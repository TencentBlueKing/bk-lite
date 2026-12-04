"""告警中心回写关闭钩子测试。

钩子只收集监控 / 日志领域告警 ID 并发起关闭调用；失败不抛出。
"""

from datetime import timedelta

import pytest
from django.core.signing import Signer
from django.utils import timezone

from apps.alerts.constants.constants import AlertStatus, EventAction
from apps.alerts.models.alert_source import AlertSource
from apps.alerts.models.models import Alert, Event
from apps.alerts.service.source_close_hook import close_source_alerts

pytestmark = pytest.mark.django_db


@pytest.fixture
def source(db):
    return AlertSource.objects.create(name="源1", source_id="s1", source_type="nats", secret="x")


def _make_event(source, event_id, external_id="11", push_source_id="lite-monitor", action=EventAction.CREATED):
    return Event.objects.create(
        source=source,
        raw_data={"_verified_source_close_pusher": Signer(salt="alerts.source-close").sign_object([event_id, push_source_id, external_id, []])},
        title="t",
        level="0",
        start_time=timezone.now() - timedelta(minutes=10),
        event_id=event_id,
        external_id=external_id,
        action=action,
        push_source_id=push_source_id,
        item="cpu",
        resource_name="host1",
    )


def _make_alert(*events, alert_id="A1"):
    alert = Alert.objects.create(
        alert_id=alert_id,
        level="0",
        title="t",
        content="c",
        fingerprint="fp",
        status=AlertStatus.PENDING,
    )
    for event in events:
        alert.events.add(event)
    return alert


def test_close_source_alerts_without_target_does_not_call_rpc(source, monkeypatch):
    _make_alert(_make_event(source, "e1", push_source_id="prometheus"))

    def _boom(*args, **kwargs):
        raise AssertionError("没有 WeOpsX 领域告警时不应调用 RPC")

    monkeypatch.setattr("apps.rpc.monitor.Monitor.close_alerts_from_alert_center", _boom)
    monkeypatch.setattr("apps.rpc.log.Log.close_alerts_from_alert_center", _boom)

    summary = close_source_alerts("A1", operator="op1")

    assert summary == {"monitor_count": 0, "log_count": 0}


def test_close_source_alerts_calls_monitor_and_log(source, monkeypatch):
    _make_alert(
        _make_event(source, "e1", external_id="11", push_source_id="lite-monitor"),
        _make_event(source, "e2", external_id="22", push_source_id="lite-log"),
    )
    monitor_calls = []
    log_calls = []
    monkeypatch.setattr(
        "apps.rpc.monitor.Monitor.close_alerts_from_alert_center",
        lambda self, alert_ids, operator="", reason="": monitor_calls.append((alert_ids, operator, reason)),
    )
    monkeypatch.setattr(
        "apps.rpc.log.Log.close_alerts_from_alert_center",
        lambda self, alert_ids, operator="", reason="": log_calls.append((alert_ids, operator, reason)),
    )

    summary = close_source_alerts("A1", operator="op1")

    assert summary == {"monitor_count": 1, "log_count": 1}
    assert monitor_calls == [(["11"], "op1", "alert_center_manual_close")]
    assert log_calls == [(["22"], "op1", "alert_center_manual_close")]


def test_close_source_alerts_chunks_oversized_batch(source, monkeypatch):
    _make_alert(*[_make_event(source, f"e{index}", external_id=str(index)) for index in range(1, 102)])
    monitor_calls = []
    monkeypatch.setattr(
        "apps.rpc.monitor.Monitor.close_alerts_from_alert_center",
        lambda self, alert_ids, operator="", reason="": monitor_calls.append(list(alert_ids)),
    )

    close_source_alerts("A1", operator="op1")

    assert [len(call) for call in monitor_calls] == [100, 1]


def test_close_source_alerts_swallows_rpc_failure(source, monkeypatch):
    _make_alert(_make_event(source, "e1", external_id="11", push_source_id="lite-monitor"))

    def _boom(self, alert_ids, operator="", reason=""):
        raise RuntimeError("nats down")

    monkeypatch.setattr("apps.rpc.monitor.Monitor.close_alerts_from_alert_center", _boom)

    summary = close_source_alerts("A1", operator="op1")

    assert summary == {"monitor_count": 1, "log_count": 0}


def test_close_source_alerts_swallows_failed_result(source, monkeypatch):
    _make_alert(_make_event(source, "e1", external_id="11", push_source_id="lite-monitor"))
    monkeypatch.setattr(
        "apps.rpc.monitor.Monitor.close_alerts_from_alert_center",
        lambda self, alert_ids, operator="", reason="": {"result": False, "message": "unauthorized"},
    )

    summary = close_source_alerts("A1", operator="op1")

    assert summary == {"monitor_count": 1, "log_count": 0}


def test_itsm_close_does_not_enqueue_source_writeback(source, django_capture_on_commit_callbacks, monkeypatch):
    """ITSM 工单关闭回写不是人工关闭中心副本，不应回写源侧。"""
    from apps.alerts.service.alter_operator import close_alert_from_itsm

    alert = _make_alert(
        _make_event(source, "e1", external_id="11", push_source_id="lite-monitor"),
        alert_id="A-ITSM",
    )
    dispatched = []
    monkeypatch.setattr(
        "apps.alerts.tasks.tasks.close_source_alerts_from_alert_center.apply_async",
        lambda *args, **kwargs: dispatched.append((args, kwargs)),
    )

    with django_capture_on_commit_callbacks(execute=True):
        close_alert_from_itsm(alert, link_id="TICKET-1")

    assert dispatched == []


def test_preview_and_close_use_real_rpc_handlers(source, monkeypatch):
    from apps.alerts.service.source_close_preview import preview_source_close
    from apps.log.models.policy import Alert as LogAlert
    from apps.monitor.models import MonitorAlert

    monkeypatch.setenv("IS_LOCAL_RPC", "1")
    monkeypatch.setenv("ALERTS_INTERNAL_EVENT_AUTH_LITE_ALERTS_KEY", "test-close-key")
    monitor = MonitorAlert.objects.create(status="new")
    log = LogAlert.objects.create(id="a" * 32, source_id="host")
    _make_alert(
        _make_event(source, "e-monitor", external_id=str(monitor.pk), push_source_id="lite-monitor"),
        _make_event(source, "e-log", external_id=log.pk, push_source_id="lite-log"),
    )
    assert preview_source_close(["A1"]) == {"monitor_active": True, "log_active": True}
    close_source_alerts("A1", "op1")
    monitor.refresh_from_db()
    log.refresh_from_db()
    assert (monitor.status, log.status) == ("closed", "closed")
    assert preview_source_close(["A1"]) == {"monitor_active": False, "log_active": False}
