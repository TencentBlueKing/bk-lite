import json

import pytest

from apps.operation_analysis.services.dashboard_datasource_acquisition import (
    origin_create_fields,
    origin_identity_fields,
    origin_source_types,
    resolve_dashboard_data_origin,
)
from apps.operation_analysis.services.dashboard_editor_catalog import widget_chart_types
from apps.operation_analysis.services.dashboard_proposal_service import AI_CHART_TYPES, brief_from_source, prepare_dashboard_proposal
from apps.operation_analysis.services.screen_editor_catalog import SCREEN_CHART_TYPES
from apps.operation_analysis.services.screen_editor_catalog import capability_detail as screen_capability_detail
from apps.operation_analysis.services.screen_proposal_service import prepare_screen_proposal
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import (
    describe_dashboard_capability,
    describe_datasource_capability,
    describe_screen_capability,
)
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal as prepare_dashboard_tool
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_screen_proposal as prepare_screen_tool
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import resolve_dashboard_data_origin as resolve_origin_tool


def _brief(charts, fields=None):
    return brief_from_source(
        {
            "id": 218,
            "name": "CMDB 覆盖概览",
            "chart_type": charts,
            "field_schema": fields
            or [
                {"key": "model_count", "title": "模型总数", "value_type": "number"},
                {"key": "model_name", "title": "模型", "value_type": "string"},
            ],
        }
    )


def test_three_capability_tools_return_real_enums_and_unknown_categories():
    dashboard = describe_dashboard_capability.invoke({"category": "widget"})
    screen = describe_screen_capability.invoke({"category": "widget"})
    source = describe_datasource_capability.invoke({"category": "types"})

    assert dashboard["ok"] is True
    assert set(dashboard["values"]["chartType"]) == set(AI_CHART_TYPES)
    assert "composedLineBar" in dashboard["values"]["chartType"]
    assert "networkStatusTopology" not in dashboard["values"]["chartType"]
    assert "titleFrame" in dashboard["unsupported"]

    assert screen["ok"] is True
    assert set(screen["values"]["chartType"]) == set(SCREEN_CHART_TYPES)
    assert "composedLineBar" not in screen["values"]["chartType"]
    assert "networkStatusTopology" in screen["values"]["chartType"]

    assert source["ok"] is True
    assert source["values"]["source_type"] == list(origin_source_types())
    assert "mysql" in source["values"]["source_type"]

    unknown_dashboard = describe_dashboard_capability.invoke({"category": "把这个图换一种更适合展示占比的形式"})
    unknown_source = describe_datasource_capability.invoke({"category": "只新增一个 MySQL 数据源"})
    unknown_screen = describe_screen_capability.invoke({"category": "增加一个大标题"})
    assert unknown_dashboard["ok"] is False
    assert "widget" in unknown_dashboard["categories"]
    assert "composed" in unknown_dashboard["categories"]
    assert unknown_source["ok"] is False
    assert "mysql" in unknown_source["categories"]
    assert unknown_screen["ok"] is False
    assert "titleFrame" in unknown_screen["categories"]


def test_lookup_legal_values_are_accepted_and_unsupported_types_are_rejected():
    charts = describe_dashboard_capability.invoke({"category": "widget"})["values"]["chartType"]
    refresh = describe_dashboard_capability.invoke({"category": "refresh"})["values"]["refreshInterval"]
    appearance = describe_dashboard_capability.invoke({"category": "appearance"})
    brief = _brief(["single", "gauge", "pie"])
    canvas = {"widgets": [], "groups": []}

    accepted = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [{"i": "card", "type": "single", "dataSource": 218, "selectedFields": ["model_count"]}],
            "refreshInterval": refresh[1],
        },
        [brief],
        utterance="加一个指标卡",
        canvas=canvas,
    )
    assert "single" in charts
    assert accepted["ok"] is True
    assert accepted["proposal"]["layout"][0]["valueConfig"]["chartType"] == "single"
    assert accepted["proposal"]["refreshInterval"] == 60000

    rejected_chart = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [{"i": "scene", "type": "networkStatusTopology", "dataSource": 218}],
        },
        [brief],
        utterance="加一个场景图",
        canvas=canvas,
    )
    assert rejected_chart["ok"] is False

    dropped_refresh = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [], "refreshInterval": 15},
        [brief],
        utterance="改刷新",
        canvas=canvas,
    )
    assert 15 not in refresh
    assert "refreshInterval" not in dropped_refresh.get("proposal", {})

    gauge = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "gauge",
                    "type": "gauge",
                    "dataSource": 218,
                    "selectedFields": ["model_count"],
                    "gaugeShape": appearance["values"]["gaugeShape"][0],
                }
            ],
        },
        [brief],
        utterance="加一个仪表",
        canvas=canvas,
    )
    assert gauge["ok"] is True

    screen_brief = brief_from_source(
        {
            "id": 3,
            "name": "告警列表",
            "chart_type": ["table"],
            "field_schema": [{"key": "name", "title": "名称"}],
            "params": [],
        }
    )
    screen = prepare_screen_proposal(
        {
            "schemaVersion": "1.0",
            "items": [
                {
                    "id": "alarm",
                    "kind": "widget",
                    "chartType": "table",
                    "title": "告警列表",
                    "valueConfig": {"chartType": "table", "dataSource": 3, "tableConfig": {"columns": [{"key": "name"}]}},
                }
            ],
        },
        [screen_brief],
        canvas={"screenId": "a", "mode": "edit", "items": []},
        utterance="加一张表",
    )
    assert screen["ok"] is True

    composed_on_screen = prepare_screen_proposal(
        {
            "schemaVersion": "1.0",
            "items": [{"id": "mix", "kind": "widget", "chartType": "composedLineBar", "valueConfig": {"chartType": "composedLineBar"}}],
        },
        [screen_brief],
        canvas={"screenId": "a", "mode": "edit", "items": []},
        utterance="加合成图",
    )
    assert composed_on_screen["ok"] is True
    assert composed_on_screen["proposal"]["items"] == []
    assert composed_on_screen["skipped"][0]["reason"] == "screen-chart-unsupported"


