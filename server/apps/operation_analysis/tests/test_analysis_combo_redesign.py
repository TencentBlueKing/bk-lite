import pytest

from apps.operation_analysis.services.analysis_write_grant import apply_write_grant
from apps.operation_analysis.services.dashboard_proposal_service import brief_from_source, prepare_dashboard_proposal
from apps.operation_analysis.services.screen_proposal_service import prepare_screen_proposal

UTTERANCE = "帮我重新设计当前 CMDB 资源概览，已有业务数据不要动。再增加一个各业务资源排行，并把资源类型分布调整成更适合展示占比的形式。"
GRANT = {
    "grants": [
        {"target": "*", "fields": ["x", "y", "w", "h", "chartType", "name"], "create": True},
    ],
    "exclude": [],
    "values": {},
    "requirements": [
        {"id": "r1", "text": "重新设计布局"},
        {"id": "r2", "text": "各业务资源排行"},
        {"id": "r3", "text": "资源类型分布"},
    ],
}


def _brief(source_id, name, charts, fields, params):
    return brief_from_source(
        {
            "id": source_id,
            "name": name,
            "chart_type": charts,
            "field_schema": fields,
            "params": params,
        }
    )


HOST = _brief(
    1,
    "主机总数",
    ["single"],
    [{"key": "value", "title": "总数", "value_type": "number"}],
    [
        {"name": "limit", "alias_name": "返回条数", "type": "number", "required": True, "default": 10, "filterType": "params"},
        {"name": "offset", "alias_name": "偏移", "type": "number", "required": False, "filterType": "params"},
    ],
)
DIST = _brief(
    2,
    "资源类型分布",
    ["bar", "pie"],
    [{"key": "resource_type", "title": "类型", "value_type": "string"}, {"key": "total", "title": "数量", "value_type": "number"}],
    [{"name": "region", "alias_name": "区域", "type": "string", "required": False, "filterType": "params"}],
)
RANK = _brief(
    3,
    "业务资源排行",
    ["topN", "bar"],
    [{"key": "biz", "title": "业务", "value_type": "string"}, {"key": "total", "title": "数量", "value_type": "number"}],
    [{"name": "limit", "alias_name": "返回条数", "type": "number", "required": True, "default": 10, "filterType": "params"}],
)


def _param_values(config):
    return {item["name"]: item.get("value") for item in (config or {}).get("dataSourceParams") or []}


def test_dashboard_combo_keeps_bindings_params_and_legal_presentation():
    canvas = {
        "dashboardId": 7,
        "mode": "edit",
        "widgets": [
            {
                "i": "host",
                "name": "主机总数",
                "chartType": "single",
                "dataSource": 1,
                "params": [{"name": "limit", "value": 10}, {"name": "offset", "value": 0}],
            },
            {
                "i": "dist",
                "name": "资源类型分布",
                "chartType": "bar",
                "dataSource": 2,
                "dimensionField": "resource_type",
                "valueField": "total",
                "params": [{"name": "region", "value": "east"}],
            },
        ],
        "groups": [],
    }
    proposal = {
        "schemaVersion": "1.0",
        "layout": [
            {"i": "host", "x": 8, "valueConfig": {"dataSource": 99}},
            {"i": "dist", "valueConfig": {"chartType": "pie", "dataSource": 99, "dimensionField": "resource_type", "valueField": "total"}},
            {
                "i": "rank",
                "name": "各业务资源排行",
                "valueConfig": {"chartType": "topN", "dataSource": 3, "selectedFields": ["not_a_field"]},
            },
        ],
    }
    granted = apply_write_grant(proposal, GRANT, surface="dashboard", canvas=canvas, utterance=UTTERANCE)
    assert [item.get("i") for item in granted["layout"]] == ["host", "dist", "rank"], granted
    prepared = prepare_dashboard_proposal(granted, [HOST, DIST, RANK], canvas=canvas, utterance=UTTERANCE)
    assert prepared["ok"] is True, prepared
    by_id = {item["i"]: item for item in prepared["proposal"]["layout"]}
    assert "dist" in by_id, prepared
    assert "rank" not in by_id
    assert prepared.get("skipped")
    host_config = by_id["host"].get("valueConfig") or {}
    assert host_config.get("dataSource", 1) == 1
    assert _param_values(host_config).get("offset", 0) == 0
    assert by_id["host"]["x"] == 8
    assert by_id["dist"]["valueConfig"]["chartType"] == "pie"
    assert by_id["dist"]["valueConfig"]["dataSource"] == 2
    assert _param_values(by_id["dist"]["valueConfig"])["region"] == "east"


