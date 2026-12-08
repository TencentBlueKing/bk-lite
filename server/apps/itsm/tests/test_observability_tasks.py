import logging
from unittest.mock import Mock, patch

from django.test import override_settings

from apps.itsm.flowable.client import FlowableError
from apps.itsm.tasks import auto_tick


@override_settings(FLOWABLE_PASSWORD="test-only")
def test_auto_tick_logs_acquire_failure_without_response_body(caplog):
    client = Mock()
    client.acquire_jobs.side_effect = [FlowableError(503, "private-secret"), []]
    with (
        caplog.at_level(logging.WARNING, logger="itsm"),
        patch("apps.itsm.flowable.client.FlowableClient", return_value=client),
        patch("apps.itsm.services.todo_sync.drain_deliveries"),
        patch("apps.itsm.services.ticket.start_recovery.reconcile_starts", return_value=0),
        patch("apps.itsm.services.ticket.manual_recovery.reconcile_manual_operations", return_value=0),
        patch("apps.itsm.services.external_jobs.reconcile_stale_executions", return_value=0),
        patch("apps.itsm.services.external_jobs.poll_awaiting_job_templates", return_value=0),
        patch("apps.itsm.services.external_jobs.reconcile_tickets", return_value=0),
    ):
        assert auto_tick()["acquired"] == 0
    messages = [record.getMessage() for record in caplog.records]
    assert any("event=itsm_auto_acquire_failed topic=itsm.auto" in message for message in messages)
    assert all("private-secret" not in message for message in messages)


@override_settings(FLOWABLE_PASSWORD="test-only")
def test_auto_tick_drains_full_batches_within_one_schedule():
    client = Mock()
    jobs = [{"id": f"job-{index}"} for index in range(12)]
    client.acquire_jobs.side_effect = [jobs[:5], jobs[5:10], jobs[10:], []]
    with (
        patch("apps.itsm.flowable.client.FlowableClient", return_value=client),
        patch("apps.itsm.services.todo_sync.drain_deliveries"),
        patch("apps.itsm.services.ticket.start_recovery.reconcile_starts", return_value=0),
        patch("apps.itsm.services.ticket.manual_recovery.reconcile_manual_operations", return_value=0),
        patch("apps.itsm.services.external_jobs.reconcile_stale_executions", return_value=0),
        patch("apps.itsm.services.external_jobs.poll_awaiting_job_templates", return_value=0) as resume,
        patch("apps.itsm.services.external_jobs.reconcile_tickets", return_value=0),
        patch("apps.itsm.services.external_jobs.process_job", return_value=True) as process,
    ):
        assert auto_tick()["acquired"] == 12
    assert [call.args[0] for call in process.call_args_list] == [client] * 12
    assert [call.args[1] for call in process.call_args_list] == jobs
    assert [call.args[0] for call in client.acquire_jobs.call_args_list] == ["itsm.auto"] * 3 + ["itsm.notify"]
    resume.assert_called_once()


@override_settings(FLOWABLE_PASSWORD="test-only")
def test_auto_tick_time_budget_still_checks_notice_topic():
    client = Mock()
    client.acquire_jobs.side_effect = [[{"id": str(index)} for index in range(5)], []]
    with (
        patch("apps.itsm.flowable.client.FlowableClient", return_value=client),
        patch("apps.itsm.tasks.time.monotonic", side_effect=[0, 16]),
        patch("apps.itsm.services.todo_sync.drain_deliveries"),
        patch("apps.itsm.services.ticket.start_recovery.reconcile_starts", return_value=0),
        patch("apps.itsm.services.ticket.manual_recovery.reconcile_manual_operations", return_value=0),
        patch("apps.itsm.services.external_jobs.reconcile_stale_executions", return_value=0),
        patch("apps.itsm.services.external_jobs.poll_awaiting_job_templates", return_value=0),
        patch("apps.itsm.services.external_jobs.reconcile_tickets", return_value=0),
        patch("apps.itsm.services.external_jobs.process_job", return_value=True),
    ):
        assert auto_tick()["acquired"] == 5
    assert [call.args[0] for call in client.acquire_jobs.call_args_list] == ["itsm.auto", "itsm.notify"]


@override_settings(FLOWABLE_PASSWORD="test-only")
def test_auto_tick_checks_waiting_jobs_before_new_jobs_exhaust_budget():
    client = Mock()
    order = []

    def acquire(topic):
        order.append(topic)
        return [{"id": str(index)} for index in range(5)] if topic == "itsm.auto" else []

    def poll(_client, *, deadline):
        order.append("waiting")
        return int(order == ["waiting"] and deadline == 15)

    client.acquire_jobs.side_effect = acquire
    with (
        patch("apps.itsm.flowable.client.FlowableClient", return_value=client),
        patch("apps.itsm.tasks.time.monotonic", side_effect=[0, 16]),
        patch("apps.itsm.services.todo_sync.drain_deliveries"),
        patch("apps.itsm.services.ticket.start_recovery.reconcile_starts", return_value=0),
        patch("apps.itsm.services.ticket.manual_recovery.reconcile_manual_operations", return_value=0),
        patch("apps.itsm.services.external_jobs.reconcile_stale_executions", return_value=0),
        patch("apps.itsm.services.external_jobs.poll_awaiting_job_templates", side_effect=poll),
        patch("apps.itsm.services.external_jobs.reconcile_tickets", return_value=0),
        patch("apps.itsm.services.external_jobs.process_job", return_value=True),
    ):
        result = auto_tick()
    assert result["resumed"] == 1
    assert order == ["waiting", "itsm.auto", "itsm.notify"]
