"""策略最近一次扫描：五条写入路径、被锁轮次、失败日志只有一个 traceback。"""

import logging
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from celery_singleton import Singleton
from django.db.models.query import QuerySet

from apps.core.logger import SafeLogException
from apps.monitor.constants.alert_policy import AlertConstants
from apps.monitor.models.monitor_object import MonitorInstance, MonitorObject
from apps.monitor.models.monitor_policy import MonitorPolicy
from apps.monitor.services.policy_scan_record import classify_scan_result, stage_for_step
from apps.monitor.tasks.monitor_policy import PolicyScanSingleton, _pending_policy_id, _pending_scan_call, scan_policy_task
from apps.monitor.tasks.services.policy_scan.scanner import MonitorPolicyScan

pytestmark = pytest.mark.django_db

SECRET = "SENTINEL_QUERY_SECRET_9912"
REDIS_SECRET = "SENTINEL_REDIS_PASSWORD_7713"
_EXPECTED_RELEASE_SCRIPT = "if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) else return 0 end"


@pytest.fixture(autouse=True)
def _no_real_singleton_redis(mocker):
    mocker.patch("celery_singleton.singleton.get_backend", side_effect=AssertionError("no new redis"))
    mocker.patch("redis.Redis.from_url", side_effect=AssertionError("no new redis"))


class _RecordingLock:
    def __init__(self, result=True):
        self.result = result
        self.calls = []

    def __call__(self, lock, task_id, expiry=None):
        self.calls.append((lock, task_id, expiry))
        return self.result


class _FakeRedis:
    def __init__(self, *, ttl=-2, values=None, expire_error=None, ttl_error=None):
        self.ttl_value = ttl
        self.values = {} if values is None else dict(values)
        self.expire_error = expire_error
        self.ttl_error = ttl_error
        self.expire_calls = []
        self.evals = []
        self.deleted = []
        self.ttl_calls = []

    def ttl(self, key):
        self.ttl_calls.append(key)
        if self.ttl_error is not None:
            raise self.ttl_error
        return self.ttl_value

    def expire(self, key, seconds):
        if self.expire_error is not None:
            raise self.expire_error
        self.expire_calls.append((key, seconds))
        return True

    def get(self, key):
        return self.values.get(key)

    def delete(self, key):
        self.deleted.append(key)
        self.values.pop(key, None)
        return 1

    def eval(self, script, numkeys, key, task_id):
        self.evals.append((script, numkeys, key, task_id))
        if numkeys == 1 and self.values.get(key) == task_id:
            self.values.pop(key, None)
            return 1
        return 0


@contextmanager
def _installed_scan_backend(redis, *, lock_result=True):
    backend = SimpleNamespace(redis=redis, lock=_RecordingLock(lock_result))
    scan_policy_task._singleton_backend = backend
    try:
        yield backend
    finally:
        scan_policy_task.__dict__.pop("_singleton_backend", None)


def _positional_lock(policy_id):
    return scan_policy_task.generate_lock(scan_policy_task.name, [policy_id], {})


def _duplicate(policy_id, mocker):
    mocker.patch("celery_singleton.singleton.Singleton.on_duplicate", return_value="existing-task")
    token = _pending_policy_id.set(policy_id)
    try:
        return PolicyScanSingleton.on_duplicate(scan_policy_task, "existing-task")
    finally:
        _pending_policy_id.reset(token)


def _run_as_task(policy_id, task_id):
    scan_policy_task.push_request(id=task_id, args=[policy_id], kwargs={})
    try:
        return scan_policy_task.run(policy_id)
    finally:
        scan_policy_task.pop_request()


