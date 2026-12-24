"""告警/事故过滤器覆盖测试。

对照 specs/capabilities/legacy-prd-告警中心-告警.md：列表支持按级别/状态/告警源等多条件过滤。
"""

import json
from datetime import datetime
from datetime import timezone as dt_timezone

import pytest
from rest_framework.exceptions import ValidationError

from apps.alerts.constants.constants import AlertStatus
from apps.alerts.filters.alert import AlertModelFilter
from apps.alerts.filters.incident import IncidentModelFilter
from apps.alerts.models.models import Alert, Incident


def test_closed_status_includes_resolved():
    assert AlertStatus.RESOLVED in AlertStatus.CLOSED_STATUS
    assert AlertStatus.RESOLVED not in AlertStatus.ACTIVATE_STATUS


@pytest.mark.django_db
def test_alert_filter_level_multi():
    Alert.objects.create(alert_id="A1", level="0", title="t", content="c", fingerprint="fp")
    Alert.objects.create(alert_id="A2", level="1", title="t", content="c", fingerprint="fp")
    Alert.objects.create(alert_id="A3", level="2", title="t", content="c", fingerprint="fp")
    qs = Alert.objects.all()
    assert AlertModelFilter().filter_level(qs, "level", "0,1").count() == 2
    # 空值返回原查询集
    assert AlertModelFilter().filter_level(qs, "level", "").count() == 3


@pytest.mark.django_db
def test_alert_filter_status_multi():
    Alert.objects.create(alert_id="A1", level="0", title="t", content="c", fingerprint="fp", status="pending")
    Alert.objects.create(alert_id="A2", level="0", title="t", content="c", fingerprint="fp", status="closed")
    qs = Alert.objects.all()
    assert AlertModelFilter().filter_status(qs, "status", "pending").count() == 1


@pytest.mark.django_db
def test_alert_filter_empty_status_includes_auto_recovery():
    Alert.objects.create(
        alert_id="A1",
        level="0",
        title="t",
        content="c",
        fingerprint="fp-active",
        status=AlertStatus.PENDING,
    )
    Alert.objects.create(
        alert_id="A2",
        level="0",
        title="t",
        content="c",
        fingerprint="fp-recovered",
        status=AlertStatus.AUTO_RECOVERY,
    )

    result = AlertModelFilter(data={"status": ""}, queryset=Alert.objects.all()).qs

    assert set(result.values_list("alert_id", flat=True)) == {"A1", "A2"}


@pytest.mark.django_db
def test_alert_filter_source_name():
    Alert.objects.create(alert_id="A1", level="0", title="t", content="c", fingerprint="fp", source_name="prometheus")
    Alert.objects.create(alert_id="A2", level="0", title="t", content="c", fingerprint="fp", source_name="zabbix")
    qs = Alert.objects.all()
    assert AlertModelFilter().filter_source_name(qs, "source_name", "prometheus").count() == 1


@pytest.mark.django_db
def test_alert_filter_activate_excludes_closed():
    Alert.objects.create(alert_id="A1", level="0", title="t", content="c", fingerprint="fp", status="pending")
    closed_status = list(AlertStatus.CLOSED_STATUS)[0]
    Alert.objects.create(alert_id="A2", level="0", title="t", content="c", fingerprint="fp", status=closed_status)
    qs = Alert.objects.all()
    result = AlertModelFilter().filter_activate(qs, "activate", "true")
    assert "A1" in set(result.values_list("alert_id", flat=True))
    assert "A2" not in set(result.values_list("alert_id", flat=True))


@pytest.mark.django_db
def test_alert_filter_activate_excludes_resolved():
    Alert.objects.create(alert_id="A-active", level="0", title="t", content="c", fingerprint="fp-a", status=AlertStatus.PENDING)
    Alert.objects.create(
        alert_id="A-resolved",
        level="0",
        title="t",
        content="c",
        fingerprint="fp-r",
        status=AlertStatus.RESOLVED,
    )
    result = AlertModelFilter().filter_activate(Alert.objects.all(), "activate", "1")
    assert set(result.values_list("alert_id", flat=True)) == {"A-active"}


@pytest.mark.django_db
def test_alert_filter_resource_type_and_id_exact():
    Alert.objects.create(
        alert_id="A1",
        level="0",
        title="t",
        content="c",
        fingerprint="fp-host",
        resource_type="host",
        resource_id="host-1",
    )
    Alert.objects.create(
        alert_id="A2",
        level="0",
        title="t",
        content="c",
        fingerprint="fp-pod",
        resource_type="pod",
        resource_id="pod-1",
    )
    queryset = Alert.objects.all()

    by_type = AlertModelFilter(data={"resource_type": "host"}, queryset=queryset).qs
    by_id = AlertModelFilter(data={"resource_id": "pod-1"}, queryset=queryset).qs

    assert set(by_type.values_list("alert_id", flat=True)) == {"A1"}
    assert set(by_id.values_list("alert_id", flat=True)) == {"A2"}


