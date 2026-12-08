import logging
import shlex
from unittest.mock import Mock, patch

import pytest
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone

from apps.itsm.models import Ticket, TicketLog, TicketTask, Workflow, WorkflowVersion
from apps.itsm.services.external_jobs import process_job
from apps.job_mgmt.models import JobExecution, Script, Target
from apps.job_mgmt.services.template_revision import payload_hash, script_payload

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def flow():
    script = Script.objects.create(name="读取申请", content='echo "$1"', params=[{"name": "spec", "is_required": True}], team=[1])
    target = Target.objects.create(name="执行机", ip="192.0.2.11", team=[1], ssh_user="tester", ssh_password="test-only-secret")
    auto = {"kind": "job_template", "script_id": script.id, "target_id": target.id, "table_key": "machines", "params": {"spec": "size"}}
    auto["binding"] = {"operator": "publisher", "team_id": 1, "script_hash": payload_hash(script_payload(script))}
    workflow = Workflow.objects.create(key="batch", name="批量只读")
    nodes = [{"id": "review", "type": "approval"}, {"id": "inspect", "type": "auto", "auto": auto}]
    version = WorkflowVersion.objects.create(workflow=workflow, version_no=1, is_published=True, design={"nodes": nodes})
    ticket = Ticket.objects.create(
        workflow=workflow,
        workflow_version=version,
        creator="staff",
        team=[1],
        sn="REQ-1",
        process_instance_id="parent",
        form_data={"machines": [{"size": "生产网段（上海 A）, vlan-012"}, {"size": "4 cpu"}]},
    )
    task = TicketTask.objects.create(ticket=ticket, node_id="review", process_instance_id="parent", status="done", assignee="operator")
    TicketLog.objects.create(ticket=ticket, task=task, action="approve", operator="operator")
    client = Mock()
    client.list_tasks_including_children.return_value = []
    client.get_process_instance.return_value = {"id": "parent"}
    return ticket, script, target, client, {"id": "fj1", "processInstanceId": "parent", "elementId": "inspect"}


def test_waiting_template_is_reconciled_while_flowable_lock_is_owned(flow):
    from datetime import timedelta

    from apps.itsm.services.external_jobs import poll_awaiting_job_templates

    ticket, _, _, client, job = flow
    cache.delete("itsm:awaiting-template-cursor")
    client.get_external_job.return_value = {**job, "lockOwner": "itsm", "lockExpirationTime": (timezone.now() + timedelta(seconds=30)).isoformat()}
    with (
        patch("apps.itsm.services.job_template_delivery.require_job_permission"),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise") as dispatch,
    ):
        assert not process_job(client, job)
        jobs = list(JobExecution.objects.order_by("pk"))
        JobExecution.objects.filter(pk__in=[item.pk for item in jobs]).update(status="success")
        assert poll_awaiting_job_templates(client) == 1
        assert poll_awaiting_job_templates(client) == 0
        assert dispatch.call_count == len(jobs)
    assert ticket.auto_executions.get().status == "done"
    client.complete_external_job.assert_called_once()


@pytest.mark.parametrize("engine_job", [None, "wrong_owner", "wrong_node", "wrong_process"])
def test_waiting_template_skips_unowned_or_invalid_flowable_jobs(flow, engine_job):
    from datetime import timedelta

    from apps.itsm.flowable.client import FlowableError
    from apps.itsm.services.external_jobs import poll_awaiting_job_templates

    ticket, _, _, client, job = flow
    cache.delete("itsm:awaiting-template-cursor")
    if engine_job is None:
        client.get_external_job.side_effect = FlowableError(404, "gone")
    else:
        client.get_external_job.return_value = {
            **job,
            "lockOwner": "someone-else" if engine_job == "wrong_owner" else "itsm",
            "lockExpirationTime": (timezone.now() + timedelta(seconds=30)).isoformat(),
            "processInstanceId": "other" if engine_job == "wrong_process" else job["processInstanceId"],
            "elementId": "other" if engine_job == "wrong_node" else job["elementId"],
        }
    with (
        patch("apps.itsm.services.job_template_delivery.require_job_permission"),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise"),
    ):
        assert not process_job(client, job)
        JobExecution.objects.update(status="success")
        assert poll_awaiting_job_templates(client) == 0
    assert ticket.auto_executions.get().status == "awaiting_job"
    client.complete_external_job.assert_not_called()


