"""AP 概况：按父实例归类，状态只来自实际上报。"""

import pytest

from apps.monitor.models.monitor_object import MonitorInstance, MonitorInstanceOrganization, MonitorObject
from apps.monitor.services.wireless_ap_summary import summarize

pytestmark = pytest.mark.django_db


def _wireless(name="Wireless"):
    return MonitorObject.objects.create(name=name, level="base", instance_id_keys=["instance_id"])


def _parent(object_id, storage_id, active=True, organizations=()):
    parent = MonitorInstance.objects.create(
        id=storage_id,
        name=storage_id,
        monitor_object_id=object_id,
        is_active=active,
    )
    for organization in organizations:
        MonitorInstanceOrganization.objects.create(monitor_instance=parent, organization=organization)
    return parent


def _visible():
    return MonitorInstance.objects.all()


def test_summary_counts_states_and_missing_children(mocker):
    wireless = _wireless()
    ap = MonitorObject.objects.create(name="Wireless AP", level="derivative", parent=wireless)
    parent = _parent(wireless.id, "('region_wireless_snmp_huawei_ac_10.0.0.8',)", organizations=[7])
    seen = MonitorInstance.objects.create(
        id="('region_wireless_snmp_huawei_ac_10.0.0.8', '0.1')",
        name="AP-1",
        monitor_object=ap,
        auto=True,
    )
    missing = MonitorInstance.objects.create(
        id="('region_wireless_snmp_huawei_ac_10.0.0.8', '0.2')",
        name="AP-2",
        monitor_object=ap,
        auto=True,
        is_active=False,
    )
    for child in (seen, missing):
        MonitorInstanceOrganization.objects.create(monitor_instance=child, organization=7)
    mocker.patch(
        "apps.monitor.services.wireless_ap_summary.VictoriaMetricsAPI.query",
        return_value={
            "data": {
                "result": [
                    {"metric": {"resource_id": "0.1"}, "value": [0, "8"]},
                ]
            }
        },
    )

    data = summarize(parent.id, _visible())

    assert data["mode"] == "summary"
    assert data["total"] == 2
    assert data["normal"] == 1
    assert data["nodata"] == 1
    assert data["ap_object_id"] == ap.id


def test_unsupported_controller_without_rows(mocker):
    wireless = _wireless()
    parent = _parent(wireless.id, "('region_wireless_snmp_cisco_wireless_10.0.0.9',)")
    query = mocker.patch(
        "apps.monitor.services.wireless_ap_summary.VictoriaMetricsAPI.query",
        return_value={"data": {"result": []}},
    )

    data = summarize(parent.id, _visible())

    assert data["mode"] == "unsupported"
    assert query.called


def test_hidden_for_non_ac_wireless(mocker):
    wireless = _wireless()
    parent = _parent(wireless.id, "('region_wireless_snmp_cambium_10.0.0.3',)")
    mocker.patch(
        "apps.monitor.services.wireless_ap_summary.VictoriaMetricsAPI.query",
        return_value={"data": {"result": []}},
    )

    assert summarize(parent.id, _visible())["mode"] == "hidden"


def test_invisible_parent_stays_hidden(mocker):
    wireless = _wireless()
    parent = _parent(wireless.id, "('region_wireless_snmp_huawei_ac_10.0.0.8',)", organizations=[7])
    mocker.patch("apps.monitor.services.wireless_ap_summary.VictoriaMetricsAPI.query")

    assert summarize(parent.id, MonitorInstance.objects.none())["mode"] == "hidden"


def test_state_query_failure_does_not_invent_counts(mocker, caplog):
    wireless = _wireless()
    parent = _parent(wireless.id, "('region_wireless_snmp_huawei_ac_10.0.0.8',)", organizations=[7])
    mocker.patch(
        "apps.monitor.services.wireless_ap_summary.VictoriaMetricsAPI.query",
        side_effect=RuntimeError("secret-query-body"),
    )
    caplog.set_level("WARNING", logger="monitor")

    data = summarize(parent.id, _visible())

    assert data["mode"] == "empty"
    assert data["states_available"] is False
    assert data["normal"] == 0
    assert "secret-query-body" not in caplog.text
    assert any(record.msg == "无线AP概况状态查询失败: parent_instance_id=%s error_type=%s" for record in caplog.records)
