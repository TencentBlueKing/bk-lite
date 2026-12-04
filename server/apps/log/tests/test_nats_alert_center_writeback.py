"""告警中心回写关闭的日志 NATS 入口测试：必须校验 lite-alerts 签名。"""

import pytest

from apps.log.constants.alert_policy import AlertConstants
from apps.log.models.policy import Alert, Event, Policy
from apps.log.nats import log as nats_log

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _auth_key(monkeypatch):
    monkeypatch.setenv("ALERTS_INTERNAL_EVENT_AUTH_LITE_ALERTS_KEY", "alerts-secret")


def _policy():
    return Policy.objects.create(
        name="策略",
        alert_type="keyword",
        alert_name="告警",
        alert_condition={"query": "error"},
        schedule={"type": "min", "value": 5},
        period={"type": "min", "value": 5},
    )


def _alert(policy, alert_id="a" * 32, status=AlertConstants.STATUS_NEW):
    return Alert.objects.create(
        id=alert_id,
        policy=policy,
        source_id="host-a",
        level="warning",
        content="内容",
        status=status,
    )


def _signed(scope, values):
    from apps.core.utils.internal_event_auth import build_internal_event_payload, sign_internal_event

    payload = build_internal_event_payload(scope, values)
    return {**payload, "internal_auth": sign_internal_event(scope, payload, caller="lite-alerts")}


def test_query_returns_active_ids():
    policy = _policy()
    active = _alert(policy, alert_id="a" * 32)
    closed = _alert(policy, alert_id="b" * 32, status=AlertConstants.STATUS_CLOSED)

    out = nats_log.log_query_active_alerts_from_alert_center(
        _signed("log.query_active_alerts_from_alert_center", {"alert_ids": [active.id, closed.id]})
    )

    assert out["result"] is True
    assert out["data"]["active_ids"] == [active.id]


def test_query_rejects_missing_signature():
    policy = _policy()
    active = _alert(policy)

    out = nats_log.log_query_active_alerts_from_alert_center({"alert_ids": [active.id]})

    assert out["result"] is False
    assert out["data"]["active_ids"] == []


def test_query_rejects_wrong_caller():
    from apps.core.utils.internal_event_auth import build_internal_event_payload, sign_internal_event

    policy = _policy()
    active = _alert(policy)
    scope = "log.query_active_alerts_from_alert_center"
    payload = build_internal_event_payload(scope, {"alert_ids": [active.id]})
    auth = sign_internal_event(scope, payload, caller="lite-log")

    out = nats_log.log_query_active_alerts_from_alert_center({**payload, "internal_auth": auth})

    assert out["result"] is False


def test_close_closes_alert_and_writes_event():
    from unittest.mock import Mock

    from apps.log.tasks.services.policy_scan import LogPolicyScan

    policy = _policy()
    alert = _alert(policy)
    alert.handlers = ["someone-else"]
    alert.save(update_fields=["handlers"])

    request = _signed(
        "log.close_alerts_from_alert_center",
        {"alert_ids": [alert.id, "missing"], "operator": "op1", "reason": "alert_center_manual_close"},
    )
    out = nats_log.log_close_alerts_from_alert_center(request)

    assert out["result"] is True
    assert out["data"]["closed_count"] == 1
    alert.refresh_from_db()
    assert alert.status == AlertConstants.STATUS_CLOSED
    assert alert.operator == "op1"
    assert alert.notice is True
    assert alert.end_event_time is not None
    event = Event.objects.get(alert=alert, action=Event.Action.CLOSED)
    assert "alert_center_manual_close" in event.content
    notifier = Mock()
    LogPolicyScan._reconcile_closed_after_created(event, notifier)
    notifier.notify_closed.assert_not_called()
    assert nats_log.log_close_alerts_from_alert_center(request)["data"]["closed_count"] == 0


def test_close_rejects_missing_signature():
    policy = _policy()
    alert = _alert(policy)

    out = nats_log.log_close_alerts_from_alert_center({"alert_ids": [alert.id], "operator": "op1", "reason": "alert_center_manual_close"})

    assert out["result"] is False
    alert.refresh_from_db()
    assert alert.status == AlertConstants.STATUS_NEW


def test_close_rejects_oversized_batch():
    policy = _policy()
    alert = _alert(policy)

    out = nats_log.log_close_alerts_from_alert_center(
        _signed(
            "log.close_alerts_from_alert_center",
            {"alert_ids": [alert.id] * 101, "operator": "op1", "reason": "alert_center_manual_close"},
        )
    )

    assert out["result"] is False
    alert.refresh_from_db()
    assert alert.status == AlertConstants.STATUS_NEW