def test_waiting_template_acks_expired_lock_still_owned_by_same_worker(flow):
    from datetime import timedelta

    from apps.itsm.services.external_jobs import poll_awaiting_job_templates

    ticket, _, _, client, job = flow
    cache.delete("itsm:awaiting-template-cursor")
    client.get_external_job.return_value = {**job, "lockOwner": "itsm", "lockExpirationTime": (timezone.now() - timedelta(seconds=5)).isoformat()}
    with (
        patch("apps.itsm.services.job_template_delivery.require_job_permission"),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise"),
    ):
        assert not process_job(client, job)
        JobExecution.objects.update(status="success")
        assert poll_awaiting_job_templates(client) == 1
    assert ticket.auto_executions.get().status == "done"
    client.complete_external_job.assert_called_once()


def test_waiting_template_does_not_read_engine_while_local_jobs_run(flow):
    from apps.itsm.services.external_jobs import poll_awaiting_job_templates

    ticket, _, _, client, job = flow
    cache.delete("itsm:awaiting-template-cursor")
    with (
        patch("apps.itsm.services.job_template_delivery.require_job_permission"),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise"),
    ):
        assert not process_job(client, job)
        assert poll_awaiting_job_templates(client) == 0
    assert ticket.auto_executions.get().status == "awaiting_job"
    client.get_external_job.assert_not_called()


def test_waiting_template_reconciles_missing_local_job_record(flow):
    from datetime import timedelta

    from apps.itsm.services.external_jobs import poll_awaiting_job_templates

    ticket, _, _, client, job = flow
    cache.delete("itsm:awaiting-template-cursor")
    client.get_external_job.return_value = {**job, "lockOwner": "itsm", "lockExpirationTime": (timezone.now() + timedelta(seconds=30)).isoformat()}
    with (
        patch("apps.itsm.services.job_template_delivery.require_job_permission"),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise"),
    ):
        assert not process_job(client, job)
        JobExecution.objects.order_by("pk").first().delete()
        assert poll_awaiting_job_templates(client) == 0
    assert ticket.auto_executions.get().status == "failed"
    client.get_external_job.assert_called_once_with(job["id"])


