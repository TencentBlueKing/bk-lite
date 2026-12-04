"""告警中心回写关闭的目标收集测试。

只收集 lite-monitor / lite-log 的创建事件；外部事件 ID 是源侧主键的字符串形式。
监控主键是整数，日志主键是 uuid 字符串，这里按来源各自保留原样。
"""

from datetime import timedelta

import pytest
from django.core.signing import Signer
from django.utils import timezone

from apps.alerts.constants.constants import AlertStatus, EventAction
from apps.alerts.models.alert_source import AlertSource
from apps.alerts.models.models import Alert, Event
from apps.alerts.service.source_targets import collect_source_targets, collect_source_targets_for_alerts


@pytest.fixture
def source(db):
    return AlertSource.objects.create(name="源1", source_id="s1", source_type="nats", secret="x")


def _make_event(source, event_id, external_id="ext-1", action=EventAction.CREATED, push_source_id="lite-monitor", **over):
    defaults = dict(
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
    defaults.update(over)
    return Event.objects.create(**defaults)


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


@pytest.mark.django_db
def test_collect_source_targets_filters_and_dedups(source):
    alert = _make_alert(
        _make_event(source, "e1", external_id="11", push_source_id="lite-monitor"),
        _make_event(source, "e2", external_id="11", push_source_id="lite-monitor"),
        _make_event(source, "e3", external_id="22", push_source_id="lite-log"),
        _make_event(source, "e4", external_id="33", push_source_id="prometheus"),
        _make_event(source, "e6", external_id="", push_source_id="lite-monitor"),
        _make_event(source, "e7", external_id="44", push_source_id="lite-monitor", action=EventAction.CLOSED),
    )

    assert collect_source_targets(alert) == {"monitor_ids": ["11"], "log_ids": ["22"]}


@pytest.mark.django_db
def test_collect_source_targets_keeps_log_uuid_ids(source):
    log_id = "a" * 32
    alert = _make_alert(_make_event(source, "e1", external_id=log_id, push_source_id="lite-log"))

    assert collect_source_targets(alert) == {"monitor_ids": [], "log_ids": [log_id]}


@pytest.mark.django_db
def test_collect_source_targets_for_alerts_dedups_across_alerts(source):
    first = _make_alert(
        _make_event(source, "e1", external_id="11"),
        alert_id="A1",
    )
    second = _make_alert(
        _make_event(source, "e2", external_id="11"),
        _make_event(source, "e3", external_id="12"),
        alert_id="A2",
    )

    assert collect_source_targets_for_alerts([first.alert_id, second.alert_id]) == {
        "monitor_ids": ["11", "12"],
        "log_ids": [],
    }


@pytest.mark.django_db
def test_collect_source_targets_without_source_events(source):
    alert = _make_alert(
        _make_event(source, "e1", external_id="11", push_source_id="prometheus"),
    )

    assert collect_source_targets(alert) == {"monitor_ids": [], "log_ids": []}
    assert collect_source_targets_for_alerts([]) == {"monitor_ids": [], "log_ids": []}


@pytest.mark.django_db
def test_source_marker_cannot_be_reused_for_another_alert_id(source):
    event = _make_event(source, "e1", external_id="11", push_source_id="lite-monitor")
    Event.objects.filter(pk=event.pk).update(external_id="12")
    alert = _make_alert(event)

    assert collect_source_targets(alert) == {"monitor_ids": [], "log_ids": []}
