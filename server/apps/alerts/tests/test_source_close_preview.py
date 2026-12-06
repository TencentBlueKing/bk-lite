"""告警中心关闭前预览测试。

预览只判断本地是否关联监控 / 日志创建事件，不 round-trip 源侧。
"""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.alerts.constants.constants import AlertStatus, EventAction
from apps.alerts.models.alert_source import AlertSource
from apps.alerts.models.models import Alert, Event
from apps.alerts.service.source_close_preview import preview_source_close

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _grant_permissions(monkeypatch, settings):
    """让组织权限过滤放行 team=1，视图测试才能拿到告警。"""
    settings.LICENSE_MGMT_ENABLED = False
    monkeypatch.setenv("LICENSE_MGMT_ENABLED", "0")
    monkeypatch.setattr(
        "apps.core.utils.viewset_utils.get_permission_rules",
        lambda *a, **k: {"instance": [], "team": ["1"]},
    )


@pytest.fixture
def source(db):
    return AlertSource.objects.create(name="源1", source_id="s1", source_type="nats", secret="x")


def _make_event(source, event_id, external_id="11", push_source_id="lite-monitor"):
    return Event.objects.create(
        source=source,
        raw_data={},
        title="t",
        level="0",
        start_time=timezone.now() - timedelta(minutes=10),
        event_id=event_id,
        external_id=external_id,
        action=EventAction.CREATED,
        push_source_id=push_source_id,
        item="cpu",
        resource_name="host1",
    )


def _make_alert(*events, alert_id="A1", team=None):
    alert = Alert.objects.create(
        alert_id=alert_id,
        level="0",
        title="t",
        content="c",
        fingerprint="fp",
        status=AlertStatus.PENDING,
        team=team if team is not None else [1],
    )
    for event in events:
        alert.events.add(event)
    return alert


def test_preview_reports_monitor_involved(source, monkeypatch):
    _make_alert(_make_event(source, "e1", external_id="11", push_source_id="lite-monitor"))

    def _boom(self, alert_ids):
        raise AssertionError("预览不应查询源侧是否活跃")

    monkeypatch.setattr("apps.rpc.monitor.Monitor.query_active_alerts_from_alert_center", _boom)
    monkeypatch.setattr("apps.rpc.log.Log.query_active_alerts_from_alert_center", _boom)

    assert preview_source_close(["A1"]) == {
        "monitor_involved": True,
        "log_involved": False,
    }


def test_preview_reports_log_involved(source, monkeypatch):
    _make_alert(_make_event(source, "e1", external_id="22", push_source_id="lite-log"))

    def _boom(self, alert_ids):
        raise AssertionError("预览不应查询源侧是否活跃")

    monkeypatch.setattr("apps.rpc.monitor.Monitor.query_active_alerts_from_alert_center", _boom)
    monkeypatch.setattr("apps.rpc.log.Log.query_active_alerts_from_alert_center", _boom)

    assert preview_source_close(["A1"]) == {
        "monitor_involved": False,
        "log_involved": True,
    }


def test_preview_reports_both_involved(source):
    _make_alert(
        _make_event(source, "e1", external_id="11", push_source_id="lite-monitor"),
        _make_event(source, "e2", external_id="22", push_source_id="lite-log"),
    )

    assert preview_source_close(["A1"]) == {
        "monitor_involved": True,
        "log_involved": True,
    }


def test_preview_without_source_events_is_not_involved(source):
    _make_alert(_make_event(source, "e1", external_id="11", push_source_id="prometheus"))

    assert preview_source_close(["A1"]) == {
        "monitor_involved": False,
        "log_involved": False,
    }


def test_preview_view_returns_involved_flags(authenticated_user, source, monkeypatch):
    from django.urls import reverse
    from rest_framework.test import APIClient

    authenticated_user.is_superuser = True
    authenticated_user.save(update_fields=["is_superuser"])
    _make_alert(_make_event(source, "e1", external_id="11", push_source_id="lite-monitor"))

    def _boom(self, alert_ids):
        raise AssertionError("预览接口不应查询源侧是否活跃")

    monkeypatch.setattr("apps.rpc.monitor.Monitor.query_active_alerts_from_alert_center", _boom)

    client = APIClient()
    client.force_authenticate(user=authenticated_user)
    client.cookies["current_team"] = "1"
    response = client.post(
        reverse("alerts-source_close_preview"),
        {"alert_id": ["A1"]},
        format="json",
    )

    assert response.status_code == 200
    assert response.json()["data"] == {
        "monitor_involved": True,
        "log_involved": False,
    }


def test_preview_view_ignores_inaccessible_alerts(authenticated_user, source, monkeypatch):
    from django.urls import reverse
    from rest_framework.test import APIClient

    authenticated_user.is_superuser = True
    authenticated_user.save(update_fields=["is_superuser"])
    _make_alert(_make_event(source, "e1", external_id="11", push_source_id="lite-monitor"))

    def _boom(self, alert_ids):
        raise AssertionError("无权限的告警不应触发源侧查询")

    monkeypatch.setattr("apps.rpc.monitor.Monitor.query_active_alerts_from_alert_center", _boom)

    client = APIClient()
    client.force_authenticate(user=authenticated_user)
    client.cookies["current_team"] = "1"
    response = client.post(
        reverse("alerts-source_close_preview"),
        {"alert_id": ["NOT-MINE"]},
        format="json",
    )

    assert response.status_code == 200
    assert response.json()["data"] == {
        "monitor_involved": False,
        "log_involved": False,
    }