def _mock_scan(mocker):
    return mocker.patch(
        "apps.monitor.tasks.services.policy_scan.MonitorPolicyScan",
        return_value=SimpleNamespace(run=lambda: {"result": "ok", "covered": 1, "hit": 0, "new_alerts": 0, "stage": "detect"}),
    )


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
        "apps.monitor.tasks.services.policy_scan.MonitorPolicyScan",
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
        "apps.monitor.tasks.services.policy_scan.MonitorPolicyScan",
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
    redis = _FakeRedis(ttl=-2)
    mocker.patch("celery_singleton.singleton.Singleton.on_duplicate", return_value="existing-task")

    with _installed_scan_backend(redis):
        token = _pending_policy_id.set(policy.id)
        try:
            assert PolicyScanSingleton.on_duplicate(scan_policy_task, "existing-task") == "existing-task"
            policy.refresh_from_db()
            first_since = policy.last_scan_detail["locked_since"]
            assert policy.last_scan_result == "locked"
            assert policy.last_scan_detail["locked_rounds"] == 1
            assert PolicyScanSingleton.on_duplicate(scan_policy_task, "existing-task") == "existing-task"
        finally:
            _pending_policy_id.reset(token)
    assert redis.ttl_calls
    assert redis.expire_calls == []

    policy.refresh_from_db()
    assert policy.last_scan_detail["locked_rounds"] == 2
    assert policy.last_scan_detail["locked_since"] == first_since

    mocker.patch(
        "apps.monitor.tasks.services.policy_scan.MonitorPolicyScan",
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


def test_lock_expiry_is_thirty_minutes_when_acquiring():
    assert scan_policy_task.lock_expiry == 1800
    assert scan_policy_task.lock_expiry == 30 * 60
    with _installed_scan_backend(_FakeRedis()) as backend:
        assert scan_policy_task.aquire_lock("lock-key", "task-1") is True
    assert backend.lock.calls == [("lock-key", "task-1", 1800)]


def test_class_comment_says_the_lock_expires_and_release_is_conditional():
    doc = PolicyScanSingleton.__doc__ or ""
    assert "锁会过期" in doc
    assert "只释放自己仍持有的锁" in doc
    assert "不改变 Singleton 的锁语义" not in doc
    assert "unlock" not in PolicyScanSingleton.__dict__
    assert PolicyScanSingleton.unlock is Singleton.unlock


def test_apply_async_remembers_the_call_until_it_returns(mocker):
    seen = {}

    def capture(self, args=None, kwargs=None, **options):
        seen["call"] = _pending_scan_call.get()
        seen["policy_id"] = _pending_policy_id.get()
        return "queued"

    mocker.patch("celery_singleton.singleton.Singleton.apply_async", capture)

    assert scan_policy_task.apply_async(args=[17]) == "queued"
    assert seen == {"call": ([17], {}), "policy_id": 17}
    assert _pending_scan_call.get() is None
    assert _pending_policy_id.get() is None

    assert scan_policy_task.apply_async(kwargs={"policy_id": 19}) == "queued"
    assert seen["call"] == ([], {"policy_id": 19})
    assert seen["policy_id"] == 19
    assert _pending_scan_call.get() is None
    assert _pending_policy_id.get() is None


def test_negative_one_ttl_sets_expiry_before_recording_the_skip(mocker, caplog):
    policy = _policy()
    redis = _FakeRedis(ttl=-1)
    key = _positional_lock(policy.id)
    with _installed_scan_backend(redis):
        with caplog.at_level(logging.INFO, logger="celery"):
            assert _duplicate(policy.id, mocker) == "existing-task"

    assert redis.expire_calls == [(key, 1800)]
    assert redis.deleted == []
    policy.refresh_from_db()
    assert policy.last_scan_result == "locked"
    assert policy.last_scan_detail["locked_rounds"] == 1
    records = [record for record in caplog.records if record.msg == "event=policy_scan_lock_expiry_set policy_id=%s"]
    assert len(records) == 1
    record = records[0]
    assert record.name == "celery"
    assert record.levelno == logging.INFO
    assert record.args == (policy.id,)
    assert record.exc_info is None
    assert record.getMessage() == f"event=policy_scan_lock_expiry_set policy_id={policy.id}"
    assert key not in record.getMessage()


@pytest.mark.parametrize("ttl", [900, -2])
def test_existing_or_missing_ttl_is_not_extended(mocker, caplog, ttl):
    policy = _policy()
    redis = _FakeRedis(ttl=ttl)
    with _installed_scan_backend(redis):
        with caplog.at_level(logging.INFO, logger="celery"):
            _duplicate(policy.id, mocker)

    assert redis.expire_calls == []
    assert [record for record in caplog.records if record.msg == "event=policy_scan_lock_expiry_set policy_id=%s"] == []
    policy.refresh_from_db()
    assert policy.last_scan_result == "locked"
    assert policy.last_scan_detail["locked_rounds"] == 1


def test_duplicate_expires_the_lock_for_the_pending_call(mocker):
    policy = _policy()
    positional = _positional_lock(policy.id)
    keyword = scan_policy_task.generate_lock(scan_policy_task.name, [], {"policy_id": policy.id})
    assert positional != keyword
    redis = _FakeRedis(ttl=-1)
    token = _pending_scan_call.set(([], {"policy_id": policy.id}))
    try:
        with _installed_scan_backend(redis):
            _duplicate(policy.id, mocker)
    finally:
        _pending_scan_call.reset(token)
    assert redis.expire_calls == [(keyword, 1800)]


@pytest.mark.parametrize("where", ["ttl", "expire"])
def test_expiry_failure_still_increments_locked_rounds(mocker, caplog, where):
    policy = _policy()
    error = ConnectionError(f"redis://:{REDIS_SECRET}@127.0.0.1:6379/3")
    redis = _FakeRedis(ttl=-2)
    with _installed_scan_backend(redis):
        _duplicate(policy.id, mocker)
        policy.refresh_from_db()
        assert policy.last_scan_detail["locked_rounds"] == 1
        redis.ttl_value = -1
        if where == "ttl":
            redis.ttl_error = error
        else:
            redis.expire_error = error
        with caplog.at_level(logging.DEBUG, logger="celery"):
            _duplicate(policy.id, mocker)

    policy.refresh_from_db()
    assert policy.last_scan_result == "locked"
    assert policy.last_scan_detail["locked_rounds"] == 2
    failed = [record for record in caplog.records if record.msg == "event=policy_scan_lock_expiry_failed policy_id=%s error_type=%s"]
    assert len(failed) == 1
    record = failed[0]
    assert record.levelno == logging.WARNING
    assert record.args == (policy.id, "ConnectionError")
    assert record.exc_info is None
    formatted = logging.Formatter().format(record)
    assert "Traceback" not in formatted
    assert REDIS_SECRET not in record.getMessage()
    assert REDIS_SECRET not in formatted
    assert REDIS_SECRET not in "".join(str(arg) for arg in record.args)
    assert [item for item in caplog.records if "policy_scan_lock_expiry_set" in item.getMessage()] == []


def test_missing_redis_client_still_records_locked(mocker, caplog):
    policy = _policy()
    with _installed_scan_backend(None):
        with caplog.at_level(logging.DEBUG, logger="celery"):
            assert _duplicate(policy.id, mocker) == "existing-task"

    policy.refresh_from_db()
    assert policy.last_scan_result == "locked"
    assert policy.last_scan_detail["locked_rounds"] == 1
    failed = [record for record in caplog.records if record.msg == "event=policy_scan_lock_expiry_failed policy_id=%s error_type=%s"]
    assert len(failed) == 1
    assert failed[0].args == (policy.id, "_PolicyScanRedisUnavailable")
    assert failed[0].exc_info is None
    assert "Traceback" not in logging.Formatter().format(failed[0])


def test_redis_client_error_does_not_log_the_url(mocker, caplog):
    policy = _policy()

    class _HiddenUrl:
        @property
        def redis(self):
            raise RuntimeError(f"redis://:{REDIS_SECRET}@127.0.0.1:6379/3")

    scan_policy_task._singleton_backend = _HiddenUrl()
    try:
        with caplog.at_level(logging.DEBUG, logger="celery"):
            _duplicate(policy.id, mocker)
    finally:
        scan_policy_task.__dict__.pop("_singleton_backend", None)

    policy.refresh_from_db()
    assert policy.last_scan_result == "locked"
    failed = [record for record in caplog.records if record.msg == "event=policy_scan_lock_expiry_failed policy_id=%s error_type=%s"]
    assert len(failed) == 1
    assert failed[0].args == (policy.id, "_PolicyScanRedisUnavailable")
    assert failed[0].exc_info is None
    formatted = logging.Formatter().format(failed[0])
    assert REDIS_SECRET not in formatted
    assert REDIS_SECRET not in failed[0].getMessage()
    assert "Traceback" not in formatted


@pytest.mark.parametrize("method", ["on_success", "on_failure"])
@pytest.mark.parametrize("owner", ["callback-id", "other-task"])
def test_callbacks_delete_only_the_matching_lock(method, owner):
    key = _positional_lock(11)
    redis = _FakeRedis(values={key: owner})
    with _installed_scan_backend(redis):
        scan_policy_task.push_request(id="request-id", args=[11], kwargs={})
        try:
            if method == "on_success":
                scan_policy_task.on_success({"success": True}, "callback-id", [11], {})
            else:
                scan_policy_task.on_failure(RuntimeError(f"redis://:{REDIS_SECRET}"), "callback-id", [11], {}, None)
        finally:
            scan_policy_task.pop_request()

    assert redis.deleted == []
    assert len(redis.evals) == 1
    script, numkeys, eval_key, task_id = redis.evals[0]
    assert script == _EXPECTED_RELEASE_SCRIPT
    assert "redis.call('GET', KEYS[1]) == ARGV[1]" in script
    assert "redis.call('DEL', KEYS[1])" in script
    assert numkeys == 1
    assert eval_key == key
    assert task_id == "callback-id"
    if owner == "callback-id":
        assert key not in redis.values
    else:
        assert redis.values[key] == "other-task"


def test_release_without_a_redis_client_does_not_raise():
    with _installed_scan_backend(None):
        scan_policy_task.on_success({"success": True}, "task-1", [4], {})
        scan_policy_task.on_failure(RuntimeError("x"), "task-1", [4], {}, None)


def test_direct_call_skips_the_lock_check(mocker):
    policy = _policy()
    guard = mocker.patch(
        "apps.monitor.tasks.monitor_policy._policy_scan_redis",
        side_effect=AssertionError("redis"),
    )
    _mock_scan(mocker)
    out = scan_policy_task(policy.id)
    assert out["success"] is True
    guard.assert_not_called()


def test_scan_continues_when_this_task_owns_the_lock(mocker, caplog):
    policy = _policy()
    key = _positional_lock(policy.id)
    redis = _FakeRedis(values={key: "our-task"})
    scan = _mock_scan(mocker)
    with _installed_scan_backend(redis) as backend:
        with caplog.at_level(logging.INFO, logger="celery"):
            out = _run_as_task(policy.id, "our-task")

    assert out["success"] is True
    scan.assert_called_once()
    assert backend.lock.calls == []
    assert [record for record in caplog.records if record.msg == "event=policy_scan_lock_lost policy_id=%s"] == []
    policy.refresh_from_db()
    assert policy.last_scan_result == "ok"


def test_scan_returns_lock_lost_when_lock_belongs_to_someone_else(mocker, caplog):
    watermark = datetime(2026, 11, 17, 23, 25, 22, tzinfo=timezone.utc)
    policy = _policy(
        last_run_time=watermark,
        last_scan_result="ok",
        last_scan_at=watermark,
        last_scan_detail={"stage": "detect", "covered": 2, "hit": 1, "new_alerts": 0},
    )
    policy.refresh_from_db()
    before = (policy.last_run_time, policy.last_scan_result, policy.last_scan_at, dict(policy.last_scan_detail))
    key = _positional_lock(policy.id)
    redis = _FakeRedis(values={key: "other-task"})
    scan = _mock_scan(mocker)
    with _installed_scan_backend(redis) as backend:
        with caplog.at_level(logging.INFO, logger="celery"):
            out = _run_as_task(policy.id, "our-task")

    assert out["success"] is False
    assert out["message"] == "lock lost"
    assert isinstance(out["duration"], float)
    assert out["duration"] >= 0
    scan.assert_not_called()
    assert backend.lock.calls == []
    policy.refresh_from_db()
    assert (policy.last_run_time, policy.last_scan_result, policy.last_scan_at, policy.last_scan_detail) == before
    lost = [record for record in caplog.records if record.msg == "event=policy_scan_lock_lost policy_id=%s"]
    assert len(lost) == 1
    assert lost[0].name == "celery"
    assert lost[0].levelno == logging.INFO
    assert lost[0].args == (policy.id,)
    assert lost[0].exc_info is None
    assert lost[0].getMessage() == f"event=policy_scan_lock_lost policy_id={policy.id}"
    formatted = logging.Formatter().format(lost[0])
    assert "other-task" not in formatted
    assert key not in formatted


def test_scan_continues_after_reacquiring_a_missing_lock(mocker):
    policy = _policy()
    key = _positional_lock(policy.id)
    redis = _FakeRedis()
    scan = _mock_scan(mocker)
    with _installed_scan_backend(redis, lock_result=True) as backend:
        out = _run_as_task(policy.id, "our-task")

    assert out["success"] is True
    assert backend.lock.calls == [(key, "our-task", 1800)]
    scan.assert_called_once()
    policy.refresh_from_db()
    assert policy.last_scan_result == "ok"


def test_scan_returns_lock_lost_when_reacquire_fails(mocker, caplog):
    policy = _policy(last_scan_result="below_threshold")
    key = _positional_lock(policy.id)
    redis = _FakeRedis()
    scan = _mock_scan(mocker)
    with _installed_scan_backend(redis, lock_result=False) as backend:
        with caplog.at_level(logging.INFO, logger="celery"):
            out = _run_as_task(policy.id, "our-task")

    assert out["success"] is False
    assert out["message"] == "lock lost"
    scan.assert_not_called()
    assert backend.lock.calls == [(key, "our-task", 1800)]
    policy.refresh_from_db()
    assert policy.last_scan_result == "below_threshold"
    lost = [record for record in caplog.records if record.msg == "event=policy_scan_lock_lost policy_id=%s"]
    assert len(lost) == 1
    assert lost[0].args == (policy.id,)


def test_missing_redis_at_scan_start_is_lock_lost(mocker, caplog):
    policy = _policy(last_scan_result="ok")
    scan = _mock_scan(mocker)
    with _installed_scan_backend(None):
        with caplog.at_level(logging.INFO, logger="celery"):
            out = _run_as_task(policy.id, "our-task")

    assert out["success"] is False
    assert out["message"] == "lock lost"
    scan.assert_not_called()
    policy.refresh_from_db()
    assert policy.last_scan_result == "ok"
    lost = [record for record in caplog.records if record.msg == "event=policy_scan_lock_lost policy_id=%s"]
    assert len(lost) == 1
    assert lost[0].args == (policy.id,)
    assert lost[0].exc_info is None
