"""策略最近一次扫描：五条写入路径、被锁轮次、失败日志只有一个 traceback。"""

import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from django.db.models.query import QuerySet

from apps.core.logger import SafeLogException
from apps.monitor.constants.alert_policy import AlertConstants
from apps.monitor.models.monitor_object import MonitorInstance, MonitorObject
from apps.monitor.models.monitor_policy import MonitorPolicy
from apps.monitor.services.policy_scan_record import classify_scan_result, stage_for_step
from apps.monitor.tasks.monitor_policy import PolicyScanSingleton, _pending_policy_id, scan_policy_task
from apps.monitor.tasks.services.policy_scan.scanner import MonitorPolicyScan

pytestmark = pytest.mark.django_db

SECRET = "SENTINEL_QUERY_SECRET_9912"


def _policy(**kwargs):
    obj = MonitorObject.objects.create(name=kwargs.pop("obj_name", "ScanObj"), level="base")
    base = dict(
        monitor_object=obj,
        name="scan-policy",
        algorithm="max",
        query_condition={"type": "pmq", "query": "up", "instance_id_keys": ["instance_id"]},
        source={"type": "instance", "values": ["('host-1',)"]},
        group_by=["instance_id"],
        enable=True,
        enable_alerts=["threshold"],
        period={"type": "min", "value": 5},
        last_run_time=None,
    )
    base.update(kwargs)
    return MonitorPolicy.objects.create(**base)


def _instance(monitor_object, instance_id="('host-1',)"):
    return MonitorInstance.objects.create(
        id=instance_id,
        name="host-1",
        monitor_object=monitor_object,
    )


class TestClassifyScanResult:
    def test_alert_events_are_ok_even_when_the_query_hit_nothing(self):
        assert classify_scan_result(covered=3, hit=0, alert_events=1) == "ok"

    def test_hits_without_crossing_the_line_are_below_threshold(self):
        assert classify_scan_result(covered=3, hit=2, alert_events=0) == "below_threshold"

    def test_covered_instances_with_no_hit_are_zero_hit(self):
        assert classify_scan_result(covered=3, hit=0, alert_events=0) == "zero_hit"

    def test_no_covered_instance_is_no_instance(self):
        assert classify_scan_result(covered=0, hit=0, alert_events=0) == "no_instance"

    def test_alert_events_outrank_hits(self):
        assert classify_scan_result(covered=3, hit=4, alert_events=1) == "ok"


def test_timeout_inside_the_query_step_is_stage_query():
    assert stage_for_step("Process threshold alerts", TimeoutError("slow")) == "query"
    assert stage_for_step("Process threshold alerts", ValueError("bad")) == "detect"
    assert stage_for_step("Set monitor instance key", TimeoutError("slow")) == "pre_check"
    assert stage_for_step("Create events and alerts", RuntimeError("db")) == "persist"


def test_success_writes_result_in_the_same_update_as_the_watermark(mocker):
    policy = _policy()
    scan_time_box = {}
    calls = []
    real_update = QuerySet.update

    def spy(self, **kwargs):
        if "last_run_time" in kwargs or "last_scan_result" in kwargs:
            calls.append(dict(kwargs))
        return real_update(self, **kwargs)

    mocker.patch.object(QuerySet, "update", spy)
    mocker.patch(
        "apps.monitor.tasks.monitor_policy.MonitorPolicyScan",
        return_value=SimpleNamespace(
            run=lambda: {
                "result": "ok",
                "covered": 4,
                "hit": 2,
                "new_alerts": 1,
                "stage": "detect",
            }
        ),
    )

    out = scan_policy_task(policy.id)

    assert out["success"] is True
    policy.refresh_from_db()
    assert policy.last_scan_result == "ok"
    assert policy.last_scan_detail["covered"] == 4
    assert policy.last_scan_detail["hit"] == 2
    assert policy.last_scan_detail["new_alerts"] == 1
    assert "locked_rounds" not in policy.last_scan_detail
    assert "locked_since" not in policy.last_scan_detail
    watermark_writes = [item for item in calls if item.get("last_run_time") is not None]
    assert len(watermark_writes) == 1
    assert watermark_writes[0]["last_scan_result"] == "ok"
    assert watermark_writes[0]["last_run_time"] == policy.last_run_time
    scan_time_box["at"] = policy.last_run_time
    assert policy.last_scan_at == scan_time_box["at"]
    assert policy.last_scan_detail["window_end"] == policy.last_run_time.isoformat()


def test_backfill_keeps_only_the_last_window(mocker):
    behind = datetime.now(timezone.utc) - timedelta(minutes=5 * 10 + 1)
    policy = _policy(last_run_time=behind, source={})
    windows = [
        {"result": "zero_hit", "covered": 2, "hit": 0, "new_alerts": 0, "stage": "detect"},
        {"result": "below_threshold", "covered": 2, "hit": 1, "new_alerts": 0, "stage": "detect"},
        {"result": "ok", "covered": 2, "hit": 3, "new_alerts": 1, "stage": "detect"},
    ]
    mocker.patch(
        "apps.monitor.tasks.monitor_policy.MonitorPolicyScan",
        return_value=SimpleNamespace(run=lambda: windows.pop(0)),
    )

    out = scan_policy_task(policy.id)

    assert out["success"] is True
    policy.refresh_from_db()
    assert policy.last_scan_result == "ok"
    assert policy.last_scan_detail["hit"] == 3
    assert policy.last_scan_detail["new_alerts"] == 1
    assert policy.last_run_time == behind + timedelta(minutes=5 * AlertConstants.MAX_BACKFILL_PER_TASK)


