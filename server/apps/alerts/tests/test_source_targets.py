"""中心告警收集源域 ID：仅 lite-monitor / lite-log 的 CREATED 事件，去重后稳定顺序。"""

import logging
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.alerts.constants.constants import EventAction
from apps.alerts.models.alert_source import AlertSource
from apps.alerts.models.models import Alert, Event
from apps.alerts.service.source_targets import collect_source_targets, collect_source_targets_for_alerts
from apps.core.logger import alert_logger

pytestmark = pytest.mark.django_db


@pytest.fixture
def source(db):
    return AlertSource.objects.create(name="源1", source_id="s1", source_type="restful", secret="x")


def _make_event(source, event_id, external_id="ext-1", action=EventAction.CREATED, start_minutes_ago=10, **over):
    defaults = dict(
        source=source,
        raw_data={},
        title="t",
        level="0",
        start_time=timezone.now() - timedelta(minutes=start_minutes_ago),
        event_id=event_id,
        external_id=external_id,
        action=action,
        item="cpu",
        resource_name="host1",
    )
    defaults.update(over)
    return Event.objects.create(**defaults)


def test_collect_source_targets_filters_and_dedups(source):
    alert = Alert.objects.create(alert_id="A1", level="0", title="t", content="c", fingerprint="fp")
    created = _make_event(source, "e1", external_id="11", push_source_id="lite-monitor")
    dup = _make_event(source, "e2", external_id="11", push_source_id="lite-monitor")
    log_evt = _make_event(source, "e3", external_id="22", push_source_id="lite-log")
    prom = _make_event(source, "e4", external_id="33", push_source_id="prometheus")
    bad = _make_event(source, "e5", external_id="x", push_source_id="lite-monitor")
    alert.events.add(created, dup, log_evt, prom, bad)
    assert collect_source_targets(alert) == {"monitor_ids": [11], "log_ids": [22]}


def test_collect_source_targets_drops_empty_external_id(source):
    alert = Alert.objects.create(alert_id="A1", level="0", title="t", content="c", fingerprint="fp")
    empty = _make_event(source, "e1", external_id="", push_source_id="lite-monitor")
    none = _make_event(source, "e2", external_id=None, push_source_id="lite-log")
    alert.events.add(empty, none)
    assert collect_source_targets(alert) == {"monitor_ids": [], "log_ids": []}


def test_collect_source_targets_drops_closed_and_recovery(source):
    alert = Alert.objects.create(alert_id="A1", level="0", title="t", content="c", fingerprint="fp")
    closed = _make_event(
        source, "e1", external_id="11", push_source_id="lite-monitor", action=EventAction.CLOSED
    )
    recovery = _make_event(
        source, "e2", external_id="22", push_source_id="lite-monitor", action=EventAction.RECOVERY
    )
    alert.events.add(closed, recovery)
    assert collect_source_targets(alert) == {"monitor_ids": [], "log_ids": []}


def test_collect_source_targets_keeps_first_appearance_order(source):
    alert = Alert.objects.create(alert_id="A1", level="0", title="t", content="c", fingerprint="fp")
    first = _make_event(source, "e1", external_id="11", push_source_id="lite-monitor")
    second = _make_event(source, "e2", external_id="44", push_source_id="lite-monitor")
    alert.events.add(first, second)
    assert collect_source_targets(alert) == {"monitor_ids": [11, 44], "log_ids": []}


def test_collect_source_targets_for_alerts_unions_and_dedups(source):
    alert1 = Alert.objects.create(alert_id="A1", level="0", title="t", content="c", fingerprint="fp1")
    alert2 = Alert.objects.create(alert_id="A2", level="0", title="t", content="c", fingerprint="fp2")
    shared = _make_event(source, "e1", external_id="11", push_source_id="lite-monitor")
    extra = _make_event(source, "e2", external_id="44", push_source_id="lite-monitor")
    log_evt = _make_event(source, "e3", external_id="22", push_source_id="lite-log")
    alert1.events.add(shared, extra)
    alert2.events.add(shared, log_evt)
    assert collect_source_targets_for_alerts(["A1", "A2"]) == {"monitor_ids": [11, 44], "log_ids": [22]}


def test_collect_source_targets_prometheus_only_is_empty(source):
    alert = Alert.objects.create(alert_id="A1", level="0", title="t", content="c", fingerprint="fp")
    prom = _make_event(source, "e1", external_id="33", push_source_id="prometheus")
    alert.events.add(prom)
    assert collect_source_targets(alert) == {"monitor_ids": [], "log_ids": []}


def test_collect_source_targets_warns_on_non_integer_external_id(source, caplog):
    alert = Alert.objects.create(alert_id="A1", level="0", title="t", content="c", fingerprint="fp")
    bad = _make_event(source, "e5", external_id="x", push_source_id="lite-monitor")
    alert.events.add(bad)
    with caplog.at_level(logging.WARNING, logger=alert_logger.name):
        assert collect_source_targets(alert) == {"monitor_ids": [], "log_ids": []}
    messages = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("e5" in m and "lite-monitor" in m for m in messages)
    assert all("external_id=x" not in m for m in messages)
