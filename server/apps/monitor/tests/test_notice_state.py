"""通知结果在三个写入点重算，告警中心以 outbox 为准，未开通知单独成态。"""

import pytest

from apps.monitor.filters.monitor_alert import MonitorAlertFilter
from apps.monitor.models.monitor_object import MonitorObject
from apps.monitor.models.monitor_policy import MonitorAlert, MonitorAlertCenterDelivery, MonitorPolicy
from apps.monitor.serializers.monitor_alert import MonitorAlertSerializer
from apps.monitor.services.alert_center_delivery import deliver_alert_center_delivery
from apps.monitor.services.alert_lifecycle_notify import AlertLifecycleNotifier
from apps.monitor.tasks.monitor_policy import retry_alert_center_lifecycle_notify_task
from apps.system_mgmt.models.channel import Channel

pytestmark = pytest.mark.django_db


def _policy(*, notice=True):
    obj = MonitorObject.objects.create(name="NoticeObj", level="base")
    return MonitorPolicy.objects.create(
        monitor_object=obj,
        name="notice-policy",
        algorithm="max",
        query_condition={"type": "pmq", "query": "up"},
        source={},
        notice=notice,
        enable=True,
    )


def _alert(policy, **kwargs):
    base = dict(
        policy_id=policy.id,
        monitor_instance_id="('host-1',)",
        monitor_instance_name="host-1",
        status="new",
        level="warning",
        alert_center_notified=True,
        alert_center_retry_count=0,
    )
    base.update(kwargs)
    return MonitorAlert.objects.create(**base)


def _channel(name, channel_type, **config):
    return Channel.objects.create(name=name, channel_type=channel_type, description=name, config=config)


def test_persist_notice_logs_recomputes_partial_failure():
    policy = _policy()
    wecom = _channel("企业微信", "enterprise_wechat")
    mail = _channel("邮箱", "email")
    alert = _alert(policy, notice_type_ids=[wecom.id, mail.id])
    AlertLifecycleNotifier(policy)._persist_notice_logs(
        [alert],
        {
            alert.id: [
                {"channel_id": wecom.id, "channel_name": "企业微信", "success": False, "error": "invalid recipient"},
                {"channel_id": mail.id, "channel_name": "邮箱", "success": True},
            ]
        },
    )

    alert.refresh_from_db()
    assert alert.notice_state == "partial_failed"
    summary = MonitorAlertSerializer(alert, context={"include_notice_channels": False}).data["notice_result"]
    assert "channels" not in summary
    assert summary["state"] == "partial_failed"
    assert summary["total"] == 2
    assert summary["failed"] == 1
    assert summary["failed_channels"] == ["企业微信"]
    detail = MonitorAlertSerializer(alert, context={"include_notice_channels": True}).data["notice_result"]
    failed = next(item for item in detail["channels"] if item["name"] == "企业微信")
    assert failed["status"] == "failed"
    assert failed["retrying"] is False
    assert failed["next_step"] == "检查渠道配置和接收人"


def test_outbox_status_change_overrides_legacy_success():
    policy = _policy()
    center = _channel("告警中心", "nats", method_name="receive_alert_events")
    alert = _alert(
        policy,
        alert_center_notified=True,
        notice_logs=[{"channel_id": center.id, "channel_name": "告警中心", "is_alert_center": True, "success": True}],
    )
    delivery = MonitorAlertCenterDelivery.objects.create(
        alert=alert,
        action="created",
        generation=1,
        delivery_id="chain-delivery-1",
        channel_id=center.id,
        payload={"title": "disk"},
        status=MonitorAlertCenterDelivery.Status.PENDING,
        attempts=10,
        max_attempts=10,
    )

    assert deliver_alert_center_delivery(delivery.id) is False

    alert.refresh_from_db()
    delivery.refresh_from_db()
    assert delivery.status == MonitorAlertCenterDelivery.Status.FAILED
    assert alert.notice_state == "all_failed"
    detail = MonitorAlertSerializer(alert, context={"include_notice_channels": True, "_notice_policies": {policy.id: policy}}).data
    channel = detail["notice_result"]["channels"][0]
    assert channel["status"] == "failed"
    assert channel["next_step"] == "检查告警中心渠道配置"