def test_dashboard_and_screen_capabilities_do_not_mix():
    dashboard_widget = describe_dashboard_capability.invoke({"category": "widget"})
    screen_title = describe_screen_capability.invoke({"category": "titleFrame"})
    dashboard_title = describe_dashboard_capability.invoke({"category": "titleFrame"})
    screen_composed = describe_screen_capability.invoke({"category": "composed"})

    assert dashboard_title["ok"] is False
    assert screen_composed["ok"] is False
    assert screen_title["ok"] is True
    assert "hero-1" in screen_title["values"]["preset"]
    assert "hero-1" not in json.dumps(dashboard_widget, ensure_ascii=False)
    assert "titleFrame" not in dashboard_widget["values"]["chartType"]
    assert screen_capability_detail("appearance")["values"]["frame"] == ["panel", "bare"]


def test_screen_capability_lookup_does_not_regress():
    index = prepare_screen_tool.description
    assert "describe_screen_capability" in index
    assert "hero-1" not in index
    assert "不要写顶层 name" in index
    assert "titleFrame" in index
    assert "content" in index
    assert "schemaVersion、screenId、items" in index
    frame = describe_screen_capability.invoke({"category": "appearance"})
    assert frame["values"]["frame"] == ["panel", "bare"]
    unknown = describe_screen_capability.invoke({"category": "增加一个大标题，把这些组件都改成无边框"})
    assert unknown["ok"] is False
    assert "appearance" in unknown["categories"]


def test_datasource_lookup_hides_credentials_and_matches_required_fields():
    mysql = describe_datasource_capability.invoke({"category": "mysql"})
    confirm = describe_datasource_capability.invoke({"category": "confirm"})
    blob = json.dumps({"mysql": mysql, "confirm": confirm}, ensure_ascii=False)

    assert mysql["ok"] is True
    assert mysql["required"]["identity"] == origin_identity_fields("mysql")
    assert mysql["required"]["create"] == origin_create_fields("mysql")
    assert "password" in mysql["sensitiveFields"]
    assert "plain-secret" not in blob
    assert "password" in mysql["fields"]
    assert "SENSITIVE" not in blob
    assert confirm["ok"] is True
    assert "confirm" in confirm["values"]["action"]


@pytest.mark.django_db
def test_unsupported_datasource_type_is_still_rejected(authenticated_user):
    authenticated_user.is_superuser = True
    result = resolve_dashboard_data_origin(
        utterance="新增一个 mongodb 数据源",
        intent={"source_type": "mongodb", "address": "127.0.0.1"},
        ledger="",
        actor=authenticated_user,
        team_id=1,
        group_ids=[1],
    )
    assert "mongodb" not in origin_source_types()
    assert result["action"] == "ask"
    assert "source_type" in result["missing"]


def test_short_catalog_replaces_long_enum_dump_after_lookup_exists():
    dashboard = prepare_dashboard_tool.description
    origin = resolve_origin_tool.description
    widget = describe_dashboard_capability.invoke({"category": "widget"})
    mysql = describe_datasource_capability.invoke({"category": "mysql"})

    assert "describe_dashboard_capability" in dashboard
    assert "hero-1" not in dashboard
    assert "single" in widget["values"]["chartType"]
    assert widget["charts"]
    assert "describe_datasource_capability" in origin
    assert "sql" in mysql["required"]["identity"]
    assert len(dashboard) < 5746
    assert widget_chart_types() == AI_CHART_TYPES
