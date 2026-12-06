"""告警中心回写关闭的日志 NATS 入口测试。"""

import pytest

from apps.log.constants.alert_policy import AlertConstants
from apps.log.models.policy import Alert, Event, Policy
from apps.log.nats import log as nats_log

pytestmark = pytest.mark.django_db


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


def test_query_returns_active_ids():
    policy = _policy()
    active = _alert(policy, alert_id="a" * 32)
    closed = _alert(policy, alert_id="b" * 32, status=AlertConstants.STATUS_CLOSED)

    out = nats_log.log_query_active_alerts_from_alert_center({"alert_ids": [active.id, closed.id]})

    assert out["result"] is True
    assert out["data"]["active_ids"] == [active.id]


def test_close_closes_alert_and_writes_event():
    policy = _policy()
    alert = _alert(policy)
    alert.handlers = ["someone-else"]
    alert.save(update_fields=["handlers"])

    request = {
        "alert_ids": [alert.id, "missing"],
        "operator": "op1",
        "reason": "alert_center_manual_close",
    }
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
    assert nats_log.log_close_alerts_from_alert_center(request)["data"]["closed_count"] == 0


def test_close_rejects_oversized_batch():
    policy = _policy()
    alert = _alert(policy)

    out = nats_log.log_close_alerts_from_alert_center({"alert_ids": [alert.id] * 101, "operator": "op1", "reason": "alert_center_manual_close"})

    assert out["result"] is False
    alert.refresh_from_db()
    assert alert.status == AlertConstants.STATUS_NEW