def test_waiting_template_dispatches_next_batch_only_after_current_batch_finishes(flow):
    from datetime import timedelta

    from apps.itsm.services.external_jobs import poll_awaiting_job_templates

    ticket, _, _, client, job = flow
    configure_execution(ticket, mode="each", collection="form.hosts", batch_size=1, params={"spec": {"source": "item", "key": ""}})
    ticket.form_data = {"hosts": ["first", "second"]}
    ticket.save()
    cache.delete("itsm:awaiting-template-cursor")
    client.get_external_job.return_value = {**job, "lockOwner": "itsm", "lockExpirationTime": (timezone.now() + timedelta(seconds=30)).isoformat()}
    with (
        patch("apps.itsm.services.job_template_delivery.require_job_permission"),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise") as dispatch,
    ):
        assert not process_job(client, job)
        first = JobExecution.objects.get()
        assert poll_awaiting_job_templates(client) == 0
        client.get_external_job.assert_not_called()
        JobExecution.objects.filter(pk=first.pk).update(status="success")
        assert poll_awaiting_job_templates(client) == 0
        second = JobExecution.objects.latest("pk")
        assert second.pk != first.pk
        assert shlex.split(second.params) == ["second"]
        assert dispatch.call_count == 2
        assert poll_awaiting_job_templates(client) == 0
        JobExecution.objects.filter(pk=second.pk).update(status="success")
        assert poll_awaiting_job_templates(client) == 1
    assert ticket.auto_executions.get().status == "done"
    client.complete_external_job.assert_called_once()


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
def test_waiting_template_keeps_unchecked_job_after_budget_expires(flow):
    from datetime import timedelta

    from apps.itsm.services.external_jobs import poll_awaiting_job_templates

    ticket, _, _, client, job = flow
    cache.delete("itsm:awaiting-template-cursor")
    client.get_external_job.return_value = {**job, "lockOwner": "itsm", "lockExpirationTime": (timezone.now() + timedelta(seconds=30)).isoformat()}
    with (
        patch("apps.itsm.services.job_template_delivery.require_job_permission"),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise"),
    ):
        assert not process_job(client, job)
        JobExecution.objects.update(status="success")
        assert poll_awaiting_job_templates(client, limit=1, deadline=0) == 0
        client.get_external_job.assert_not_called()
        assert poll_awaiting_job_templates(client, limit=1) == 1
    assert ticket.auto_executions.get().status == "done"


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
def test_waiting_template_poll_rotates_past_long_running_jobs(flow):
    from datetime import timedelta

    from apps.itsm.services.external_jobs import poll_awaiting_job_templates

    first, _, _, client, first_job = flow
    second = Ticket.objects.create(
        workflow=first.workflow,
        workflow_version=first.workflow_version,
        creator=first.creator,
        team=[1],
        sn="REQ-2",
        process_instance_id="second",
        form_data=first.form_data,
    )
    second_task = TicketTask.objects.create(ticket=second, node_id="review", process_instance_id="second", status="done", assignee="operator")
    TicketLog.objects.create(ticket=second, task=second_task, action="approve", operator="operator")
    second_job = {**first_job, "id": "fj2", "processInstanceId": "second"}
    cache.delete("itsm:awaiting-template-cursor")
    expiry = (timezone.now() + timedelta(seconds=30)).isoformat()
    client.get_external_job.side_effect = lambda job_id: {
        **(first_job if job_id == "fj1" else second_job),
        "lockOwner": "itsm",
        "lockExpirationTime": expiry,
    }
    with (
        patch("apps.itsm.services.job_template_delivery.require_job_permission"),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise"),
    ):
        assert not process_job(client, first_job)
        assert not process_job(client, second_job)
        second_ids = [row["job_id"] for row in second.auto_executions.get().detail["job_template"]["rows"]]
        JobExecution.objects.filter(pk__in=second_ids).update(status="success")
        assert poll_awaiting_job_templates(client, limit=1) == 0
        assert poll_awaiting_job_templates(client, limit=1) == 1
    assert first.auto_executions.get().status == "awaiting_job"
    assert second.auto_executions.get().status == "done"
    client.complete_external_job.assert_called_once()
    assert [item.args[0] for item in client.get_external_job.call_args_list] == ["fj2"]


@pytest.mark.parametrize("lost_ack", [False, True])
def test_two_rows_use_real_job_records_and_wait_for_all(flow, lost_ack):
    from datetime import timedelta

    from django.utils import timezone

    from apps.itsm.flowable.client import FlowableError
    from apps.itsm.services.external_jobs import reconcile_stale_executions

    ticket, script, target, client, job = flow
    with (
        patch("apps.itsm.services.job_template_delivery.require_job_permission"),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise") as dispatch,
    ):
        assert not process_job(client, job)
        jobs = list(JobExecution.objects.order_by("pk"))
        assert len(jobs) == 2
        assert [shlex.split(record.params) for record in jobs] == [["生产网段（上海 A）, vlan-012"], ["4 cpu"]]
        assert all(
            record.executor_user == "publisher" and record.script_id == script.pk and record.target_list == [{"target_id": target.pk}]
            for record in jobs
        )
        JobExecution.objects.filter(pk=jobs[0].pk).update(status="success")
        assert not process_job(client, job)
        client.complete_external_job.assert_not_called()
        JobExecution.objects.filter(pk=jobs[1].pk).update(status="success")
        if lost_ack:
            client.complete_external_job.side_effect = FlowableError(0, "引擎完成后连接中断")
            assert not process_job(client, job)
            pending = ticket.auto_executions.get()
            assert pending.status == "executed"
            assert [r["job_id"] for r in pending.detail["job_template"]["rows"]] == [record.pk for record in jobs]
            ticket.auto_executions.update(updated_at=timezone.now() - timedelta(minutes=6))
            client.confirmed_external_job.return_value = True
            assert reconcile_stale_executions(client) == 1
        else:
            assert process_job(client, job)
        assert process_job(client, job)
        assert ticket.auto_executions.get().status == "done"
        assert dispatch.call_count == 2
    assert ticket.auto_executions.get().detail["job_template"]["rows"] == [
        {"row": i, "job_id": record.pk, "status": "success"} for i, record in enumerate(jobs, 1)
    ]
    client.complete_external_job.assert_called_once()


