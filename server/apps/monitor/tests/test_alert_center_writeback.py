"""告警中心回写：查询活跃 ID / 系统关闭（服务层 + NATS）。"""

import pytest

from apps.monitor.models import MonitorAlert, MonitorEvent, PolicyInstanceBaseline
from apps.monitor.models.monitor_object import MonitorObject
from apps.monitor.models.monitor_policy import MonitorPolicy, PolicyOrganization
from apps.monitor.services.alert_center_writeback import close_alerts_from_alert_center, query_active_alert_ids

pytestmark = pytest.mark.django_db


def _policy(**overrides):
    obj = MonitorObject.objects.create(name="AlertViewObj", level="base")
    values = {
        "monitor_object": obj,
        "name": "p",
        "algorithm": "max",
        "query_condition": {},
        "source": {},
        "group_by": [],
    }
    values.update(overrides)
    policy = MonitorPolicy.objects.create(organizations=[1], **values)
    PolicyOrganization.objects.create(policy=policy, organization=1)
    return policy


def _alert(policy, **kwargs):
    kwargs.setdefault("organizations", [1])
    return MonitorAlert.objects.create(policy_id=policy.id, **kwargs)


class TestQueryActiveAlertIds:
    def test_returns_only_new_ids(self):
        policy = _policy()
        active = _alert(policy, monitor_instance_id="new-1", status="new")
        recovered = _alert(policy, monitor_instance_id="rec-1", status="recovered")
        closed = _alert(policy, monitor_instance_id="cls-1", status="closed")
        missing_id = closed.id + 99999

        result = query_active_alert_ids([active.id, recovered.id, closed.id, missing_id])

        assert result["result"] is True
        assert result["data"]["active_ids"] == [active.id]

    @pytest.mark.parametrize("alert_ids", [[], "not-a-list", list(range(101))])
    def test_invalid_batch_is_rejected(self, alert_ids):
        policy = _policy()
        alert = _alert(policy, monitor_instance_id="keep-new", status="new")

        result = query_active_alert_ids(alert_ids)

        assert result == {"result": False, "message": "invalid"}
        alert.refresh_from_db()
        assert alert.status == "new"


class TestCloseAlertsFromAlertCenter:
    def test_closes_new_alert_without_notify(self, mocker):
        policy = _policy()
        alert = _alert(
            policy,
            monitor_instance_id="new-1",
            status="new",
            alert_center_notified=False,
        )
        notify = mocker.patch("apps.monitor.services.alert_lifecycle_notify.AlertLifecycleNotifier.notify_alerts")

        result = close_alerts_from_alert_center([alert.id], operator="lite-alerts", reason="source_closed")

        assert result["result"] is True
        assert result["closed_count"] == 1
        assert result["skipped_ids"] == []
        alert.refresh_from_db()
        assert alert.status == "closed"
        assert alert.operator == "lite-alerts"
        assert alert.alert_center_notified is True
        assert any(
            log.get("action") == "closed" and log.get("operator") == "lite-alerts" and log.get("reason") == "source_closed"
            for log in (alert.operation_logs or [])
        )
        assert MonitorEvent.objects.filter(alert_id=alert.id, action=MonitorEvent.Action.CLOSED).exists()
        notify.assert_not_called()

    def test_already_closed_is_skipped(self):
        policy = _policy()
        alert = _alert(policy, monitor_instance_id="cls-1", status="closed")

        result = close_alerts_from_alert_center([alert.id], operator="lite-alerts", reason="source_closed")

        assert result == {"result": True, "closed_count": 0, "skipped_ids": [alert.id]}
        alert.refresh_from_db()
        assert alert.status == "closed"

    def test_handlers_do_not_block_close(self, mocker):
        policy = _policy()
        alert = _alert(
            policy,
            monitor_instance_id="owned-1",
            status="new",
            handlers=["someone-else"],
        )
        ensure = mocker.patch("apps.monitor.services.alert_handlers.ensure_manual_close_allowed")

        result = close_alerts_from_alert_center([alert.id], operator="lite-alerts", reason="source_closed")

        assert result["closed_count"] == 1
        alert.refresh_from_db()
        assert alert.status == "closed"
        ensure.assert_not_called()

    def test_no_data_deletes_matching_baseline_without_refresh(self, mocker):
        policy = _policy()
        alert = _alert(
            policy,
            monitor_instance_id="h1",
            metric_instance_id="m1",
            alert_type="no_data",
            status="new",
        )
        PolicyInstanceBaseline.objects.create(policy=policy, monitor_instance_id="h1", metric_instance_id="m1")
        PolicyInstanceBaseline.objects.create(policy=policy, monitor_instance_id="h1", metric_instance_id="keep")
        refresh = mocker.patch("apps.monitor.services.policy_baseline.PolicyBaselineService.refresh")

        result = close_alerts_from_alert_center([alert.id], operator="lite-alerts", reason="source_closed")

        assert result["closed_count"] == 1
        assert not PolicyInstanceBaseline.objects.filter(policy=policy, metric_instance_id="m1").exists()
        assert PolicyInstanceBaseline.objects.filter(policy=policy, metric_instance_id="keep").exists()
        refresh.assert_not_called()

    @pytest.mark.parametrize("alert_ids", [[], "not-a-list", list(range(101))])
    def test_invalid_batch_does_not_write(self, alert_ids):
        policy = _policy()
        alert = _alert(policy, monitor_instance_id="keep-new", status="new")
        if isinstance(alert_ids, list) and alert_ids:
            alert_ids = [alert.id] + list(range(alert.id + 1, alert.id + 101))

        result = close_alerts_from_alert_center(alert_ids, operator="lite-alerts", reason="source_closed")

        assert result == {"result": False, "message": "invalid"}
        alert.refresh_from_db()
        assert alert.status == "new"
        assert not MonitorEvent.objects.filter(alert_id=alert.id, action=MonitorEvent.Action.CLOSED).exists()

    def test_recovered_alerts_are_skipped(self):
        policy = _policy()
        alert = _alert(policy, monitor_instance_id="rec-1", status="recovered")

        result = close_alerts_from_alert_center([alert.id], operator="lite-alerts", reason="source_closed")

        assert result["closed_count"] == 0
        assert alert.id in result["skipped_ids"]
        alert.refresh_from_db()
        assert alert.status == "recovered"


class TestNatsAlertCenterWritebackHandlers:
    def test_query_returns_active_ids(self):
        from apps.monitor.nats.monitor import monitor_query_active_alerts_from_alert_center

        policy = _policy()
        active = _alert(policy, monitor_instance_id="new-1", status="new")
        closed = _alert(policy, monitor_instance_id="cls-1", status="closed")

        result = monitor_query_active_alerts_from_alert_center({"alert_ids": [active.id, closed.id]})

        assert result["result"] is True
        assert result["data"]["active_ids"] == [active.id]

    def test_close_closes_new_alert(self):
        from apps.monitor.nats.monitor import monitor_close_alerts_from_alert_center

        policy = _policy()
        alert = _alert(policy, monitor_instance_id="new-1", status="new")

        result = monitor_close_alerts_from_alert_center({"alert_ids": [alert.id], "operator": "op1", "reason": "source_closed"})

        assert result["result"] is True
        assert result["closed_count"] == 1
        alert.refresh_from_db()
        assert alert.status == "closed"