def test_dashboard_combo_creates_rank_and_keeps_partial_success():
    canvas = {
        "dashboardId": 7,
        "mode": "edit",
        "widgets": [
            {
                "i": "host",
                "name": "主机总数",
                "chartType": "single",
                "dataSource": 1,
                "params": [{"name": "limit", "value": 10}, {"name": "offset", "value": 0}],
            },
            {
                "i": "dist",
                "name": "资源类型分布",
                "chartType": "bar",
                "dataSource": 2,
                "dimensionField": "resource_type",
                "valueField": "total",
                "params": [{"name": "region", "value": "east"}],
            },
        ],
        "groups": [],
    }
    broken = {
        "schemaVersion": "1.0",
        "layout": [
            {"i": "host", "x": 8, "valueConfig": {"dataSource": 99}},
            {"i": "dist", "valueConfig": {"chartType": "pie", "dataSource": 99, "dimensionField": "resource_type", "valueField": "total"}},
            {
                "i": "rank",
                "name": "各业务资源排行",
                "valueConfig": {"chartType": "topN", "dataSource": 3, "topNLabelField": "not_a_field", "topNValueField": "total"},
            },
        ],
    }
    granted = apply_write_grant(broken, GRANT, surface="dashboard", canvas=canvas, utterance=UTTERANCE)
    prepared = prepare_dashboard_proposal(granted, [HOST, DIST, RANK], canvas=canvas, utterance=UTTERANCE)
    assert prepared["ok"] is True, prepared
    by_id = {item["i"]: item for item in prepared["proposal"]["layout"]}
    assert "host" in by_id and "dist" in by_id
    assert "rank" not in by_id
    assert prepared.get("skipped")

    repaired = {
        "schemaVersion": "1.0",
        "layout": [
            {"i": "host", "x": 8},
            {"i": "dist", "valueConfig": {"chartType": "pie"}},
            {
                "i": "rank",
                "name": "各业务资源排行",
                "valueConfig": {"chartType": "topN", "dataSource": 3, "topNLabelField": "biz", "topNValueField": "total"},
            },
        ],
    }
    granted_ok = apply_write_grant(repaired, GRANT, surface="dashboard", canvas=canvas, utterance=UTTERANCE)
    prepared_ok = prepare_dashboard_proposal(granted_ok, [HOST, DIST, RANK], canvas=canvas, utterance=UTTERANCE)
    assert prepared_ok["ok"] is True, prepared_ok
    created = {item["i"]: item for item in prepared_ok["proposal"]["layout"]}
    assert [item["i"] for item in prepared_ok["proposal"]["layout"]].count("dist") == 1
    assert created["rank"]["valueConfig"]["dataSource"] == 3
    assert created["rank"]["valueConfig"]["topNLabelField"] == "biz"
    assert created["rank"]["valueConfig"]["topNValueField"] == "total"
    assert _param_values(created["rank"]["valueConfig"]).get("limit") == 10
    assert created["dist"]["valueConfig"]["dataSource"] == 2
    assert _param_values(created["host"].get("valueConfig") or {}).get("offset", 0) == 0


def test_dashboard_combo_continuation_does_not_recreate_applied_widgets():
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import _drop_continued_canvas_creates

    canvas = {
        "widgets": [
            {"i": "host", "name": "主机总数"},
            {"i": "dist", "name": "资源类型分布"},
            {"i": "rank", "name": "各业务资源排行"},
        ]
    }
    kept = _drop_continued_canvas_creates(
        {
            "layout": [
                {"i": "host", "name": "主机总数"},
                {"i": "dist", "name": "资源类型分布"},
                {"i": "rank", "name": "各业务资源排行"},
                {"i": "pending", "name": "待补参数"},
            ]
        },
        canvas,
        "dashboard",
    )
    assert [item["i"] for item in kept["layout"]] == ["pending"]


def test_screen_combo_keeps_bindings_and_allows_compatible_chart_switch():
    canvas = {
        "screenId": 7,
        "mode": "edit",
        "items": [
            {
                "id": "host",
                "kind": "widget",
                "title": "主机总数",
                "chartType": "single",
                "valueConfig": {
                    "chartType": "single",
                    "dataSource": 1,
                    "dataSourceParams": [{"name": "limit", "value": 10}, {"name": "offset", "value": 0}],
                },
            },
            {
                "id": "dist",
                "kind": "widget",
                "title": "资源类型分布",
                "chartType": "bar",
                "valueConfig": {
                    "chartType": "bar",
                    "dataSource": 2,
                    "dimensionField": "resource_type",
                    "valueField": "total",
                    "dataSourceParams": [{"name": "region", "value": "east"}],
                },
            },
        ],
    }
    proposal = {
        "schemaVersion": "1.0",
        "items": [
            {"id": "host", "x": 120, "valueConfig": {"dataSource": 99}},
            {"id": "dist", "chartType": "pie", "valueConfig": {"chartType": "pie", "dataSource": 99}},
            {
                "id": "rank",
                "kind": "widget",
                "title": "各业务资源排行",
                "chartType": "topN",
                "valueConfig": {"chartType": "topN", "dataSource": 3, "topNLabelField": "biz", "topNValueField": "total"},
            },
        ],
    }
    granted = apply_write_grant(proposal, GRANT, surface="screen", canvas=canvas, utterance=UTTERANCE)
    prepared = prepare_screen_proposal(granted, [HOST, DIST, RANK], canvas=canvas, utterance=UTTERANCE)
    assert prepared["ok"] is True, prepared
    by_id = {item["id"]: item for item in prepared["proposal"]["items"]}
    host_config = by_id["host"].get("valueConfig") or {}
    assert host_config.get("dataSource", 1) == 1
    assert _param_values(host_config).get("offset", 0) == 0
    dist_chart = (by_id["dist"].get("valueConfig") or {}).get("chartType") or by_id["dist"].get("chartType")
    assert dist_chart == "pie"
    dist_config = by_id["dist"].get("valueConfig") or {}
    assert dist_config.get("dataSource", 2) == 2
    assert _param_values(dist_config).get("region", "east") == "east"
    assert "rank" in by_id, prepared
    rank_config = by_id["rank"].get("valueConfig") or {}
    assert rank_config.get("dataSource") == 3
    assert rank_config.get("topNLabelField") == "biz"
    assert rank_config.get("topNValueField") == "total"
    assert _param_values(rank_config).get("limit") == 10


@pytest.mark.parametrize("mode", ["share", "homepage", "playback", "render"])
def test_dashboard_locked_modes_refuse_writes(mode):
    prepared = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [{"i": "host", "name": "主机总数"}]},
        [HOST],
        canvas={"dashboardId": 7, "mode": mode, "widgets": []},
        utterance="把标题改成服务器总数",
    )
    assert prepared == {"ok": False, "reason": "dashboard_locked", "pending": []}