def test_long_running_job_waits_without_recreating_records(flow):
    from datetime import timedelta

    from django.utils import timezone

    ticket, script, _, client, job = flow
    script.timeout = 900
    script.save(update_fields=["timeout"])
    version = ticket.workflow_version
    version.design["nodes"][1]["auto"]["binding"]["script_hash"] = payload_hash(script_payload(script))
    version.save(update_fields=["design"])
    with (
        patch("apps.itsm.services.job_template_delivery.require_job_permission"),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise") as dispatch,
    ):
        assert not process_job(client, job)
        jobs = list(JobExecution.objects.order_by("pk"))
        assert len(jobs) == 2
        assert all(record.timeout == 900 for record in jobs)
        ten_minutes_ago = timezone.now() - timedelta(minutes=10)
        JobExecution.objects.filter(pk__in=[record.pk for record in jobs]).update(status="running", started_at=ten_minutes_ago)
        assert not process_job(client, job)
        assert ticket.auto_executions.get().status == "awaiting_job"
        assert dispatch.call_count == 2
        JobExecution.objects.filter(pk__in=[record.pk for record in jobs]).update(status="success")
        assert process_job(client, job)
        assert ticket.auto_executions.get().status == "done"
        assert dispatch.call_count == 2
    client.complete_external_job.assert_called_once()


@pytest.mark.parametrize(
    "invalid",
    ["domain", "target_team", "approval", "test", "last_row", "permission", "template_change", "non_scalar", "multiline", "template_syntax"],
)
def test_refuses_invalid_batch_before_dispatch(flow, invalid):
    ticket, script, target, client, job = flow
    if invalid == "domain":
        Script.objects.filter(pk=script.pk).update(domain="other")
    elif invalid == "target_team":
        target.team = [2]
        target.save()
    elif invalid == "approval":
        ticket.logs.update(action="reject")
    elif invalid == "test":
        Ticket.objects.filter(pk=ticket.pk).update(is_test=True)
    elif invalid == "template_change":
        Script.objects.filter(pk=script.pk).update(content="date")
    elif invalid in {"non_scalar", "multiline", "template_syntax"}:
        bad = {"non_scalar": [12, 13], "multiline": "multi\nline", "template_syntax": "{{ spec }}"}[invalid]
        Ticket.objects.filter(pk=ticket.pk).update(form_data={"machines": [{"size": "yes"}, {"size": bad}]})
    elif invalid == "last_row":
        Ticket.objects.filter(pk=ticket.pk).update(form_data={"machines": [{"size": "yes"}, {}]})
    with patch(
        "apps.itsm.services.job_template_delivery.require_job_permission",
        side_effect=PermissionError("缺少执行权限") if invalid == "permission" else None,
    ):
        assert not process_job(client, job)
    assert not JobExecution.objects.exists()
    assert ticket.auto_executions.get().status == "failed"


def test_job_parameter_rejects_null_character():
    from apps.itsm.services.job_template_delivery import row_parameters

    with pytest.raises(ValueError, match="控制字符"):
        row_parameters([{"name": "spec"}], {"spec": "size"}, {"size": "a\0b"})


