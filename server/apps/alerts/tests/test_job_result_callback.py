"""作业 NATS 终态写回告警执行记录。"""

from unittest.mock import patch

import pytest
from celery.exceptions import MaxRetriesExceededError, Retry

from apps.alerts.action.job_result import apply_job_result
from apps.alerts.models.action import ActionExecution, ActionRule
from apps.alerts.models.models import Alert
from apps.alerts.nats.job_result import alert_job_result, job_result_subject
from apps.alerts.tasks.action_tasks import retry_alert_job_result

STDOUT_SENTINEL = "SECRET-STDOUT-SHOULD-NOT-LEAK"


def _execution(task_id=53, status="running", result=None):
    alert = Alert.objects.create(alert_id=f"A-{task_id}", fingerprint=f"fp-{task_id}", title="t", content="c", level="1")
    rule = ActionRule.objects.create(name="r", team=[1])
    return ActionExecution.objects.create(
        rule=rule,
        alert=alert,
        trigger_event="manual",
        trigger_type="manual",
        idempotency_key=f"k-{task_id}",
        status=status,
        action_type="job",
        job_task_id=task_id,
        result=result or {"target_ip": "10.6.22.34", "mode": "from_alert"},
    )


def _payload(task_id=53, status="success"):
    return {
        "task_id": task_id,
        "status": status,
        "total_count": 1,
        "success_count": 1 if status == "success" else 0,
        "failed_count": 0 if status == "success" else 1,
        "finished_at": "2026-11-30T09:40:04+00:00",
        "execution_results": [{"stdout": STDOUT_SENTINEL}],
    }


def test_subject_follows_nats_namespace(settings):
    settings.NATS_NAMESPACE = "weopsx"
    assert job_result_subject() == "weopsx.alert_job_result"


@pytest.mark.django_db
def test_apply_success_keeps_target_and_hides_stdout():
    execution = _execution()
    with patch("apps.alerts.action.job_result.logger") as log:
        assert apply_job_result(_payload()) == "updated"
    execution.refresh_from_db()
    assert execution.status == "success"
    assert execution.result["target_ip"] == "10.6.22.34"
    assert execution.result["success_count"] == 1
    assert STDOUT_SENTINEL not in str(execution.result)
    template, execution_id, task_id, status = log.info.call_args[0]
    rendered = template % (execution_id, task_id, status)
    assert template == "[callback] ActionExecution 状态已更新: id=%s, job_task_id=%s, status=%s"
    assert rendered == f"[callback] ActionExecution 状态已更新: id={execution.id}, job_task_id=53, status=success"
    assert STDOUT_SENTINEL not in rendered


@pytest.mark.django_db
def test_apply_non_success_marks_failed():
    execution = _execution(task_id=54)
    assert apply_job_result(_payload(task_id=54, status="timeout")) == "updated"
    execution.refresh_from_db()
    assert execution.status == "failed"
    assert execution.result["raw_status"] == "timeout"


@pytest.mark.django_db
def test_apply_string_task_id_matches():
    execution = _execution(task_id=55)
    assert apply_job_result(_payload(task_id="55")) == "updated"
    execution.refresh_from_db()
    assert execution.status == "success"


@pytest.mark.django_db
def test_missing_task_schedules_retry_without_stdout():
    with patch("apps.alerts.tasks.action_tasks.retry_alert_job_result.delay") as delay:
        result = alert_job_result(_payload(task_id=99))
    assert result["outcome"] == "missing"
    delayed = delay.call_args[0][0]
    assert delayed["task_id"] == 99
    assert delayed["status"] == "success"
    assert "execution_results" not in delayed
    assert STDOUT_SENTINEL not in str(delayed)


@pytest.mark.django_db
def test_retry_task_retries_while_unlinked():
    with patch.object(retry_alert_job_result, "retry", side_effect=Retry()) as retry:
        with pytest.raises(Retry):
            retry_alert_job_result.run({"task_id": 99, "status": "success"})
    retry.assert_called_once()


@pytest.mark.django_db
def test_retry_task_warns_once_when_exhausted():
    with patch.object(retry_alert_job_result, "retry", side_effect=MaxRetriesExceededError()) as retry, patch(
        "apps.alerts.tasks.action_tasks.logger"
    ) as log:
        assert retry_alert_job_result.run({"task_id": 99, "status": "success", "execution_results": [{"stdout": STDOUT_SENTINEL}]}) == "missing"
    retry.assert_called_once()
    template, task_id = log.warning.call_args[0]
    rendered = template % task_id
    assert template == "event=alert_job_result_unmatched job_task_id=%s failed_stage=match error_type=not_found"
    assert rendered == "event=alert_job_result_unmatched job_task_id=99 failed_stage=match error_type=not_found"
    assert STDOUT_SENTINEL not in rendered
    assert log.exception.call_count == 0


def test_invalid_task_id_is_ignored():
    assert apply_job_result({"status": "success"}) == "ignored"
    assert apply_job_result({"task_id": True, "status": "success"}) == "ignored"
    assert apply_job_result("not-a-dict") == "ignored"
