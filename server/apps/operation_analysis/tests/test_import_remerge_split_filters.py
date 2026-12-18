"""拆分期间导出的画布包在导入和导入更新时合回旧筛选身份。"""

import copy
import json
from urllib.parse import quote

import pytest
import yaml

from apps.operation_analysis.constants.import_export import YAML_SCHEMA_VERSION, ConflictAction
from apps.operation_analysis.models.models import Architecture, Dashboard, Directory, Report, Screen, Topology
from apps.operation_analysis.schemas.import_export_schema import YAMLDocument
from apps.operation_analysis.services.import_export.canvas_import_update_service import CanvasImportUpdateService
from apps.operation_analysis.services.import_export.import_service import ImportService
from apps.operation_analysis.services.split_filter_identity import restore_split_filter_document, restore_split_filters

_QUOTE_SAFE = "-_.!~*'()"


def _ds_filter_id(handle, legacy_id):
    return f"@ds:{quote(handle, safe=_QUOTE_SAFE)}:{legacy_id}"


def _filter(filter_id, *, key="room_id", name="机房", filter_type="string", order=0, ref=None):
    item = {
        "id": filter_id,
        "key": key,
        "name": name,
        "type": filter_type,
        "order": order,
        "enabled": True,
    }
    if ref is not None:
        item["inputConfig"] = {"optionsSource": {"queryParams": {"site": {"ref": ref}}}}
    return item


def _doc(**sections):
    data = {"meta": {"schema_version": YAML_SCHEMA_VERSION}}
    data.update(sections)
    return YAMLDocument(**data)


def _service(doc, **over):
    kwargs = dict(
        doc=doc,
        target_directory_id=None,
        conflict_decisions={},
        secret_supplements={},
        created_by="tester",
        updated_by="tester",
        groups=[1],
    )
    kwargs.update(over)
    return ImportService(**kwargs)


def _contains_split_id(value) -> bool:
    return "@ds:" in json.dumps(value, ensure_ascii=False)


def _split_dashboard_section():
    host_id = _ds_filter_id("portable::host-key", "room_id__string")
    clone_id = _ds_filter_id("portable::room-source", "room_id__string")
    site_id = _ds_filter_id("portable::host-key", "site_id__string")
    first_list_id = _ds_filter_id("portable::host-key", "instance_ids__stringList")
    second_list_id = _ds_filter_id("portable::monitor-key", "instance_ids__stringList")
    return {
        "key": "dashboard::db-split",
        "name": "db-split",
        "desc": "split-package",
        "filters": [
            _filter("room_id__string", name="场景机房", ref=site_id),
            _filter(clone_id, name="数据源机房", ref=site_id),
            _filter(first_list_id, key="instance_ids", name="实例甲", filter_type="stringList", order=1),
            _filter(second_list_id, key="instance_ids", name="实例乙", filter_type="stringList", order=2),
        ],
        "view_sets": [
            {
                "i": "host",
                "name": "主机",
                "valueConfig": {
                    "filterBindings": {
                        clone_id: False,
                        "room_id__string": True,
                        "instance_ids__string": False,
                        first_list_id: True,
                    },
                    "paramInputs": {"p": {"ref": host_id}},
                    "dataSourceParams": [
                        {
                            "name": "site",
                            "type": "string",
                            "inputConfig": {"optionsSource": {"queryParams": {"site": {"ref": site_id}}}},
                        }
                    ],
                },
            }
        ],
        "other": {
            "note": "keep-me",
            "dataVariables": [{"id": "dv", "filterBindings": {_ds_filter_id("portable::monitor-key", "room_id__string"): True}}],
        },
    }


def test_restore_leaves_legacy_document_unchanged_and_is_idempotent():
    filters = [_filter("room_id__string", ref="site_id__string")]
    document = {
        "filters": filters,
        "items": [
            {
                "valueConfig": {
                    "filterBindings": {"room_id__string": False},
                    "paramInputs": {"p": {"ref": "room_id__string"}},
                    "dataSourceParams": [{"inputConfig": {"value": {"ref": "site_id__string"}}}],
                }
            }
        ],
    }

    assert restore_split_filters(filters) == filters
    assert restore_split_filter_document(document) == document
    assert restore_split_filter_document(restore_split_filter_document(document)) == document


@pytest.mark.django_db
def test_import_plain_dashboard_package_unchanged():
    filters = [_filter("room_id__string", ref="site_id__string")]
    view_sets = [
        {
            "i": "host",
            "name": "主机",
            "valueConfig": {
                "filterBindings": {"room_id__string": False},
                "paramInputs": {"p": {"ref": "room_id__string"}},
                "dataSourceParams": [
                    {
                        "name": "site",
                        "type": "string",
                        "inputConfig": {"optionsSource": {"queryParams": {"site": {"ref": "site_id__string"}}}},
                    }
                ],
            },
        }
    ]
    other = {"note": "keep-me", "dataVariables": [{"id": "dv", "filterBindings": {"room_id__string": True}}]}
    payload = {
        "key": "dashboard::db-plain",
        "name": "db-plain",
        "desc": "plain",
        "filters": filters,
        "view_sets": view_sets,
        "other": other,
    }

    result = _service(_doc(dashboards=[copy.deepcopy(payload)])).execute()

    assert result["success"] is True
    dashboard = Dashboard.objects.get(name="db-plain")
    assert dashboard.filters == filters
    assert dashboard.view_sets == view_sets
    assert dashboard.other == other
    assert not _contains_split_id((dashboard.filters, dashboard.view_sets, dashboard.other))
    assert _contains_split_id(payload) is False