def test_terminal_failure_keeps_original_jobs_and_blocks_ack(flow):
    ticket, script, target, client, job = flow
    with (
        patch("apps.itsm.services.job_template_delivery.require_job_permission"),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise") as dispatch,
    ):
        assert not process_job(client, job)
        jobs = list(JobExecution.objects.order_by("pk"))
        JobExecution.objects.filter(pk=jobs[0].pk).update(status="failed")
        assert not process_job(client, job)
        JobExecution.objects.filter(pk=jobs[1].pk).update(status="success")
        assert not process_job(client, job)
        assert not process_job(client, job)
        assert dispatch.call_count == 2
    execution = ticket.auto_executions.get()
    assert execution.status == "failed" and not execution.detail["retryable"]
    assert "第 1 项" in execution.detail["reason"]
    assert execution.detail["job_template"]["rows"][0]["job_id"] == jobs[0].pk
    client.complete_external_job.assert_not_called()


def test_failed_row_can_be_confirmed_success_without_new_job(flow):
    from apps.itsm.services.external_jobs import reconcile_execution, review_available

    ticket, _, _, client, job = flow
    with (
        patch("apps.itsm.services.job_template_delivery.require_job_permission"),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise") as dispatch,
    ):
        assert not process_job(client, job)
        first, second = JobExecution.objects.order_by("pk")
        JobExecution.objects.filter(pk=first.pk).update(status="failed")
        JobExecution.objects.filter(pk=second.pk).update(status="success")
        assert not process_job(client, job)
        execution = ticket.auto_executions.get()
        assert review_available(ticket, execution)
        assert reconcile_execution(
            ticket,
            execution.pk,
            "operator",
            {"review_token": execution.updated_at.isoformat(), "outcome": "executed", "row": 1, "note": "已核对目标系统流水"},
        )
        assert process_job(client, job)
        assert dispatch.call_count == 2
    assert JobExecution.objects.count() == 2
    execution = ticket.auto_executions.get()
    assert execution.status == "done"
    from apps.itsm.services.ticket.history import job_execution_progress

    assert job_execution_progress(execution.detail["job_template"])["job_records"][0]["verified_success"]


def test_successful_row_cannot_be_selected_for_failed_template_review(flow):
    from apps.itsm.services.external_jobs import reconcile_execution

    ticket, _, _, client, job = flow
    with (
        patch("apps.itsm.services.job_template_delivery.require_job_permission"),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise"),
    ):
        assert not process_job(client, job)
        first, second = JobExecution.objects.order_by("pk")
        JobExecution.objects.filter(pk=first.pk).update(status="failed")
        JobExecution.objects.filter(pk=second.pk).update(status="success")
        assert not process_job(client, job)
        execution = ticket.auto_executions.get()
        with pytest.raises(ValueError, match="作业行已变化"):
            reconcile_execution(
                ticket,
                execution.pk,
                "operator",
                {"review_token": execution.updated_at.isoformat(), "outcome": "executed", "row": 2, "note": "误选成功项"},
            )
    assert JobExecution.objects.count() == 2


def test_late_successful_job_record_can_resume_failed_template(flow):
    from apps.itsm.services.external_jobs import reconcile_execution

    ticket, _, _, client, job = flow
    with (
        patch("apps.itsm.services.job_template_delivery.require_job_permission"),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise") as dispatch,
    ):
        assert not process_job(client, job)
        first, second = JobExecution.objects.order_by("pk")
        JobExecution.objects.filter(pk=first.pk).update(status="failed")
        JobExecution.objects.filter(pk=second.pk).update(status="success")
        assert not process_job(client, job)
        JobExecution.objects.filter(pk=first.pk).update(status="success")
        execution = ticket.auto_executions.get()
        assert reconcile_execution(
            ticket,
            execution.pk,
            "operator",
            {"review_token": execution.updated_at.isoformat(), "outcome": "executed", "row": 1, "note": "作业平台已补齐成功回执"},
        )
        assert process_job(client, job)
        assert dispatch.call_count == 2


