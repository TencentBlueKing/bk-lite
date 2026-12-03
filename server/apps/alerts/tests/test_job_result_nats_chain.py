"""告警自愈作业终态经 NATS 写回执行记录的整链。

节点查询、脚本下发、Celery broker 和 NATS broker 不在这条链路里，测试里替换掉。
作业入库、终态组包、RPC 信封、listener 按主题分发、以及执行记录回写都走真实代码。
发布在 Celery 任务里结束；listener 再按真实 handler 分发。分发会换线程，
所以这些测试提交事务，让那条线程能读到已落库的执行记录。
"""

import asyncio
import json
from contextlib import contextmanager

import pytest

from apps.alerts.action.handlers.job import JobActionHandler
from apps.alerts.models.action import ActionExecution, ActionRule
from apps.alerts.models.models import Alert
from apps.alerts.nats.job_result import job_result_subject
from apps.alerts.tasks.action_tasks import retry_alert_job_result
from apps.job_mgmt.constants import ExecutionStatus
from apps.job_mgmt.models import JobExecution, Script
from apps.job_mgmt.services.execution_base_service import ExecutionTaskBaseService
from nats_client.management.commands.nats_listener import Command
from nats_client.registry import default_registry

STDOUT = "SECRET-STDOUT-SHOULD-NOT-LEAK"
TARGET = {"node_id": "n1", "name": "WeOpsX部署机", "ip": "10.6.22.34", "os": "linux", "cloud_region_id": 1}
NATS_TASK = "apps.job_mgmt.tasks.do_nats_callback_task"


def _consume(subject, body):
    """发布已经结束，再走 listener.handler → nats_handler。"""
    asyncio.run(Command().handler(subject, body))


@contextmanager
def _loopback():
    published = []
    tasks = []
    errors = []
    delivered = 0

    class _Client:
        async def publish(self, subject, payload):
            body = payload.decode() if isinstance(payload, (bytes, bytearray)) else payload
            published.append((subject, body))

        async def close(self):
            return None

    async def _client(*_args, **_kwargs):
        return _Client()

    def send_task(name, args=None, **_kwargs):
        nonlocal delivered
        tasks.append(name)
        if name != NATS_TASK:
            raise AssertionError(name)
        from apps.job_mgmt.tasks import do_nats_callback_task

        do_nats_callback_task(*(args or []))
        pending = published[delivered:]
        delivered = len(published)
        for subject, body in pending:
            try:
                _consume(subject, body)
            except Exception as exc:
                errors.append(exc)

    from unittest.mock import patch

    with (
        patch("nats_client.clients.get_nc_client", _client),
        patch("apps.job_mgmt.services.callback_service.current_app.send_task", send_task),
    ):
        yield published, tasks, errors


def _prepare(name):
    script = Script.objects.create(name=name, content="echo ok", script_type="shell", team=[1])
    alert = Alert.objects.create(
        alert_id=name,
        fingerprint=name[:32],
        title="t",
        content="c",
        level="1",
        team=[1],
        labels={"ip": TARGET["ip"]},
    )
    rule = ActionRule.objects.create(
        name=name,
        team=[1],
        action_config={
            "script_id": script.id,
            "target_binding": {"source": "node_mgmt", "match_by": "ip", "host_field": "ip"},
        },
    )
    execution = ActionExecution.objects.create(
        rule=rule,
        alert=alert,
        trigger_event="manual",
        trigger_type="manual",
        idempotency_key=name,
        status="pending",
        action_type="job",
    )
    return alert, rule, execution


def _execute(monkeypatch, alert, rule, execution, on_dispatch=None):
    monkeypatch.setenv("IS_LOCAL_RPC", "1")

    def dispatch(_task, job):
        job.celery_task_id = "chain"
        job.save(update_fields=["celery_task_id", "updated_at"])
        if on_dispatch is not None:
            on_dispatch(job)
        return "chain"

    from unittest.mock import patch

    with (
        patch("apps.job_mgmt.nats_api.dispatch_celery_task", dispatch),
        patch("apps.alerts.action.handlers.job.resolve_node_target", return_value=TARGET),
    ):
        JobActionHandler().execute(rule, alert, execution)