@pytest.mark.django_db
def test_import_dashboard_package_remerges_split_filter_identity():
    payload = _split_dashboard_section()
    assert _contains_split_id(payload)

    result = _service(_doc(dashboards=[copy.deepcopy(payload)])).execute()

    assert result["success"] is True
    dashboard = Dashboard.objects.get(name="db-split")
    assert [item["id"] for item in dashboard.filters] == ["room_id__string", "instance_ids__string"]
    assert dashboard.filters[0]["name"] == "场景机房"
    assert dashboard.filters[0]["inputConfig"]["optionsSource"]["queryParams"]["site"]["ref"] == "site_id__string"
    assert dashboard.filters[1]["name"] == "实例甲"
    assert dashboard.filters[1]["type"] == "string"
    assert dashboard.filters[1]["inputConfig"]["multiple"] is True
    widget = dashboard.view_sets[0]
    assert widget["name"] == "主机"
    assert widget["valueConfig"]["filterBindings"] == {
        "room_id__string": True,
        "instance_ids__string": True,
    }
    assert widget["valueConfig"]["paramInputs"] == {"p": {"ref": "room_id__string"}}
    assert widget["valueConfig"]["dataSourceParams"][0]["inputConfig"]["optionsSource"]["queryParams"]["site"]["ref"] == "site_id__string"
    assert dashboard.other == {
        "note": "keep-me",
        "dataVariables": [{"id": "dv", "filterBindings": {"room_id__string": True}}],
    }
    assert not _contains_split_id((dashboard.filters, dashboard.view_sets, dashboard.other))
    assert _contains_split_id(payload)


@pytest.mark.django_db
def test_import_split_dashboard_package_twice_is_idempotent():
    payload = _split_dashboard_section()
    first = _service(_doc(dashboards=[copy.deepcopy(payload)])).execute()
    assert first["success"] is True
    dashboard = Dashboard.objects.get(name="db-split")
    snapshot = copy.deepcopy((dashboard.filters, dashboard.view_sets, dashboard.other))

    second = _service(
        _doc(dashboards=[copy.deepcopy(payload)]),
        conflict_decisions={"dashboard::db-split": ConflictAction.OVERWRITE.value},
    ).execute()

    assert second["success"] is True
    assert second["summary"]["overwritten"] == 1
    dashboard.refresh_from_db()
    assert (dashboard.filters, dashboard.view_sets, dashboard.other) == snapshot
    assert Dashboard.objects.filter(name="db-split").count() == 1


@pytest.mark.django_db
def test_import_topology_screen_and_architecture_remerge_split_filters():
    host_id = _ds_filter_id("portable::host-key", "room_id__string")
    clone_id = _ds_filter_id("portable::monitor-key", "room_id__string")
    site_id = _ds_filter_id("portable::host-key", "site_id__string")
    filters = [
        _filter(host_id, name="先出现", ref=site_id),
        _filter(clone_id, name="后出现"),
    ]
    doc = _doc(
        topologies=[
            {
                "key": "topology::topo-split",
                "name": "topo-split",
                "desc": "",
                "other": {"dataVariables": [{"id": "dv", "filterBindings": {clone_id: True}}]},
                "view_sets": {
                    "nodes": [{"id": "n", "data": {"valueConfig": {"filterBindings": {host_id: True}}}}],
                    "edges": [],
                    "filters": copy.deepcopy(filters),
                },
            }
        ],
        architectures=[
            {
                "key": "architecture::arch-split",
                "name": "arch-split",
                "desc": "",
                "other": {},
                "view_sets": {
                    "items": [{"id": "a", "valueConfig": {"filterBindings": {host_id: False}, "paramInputs": {"p": {"ref": site_id}}}}],
                    "views": [],
                },
            }
        ],
        screens=[
            {
                "key": "screen::screen-split",
                "name": "screen-split",
                "desc": "",
                "other": {},
                "view_sets": {
                    "viewport": {"width": 1920, "height": 1080},
                    "items": [{"id": "i", "valueConfig": {"dataSourceParams": [{"inputConfig": {"value": {"ref": site_id}}}]}}],
                    "decorations": {},
                    "filters": copy.deepcopy(filters),
                },
            }
        ],
    )

    result = _service(doc).execute()

    assert result["success"] is True
    topology = Topology.objects.get(name="topo-split")
    assert [item["id"] for item in topology.view_sets["filters"]] == ["room_id__string"]
    assert topology.view_sets["filters"][0]["name"] == "先出现"
    assert topology.view_sets["filters"][0]["inputConfig"]["optionsSource"]["queryParams"]["site"]["ref"] == "site_id__string"
    assert topology.view_sets["nodes"][0]["data"]["valueConfig"]["filterBindings"] == {"room_id__string": True}
    assert topology.other["dataVariables"][0]["filterBindings"] == {"room_id__string": True}

    architecture = Architecture.objects.get(name="arch-split")
    assert architecture.view_sets["items"][0]["valueConfig"]["filterBindings"] == {"room_id__string": False}
    assert architecture.view_sets["items"][0]["valueConfig"]["paramInputs"] == {"p": {"ref": "site_id__string"}}

    screen = Screen.objects.get(name="screen-split")
    assert screen.view_sets["filters"][0]["id"] == "room_id__string"
    assert screen.view_sets["items"][0]["valueConfig"]["dataSourceParams"][0]["inputConfig"]["value"] == {"ref": "site_id__string"}
    assert not _contains_split_id((topology.view_sets, topology.other, architecture.view_sets, screen.view_sets))