def test_confirmed_not_executed_retries_only_failed_row_with_original_params(flow):
    from apps.itsm.services.external_jobs import reconcile_execution

    ticket, _, _, client, job = flow
    with (
        patch("apps.itsm.services.job_template_delivery.require_job_permission"),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise") as dispatch,
    ):
        assert not process_job(client, job)
        first, second = JobExecution.objects.order_by("pk")
        JobExecution.objects.filter(pk=first.pk).update(status="failed")
        JobExecution.objects.filter(pk=second.pk).update(status="success")
        assert not process_job(client, job)
        execution = ticket.auto_executions.get()
        review = {"review_token": execution.updated_at.isoformat(), "outcome": "not_executed", "row": 1, "note": "已核对原作业未执行"}
        assert reconcile_execution(ticket, execution.pk, "operator", review)
        assert not reconcile_execution(ticket, execution.pk, "operator", review)
        replacement = JobExecution.objects.latest("pk")
        assert replacement.pk not in {first.pk, second.pk}
        assert replacement.params == first.params
        assert replacement.client_request_id != first.client_request_id
        assert JobExecution.objects.count() == 3
        from apps.itsm.services.ticket.history import job_execution_progress

        progress = ticket.auto_executions.get().detail["job_template"]
        assert job_execution_progress(progress)["job_records"][0]["previous_job_ids"] == [first.pk]
        assert not process_job(client, job)
        JobExecution.objects.filter(pk=replacement.pk).update(status="success")
        assert process_job(client, job)
        assert dispatch.call_count == 3
    assert ticket.auto_executions.get().status == "done"


def test_next_batch_failure_retries_frozen_pending_without_repeating_first_job(flow):
    from apps.itsm.services.external_jobs import request_retry

    ticket, _, _, client, job = flow
    configure_execution(ticket, mode="each", collection="form.hosts", batch_size=1, params={"spec": {"source": "item", "key": ""}})
    ticket.form_data = {"hosts": ["first", "second"]}
    ticket.save()
    with (
        patch("apps.itsm.services.job_template_delivery.require_job_permission", side_effect=[None, PermissionError("权限已撤回"), None]),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise") as dispatch,
    ):
        assert not process_job(client, job)
        first = JobExecution.objects.get()
        JobExecution.objects.filter(pk=first.pk).update(status="success")
        assert not process_job(client, job)
        execution = ticket.auto_executions.get()
        assert execution.detail["retryable"]
        ticket.form_data = {"hosts": ["changed"]}
        ticket.save()
        assert request_retry(ticket, execution.pk, "operator")
        assert request_retry(ticket, execution.pk, "operator")
        assert not process_job(client, job)
        second = JobExecution.objects.latest("pk")
        assert shlex.split(second.params) == ["second"]
        assert dispatch.call_count == 2
        JobExecution.objects.filter(pk=second.pk).update(status="success")
        assert process_job(client, job)


def test_job_delivery_logs_progress_and_failure_without_parameters(flow, caplog):
    ticket, _, _, client, job = flow
    with (
        caplog.at_level(logging.INFO, logger="itsm"),
        patch("apps.itsm.services.job_template_delivery.require_job_permission"),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise"),
    ):
        assert not process_job(client, job)
        jobs = list(JobExecution.objects.order_by("pk"))
        assert not process_job(client, job)
        JobExecution.objects.filter(pk=jobs[0].pk).update(status="failed")
        JobExecution.objects.filter(pk=jobs[1].pk).update(status="success")
        assert not process_job(client, job)
    execution = ticket.auto_executions.get()
    messages = [record.getMessage() for record in caplog.records]
    progress = [message for message in messages if "event=itsm_job_template_transition" in message]
    assert len([message for message in progress if "to_state=awaiting_job" in message]) == 1
    assert any(f"ticket_id={ticket.pk} execution_id={execution.pk}" in message and "to_state=failed row_count=2" in message for message in progress)
    assert all("生产网段" not in message and "4 cpu" not in message for message in messages)


