import importlib
from urllib.parse import quote

import pytest
from django.apps import apps

from apps.operation_analysis.models.models import Dashboard, Report, Screen, Topology
from apps.operation_analysis.models.subscription_models import DashboardReportSubscription

_QUOTE_SAFE = "-_.!~*'()"


def _ds_filter_id(handle, legacy_id):
    return f"@ds:{quote(handle, safe=_QUOTE_SAFE)}:{legacy_id}"


def _stored_filter(filter_id, ref=None):
    item = {
        "id": filter_id,
        "key": "room_id",
        "name": "机房",
        "type": "string",
        "order": 0,
        "enabled": True,
    }
    if ref is not None:
        item["inputConfig"] = {"optionsSource": {"queryParams": {"site": {"ref": ref}}}}
    return item


@pytest.mark.django_db
def test_remerge_restores_canvas_and_subscription_identity():
    migration = importlib.import_module("apps.operation_analysis.migrations.0046_remerge_split_filters_to_legacy_identity")
    host_id = _ds_filter_id("portable::host-key", "room_id__string")
    monitor_id = _ds_filter_id("portable::monitor-key", "room_id__string")
    site_id = _ds_filter_id("portable::host-key", "site_id__string")

    dashboard = Dashboard.objects.create(
        name="合并筛选画布",
        filters=[
            _stored_filter(host_id, ref=site_id),
            _stored_filter(monitor_id, ref=site_id),
        ],
        view_sets=[{"i": "host", "valueConfig": {"filterBindings": {host_id: False}, "paramInputs": {"p": {"ref": host_id}}}}],
        other={"dataVariables": [{"id": "dv", "filterBindings": {monitor_id: True}}]},
    )
    report = Report.objects.create(
        name="合并筛选报表",
        view_sets={
            "filters": [_stored_filter(host_id)],
            "sections": [
                {"id": "s", "valueConfig": {"filterBindings": {host_id: False}, "dataSourceParams": [{"inputConfig": {"value": {"ref": site_id}}}]}}
            ],
        },
    )
    screen = Screen.objects.create(
        name="合并筛选大屏",
        view_sets={"filters": [_stored_filter(host_id)], "items": [{"id": "i", "valueConfig": {"filterBindings": {host_id: True}}}]},
    )
    topology = Topology.objects.create(
        name="合并筛选拓扑",
        view_sets={"filters": [_stored_filter(host_id)], "nodes": [{"id": "n", "data": {"valueConfig": {"filterBindings": {host_id: True}}}}]},
    )
    subscription = DashboardReportSubscription.objects.create(
        dashboard=dashboard,
        resource_type="dashboard",
        resource_id=dashboard.id,
        creator="ops",
        name="日报",
        recipient_email="ops@example.com",
        config={
            "filter_snapshot": {
                "version": 1,
                "entries": {
                    host_id: {"value_kind": "static", "value": "room-1"},
                    monitor_id: {"value_kind": "static", "value": "room-1"},
                    "keep__string": {"value_kind": "static", "value": "kept"},
                },
            },
            "filter_values": {host_id: "room-1", monitor_id: "room-1"},
        },
    )

    migration.remerge_split_filters(apps, None)

    dashboard.refresh_from_db()
    report.refresh_from_db()
    screen.refresh_from_db()
    topology.refresh_from_db()
    subscription.refresh_from_db()
    assert [item["id"] for item in dashboard.filters] == ["room_id__string"]
    assert dashboard.filters[0]["inputConfig"]["optionsSource"]["queryParams"]["site"]["ref"] == "site_id__string"
    assert dashboard.view_sets[0]["valueConfig"]["filterBindings"] == {"room_id__string": False}
    assert dashboard.view_sets[0]["valueConfig"]["paramInputs"] == {"p": {"ref": "room_id__string"}}
    assert dashboard.other["dataVariables"][0]["filterBindings"] == {"room_id__string": True}
    assert report.view_sets["filters"][0]["id"] == "room_id__string"
    assert report.view_sets["sections"][0]["valueConfig"]["filterBindings"] == {"room_id__string": False}
    assert report.view_sets["sections"][0]["valueConfig"]["dataSourceParams"][0]["inputConfig"]["value"] == {"ref": "site_id__string"}
    assert screen.view_sets["filters"][0]["id"] == "room_id__string"
    assert screen.view_sets["items"][0]["valueConfig"]["filterBindings"] == {"room_id__string": True}
    assert topology.view_sets["filters"][0]["id"] == "room_id__string"
    assert topology.view_sets["nodes"][0]["data"]["valueConfig"]["filterBindings"] == {"room_id__string": True}
    assert subscription.config["filter_snapshot"]["entries"] == {
        "keep__string": {"value_kind": "static", "value": "kept"},
        "room_id__string": {"value_kind": "static", "value": "room-1"},
    }
    assert subscription.config["filter_values"] == {"room_id__string": "room-1"}

    snapshot = (
        dashboard.filters,
        dashboard.view_sets,
        dashboard.other,
        report.view_sets,
        subscription.config,
    )
    migration.remerge_split_filters(apps, None)
    dashboard.refresh_from_db()
    report.refresh_from_db()
    subscription.refresh_from_db()
    assert (
        dashboard.filters,
        dashboard.view_sets,
        dashboard.other,
        report.view_sets,
        subscription.config,
    ) == snapshot


@pytest.mark.django_db
def test_remerge_prefers_existing_legacy_filter_and_binding():
    migration = importlib.import_module("apps.operation_analysis.migrations.0046_remerge_split_filters_to_legacy_identity")
    clone_id = _ds_filter_id("portable::room-source", "server_room_id__string")
    legacy = _stored_filter("server_room_id__string")
    legacy["name"] = "场景机房"
    clone = _stored_filter(clone_id)
    clone["name"] = "数据源机房"

    dashboard = Dashboard.objects.create(
        name="保留场景筛选",
        filters=[legacy, clone],
        view_sets=[{"i": "w", "valueConfig": {"filterBindings": {"server_room_id__string": True, clone_id: False}}}],
        other={},
    )

    migration.remerge_split_filters(apps, None)

    dashboard.refresh_from_db()
    assert [item["id"] for item in dashboard.filters] == ["server_room_id__string"]
    assert dashboard.filters[0]["name"] == "场景机房"
    assert dashboard.view_sets[0]["valueConfig"]["filterBindings"] == {"server_room_id__string": True}
