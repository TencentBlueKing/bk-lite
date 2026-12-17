import copy

import pytest

from apps.operation_analysis.models.datasource_models import DataSourceAPIModel
from apps.operation_analysis.models.models import Dashboard, Report, Screen, Topology
from apps.operation_analysis.models.subscription_models import DashboardReportExecution, DashboardReportExecutionSnapshot, DashboardReportSubscription
from apps.operation_analysis.services.filter_source_split import (
    copy_subscription_filter_entries,
    datasource_filter_id,
    rewrite_filter_source_handles,
    split_saved_canvas,
    split_saved_canvases_and_subscriptions,
)


def _source(name, rest_api, *, portable_key, params):
    return DataSourceAPIModel.objects.create(
        name=name,
        rest_api=rest_api,
        source_type="nats",
        params=params,
        portable_key=portable_key,
        is_build_in=False,
    )


def _filter(filter_id="room_id__string"):
    return {
        "id": filter_id,
        "key": "room_id",
        "name": "机房",
        "type": "string",
        "defaultValue": "",
        "order": 1,
        "enabled": False,
        "inputConfig": {
            "control": "select",
            "optionsSource": {
                "type": "dynamic",
                "sourceRef": {"type": "rest_api", "value": "cmdb/rooms"},
                "valueField": "id",
                "labelField": "name",
                "queryParams": {"site": {"ref": "site_id__string"}},
            },
        },
    }


@pytest.mark.django_db
def test_split_copies_config_and_keeps_explicit_binding_off():
    host = _source(
        "主机列表",
        "cmdb/hosts",
        portable_key="host-key",
        params=[
            {"name": "room_id", "type": "string", "filterType": "filter", "alias_name": "机房"},
            {"name": "site_id", "type": "string", "filterType": "filter", "alias_name": "站点"},
        ],
    )
    monitor = _source(
        "主机列表",
        "monitor/hosts",
        portable_key="monitor-key",
        params=[
            {"name": "room_id", "type": "string", "filterType": "filter", "alias_name": "机房"},
            {"name": "site_id", "type": "string", "filterType": "filter", "alias_name": "站点"},
        ],
    )
    site = _filter("site_id__string")
    site["key"] = "site_id"
    site["name"] = "站点"
    site["inputConfig"] = {"control": "input"}
    filters, view_sets, _other = split_saved_canvas(
        [_filter(), site],
        [
            {
                "i": "host",
                "valueConfig": {
                    "dataSource": host.id,
                    "filterBindings": {"room_id__string": False},
                    "dataSourceParams": [{"name": "room_id", "type": "string", "filterType": "filter"}],
                },
            },
            {
                "i": "monitor",
                "valueConfig": {
                    "dataSource": monitor.id,
                    "filterBindings": {"room_id__string": True},
                },
            },
        ],
    )
    host_id = datasource_filter_id("portable::host-key", "room_id", "string")
    monitor_id = datasource_filter_id("portable::monitor-key", "room_id", "string")
    assert [item["id"] for item in filters] == [
        host_id,
        monitor_id,
        datasource_filter_id("portable::host-key", "site_id", "string"),
        datasource_filter_id("portable::monitor-key", "site_id", "string"),
    ]
    assert filters[0]["enabled"] is False
    assert filters[0]["name"] == "机房"
    assert filters[0]["inputConfig"]["optionsSource"]["queryParams"]["site"]["ref"] == datasource_filter_id(
        "portable::host-key",
        "site_id",
        "string",
    )
    assert filters[1]["inputConfig"]["optionsSource"]["queryParams"]["site"]["ref"] == datasource_filter_id(
        "portable::monitor-key",
        "site_id",
        "string",
    )
    assert view_sets[0]["valueConfig"]["filterBindings"] == {host_id: False}
    assert view_sets[1]["valueConfig"]["filterBindings"] == {monitor_id: True}
    again, again_view, _ = split_saved_canvas(filters, view_sets)
    assert again == filters
    assert again_view == view_sets


@pytest.mark.django_db
def test_scene_filter_stays_and_datasource_row_is_separate():
    source = _source(
        "监控主机列表",
        "monitor/hosts",
        portable_key="room-source",
        params=[{"name": "server_room_id", "type": "string", "filterType": "filter"}],
    )
    stored = {
        "id": "server_room_id__string",
        "key": "server_room_id",
        "name": "机房",
        "type": "string",
        "defaultValue": "room-1",
        "order": 0,
        "enabled": True,
    }
    filters, view_sets, _other = split_saved_canvas(
        [stored],
        [
            {"i": "room", "valueConfig": {"chartType": "room3D", "filterBindings": {"server_room_id__string": True}}},
            {"i": "chart", "valueConfig": {"dataSource": source.id, "filterBindings": {"server_room_id__string": True}}},
        ],
    )
    datasource_id = datasource_filter_id("portable::room-source", "server_room_id", "string")
    assert [item["id"] for item in filters] == ["server_room_id__string", datasource_id]
    assert filters[1]["defaultValue"] == "room-1"
    assert view_sets[0]["valueConfig"]["filterBindings"]["server_room_id__string"] is True
    assert view_sets[1]["valueConfig"]["filterBindings"] == {datasource_id: True}


