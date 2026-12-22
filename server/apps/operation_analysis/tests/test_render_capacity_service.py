from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest
from django.db import connections
from django.utils import timezone

from apps.operation_analysis.models.subscription_models import DashboardReportExecution as Execution
from apps.operation_analysis.services.execution_service import DashboardReportExecutionService
from apps.operation_analysis.tasks.tasks import render_dashboard_report_task as render


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("configured,limit", [("1", 1), ("2", 2), ("8", 2)])
def test_shared_workers_defer_excess_reports_without_claiming_them(mocker, monkeypatch, configured, limit):
    monkeypatch.setenv("DASHBOARD_REPORT_RENDER_CONCURRENCY", configured)
    ids = [Execution.objects.create(creator="report-test").pk for _ in range(4)]
    start = Barrier(len(ids), timeout=15)
    taken = Barrier(len(ids), timeout=15)

    def execute(pk):
        taken.wait()
        return Execution.objects.get(pk=pk)

    def defer(*args, **kwargs):
        taken.wait()

    mocker.patch("apps.operation_analysis.tasks.tasks.ExecutionOrchestrator.execute", side_effect=execute)
    publish = mocker.patch.object(render, "apply_async", side_effect=defer)

    def submit(pk):
        try:
            start.wait()
            return render(pk)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=len(ids)) as pool:
        results = list(pool.map(submit, ids))
    pending = set(Execution.objects.filter(pk__in=ids, status=Execution.Status.PENDING, started_at=None).values_list("pk", flat=True))
    assert sum(result["claimed"] for result in results) == limit
    assert len(pending) == len(ids) - limit
    assert publish.call_count == len(pending)
    assert {call.kwargs["args"][0] for call in publish.call_args_list} == pending
    assert all(call.kwargs["countdown"] > 0 for call in publish.call_args_list)
    mocker.patch("apps.operation_analysis.tasks.tasks.ExecutionOrchestrator.execute", side_effect=lambda pk: Execution.objects.get(pk=pk))
    for pk in pending:
        assert render(pk)["claimed"]
        assert not render(pk)["claimed"]
    assert publish.call_count == len(pending)


@pytest.mark.django_db
def test_late_dispatch_failure_cannot_overwrite_a_claimed_report():
    pending = Execution.objects.create(creator="report-test")
    assert DashboardReportExecutionService.claim_execution(pending.pk, render_slot=1)

    DashboardReportExecutionService.transition(pending, Execution.Status.FAILED, failure_stage="render")

    pending.refresh_from_db()
    assert pending.status == Execution.Status.RUNNING
    assert pending.render_slot == 1
    assert pending.finished_at is None
    assert not pending.failure_stage


@pytest.mark.django_db
def test_failed_deferred_dispatch_marks_unclaimed_report_failed(mocker, monkeypatch):
    monkeypatch.setenv("DASHBOARD_REPORT_RENDER_CONCURRENCY", "1")
    Execution.objects.create(creator="report-test", render_slot=1, started_at=timezone.now(), status=Execution.Status.RUNNING)
    waiting = Execution.objects.create(creator="report-test")
    mocker.patch.object(render, "apply_async", side_effect=RuntimeError("broker unavailable"))
    assert not render(waiting.pk)["claimed"]
    waiting.refresh_from_db()
    assert waiting.status == Execution.Status.FAILED
    assert waiting.failure_stage == "render"
    assert waiting.finished_at is not None
    assert waiting.render_slot is None


@pytest.mark.django_db
def test_render_failure_releases_slot_without_replaying_the_attempt(mocker):
    execution = Execution.objects.create(creator="report-test")
    run = mocker.patch("apps.operation_analysis.tasks.tasks.ExecutionOrchestrator.execute", side_effect=RuntimeError("render failed"))
    with pytest.raises(RuntimeError, match="render failed"):
        render(execution.pk)
    execution.refresh_from_db()
    assert execution.render_slot is None
    assert not render(execution.pk)["claimed"]
    run.assert_called_once_with(execution.pk)


@pytest.mark.django_db
def test_business_timeout_does_not_free_live_slot_and_hard_kill_cannot_block_it_forever(mocker, monkeypatch):
    monkeypatch.setenv("DASHBOARD_REPORT_RENDER_CONCURRENCY", "1")
    previous = Execution.objects.create(creator="report-test", render_slot=1, started_at=timezone.now(), status=Execution.Status.FAILED)
    waiting = Execution.objects.create(creator="report-test")
    publish = mocker.patch.object(render, "apply_async")
    run = mocker.patch("apps.operation_analysis.tasks.tasks.ExecutionOrchestrator.execute", return_value=waiting)
    assert not render(waiting.pk)["claimed"]
    assert not render(previous.pk)["claimed"]
    publish.assert_called_once()
    run.assert_not_called()
    Execution.objects.filter(pk=previous.pk).update(started_at=timezone.now() - timedelta(seconds=render.time_limit + 61))
    assert render(waiting.pk)["claimed"]
    run.assert_called_once_with(waiting.pk)
    assert not Execution.objects.filter(render_slot__isnull=False).exists()