def test_portal_submission_stamps_the_selected_authorized_team(flow):
    from apps.core.openapi.identity import CallerIdentity
    from apps.itsm.services.ticket.service import TicketService
    from apps.system_mgmt.models import Group

    existing, _, _, _, _ = flow
    Group.objects.get_or_create(pk=1, defaults={"name": "one"})
    Group.objects.get_or_create(pk=2, defaults={"name": "two"})
    identity = CallerIdentity(user="new-user", domain=existing.domain, credential_type="jwt", team_ids=[1, 2])
    version = existing.workflow_version
    with patch.object(TicketService, "_resume_creation", side_effect=lambda t: t):
        ticket = TicketService(identity=identity, current_team=1).create(version, {}, "new-user")
        assert ticket.team == [1]
        with pytest.raises(PermissionError):
            TicketService(identity=identity, current_team=2).create(version, {}, "new-user")
        identity.team_ids = [2]
        with pytest.raises(PermissionError):
            TicketService(identity=identity, current_team=1).create(version, {}, "new-user")


def test_publisher_requires_live_job_permission_in_selected_team():
    from apps.base.models import User as LoginUser
    from apps.itsm.services.job_template_delivery import require_job_permission
    from apps.system_mgmt.models import Group, Menu, Role, User

    group = Group.objects.create(name="作业域")
    other = Group.objects.create(name="其他域")
    right = Menu.objects.create(name="quick_exec-Add", app="job")
    role = Role.objects.create(name="run", app="job", menu_list=[right.pk])
    group.roles.add(role)
    actor = User.objects.create(username="publisher", group_list=[group.pk, other.pk])
    LoginUser.objects.create(username="publisher", domain="domain.com", is_active=True)
    require_job_permission(actor.username, actor.domain, group.pk)
    with pytest.raises(PermissionError):
        require_job_permission(actor.username, actor.domain, other.pk)
    actor.disabled = True
    actor.save()
    with pytest.raises(PermissionError):
        require_job_permission(actor.username, actor.domain, group.pk)


def configure_execution(ticket, **config):
    design = ticket.workflow_version.design
    design["nodes"][1]["auto"].update(config)
    ticket.workflow_version.save(update_fields=["design"])


@pytest.mark.parametrize("failed", [False, True])
def test_batches_wait_for_success_and_freeze_parameters(flow, failed):
    ticket, _, _, client, job = flow
    configure_execution(ticket, mode="each", collection="form.hosts", batch_size=2, params={"spec": {"source": "item", "key": ""}})
    ticket.form_data = {"hosts": ["a", "b", "c"]}
    ticket.save()
    with (
        patch("apps.itsm.services.job_template_delivery.require_job_permission"),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise") as dispatch,
    ):
        assert not process_job(client, job)
        summary = ticket.auto_executions.get().detail["job_template"]
        assert (summary["mode"], summary["batch_size"], summary["total"]) == ("each", 2, 3)
        assert dispatch.call_count == 2
        ticket.form_data = {"hosts": ["changed"]}
        ticket.save()
        first, second = JobExecution.objects.order_by("id")
        JobExecution.objects.filter(pk=first.pk).update(status="success")
        assert not process_job(client, job)
        assert dispatch.call_count == 2
        JobExecution.objects.filter(pk=second.pk).update(status="failed" if failed else "success")
        assert not process_job(client, job)
        if failed:
            assert ticket.auto_executions.get().status == "failed"
            assert dispatch.call_count == 2
        else:
            last = JobExecution.objects.latest("id")
            assert shlex.split(last.params) == ["c"]
            assert not process_job(client, job)
            JobExecution.objects.filter(pk=last.pk).update(status="success")
            assert process_job(client, job)
            assert dispatch.call_count == 3


@pytest.mark.parametrize("source,key,expected", [("system", "sn", "REQ-1"), ("literal", "sample", "sample"), ("form", "region", "east")])
def test_once_uses_scalar_parameters_without_collection(flow, source, key, expected):
    ticket, _, _, client, job = flow
    configure_execution(ticket, mode="once", params={"spec": {"source": source, "key": key}})
    ticket.form_data = {"region": "east"}
    ticket.save()
    with (
        patch("apps.itsm.services.job_template_delivery.require_job_permission"),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise"),
    ):
        assert not process_job(client, job)
        assert shlex.split(JobExecution.objects.get().params) == [expected]