def test_legacy_retry_recomputes_until_attempts_are_exhausted(mocker):
    policy = _policy()
    alert = _alert(policy, status="recovered", alert_center_notified=False, alert_center_retry_count=0)
    mocker.patch("apps.monitor.services.alert_center_delivery.ALERT_CENTER_OUTBOX_ENABLED", False)
    mocker.patch(
        "apps.monitor.services.alert_lifecycle_notify.AlertLifecycleNotifier.push_to_alert_center_only",
        return_value=[(alert, False)],
    )

    retry_alert_center_lifecycle_notify_task()
    alert.refresh_from_db()
    assert alert.alert_center_retry_count == 1
    assert alert.notice_state == "pending"
    summary = MonitorAlertSerializer(alert, context={"include_notice_channels": True}).data["notice_result"]
    assert summary["channels"][0]["status"] == "retrying"
    assert summary["channels"][0]["next_step"] == "等待自动重试"

    MonitorAlert.objects.filter(id=alert.id).update(alert_center_retry_count=9)
    alert.refresh_from_db()
    retry_alert_center_lifecycle_notify_task()
    alert.refresh_from_db()
    assert alert.alert_center_retry_count == 10
    assert alert.notice_state == "all_failed"


def test_disabled_notice_is_recorded_when_created_alerts_are_not_sent():
    policy = _policy(notice=False)
    alert = _alert(policy, notice_logs=[])

    AlertLifecycleNotifier(policy).notify_alerts([alert], action="created")

    alert.refresh_from_db()
    assert alert.notice_state == "disabled"
    assert MonitorAlertSerializer(alert).data["notice_result"]["state"] == "disabled"


def test_empty_notice_state_is_derived_for_display_and_skipped_by_the_failure_filter():
    policy = _policy()
    wecom = _channel("企业微信", "enterprise_wechat")
    alert = _alert(
        policy,
        notice_state=None,
        notice_logs=[{"channel_id": wecom.id, "channel_name": "企业微信", "success": False, "error": "down"}],
    )

    assert MonitorAlertSerializer(alert).data["notice_result"]["state"] == "all_failed"
    filtered = MonitorAlertFilter({"notice_state_in": "partial_failed,all_failed"}, queryset=MonitorAlert.objects.all()).qs
    assert alert.id not in list(filtered.values_list("id", flat=True))


def test_retrieve_returns_channels_and_list_does_not(api_client, mocker):
    from apps.system_mgmt.models import Group

    Group.objects.get_or_create(id=1, defaults={"name": "Default Team", "parent_id": 0})
    mocker.patch(
        "apps.monitor.views.monitor_alert.get_permissions_rules",
        return_value={"data": {"all": {"team": [1]}}, "team": [1]},
    )
    mocker.patch(
        "apps.monitor.services.alert_access.get_permissions_rules",
        return_value={"data": {"all": {"team": [1]}}, "team": [1]},
    )
    mocker.patch(
        "apps.core.utils.current_team_scope.SystemMgmt.get_authorized_groups_scoped",
        return_value={"result": True, "data": [1]},
    )
    policy = _policy()
    wecom = _channel("企业微信", "enterprise_wechat")
    alert = _alert(
        policy,
        organizations=[1],
        notice_state="all_failed",
        notice_logs=[{"channel_id": wecom.id, "channel_name": "企业微信", "success": False, "error": "bad recipient"}],
    )
    api_client.cookies["current_team"] = "1"

    detail = api_client.get(f"/api/v1/monitor/api/monitor_alert/{alert.id}/")
    listing = api_client.get("/api/v1/monitor/api/monitor_alert/", {"status_in": "new", "page": 1, "page_size": 20})

    assert detail.status_code == 200
    channel = detail.json()["data"]["notice_result"]["channels"][0]
    assert channel["name"] == "企业微信"
    assert channel["status"] == "failed"
    assert channel["next_step"] == "检查渠道配置和接收人"
    row = next(item for item in listing.json()["data"]["results"] if item["id"] == alert.id)
    assert "channels" not in row["notice_result"]