@pytest.mark.django_db
def test_alert_filter_resource_names_matches_object_name():
    Alert.objects.create(
        alert_id="A-web",
        level="0",
        title="t",
        content="c",
        fingerprint="fp-web",
        resource_name="host-ecom-web-01",
    )
    Alert.objects.create(
        alert_id="A-db",
        level="0",
        title="t",
        content="c",
        fingerprint="fp-db",
        resource_name="host-ecom-db-01",
    )
    Alert.objects.create(
        alert_id="A-empty",
        level="0",
        title="t",
        content="c",
        fingerprint="fp-empty",
        resource_name="",
    )

    matched = AlertModelFilter(
        data={"resource_names": '["HOST-ECOM-WEB-01", " host-ecom-db-01 "]'},
        queryset=Alert.objects.all(),
    ).qs
    assert set(matched.values_list("alert_id", flat=True)) == {"A-web", "A-db"}

    narrowed = AlertModelFilter(
        data={"resource_names": '["host-ecom-web-01"]', "level": "1"},
        queryset=Alert.objects.all(),
    ).qs
    assert set(narrowed.values_list("alert_id", flat=True)) == set()

    untouched = AlertModelFilter(data={"resource_names": "[]"}, queryset=Alert.objects.all()).qs
    assert set(untouched.values_list("alert_id", flat=True)) == {"A-web", "A-db", "A-empty"}

    searched = AlertModelFilter(data={"resource_name": "WEB-01"}, queryset=Alert.objects.all()).qs
    assert set(searched.values_list("alert_id", flat=True)) == {"A-web"}


@pytest.mark.django_db
@pytest.mark.parametrize(
    "payload",
    ['"host"', "[1]", '["' + ("x" * 129) + '"]', json.dumps([f"n{i}" for i in range(51)])],
)
def test_alert_filter_resource_names_rejects_invalid_payload(payload):
    with pytest.raises(ValidationError):
        AlertModelFilter(data={"resource_names": payload}, queryset=Alert.objects.all()).qs


@pytest.mark.django_db
def test_alert_filter_naive_created_at_uses_display_timezone():
    alert = Alert.objects.create(alert_id="A-tz", level="0", title="t", content="c", fingerprint="fp-tz")
    Alert.objects.filter(pk=alert.pk).update(created_at=datetime(2026, 12, 22, 2, 0, tzinfo=dt_timezone.utc))

    naive_local = AlertModelFilter(
        data={
            "created_at_after": "2026-12-22T09:00:00",
            "created_at_before": "2026-12-22T11:00:00",
        },
        queryset=Alert.objects.all(),
    ).qs
    utc_window = AlertModelFilter(
        data={
            "created_at_after": "2026-12-22T01:00:00Z",
            "created_at_before": "2026-12-22T03:00:00Z",
        },
        queryset=Alert.objects.all(),
    ).qs

    assert list(naive_local.values_list("alert_id", flat=True)) == ["A-tz"]
    assert list(utc_window.values_list("alert_id", flat=True)) == ["A-tz"]


@pytest.mark.django_db
def test_alert_filter_has_incident():
    alert = Alert.objects.create(alert_id="A1", level="0", title="t", content="c", fingerprint="fp")
    Alert.objects.create(alert_id="A2", level="0", title="t", content="c", fingerprint="fp")
    incident = Incident.objects.create(incident_id="I1", level="0", title="t", fingerprint="fp")
    incident.alert.add(alert)
    qs = Alert.objects.all()
    assert AlertModelFilter().filter_incident(qs, "has_incident", "true").count() == 1
    assert AlertModelFilter().filter_incident(qs, "has_incident", "false").count() == 1


# --------------------------------------------------------------------------
# IncidentModelFilter
# --------------------------------------------------------------------------


@pytest.mark.django_db
def test_incident_filter_level_and_status():
    Incident.objects.create(incident_id="I1", level="0", title="t", fingerprint="fp", status="pending")
    Incident.objects.create(incident_id="I2", level="1", title="t", fingerprint="fp", status="closed")
    qs = Incident.objects.all()
    assert IncidentModelFilter.filter_level(qs, "level", "0").count() == 1
    assert IncidentModelFilter.filter_status(qs, "status", "pending,closed").count() == 2
    assert IncidentModelFilter.filter_level(qs, "level", "").count() == 2