def _host_result(status):
    return [{"ip": TARGET["ip"], "status": status, "stdout": STDOUT}]


def _assert_envelope(published, job):
    assert len(published) == 1
    subject, body = published[0]
    assert subject == job.callback_subject == job_result_subject()
    assert default_registry.registry[subject]["name"] == "alert_job_result"
    message = json.loads(body)
    assert message["args"] == []
    data = message["kwargs"]["data"]
    assert data["task_id"] == job.id
    assert data["status"] == job.status
    assert data["execution_results"][0]["stdout"] == STDOUT
    return data


@pytest.mark.django_db(transaction=True)
def test_finished_job_publishes_nats_and_marks_execution_success(monkeypatch):
    alert, rule, execution = _prepare("nats-chain-ok")
    with _loopback() as (published, tasks, errors):
        _execute(monkeypatch, alert, rule, execution)
        execution.refresh_from_db()
        assert execution.status == "running", execution.result
        job = JobExecution.objects.get(id=execution.job_task_id)
        assert job.callback_type == "nats"
        assert not job.callback_url
        ExecutionTaskBaseService.finalize_execution(job, "chain", _host_result(ExecutionStatus.SUCCESS))

    assert errors == []
    assert tasks == [NATS_TASK]
    job.refresh_from_db()
    _assert_envelope(published, job)
    execution.refresh_from_db()
    assert execution.status == "success"
    assert execution.result["target_ip"] == TARGET["ip"]
    assert execution.result["success_count"] == 1
    assert execution.result["failed_count"] == 0
    assert execution.result["raw_status"] == "success"
    assert execution.result["finished_at"] == job.finished_at.isoformat()
    assert STDOUT not in str(execution.result)


@pytest.mark.django_db(transaction=True)
def test_failed_job_publishes_nats_and_marks_execution_failed(monkeypatch):
    alert, rule, execution = _prepare("nats-chain-fail")
    with _loopback() as (published, tasks, errors):
        _execute(monkeypatch, alert, rule, execution)
        job = JobExecution.objects.get(id=execution.job_task_id)
        ExecutionTaskBaseService.finalize_execution(job, "chain", _host_result(ExecutionStatus.FAILED))

    assert errors == []
    assert tasks == [NATS_TASK]
    job.refresh_from_db()
    data = _assert_envelope(published, job)
    assert data["failed_count"] == 1
    execution.refresh_from_db()
    assert execution.status == "failed"
    assert execution.result["raw_status"] == "failed"
    assert execution.result["target_ip"] == TARGET["ip"]
    assert STDOUT not in str(execution.result)


@pytest.mark.django_db(transaction=True)
def test_result_arriving_before_task_link_retries_over_same_nats_chain(monkeypatch):
    alert, rule, execution = _prepare("nats-chain-early")
    recorded = []

    def _capture(payload):
        recorded.append(payload)

    from unittest.mock import patch

    with (
        _loopback() as (published, tasks, errors),
        patch("apps.alerts.tasks.action_tasks.retry_alert_job_result.delay", _capture),
    ):

        def _finish_before_link(job):
            current = ActionExecution.objects.get(id=execution.id)
            assert current.job_task_id is None
            assert current.status == "pending"
            ExecutionTaskBaseService.finalize_execution(job, "chain", _host_result(ExecutionStatus.SUCCESS))

        _execute(monkeypatch, alert, rule, execution, on_dispatch=_finish_before_link)

    assert errors == []
    assert tasks == [NATS_TASK]
    assert len(recorded) == 1
    assert recorded[0]["status"] == "success"
    assert "execution_results" not in recorded[0]
    assert STDOUT not in str(recorded[0])
    execution.refresh_from_db()
    assert execution.status == "running"
    assert execution.job_task_id == JobExecution.objects.get().id

    assert retry_alert_job_result.run(recorded[0]) == "updated"
    execution.refresh_from_db()
    assert execution.status == "success"
    assert execution.result["target_ip"] == TARGET["ip"]
    assert STDOUT not in str(execution.result)
    _assert_envelope(published, JobExecution.objects.get(id=execution.job_task_id))