def test_uses_upstream_output_collection(flow):
    ticket, _, _, client, job = flow
    configure_execution(ticket, mode="each", collection="output.found", params={"spec": {"source": "item", "key": "host"}})
    ticket.workflow_version.design["nodes"].append({"id": "lookup", "type": "auto", "auto": {"kind": "integration", "result_field": "found"}})
    ticket.workflow_version.save()
    ticket.form_data = {"found": [{"host": "abc"}]}
    ticket.save()
    with (
        patch("apps.itsm.services.job_template_delivery.require_job_permission"),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise"),
    ):
        assert not process_job(client, job)
        assert shlex.split(JobExecution.objects.get().params) == ["abc"]


@pytest.mark.parametrize("bad", ["required_last", "invalid_batch", "not_collection", "unknown_output", "no_item", "oversized"])
def test_batch_preflight_dispatches_nothing_on_invalid_input(flow, bad):
    ticket, _, _, client, job = flow
    params = {"spec": {"source": "item", "key": ""}}
    configure_execution(
        ticket,
        mode="once" if bad == "no_item" else "each",
        collection="output.hosts" if bad == "unknown_output" else "form.hosts",
        batch_size=0 if bad == "invalid_batch" else 1,
        params=params,
    )
    value = {"required_last": ["first", ""], "not_collection": "a", "oversized": ["a"] * 101}
    ticket.form_data = {"hosts": value.get(bad, ["a"])}
    ticket.save()
    with (
        patch("apps.itsm.services.job_template_delivery.require_job_permission"),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise") as dispatch,
    ):
        assert not process_job(client, job)
        assert ticket.auto_executions.get().status == "failed"
        assert not JobExecution.objects.exists()
        dispatch.assert_not_called()


def test_rechecks_authorization_before_next_batch(flow):
    ticket, _, _, client, job = flow
    configure_execution(ticket, batch_size=1)
    with (
        patch("apps.itsm.services.job_template_delivery.require_job_permission", side_effect=[None, PermissionError("权限已撤回")]),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise") as dispatch,
    ):
        assert not process_job(client, job)
        JobExecution.objects.all().update(status="success")
        assert not process_job(client, job)
        assert dispatch.call_count == 1
        execution = ticket.auto_executions.get()
        assert execution.detail["retryable"] and execution.detail["reason"] == "权限已撤回"


def test_inflight_legacy_receipts_finish_without_rerunning_jobs(flow):
    ticket, _, _, client, job = flow
    with (
        patch("apps.itsm.services.job_template_delivery.require_job_permission"),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise") as dispatch,
    ):
        assert not process_job(client, job)
        execution = ticket.auto_executions.get()
        execution.detail["job_template"] = {"rows": execution.detail["job_template"]["rows"]}
        execution.save()
        JobExecution.objects.all().update(status="success")
        assert process_job(client, job)
        assert dispatch.call_count == 2


def test_parallel_mode_dispatches_all_items_and_waits_for_every_result(flow):
    ticket, _, _, client, job = flow
    configure_execution(ticket, mode="each", dispatch_mode="parallel", collection="form.machines")
    with (
        patch("apps.itsm.services.job_template_delivery.require_job_permission"),
        patch("apps.job_mgmt.services.execution_service.ExecutionService._dispatch_or_raise") as dispatch,
    ):
        assert not process_job(client, job)
        records = list(JobExecution.objects.order_by("pk"))
        assert len(records) == 2
        progress = ticket.auto_executions.get().detail["job_template"]
        assert progress["dispatch_mode"] == "parallel" and progress["batch_size"] == 2
        JobExecution.objects.filter(pk=records[0].pk).update(status="success")
        assert not process_job(client, job)
        assert dispatch.call_count == 2
        JobExecution.objects.filter(pk=records[1].pk).update(status="success")
        assert process_job(client, job)