@pytest.mark.django_db
def test_subscription_values_copy_and_snapshots_stay():
    source = _source(
        "主机",
        "cmdb/hosts",
        portable_key="sub-key",
        params=[{"name": "organization", "type": "string", "filterType": "filter"}],
    )
    dashboard = Dashboard.objects.create(
        name="订阅画布",
        filters=[
            {
                "id": "organization__string",
                "key": "organization",
                "name": "组织",
                "type": "string",
                "order": 0,
                "enabled": True,
            }
        ],
        view_sets=[{"i": "w", "valueConfig": {"dataSource": source.id, "filterBindings": {"organization__string": False}}}],
        other={
            "dataVariables": [
                {
                    "id": "dv_1",
                    "name": "列",
                    "dataSourceId": source.id,
                    "valueField": "name",
                    "params": {},
                    "filterBindings": {"organization__string": False},
                }
            ]
        },
    )
    subscription = DashboardReportSubscription.objects.create(
        dashboard=dashboard,
        resource_type="dashboard",
        resource_id=dashboard.id,
        creator="ops",
        name="日报",
        recipient_email="ops@example.com",
        config={"filter_snapshot": {"version": 1, "entries": {"organization__string": {"value_kind": "static", "value": "org-1"}}}},
    )
    execution = DashboardReportExecution.objects.create(
        subscription=subscription,
        dashboard=dashboard,
        resource_type="dashboard",
        resource_id=dashboard.id,
        creator="ops",
    )
    snapshot = DashboardReportExecutionSnapshot.objects.create(
        execution=execution,
        subscription_id=subscription.id,
        subscription_name=subscription.name,
        resource_type="dashboard",
        resource_id=dashboard.id,
        creator_id="ops",
        filter_values={"organization__string": "org-1"},
    )
    split_saved_canvases_and_subscriptions()
    dashboard.refresh_from_db()
    subscription.refresh_from_db()
    snapshot.refresh_from_db()
    new_id = datasource_filter_id("portable::sub-key", "organization", "string")
    assert dashboard.filters[0]["id"] == new_id
    assert dashboard.filters[0]["name"] == "组织"
    assert dashboard.view_sets[0]["valueConfig"]["filterBindings"] == {new_id: False}
    assert dashboard.other["dataVariables"][0]["filterBindings"] == {new_id: False}
    assert subscription.config["filter_snapshot"]["entries"][new_id]["value"] == "org-1"
    assert snapshot.filter_values == {"organization__string": "org-1"}


@pytest.mark.django_db
def test_report_screen_and_topology_split_too():
    source = _source(
        "报表源",
        "report/query",
        portable_key="report-key",
        params=[{"name": "region", "type": "string", "filterType": "filter"}],
    )
    stored_filter = {
        "id": "region__string",
        "key": "region",
        "name": "区域",
        "type": "string",
        "order": 0,
        "enabled": True,
    }
    Report.objects.create(
        name="报表",
        view_sets={
            "schema_version": 1,
            "filters": [copy.deepcopy(stored_filter)],
            "sections": [
                {"id": "s", "valueConfig": {"dataSource": source.id, "filterBindings": {"region__string": False}}},
            ],
        },
    )
    Screen.objects.create(
        name="大屏",
        view_sets={
            "filters": [copy.deepcopy(stored_filter)],
            "items": [
                {"id": "i", "valueConfig": {"dataSource": source.id, "filterBindings": {"region__string": True}}},
            ],
        },
    )
    Topology.objects.create(
        name="拓扑",
        view_sets={
            "filters": [copy.deepcopy(stored_filter)],
            "nodes": [
                {"id": "n", "data": {"valueConfig": {"dataSource": source.id, "filterBindings": {"region__string": False}}}},
            ],
            "edges": [],
        },
    )
    split_saved_canvases_and_subscriptions()
    new_id = datasource_filter_id("portable::report-key", "region", "string")
    report = Report.objects.get(name="报表")
    screen = Screen.objects.get(name="大屏")
    topology = Topology.objects.get(name="拓扑")
    assert report.view_sets["filters"][0]["id"] == new_id
    assert report.view_sets["sections"][0]["valueConfig"]["filterBindings"] == {new_id: False}
    assert screen.view_sets["filters"][0]["id"] == new_id
    assert screen.view_sets["items"][0]["valueConfig"]["filterBindings"] == {new_id: True}
    assert topology.view_sets["filters"][0]["id"] == new_id
    assert topology.view_sets["nodes"][0]["data"]["valueConfig"]["filterBindings"] == {new_id: False}


def test_import_handle_rewrite_replaces_only_the_datasource_segment():
    old = datasource_filter_id("portable::old-key", "organization", "string")
    rewritten = rewrite_filter_source_handles(
        {"id": old, "filterBindings": {old: False}},
        {"portable::old-key": "portable::new-key"},
    )
    assert rewritten["id"] == datasource_filter_id("portable::new-key", "organization", "string")
    assert datasource_filter_id("portable::new-key", "organization", "string") in rewritten["filterBindings"]


def test_empty_defaults_compare_equal_for_subscription_copy():
    entries = copy_subscription_filter_entries(
        {"organization__string": {"value": None}},
        [{"id": datasource_filter_id("portable::a", "organization", "string"), "key": "organization", "type": "string"}],
    )
    assert entries[datasource_filter_id("portable::a", "organization", "string")]["value"] is None