def test_pre_check_without_instances_records_no_instance():
    policy = _policy(source={"type": "instance", "values": ["('missing-host',)"]})

    out = scan_policy_task(policy.id)

    assert out["success"] is True
    policy.refresh_from_db()
    assert policy.last_scan_result == "no_instance"
    assert policy.last_scan_detail["stage"] == "pre_check"
    assert policy.last_scan_detail["covered"] == 0
    assert policy.last_run_time is not None
    assert policy.last_scan_detail["window_end"] == policy.last_run_time.isoformat()


def test_query_timeout_records_failed_with_one_traceback(mocker, caplog):
    policy = _policy()
    _instance(policy.monitor_object)
    watermark = datetime.now(timezone.utc) - timedelta(minutes=1)
    policy.last_run_time = watermark
    policy.save(update_fields=["last_run_time"])

    def explode(*_args, **_kwargs):
        raise TimeoutError(f"promql password={SECRET} up{{token={SECRET}}}")

    mocker.patch(
        "apps.monitor.tasks.services.policy_scan.metric_query.MetricQueryService.query_comparison_metrics",
        side_effect=explode,
    )

    with caplog.at_level(logging.ERROR):
        with pytest.raises(TimeoutError) as raised:
            scan_policy_task(policy.id)

    assert SECRET in str(raised.value)
    monitor_errors = [record for record in caplog.records if record.name == "monitor" and record.levelno >= logging.ERROR]
    assert len(monitor_errors) == 1
    record = monitor_errors[0]
    assert record.msg == "event=policy_scan_failed policy_id=%s failed_stage=%s error_type=%s duration=%.2fs"
    assert record.args[0] == policy.id
    assert record.args[1] == "query"
    assert record.args[2] == "TimeoutError"
    assert record.exc_info[0] is SafeLogException
    logged_tb = record.exc_info[2]
    current = raised.value.__traceback__
    assert logged_tb is not None
    while current is not None and current is not logged_tb:
        current = current.tb_next
    assert current is logged_tb
    formatted = logging.Formatter().format(record)
    assert SECRET not in record.getMessage()
    assert SECRET not in formatted
    celery_tracebacks = [item for item in caplog.records if item.name == "celery" and item.levelno >= logging.ERROR and item.exc_info]
    assert celery_tracebacks == []

    policy.refresh_from_db()
    assert policy.last_run_time == watermark
    assert policy.last_scan_result == "failed"
    assert policy.last_scan_detail["stage"] == "query"
    assert policy.last_scan_detail["error_type"] == "TimeoutError"
    assert policy.last_scan_detail["reason_code"] == "query_timeout"
    assert SECRET not in str(policy.last_scan_detail)


def test_locked_rounds_increase_and_clear_after_a_completed_scan(mocker):
    policy = _policy(source={})
    task = PolicyScanSingleton.__new__(PolicyScanSingleton)
    mocker.patch("celery_singleton.singleton.Singleton.on_duplicate", return_value="existing-task")

    token = _pending_policy_id.set(policy.id)
    try:
        assert PolicyScanSingleton.on_duplicate(task, "existing-task") == "existing-task"
        policy.refresh_from_db()
        first_since = policy.last_scan_detail["locked_since"]
        assert policy.last_scan_result == "locked"
        assert policy.last_scan_detail["locked_rounds"] == 1
        assert PolicyScanSingleton.on_duplicate(task, "existing-task") == "existing-task"
    finally:
        _pending_policy_id.reset(token)

    policy.refresh_from_db()
    assert policy.last_scan_detail["locked_rounds"] == 2
    assert policy.last_scan_detail["locked_since"] == first_since

    mocker.patch(
        "apps.monitor.tasks.monitor_policy.MonitorPolicyScan",
        return_value=SimpleNamespace(run=lambda: {"result": "below_threshold", "covered": 1, "hit": 1, "new_alerts": 0, "stage": "detect"}),
    )
    scan_policy_task(policy.id)
    policy.refresh_from_db()
    assert policy.last_scan_result == "below_threshold"
    assert "locked_rounds" not in policy.last_scan_detail
    assert "locked_since" not in policy.last_scan_detail


def test_swallowed_step_owns_one_traceback_and_hides_the_query(caplog):
    scan = MonitorPolicyScan.__new__(MonitorPolicyScan)
    scan.policy = SimpleNamespace(id=41)
    scan.failed_stage = "pre_check"

    def explode():
        raise TimeoutError(f"response body {SECRET}")

    with caplog.at_level(logging.ERROR, logger="celery"):
        ok, result = scan._execute_step("Sync baselines", explode, critical=False)

    assert ok is False and result is None
    assert scan.failed_stage == "query"
    errors = [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert len(errors) == 1
    assert errors[0].msg == "event=policy_scan_step_failed policy_id=%s failed_stage=%s error_type=%s"
    assert errors[0].args == (41, "query", "TimeoutError")
    formatted = logging.Formatter().format(errors[0])
    assert SECRET not in errors[0].getMessage()
    assert SECRET not in formatted

    caplog.clear()
    with caplog.at_level(logging.ERROR, logger="celery"):
        with pytest.raises(TimeoutError):
            scan._execute_step("Process threshold alerts", explode, critical=True)
    assert scan.failed_stage == "query"
    assert [record for record in caplog.records if record.levelno >= logging.ERROR] == []