@pytest.mark.django_db
def test_import_report_package_remerges_split_filter_refs():
    host_id = _ds_filter_id("portable::host-key", "room_id__string")
    site_id = _ds_filter_id("portable::host-key", "site_id__string")
    datasource_key = "report-source::api/table"
    doc = _doc(
        datasources=[
            {
                "key": datasource_key,
                "name": "report-ds",
                "rest_api": "api/table",
                "desc": "",
                "params": [],
                "tags": [],
                "chart_type": ["table"],
                "field_schema": [],
                "namespace_keys": [],
            }
        ],
        reports=[
            {
                "key": "report::report-split",
                "name": "report-split",
                "desc": "",
                "other": {},
                "view_sets": {
                    "schema_version": 1,
                    "filters": [_filter(host_id, ref=site_id)],
                    "sections": [
                        {
                            "id": "s",
                            "valueConfig": {
                                "chartType": "table",
                                "dataSource": datasource_key,
                                "name": "账单表",
                                "filterBindings": {host_id: False},
                                "dataSourceParams": [{"inputConfig": {"optionsSource": {"queryParams": {"site": {"ref": site_id}}}}}],
                            },
                        }
                    ],
                },
                "refs": {"datasource_keys": [datasource_key], "namespace_keys": []},
            }
        ],
    )

    result = _service(doc).execute()

    assert result["success"] is True
    report = Report.objects.get(name="report-split")
    assert report.view_sets["filters"][0]["id"] == "room_id__string"
    assert report.view_sets["filters"][0]["inputConfig"]["optionsSource"]["queryParams"]["site"]["ref"] == "site_id__string"
    section = report.view_sets["sections"][0]
    assert section["valueConfig"]["filterBindings"] == {"room_id__string": False}
    assert section["valueConfig"]["dataSourceParams"][0]["inputConfig"]["optionsSource"]["queryParams"]["site"]["ref"] == "site_id__string"
    assert isinstance(section["valueConfig"]["dataSource"], int)
    assert not _contains_split_id(report.view_sets)


@pytest.mark.django_db
def test_import_update_dashboard_remerges_split_filter_identity():
    directory = Directory.objects.create(name="导入更新目录", groups=[1], created_by="owner")
    canvas = Dashboard.objects.create(
        name="db-update",
        desc="old",
        groups=[1],
        directory=directory,
        created_by="owner",
        filters=[{"id": "old__string", "key": "old", "name": "旧", "type": "string", "order": 0, "enabled": True}],
        view_sets=[],
        other={},
    )
    payload = _split_dashboard_section()
    payload["key"] = "dashboard::db-update"
    payload["name"] = "db-update"
    counts = {
        "dashboards": 1,
        "topologies": 0,
        "architectures": 0,
        "screens": 0,
        "reports": 0,
        "network_topologies": 0,
        "datasources": 0,
        "namespaces": 0,
    }
    yaml_content = yaml.safe_dump(
        {"meta": {"schema_version": YAML_SCHEMA_VERSION, "object_counts": counts}, "dashboards": [payload]},
        allow_unicode=True,
        sort_keys=False,
    )

    result = CanvasImportUpdateService.apply(canvas=canvas, yaml_content=yaml_content, updated_by="tester")

    assert result["success"] is True, result
    canvas.refresh_from_db()
    assert canvas.pk
    assert canvas.desc == "split-package"
    assert [item["id"] for item in canvas.filters] == ["room_id__string", "instance_ids__string"]
    assert canvas.filters[0]["inputConfig"]["optionsSource"]["queryParams"]["site"]["ref"] == "site_id__string"
    assert canvas.view_sets[0]["valueConfig"]["filterBindings"]["room_id__string"] is True
    assert canvas.view_sets[0]["valueConfig"]["paramInputs"] == {"p": {"ref": "room_id__string"}}
    assert canvas.other["dataVariables"][0]["filterBindings"] == {"room_id__string": True}
    assert canvas.directory_id == directory.id
    assert canvas.groups == [1]
    assert not _contains_split_id((canvas.filters, canvas.view_sets, canvas.other))
