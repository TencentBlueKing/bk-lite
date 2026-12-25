"""准备、修复、收口和总结必须以实际投递事实为准。"""

import json

from django.test import override_settings
from langchain_core.messages import ToolMessage

from apps.operation_analysis.services.analysis_ai_harness import begin_analysis_request, recall_analysis_turn
from apps.operation_analysis.services.dashboard_proposal_service import brief_from_source, prepare_dashboard_proposal
from apps.operation_analysis.services.screen_proposal_service import prepare_screen_proposal
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import flush_held_analysis_delivery
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal as prepare_dashboard_tool
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_screen_proposal as prepare_screen_tool
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard.canvas_closeout import canvas_delivery_notice, canvas_proposal_delivered

ACTOR = {"user": "alice", "team": 7}
GRANT = {"grants": [{"target": "*", "fields": ["*"], "create": True}], "exclude": [], "values": {}, "requirements": []}
TITLE_GRANT = {"grants": [{"target": "banner", "fields": ["content"]}], "exclude": [], "values": {}, "requirements": []}


def _locmem(name):
    return {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": name}}


def _brief(source_id, charts, fields, params=None):
    return brief_from_source(
        {
            "id": source_id,
            "name": f"source-{source_id}",
            "chart_type": charts,
            "field_schema": fields,
            "params": params or [],
        }
    )


def _number(name):
    return {"key": name, "title": name, "value_type": "number"}


def _text(name):
    return {"key": name, "title": name, "value_type": "string"}


BRIEFS = [
    _brief(11, ["single", "bar", "pie", "line", "topN"], [_text("status"), _number("total")]),
    _brief(
        12,
        ["bar", "topN"],
        [_text("biz"), _number("count")],
        params=[{"name": "limit", "type": "number", "required": False}],
    ),
]


def _screen_config(message, conversation, token="req-1", items=None, grant=None):
    return {
        "configurable": {
            "conversation_key": conversation,
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": message,
            "extra_config": {
                "screen_canvas": {
                    "screenId": "s1",
                    "mode": "edit",
                    "items": list(items or []),
                    "canvasRevision": 1,
                    "sessionEpoch": "e1",
                    "requestTurn": 1,
                }
            },
            "analysis_write_grant": grant or GRANT,
            "_analysis_request_token": token,
        }
    }


def _dashboard_config(message, conversation, token="req-1", widgets=None, grant=None):
    return {
        "configurable": {
            "conversation_key": conversation,
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": message,
            "extra_config": {
                "dashboard_canvas": {
                    "dashboardId": "7",
                    "mode": "edit",
                    "widgets": list(widgets or []),
                    "canvasRevision": 1,
                    "sessionEpoch": "e1",
                    "requestTurn": 1,
                }
            },
            "analysis_write_grant": grant or GRANT,
            "_analysis_request_token": token,
        }
    }


def _patch_screen(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: prepare_screen_proposal(
            kwargs["proposal"], BRIEFS, canvas=kwargs.get("canvas"), utterance=kwargs.get("utterance") or ""
        ),
    )


def _patch_dashboard(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: prepare_dashboard_proposal(
            kwargs["proposal"], BRIEFS, canvas=kwargs.get("canvas"), utterance=kwargs.get("utterance") or ""
        ),
    )


def _ambiguous_overview():
    return {
        "schemaVersion": "1.0",
        "items": [
            {"id": "title", "kind": "titleFrame", "content": "CMDB 资源概览", "preset": "hero-1"},
            {
                "id": "hosts",
                "kind": "widget",
                "chartType": "single",
                "title": "主机总数",
                "valueConfig": {"chartType": "single", "dataSource": 11, "fields": [{"foo": "total"}]},
            },
            {
                "id": "dist",
                "kind": "widget",
                "chartType": "pie",
                "title": "资源类型分布",
                "valueConfig": {"chartType": "pie", "dataSource": 11, "fields": [{"foo": "status"}, {"foo": "total"}]},
            },
            {
                "id": "rank",
                "kind": "widget",
                "chartType": "bar",
                "title": "各业务资源排行",
                "valueConfig": {"chartType": "bar", "dataSource": 12, "fields": [{"foo": "biz"}, {"foo": "count"}]},
            },
            {
                "id": "trend",
                "kind": "widget",
                "chartType": "line",
                "title": "资源增长趋势",
                "valueConfig": {"chartType": "line", "dataSource": 11, "fields": [{"foo": "status"}, {"foo": "total"}]},
            },
        ],
    }


def _named_object_overview():
    proposal = _ambiguous_overview()
    proposal["items"][1]["valueConfig"]["fields"] = [{"name": "total"}]
    proposal["items"][2]["valueConfig"]["fields"] = [{"name": "status"}, {"name": "total"}]
    proposal["items"][3]["valueConfig"]["fields"] = [{"name": "biz"}, {"name": "count"}]
    proposal["items"][4]["valueConfig"]["fields"] = [{"name": "status"}, {"name": "total"}]
    return proposal


def _fixed_chart(ident, title, chart, source, fields):
    config = {"chartType": chart, "dataSource": source}
    if chart == "single":
        config["selectedFields"] = fields
    elif chart in {"pie", "bar", "line"}:
        config["dimensionField"] = fields[0]
        config["valueField"] = fields[1]
    return {"id": ident, "kind": "widget", "chartType": chart, "title": title, "valueConfig": config}


def test_ambiguous_object_fields_do_not_deliver_title_on_first_prepare(monkeypatch):
    _patch_screen(monkeypatch)
    config = _screen_config("帮我做一个 CMDB 资源概览大屏", "conv-close-1")
    with override_settings(CACHES=_locmem("close-1")):
        first = prepare_screen_tool.func(_ambiguous_overview(), "current", config)
        held = recall_analysis_turn("conv-close-1", ACTOR)
    assert first["success"] is False
    assert first["data"]["failureClass"] == "repairable"
    assert "pageAction" not in first["data"]
    pending_ids = {item.get("i") for item in first["data"]["pending"]}
    assert pending_ids == {"hosts", "dist", "rank", "trend"}
    assert all(item.get("field") == "fields" for item in first["data"]["pending"])
    assert held["held"]["proposal"]["items"][0]["id"] == "title"


def test_unambiguous_object_fields_normalize_and_pass_validation():
    prepared = prepare_screen_proposal(_named_object_overview(), BRIEFS, canvas={"screenId": "s1", "mode": "edit", "items": []})
    assert prepared["ok"] is True
    by_id = {item["id"]: item for item in prepared["proposal"]["items"]}
    assert set(by_id) == {"title", "hosts", "dist", "rank", "trend"}
    assert by_id["hosts"]["valueConfig"]["selectedFields"] == ["total"]
    assert by_id["dist"]["valueConfig"]["dimensionField"] == "status"
    assert by_id["dist"]["valueConfig"]["valueField"] == "total"
    assert by_id["rank"]["valueConfig"]["dimensionField"] == "biz"
    assert by_id["rank"]["valueConfig"]["valueField"] == "count"
    dashboard = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {"i": "hosts", "name": "主机总数", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": [{"name": "total"}]}}
            ],
        },
        BRIEFS,
        canvas={"dashboardId": "7", "mode": "edit", "widgets": []},
    )
    assert dashboard["ok"] is True
    assert dashboard["proposal"]["layout"][0]["valueConfig"]["selectedFields"] == ["total"]


def test_second_prepare_repairs_charts_and_delivers_once(monkeypatch):
    _patch_screen(monkeypatch)
    config = _screen_config("帮我做一个 CMDB 资源概览大屏", "conv-close-3")
    repaired = {
        "schemaVersion": "1.0",
        "items": [
            _fixed_chart("hosts", "主机总数", "single", 11, ["total"]),
            _fixed_chart("dist", "资源类型分布", "pie", 11, ["status", "total"]),
            _fixed_chart("rank", "各业务资源排行", "bar", 12, ["biz", "count"]),
            _fixed_chart("trend", "资源增长趋势", "line", 11, ["status", "total"]),
        ],
    }
    with override_settings(CACHES=_locmem("close-3")):
        first = prepare_screen_tool.func(_ambiguous_overview(), "current", config)
        second = prepare_screen_tool.func(repaired, "current", config)
        again = prepare_screen_tool.func(repaired, "current", config)
        flushed = flush_held_analysis_delivery(config)
    assert first["success"] is False
    assert second["success"] is True, second
    ids = [item["id"] for item in second["data"]["pageAction"]["value"]["proposal"]["items"]]
    assert ids == ["title", "hosts", "dist", "rank", "trend"]
    assert "pageAction" not in (again.get("data") or {})
    assert flushed is None
    assert again["data"]["reason"] == "already_delivered"
    assert again["data"]["action"] == "stop"


def test_delivered_request_rejects_illegal_retry_before_schema(monkeypatch):
    _patch_screen(monkeypatch)
    config = _screen_config("帮我做一个 CMDB 资源概览大屏", "conv-close-3b")
    repaired = {
        "schemaVersion": "1.0",
        "items": [_fixed_chart("hosts", "主机总数", "single", 11, ["total"])],
    }
    with override_settings(CACHES=_locmem("close-3b")):
        first = prepare_screen_tool.func(repaired, "current", config)
        illegal = prepare_screen_tool.func({"schemaVersion": "1.0", "name": "CMDB 资源概览", "items": repaired["items"]}, "current", config)
        begin_analysis_request("conv-close-3b", ACTOR, token="req-2", continued=False)
        stale = prepare_screen_tool.func(repaired, "current", config)
    assert first["success"] is True, first
    assert first["data"].get("action") == "stop"
    assert illegal["success"] is False
    assert illegal["data"]["reason"] == "already_delivered"
    assert illegal["data"]["action"] == "stop"
    assert illegal["data"].get("fields") != ["name"]
    assert "pageAction" not in (illegal.get("data") or {})
    assert stale["success"] is False
    assert stale["data"]["reason"] == "request_stale"
    assert "pageAction" not in (stale.get("data") or {})


def test_new_request_is_not_blocked_by_previous_delivery(monkeypatch):
    _patch_screen(monkeypatch)
    first_config = _screen_config("帮我做一个 CMDB 资源概览大屏", "conv-close-3c", token="req-1")
    second_config = _screen_config("帮我做一个 CMDB 资源概览大屏", "conv-close-3c", token="req-2")
    proposal = {"schemaVersion": "1.0", "items": [_fixed_chart("hosts", "主机总数", "single", 11, ["total"])]}
    with override_settings(CACHES=_locmem("close-3c")):
        first = prepare_screen_tool.func(proposal, "current", first_config)
        second = prepare_screen_tool.func(
            {"schemaVersion": "1.0", "items": [_fixed_chart("models", "模型总数", "single", 11, ["total"])]},
            "current",
            second_config,
        )
    assert first["success"] is True, first
    assert second["success"] is True, second
    assert second["data"]["pageAction"]["value"]["proposalId"] != first["data"]["pageAction"]["value"]["proposalId"]


def test_partial_repair_delivers_only_legal_items(monkeypatch):
    _patch_screen(monkeypatch)
    config = _screen_config("帮我做一个 CMDB 资源概览大屏", "conv-close-4")
    partial = {
        "schemaVersion": "1.0",
        "items": [
            _fixed_chart("hosts", "主机总数", "single", 11, ["total"]),
            _fixed_chart("dist", "资源类型分布", "pie", 11, ["status", "total"]),
        ],
    }
    with override_settings(CACHES=_locmem("close-4")):
        prepare_screen_tool.func(_ambiguous_overview(), "current", config)
        second = prepare_screen_tool.func(partial, "current", config)
        flushed = flush_held_analysis_delivery(config)
    delivered = second if second.get("success") else flushed
    assert delivered["success"] is True, delivered
    ids = [item["id"] for item in delivered["data"]["pageAction"]["value"]["proposal"]["items"]]
    assert "title" in ids and "hosts" in ids and "dist" in ids
    assert "rank" not in ids and "trend" not in ids
    skipped = {item.get("i") for item in delivered["data"].get("skipped") or []}
    assert {"rank", "trend"} <= skipped or {"rank", "trend"} <= {item.get("i") for item in (delivered["data"].get("turn") or {}).get("entries") or []}


def test_title_only_overview_is_not_delivered(monkeypatch):
    _patch_screen(monkeypatch)
    config = _screen_config("帮我做一个 CMDB 资源概览大屏", "conv-close-5")
    with override_settings(CACHES=_locmem("close-5")):
        first = prepare_screen_tool.func(_ambiguous_overview(), "current", config)
        flushed = flush_held_analysis_delivery(config)
        held = recall_analysis_turn("conv-close-5", ACTOR)
    assert first["success"] is False
    assert flushed is None
    assert held.get("delivered") is not True


def test_omitted_failed_item_stays_unresolved(monkeypatch):
    _patch_screen(monkeypatch)
    config = _screen_config("帮我做一个 CMDB 资源概览大屏", "conv-close-6")
    with override_settings(CACHES=_locmem("close-6")):
        prepare_screen_tool.func(_ambiguous_overview(), "current", config)
        second = prepare_screen_tool.func(
            {"schemaVersion": "1.0", "items": [_fixed_chart("hosts", "主机总数", "single", 11, ["total"])]},
            "current",
            config,
        )
        held = recall_analysis_turn("conv-close-6", ACTOR)
    assert second["success"] is False
    assert "pageAction" not in second["data"]
    pending_ids = {item.get("i") for item in second["data"]["pending"]}
    held_ids = {item.get("i") for item in (held.get("held") or {}).get("skips") or []}
    assert {"dist", "rank", "trend"} <= pending_ids | held_ids


def test_rank_limit_change_keeps_source_and_other_params(monkeypatch):
    _patch_dashboard(monkeypatch)
    stored = {
        "i": "rank",
        "name": "排行榜",
        "valueConfig": {
            "chartType": "topN",
            "dataSource": 12,
            "topNLabelField": "biz",
            "topNValueField": "count",
            "dataSourceParams": [{"name": "limit", "value": 10}],
        },
    }
    grant = {"grants": [{"target": "rank", "fields": ["dataSourceParams"]}], "exclude": [], "values": {"rank": {"limit": 20}}, "requirements": []}
    config = _dashboard_config("将排行榜返回条数改为 20", "conv-close-7", widgets=[stored], grant=grant)
    with override_settings(CACHES=_locmem("close-7")):
        result = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [{"i": "rank", "valueConfig": {"chartType": "topN", "dataSourceParams": [{"name": "limit", "value": 20}]}}],
            },
            "current",
            config,
        )
    written = result["data"]["pageAction"]["value"]["proposal"]["layout"][0]["valueConfig"]
    params = {item["name"]: item["value"] for item in written.get("dataSourceParams") or []}
    assert result["success"] is True, result
    assert written.get("dataSource") in (None, 12)
    assert written.get("topNLabelField") in (None, "biz")
    assert written.get("topNValueField") in (None, "count")
    assert params["limit"] == 20


def test_failed_limit_change_does_not_deliver_unrelated_edit(monkeypatch):
    _patch_dashboard(monkeypatch)
    stored = {
        "i": "rank",
        "name": "排行榜",
        "valueConfig": {
            "chartType": "topN",
            "dataSource": 12,
            "topNLabelField": "biz",
            "topNValueField": "count",
            "dataSourceParams": [{"name": "limit", "value": 10}],
        },
    }
    grant = {
        "grants": [{"target": "rank", "fields": ["dataSourceParams", "name"]}],
        "exclude": [],
        "values": {"rank": {"limit": 20}},
        "requirements": [],
    }
    config = _dashboard_config("将排行榜返回条数改为 20", "conv-close-7b", widgets=[stored], grant=grant)
    with override_settings(CACHES=_locmem("close-7b")):
        result = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [{"i": "rank", "name": "新名字", "valueConfig": {"chartType": "topN", "dataSourceParams": [{"name": "limit", "value": 10}]}}],
            },
            "current",
            config,
        )
        flushed = flush_held_analysis_delivery(config)
    assert result["success"] is False, result
    assert "pageAction" not in (result.get("data") or {})
    assert flushed is None or "pageAction" not in (flushed.get("data") or {})


def test_datasource_change_with_invalid_fields_keeps_original(monkeypatch):
    _patch_dashboard(monkeypatch)
    stored = {
        "i": "hosts",
        "name": "主机总数",
        "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]},
    }
    grant = {
        "grants": [{"target": "hosts", "fields": ["dataSource", "selectedFields", "chartType"]}],
        "exclude": [],
        "values": {},
        "requirements": [],
    }
    config = _dashboard_config("把主机总数换成排行数据源", "conv-close-7c", widgets=[stored], grant=grant)
    with override_settings(CACHES=_locmem("close-7c")):
        result = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [{"i": "hosts", "valueConfig": {"chartType": "topN", "dataSource": 12, "selectedFields": ["missing"]}}],
            },
            "current",
            config,
        )
        flushed = flush_held_analysis_delivery(config)
    assert result["success"] is False
    assert "pageAction" not in result["data"]
    if flushed and flushed.get("data", {}).get("pageAction"):
        written = flushed["data"]["pageAction"]["value"]["proposal"]["layout"][0]["valueConfig"]
        assert not (written.get("dataSource") == 12 and written.get("selectedFields") == ["total"])
        assert written.get("selectedFields") != ["missing"]
    else:
        assert flushed is None or flushed.get("success") is not True


def test_missing_param_delivers_other_legal_widgets(monkeypatch):
    briefs = BRIEFS + [
        _brief(
            13,
            ["single"],
            [_number("total")],
            params=[{"name": "region", "alias_name": "区域", "type": "string", "required": True, "filterType": "params"}],
        )
    ]
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: prepare_dashboard_proposal(
            kwargs["proposal"], briefs, canvas=kwargs.get("canvas"), utterance=kwargs.get("utterance") or ""
        ),
    )
    config = _dashboard_config("搭建两个图表", "conv-close-8")
    with override_settings(CACHES=_locmem("close-8")):
        result = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    {"i": "ok", "name": "合法", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]}},
                    {"i": "need", "name": "缺参", "valueConfig": {"chartType": "single", "dataSource": 13, "selectedFields": ["total"]}},
                ],
            },
            "current",
            config,
        )
    assert result["success"] is True, result
    assert [item["i"] for item in result["data"]["pageAction"]["value"]["proposal"]["layout"]] == ["ok"]
    assert any(item.get("i") == "need" for item in result["data"].get("skipped") or [])


def test_summary_uses_delivered_items_not_search_candidates():
    payload = {
        "success": True,
        "data": {
            "ok": True,
            "pageAction": {
                "name": "screen_config_apply",
                "value": {
                    "proposal": {
                        "items": [
                            {"id": "hosts", "title": "主机总数"},
                            {"id": "dist", "title": "资源类型分布"},
                        ]
                    }
                },
            },
            "skipped": [{"i": "rank", "name": "各业务资源排行"}],
            "turn": {"delivered": True, "outcome": "prepared"},
        },
    }
    message = ToolMessage(content=json.dumps(payload, ensure_ascii=False), name="prepare_screen_proposal", tool_call_id="t1")
    notice = canvas_delivery_notice([message])
    assert canvas_proposal_delivered([message]) is True
    assert "主机总数" in notice and "资源类型分布" in notice
    assert "五个" not in notice
    assert "尚未确认应用" in notice
    assert "尚未保存" in notice
    assert "已应用" not in notice


def test_closeout_guards_still_hold(monkeypatch):
    _patch_screen(monkeypatch)
    config = _screen_config("帮我做一个 CMDB 资源概览大屏", "conv-close-10")
    with override_settings(CACHES=_locmem("close-10")):
        prepare_screen_tool.func(_ambiguous_overview(), "current", config)
        cancelled = prepare_screen_tool.func(_ambiguous_overview(), "current", _screen_config("停止。", "conv-close-10", token="req-2"))
        flushed = flush_held_analysis_delivery(_screen_config("停止。", "conv-close-10", token="req-2"))
        late = prepare_screen_tool.func(_named_object_overview(), "current", config)
    assert "pageAction" not in (cancelled.get("data") or {})
    assert flushed is None
    assert "pageAction" not in (late.get("data") or {})


def test_dashboard_full_partial_fail_and_missing_param_do_not_regress(monkeypatch):
    _patch_dashboard(monkeypatch)
    full = {
        "schemaVersion": "1.0",
        "layout": [{"i": "hosts", "name": "主机总数", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]}}],
    }
    with override_settings(CACHES=_locmem("close-11a")):
        ok = prepare_dashboard_tool.func(full, "current", _dashboard_config("搭建主机总数", "conv-close-11a"))
    assert ok["success"] is True
    mixed = {
        "schemaVersion": "1.0",
        "layout": [
            {"i": "hosts", "name": "主机总数", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]}},
            {"i": "bad", "name": "非法", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["missing"]}},
        ],
    }
    with override_settings(CACHES=_locmem("close-11b")):
        partial = prepare_dashboard_tool.func(mixed, "current", _dashboard_config("搭建两个图表", "conv-close-11b"))
        flushed = flush_held_analysis_delivery(_dashboard_config("搭建两个图表", "conv-close-11b"))
    assert partial["success"] is False
    assert partial["data"]["failureClass"] == "repairable"
    assert flushed["success"] is True
    assert [item["i"] for item in flushed["data"]["pageAction"]["value"]["proposal"]["layout"]] == ["hosts"]
    with override_settings(CACHES=_locmem("close-11c")):
        failed = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [{"i": "bad", "name": "非法", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["missing"]}}],
            },
            "current",
            _dashboard_config("搭建主机总数", "conv-close-11c"),
        )
    assert failed["success"] is False
    assert failed["data"].get("failureClass") == "repairable"
    assert "pageAction" not in failed["data"]


def test_title_only_request_still_delivers(monkeypatch):
    _patch_screen(monkeypatch)
    canvas = [{"id": "banner", "kind": "titleFrame", "content": "旧标题", "preset": "hero-1"}]
    config = _screen_config("把标题改成新标题", "conv-close-title", items=canvas, grant=TITLE_GRANT)
    with override_settings(CACHES=_locmem("close-title")):
        result = prepare_screen_tool.func(
            {"schemaVersion": "1.0", "items": [{"id": "banner", "kind": "titleFrame", "content": "新标题"}]},
            "current",
            config,
        )
    assert result["success"] is True, result
    assert result["data"]["pageAction"]["value"]["proposal"]["items"][0]["content"] == "新标题"


def test_no_receipt_cannot_claim_applied_or_saved():
    payload = {
        "success": True,
        "data": {
            "ok": True,
            "pageAction": {"name": "dashboard_config_apply", "value": {"proposal": {"layout": [{"i": "hosts", "name": "主机总数"}]}}},
            "turn": {"delivered": True, "outcome": "prepared"},
        },
    }
    notice = canvas_delivery_notice(
        [ToolMessage(content=json.dumps(payload, ensure_ascii=False), name="prepare_dashboard_proposal", tool_call_id="t2")]
    )
    assert "尚未确认应用" in notice
    assert "尚未保存" in notice
    assert "已经改上" not in notice
    assert "已经保存" not in notice


def _anon_screen_chart(title, chart, fields, *, bad=False):
    config = {"chartType": chart, "dataSource": 11}
    if bad:
        config["fields"] = [{"foo": fields[0]}]
    elif chart == "single":
        config["selectedFields"] = fields
    else:
        config["dimensionField"] = fields[0]
        config["valueField"] = fields[1]
    return {"kind": "widget", "chartType": chart, "title": title, "valueConfig": config}


def _receipt_ids(receipt):
    data = receipt.get("data") if isinstance(receipt.get("data"), dict) else {}
    ids = [item.get("i") for item in data.get("identities") or [] if isinstance(item, dict) and item.get("i")]
    if ids:
        return ids
    return [item.get("i") for item in data.get("pending") or [] if isinstance(item, dict) and item.get("i")]


def _identified_screen_overview(receipt, *, bad_titles):
    proposal = _anon_screen_overview(bad_titles=bad_titles)
    ids = _receipt_ids(receipt)
    if len(ids) == len(proposal["items"]):
        for item, ident in zip(proposal["items"], ids):
            item["id"] = ident
    return proposal


def _identified_dashboard_layout(receipt, layout):
    ids = _receipt_ids(receipt)
    identified = []
    for index, item in enumerate(layout):
        copied = dict(item)
        if index < len(ids):
            copied["i"] = ids[index]
        identified.append(copied)
    return {"schemaVersion": "1.0", "layout": identified}


def _anon_screen_overview(*, bad_titles):
    charts = [
        ("采集任务状态", "single", ["total"]),
        ("模型覆盖率", "single", ["total"]),
        ("各分类模型实例数占比", "pie", ["status", "total"]),
        ("模型实例数分布", "bar", ["status", "total"]),
        ("模型实例数排行", "bar", ["status", "total"]),
        ("模型实例明细", "bar", ["status", "total"]),
    ]
    items = [{"kind": "titleFrame", "content": "CMDB 模型概览", "preset": "hero-1"}]
    for title, chart, fields in charts:
        items.append(_anon_screen_chart(title, chart, fields, bad=title in bad_titles))
    return {"schemaVersion": "1.0", "items": items}


def _delivered_screen_items(result):
    return result["data"]["pageAction"]["value"]["proposal"]["items"]


def test_screen_three_full_resubmits_without_ids_deliver_seven_items(monkeypatch):
    _patch_screen(monkeypatch)
    config = _screen_config("帮我做一个CMDB模型概览大屏", "conv-merge-177")
    titles = ["采集任务状态", "模型覆盖率", "各分类模型实例数占比", "模型实例数分布", "模型实例数排行", "模型实例明细"]
    with override_settings(CACHES=_locmem("merge-177")):
        first = prepare_screen_tool.func(_anon_screen_overview(bad_titles=set(titles)), "current", config)
        second = prepare_screen_tool.func(
            _identified_screen_overview(first, bad_titles={"模型实例数排行"}),
            "current",
            config,
        )
        third = prepare_screen_tool.func(
            _identified_screen_overview(first, bad_titles=set()),
            "current",
            config,
        )
    assert first["success"] is False
    assert second["success"] is False
    assert third["success"] is True, third
    items = _delivered_screen_items(third)
    assert len(items) == 7
    assert len({item.get("id") for item in items}) == 7
    notice = canvas_delivery_notice([ToolMessage(content=json.dumps(third, ensure_ascii=False), name="prepare_screen_proposal", tool_call_id="t177")])
    assert "尚未确认应用" in notice
    assert "采集任务状态" in notice


def test_screen_three_anonymous_full_resubmits_do_not_duplicate_or_drop_pending(monkeypatch):
    _patch_screen(monkeypatch)
    config = _screen_config("帮我做一个CMDB模型概览大屏", "conv-merge-177-anon")
    titles = ["采集任务状态", "模型覆盖率", "各分类模型实例数占比", "模型实例数分布", "模型实例数排行", "模型实例明细"]
    with override_settings(CACHES=_locmem("merge-177-anon")):
        first = prepare_screen_tool.func(_anon_screen_overview(bad_titles=set(titles)), "current", config)
        second = prepare_screen_tool.func(_anon_screen_overview(bad_titles={"模型实例数排行"}), "current", config)
        third = prepare_screen_tool.func(_anon_screen_overview(bad_titles=set()), "current", config)
        held = recall_analysis_turn("conv-merge-177-anon", ACTOR)
    assert first["success"] is False
    assert second["success"] is False
    assert third["success"] is False
    assert "pageAction" not in third["data"]
    first_pending = {item.get("i") for item in first["data"]["pending"]}
    assert first_pending <= {item.get("i") for item in third["data"]["pending"]}
    assert len(held["held"]["proposal"]["items"]) == 1


def test_screen_partial_repair_keeps_held_legal_items(monkeypatch):
    _patch_screen(monkeypatch)
    config = _screen_config("帮我做一个CMDB模型概览大屏", "conv-merge-partial")
    titles = ["采集任务状态", "模型覆盖率", "各分类模型实例数占比", "模型实例数分布", "模型实例数排行", "模型实例明细"]
    with override_settings(CACHES=_locmem("merge-partial")):
        first = prepare_screen_tool.func(_anon_screen_overview(bad_titles=set(titles)), "current", config)
        pending = first["data"]["pending"]
        repairs = []
        for item in pending:
            title = item["name"]
            chart = "single" if title in {"采集任务状态", "模型覆盖率"} else "pie" if "占比" in title else "bar"
            fields = ["total"] if chart == "single" else ["status", "total"]
            fixed = _anon_screen_chart(title, chart, fields)
            fixed["id"] = item["i"]
            repairs.append(fixed)
        second = prepare_screen_tool.func({"schemaVersion": "1.0", "items": repairs}, "current", config)
    assert first["success"] is False
    assert all(isinstance(item.get("i"), str) and item["i"] for item in pending)
    assert second["success"] is True, second
    items = _delivered_screen_items(second)
    assert len(items) == 7
    assert {item.get("content") or item.get("title") for item in items} == {"CMDB 模型概览", *titles}


def test_screen_same_held_item_edited_twice_creates_once(monkeypatch):
    _patch_screen(monkeypatch)
    config = _screen_config("搭建两个图表", "conv-merge-twice")
    first_proposal = {
        "schemaVersion": "1.0",
        "items": [
            {
                "id": "ok",
                "kind": "widget",
                "chartType": "single",
                "title": "合法",
                "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]},
            },
            {
                "id": "bad",
                "kind": "widget",
                "chartType": "bar",
                "title": "待修",
                "valueConfig": {"chartType": "bar", "dataSource": 11, "fields": [{"foo": "status"}]},
            },
        ],
    }
    with override_settings(CACHES=_locmem("merge-twice")):
        first = prepare_screen_tool.func(first_proposal, "current", config)
        mid = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [
                    {
                        "id": "bad",
                        "kind": "widget",
                        "chartType": "bar",
                        "title": "待修",
                        "valueConfig": {"chartType": "bar", "dataSource": 11, "dimensionField": "status", "valueField": "total"},
                    }
                ],
            },
            "current",
            config,
        )
    assert first["success"] is False
    assert mid["success"] is True, mid
    items = _delivered_screen_items(mid)
    assert [item["id"] for item in items] == ["ok", "bad"]


def test_screen_same_title_and_source_keep_distinct_ids(monkeypatch):
    _patch_screen(monkeypatch)
    config = _screen_config("搭建两个同名图表", "conv-merge-twins")
    proposal = {
        "schemaVersion": "1.0",
        "items": [
            {
                "id": "left",
                "kind": "widget",
                "chartType": "single",
                "title": "同名",
                "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]},
            },
            {
                "id": "right",
                "kind": "widget",
                "chartType": "single",
                "title": "同名",
                "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]},
            },
        ],
    }
    with override_settings(CACHES=_locmem("merge-twins")):
        result = prepare_screen_tool.func(proposal, "current", config)
    assert result["success"] is True, result
    items = _delivered_screen_items(result)
    assert [item["id"] for item in items] == ["left", "right"]
    notice = canvas_delivery_notice(
        [ToolMessage(content=json.dumps(result, ensure_ascii=False), name="prepare_screen_proposal", tool_call_id="twins")]
    )
    assert "尚未确认应用" in notice
    assert "同名" in notice


def test_screen_omitted_unrepaired_item_stays_pending(monkeypatch):
    _patch_screen(monkeypatch)
    config = _screen_config("搭建两个图表", "conv-merge-omit")
    with override_settings(CACHES=_locmem("merge-omit")):
        first = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [
                    {
                        "id": "ok",
                        "kind": "widget",
                        "chartType": "single",
                        "title": "合法",
                        "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]},
                    },
                    {
                        "id": "bad",
                        "kind": "widget",
                        "chartType": "bar",
                        "title": "待修",
                        "valueConfig": {"chartType": "bar", "dataSource": 11, "fields": [{"foo": "status"}]},
                    },
                ],
            },
            "current",
            config,
        )
        second = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [
                    {
                        "id": "ok",
                        "kind": "widget",
                        "chartType": "single",
                        "title": "合法",
                        "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]},
                    },
                ],
            },
            "current",
            config,
        )
        held = recall_analysis_turn("conv-merge-omit", ACTOR)
    assert first["success"] is False
    assert second["success"] is False
    assert "pageAction" not in second["data"]
    assert any(item.get("i") == "bad" for item in second["data"]["pending"])
    assert any(item.get("id") == "ok" for item in held["held"]["proposal"]["items"])


def test_screen_unmatched_anonymous_partial_does_not_duplicate(monkeypatch):
    _patch_screen(monkeypatch)
    config = _screen_config("帮我做一个CMDB模型概览大屏", "conv-merge-unmatched")
    titles = ["采集任务状态", "模型覆盖率", "各分类模型实例数占比", "模型实例数分布", "模型实例数排行", "模型实例明细"]
    with override_settings(CACHES=_locmem("merge-unmatched")):
        first = prepare_screen_tool.func(_anon_screen_overview(bad_titles=set(titles)), "current", config)
        held_before = recall_analysis_turn("conv-merge-unmatched", ACTOR)
        second = prepare_screen_tool.func(
            {"schemaVersion": "1.0", "items": [_anon_screen_chart("采集任务状态", "single", ["total"])]},
            "current",
            config,
        )
        held_after = recall_analysis_turn("conv-merge-unmatched", ACTOR)
    assert first["success"] is False
    assert second["success"] is False
    assert "pageAction" not in second["data"]
    assert len(held_after["held"]["proposal"]["items"]) == len(held_before["held"]["proposal"]["items"])
    first_pending = {item.get("i") for item in first["data"]["pending"]}
    assert first_pending <= {item.get("i") for item in second["data"]["pending"]}


def _anon_dashboard_chart(name, *, bad=False):
    fields = ["missing"] if bad else ["total"]
    return {"name": name, "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": fields}}


def test_dashboard_three_full_resubmits_without_ids_deliver_three_items(monkeypatch):
    _patch_dashboard(monkeypatch)
    config = _dashboard_config("搭建三个图表", "conv-merge-dash")
    with override_settings(CACHES=_locmem("merge-dash")):
        first = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [_anon_dashboard_chart("甲", bad=True), _anon_dashboard_chart("乙", bad=True), _anon_dashboard_chart("丙", bad=True)],
            },
            "current",
            config,
        )
        second = prepare_dashboard_tool.func(
            _identified_dashboard_layout(
                first,
                [_anon_dashboard_chart("甲"), _anon_dashboard_chart("乙"), _anon_dashboard_chart("丙", bad=True)],
            ),
            "current",
            config,
        )
        third = prepare_dashboard_tool.func(
            _identified_dashboard_layout(
                second if (second.get("data") or {}).get("identities") else first,
                [_anon_dashboard_chart("甲"), _anon_dashboard_chart("乙"), _anon_dashboard_chart("丙")],
            ),
            "current",
            config,
        )
    assert first["success"] is False
    assert second["success"] is False
    assert (second.get("data") or {}).get("identities")
    assert third["success"] is True, third
    layout = third["data"]["pageAction"]["value"]["proposal"]["layout"]
    assert len(layout) == 3
    assert len({item.get("i") for item in layout}) == 3
    notice = canvas_delivery_notice(
        [ToolMessage(content=json.dumps(third, ensure_ascii=False), name="prepare_dashboard_proposal", tool_call_id="dash177")]
    )
    assert "尚未确认应用" in notice
    assert "交给页面的组件是" in notice


def test_dashboard_partial_repair_keeps_held_legal_items(monkeypatch):
    _patch_dashboard(monkeypatch)
    config = _dashboard_config("搭建三个图表", "conv-merge-dash-partial")
    with override_settings(CACHES=_locmem("merge-dash-partial")):
        first = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    _anon_dashboard_chart("甲"),
                    _anon_dashboard_chart("乙", bad=True),
                    _anon_dashboard_chart("丙", bad=True),
                ],
            },
            "current",
            config,
        )
        pending = first["data"]["pending"]
        repairs = []
        for item in pending:
            fixed = _anon_dashboard_chart(item["name"])
            fixed["i"] = item["i"]
            repairs.append(fixed)
        second = prepare_dashboard_tool.func({"schemaVersion": "1.0", "layout": repairs}, "current", config)
    assert first["success"] is False
    assert all(isinstance(item.get("i"), str) and item["i"] for item in pending)
    assert second["success"] is True, second
    layout = second["data"]["pageAction"]["value"]["proposal"]["layout"]
    assert len(layout) == 3
    assert {item.get("name") for item in layout} == {"甲", "乙", "丙"}


def test_dashboard_same_held_item_edited_twice_creates_once(monkeypatch):
    _patch_dashboard(monkeypatch)
    config = _dashboard_config("搭建两个图表", "conv-merge-dash-twice")
    with override_settings(CACHES=_locmem("merge-dash-twice")):
        first = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    {"i": "ok", "name": "合法", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]}},
                    {"i": "bad", "name": "待修", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["missing"]}},
                ],
            },
            "current",
            config,
        )
        mid = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [{"i": "bad", "name": "待修", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]}}],
            },
            "current",
            config,
        )
    assert first["success"] is False
    assert mid["success"] is True, mid
    layout = mid["data"]["pageAction"]["value"]["proposal"]["layout"]
    assert [item["i"] for item in layout] == ["ok", "bad"]


def test_dashboard_same_title_and_source_keep_distinct_ids(monkeypatch):
    _patch_dashboard(monkeypatch)
    config = _dashboard_config("搭建两个同名图表", "conv-merge-dash-twins")
    with override_settings(CACHES=_locmem("merge-dash-twins")):
        result = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    {"i": "left", "name": "同名", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]}},
                    {"i": "right", "name": "同名", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]}},
                ],
            },
            "current",
            config,
        )
    assert result["success"] is True, result
    layout = result["data"]["pageAction"]["value"]["proposal"]["layout"]
    assert [item["i"] for item in layout] == ["left", "right"]
    notice = canvas_delivery_notice(
        [ToolMessage(content=json.dumps(result, ensure_ascii=False), name="prepare_dashboard_proposal", tool_call_id="dash-twins")]
    )
    assert "尚未确认应用" in notice
    assert "同名" in notice


def test_dashboard_omitted_unrepaired_item_stays_pending(monkeypatch):
    _patch_dashboard(monkeypatch)
    config = _dashboard_config("搭建两个图表", "conv-merge-dash-omit")
    with override_settings(CACHES=_locmem("merge-dash-omit")):
        first = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    {"i": "ok", "name": "合法", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]}},
                    {"i": "bad", "name": "待修", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["missing"]}},
                ],
            },
            "current",
            config,
        )
        second = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [{"i": "ok", "name": "合法", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]}}],
            },
            "current",
            config,
        )
        held = recall_analysis_turn("conv-merge-dash-omit", ACTOR)
    assert first["success"] is False
    assert second["success"] is False
    assert "pageAction" not in second["data"]
    assert any(item.get("i") == "bad" for item in second["data"]["pending"])
    assert any(item.get("i") == "ok" for item in held["held"]["proposal"]["layout"])


def test_dashboard_unmatched_anonymous_partial_does_not_duplicate(monkeypatch):
    _patch_dashboard(monkeypatch)
    config = _dashboard_config("搭建三个图表", "conv-merge-dash-unmatched")
    with override_settings(CACHES=_locmem("merge-dash-unmatched")):
        first = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    _anon_dashboard_chart("甲"),
                    _anon_dashboard_chart("乙", bad=True),
                    _anon_dashboard_chart("丙", bad=True),
                ],
            },
            "current",
            config,
        )
        held_before = recall_analysis_turn("conv-merge-dash-unmatched", ACTOR)
        second = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": [_anon_dashboard_chart("乙")]},
            "current",
            config,
        )
        held_after = recall_analysis_turn("conv-merge-dash-unmatched", ACTOR)
    assert first["success"] is False
    assert second["success"] is False
    assert "pageAction" not in second["data"]
    assert len(held_after["held"]["proposal"]["layout"]) == len(held_before["held"]["proposal"]["layout"])
    first_pending = {item.get("i") for item in first["data"]["pending"]}
    assert first_pending <= {item.get("i") for item in second["data"]["pending"]}


def test_screen_same_count_anonymous_replace_keeps_unrepaired_item(monkeypatch):
    _patch_screen(monkeypatch)
    config = _screen_config("搭建两个图表", "conv-f1-screen")
    with override_settings(CACHES=_locmem("f1-screen")):
        first = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [
                    _anon_screen_chart("A", "single", ["total"]),
                    _anon_screen_chart("B", "bar", ["status", "total"], bad=True),
                ],
            },
            "current",
            config,
        )
        pending_b = next(item["i"] for item in first["data"]["pending"] if item.get("name") == "B")
        second = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [
                    _anon_screen_chart("A", "single", ["total"]),
                    _anon_screen_chart("C", "single", ["total"]),
                ],
            },
            "current",
            config,
        )
        held = recall_analysis_turn("conv-f1-screen", ACTOR)
    assert first["success"] is False
    assert second["success"] is False
    assert "pageAction" not in second["data"]
    assert any(item.get("i") == pending_b for item in second["data"]["pending"])
    assert any(item.get("i") == pending_b for item in held["held"]["skips"])
    assert all(item.get("title") != "C" for item in held["held"]["proposal"]["items"])


def test_dashboard_same_count_anonymous_replace_keeps_unrepaired_item(monkeypatch):
    _patch_dashboard(monkeypatch)
    config = _dashboard_config("搭建两个图表", "conv-f1-dash")
    with override_settings(CACHES=_locmem("f1-dash")):
        first = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": [_anon_dashboard_chart("A"), _anon_dashboard_chart("B", bad=True)]},
            "current",
            config,
        )
        pending_b = next(item["i"] for item in first["data"]["pending"] if item.get("name") == "B")
        second = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": [_anon_dashboard_chart("A"), _anon_dashboard_chart("C")]},
            "current",
            config,
        )
        held = recall_analysis_turn("conv-f1-dash", ACTOR)
    assert first["success"] is False
    assert second["success"] is False
    assert "pageAction" not in second["data"]
    assert any(item.get("i") == pending_b for item in second["data"]["pending"])
    assert any(item.get("i") == pending_b for item in held["held"]["skips"])
    assert all(item.get("name") != "C" for item in held["held"]["proposal"]["layout"])


def test_screen_mixed_identity_submit_is_rejected_and_keeps_pending(monkeypatch):
    _patch_screen(monkeypatch)
    config = _screen_config("搭建两个图表", "conv-f2-screen")
    with override_settings(CACHES=_locmem("f2-screen")):
        first = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [
                    {
                        "id": "ok",
                        "kind": "widget",
                        "chartType": "single",
                        "title": "合法",
                        "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]},
                    },
                    {
                        "id": "bad",
                        "kind": "widget",
                        "chartType": "bar",
                        "title": "待修",
                        "valueConfig": {"chartType": "bar", "dataSource": 11, "fields": [{"foo": "status"}]},
                    },
                ],
            },
            "current",
            config,
        )
        held_before = recall_analysis_turn("conv-f2-screen", ACTOR)
        second = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [
                    {
                        "id": "bad",
                        "kind": "widget",
                        "chartType": "bar",
                        "title": "待修",
                        "valueConfig": {"chartType": "bar", "dataSource": 11, "dimensionField": "status", "valueField": "total"},
                    },
                    _anon_screen_chart("新图", "single", ["total"]),
                ],
            },
            "current",
            config,
        )
        held_after = recall_analysis_turn("conv-f2-screen", ACTOR)
    assert first["success"] is False
    assert second["success"] is False
    assert second["data"]["failureClass"] == "repairable"
    assert second["data"]["reason"] == "missing_widget_id"
    assert "pageAction" not in second["data"]
    assert any(item.get("i") == "bad" for item in second["data"]["pending"])
    assert [item.get("id") for item in held_after["held"]["proposal"]["items"]] == [
        item.get("id") for item in held_before["held"]["proposal"]["items"]
    ]
    assert all(item.get("title") != "新图" for item in held_after["held"]["proposal"]["items"])


def test_dashboard_mixed_identity_submit_is_rejected_and_keeps_pending(monkeypatch):
    _patch_dashboard(monkeypatch)
    config = _dashboard_config("搭建两个图表", "conv-f2-dash")
    with override_settings(CACHES=_locmem("f2-dash")):
        first = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    {"i": "ok", "name": "合法", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]}},
                    {"i": "bad", "name": "待修", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["missing"]}},
                ],
            },
            "current",
            config,
        )
        held_before = recall_analysis_turn("conv-f2-dash", ACTOR)
        second = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    {"i": "bad", "name": "待修", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]}},
                    _anon_dashboard_chart("新图"),
                ],
            },
            "current",
            config,
        )
        held_after = recall_analysis_turn("conv-f2-dash", ACTOR)
    assert first["success"] is False
    assert second["success"] is False
    assert second["data"]["failureClass"] == "repairable"
    assert second["data"]["reason"] == "missing_widget_id"
    assert "pageAction" not in second["data"]
    assert any(item.get("i") == "bad" for item in second["data"]["pending"])
    assert [item.get("i") for item in held_after["held"]["proposal"]["layout"]] == [
        item.get("i") for item in held_before["held"]["proposal"]["layout"]
    ]
    assert all(item.get("name") != "新图" for item in held_after["held"]["proposal"]["layout"])


def test_screen_auto_id_does_not_collide_with_explicit_draft_id(monkeypatch):
    _patch_screen(monkeypatch)
    config = _screen_config("搭建两个图表", "conv-f3-screen")
    with override_settings(CACHES=_locmem("f3-screen")):
        result = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [
                    {
                        "kind": "widget",
                        "chartType": "single",
                        "title": "A",
                        "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]},
                    },
                    {
                        "id": "draft-1",
                        "kind": "widget",
                        "chartType": "single",
                        "title": "B",
                        "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]},
                    },
                ],
            },
            "current",
            config,
        )
    assert result["success"] is True, result
    ids = [item.get("id") for item in _delivered_screen_items(result)]
    assert len(ids) == 2
    assert len(set(ids)) == 2
    assert "draft-1" in ids


def test_dashboard_auto_id_does_not_collide_with_explicit_draft_id(monkeypatch):
    _patch_dashboard(monkeypatch)
    config = _dashboard_config("搭建两个图表", "conv-f3-dash")
    with override_settings(CACHES=_locmem("f3-dash")):
        result = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    {"name": "A", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]}},
                    {"i": "draft-1", "name": "B", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]}},
                ],
            },
            "current",
            config,
        )
    assert result["success"] is True, result
    ids = [item.get("i") for item in result["data"]["pageAction"]["value"]["proposal"]["layout"]]
    assert len(ids) == 2
    assert len(set(ids)) == 2
    assert "draft-1" in ids


def test_screen_duplicate_ids_in_one_submit_are_rejected(monkeypatch):
    _patch_screen(monkeypatch)
    config = _screen_config("搭建两个图表", "conv-f3-dup-screen")
    with override_settings(CACHES=_locmem("f3-dup-screen")):
        result = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [
                    {
                        "id": "same",
                        "kind": "widget",
                        "chartType": "single",
                        "title": "A",
                        "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]},
                    },
                    {
                        "id": "same",
                        "kind": "widget",
                        "chartType": "single",
                        "title": "B",
                        "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]},
                    },
                ],
            },
            "current",
            config,
        )
    assert result["success"] is False
    assert result["data"]["failureClass"] == "repairable"
    assert result["data"]["reason"] == "duplicate_widget_id"
    assert "pageAction" not in result["data"]


def test_dashboard_duplicate_ids_in_one_submit_are_rejected(monkeypatch):
    _patch_dashboard(monkeypatch)
    config = _dashboard_config("搭建两个图表", "conv-f3-dup-dash")
    with override_settings(CACHES=_locmem("f3-dup-dash")):
        result = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    {"i": "same", "name": "A", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]}},
                    {"i": "same", "name": "B", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]}},
                ],
            },
            "current",
            config,
        )
    assert result["success"] is False
    assert result["data"]["failureClass"] == "repairable"
    assert result["data"]["reason"] == "duplicate_widget_id"
    assert "pageAction" not in result["data"]


def _required_param_briefs():
    return BRIEFS + [
        _brief(
            13,
            ["single"],
            [_number("total")],
            params=[{"name": "region", "alias_name": "区域", "type": "string", "required": True, "filterType": "params"}],
        )
    ]


def test_screen_anonymous_replace_keeps_user_param_skip(monkeypatch):
    briefs = _required_param_briefs()
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: prepare_screen_proposal(
            kwargs["proposal"], briefs, canvas=kwargs.get("canvas"), utterance=kwargs.get("utterance") or ""
        ),
    )
    config = _screen_config("搭建三个图表", "conv-f4-screen")
    with override_settings(CACHES=_locmem("f4-screen")):
        first = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [
                    _anon_screen_chart("合法", "single", ["total"]),
                    _anon_screen_chart("待修", "bar", ["status", "total"], bad=True),
                    {
                        "kind": "widget",
                        "chartType": "single",
                        "title": "缺参",
                        "valueConfig": {"chartType": "single", "dataSource": 13, "selectedFields": ["total"]},
                    },
                ],
            },
            "current",
            config,
        )
        held_before = recall_analysis_turn("conv-f4-screen", ACTOR)
        second = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [
                    _anon_screen_chart("合法", "single", ["total"]),
                    _anon_screen_chart("待修", "bar", ["status", "total"]),
                ],
            },
            "current",
            config,
        )
        held_after = recall_analysis_turn("conv-f4-screen", ACTOR)
    assert first["success"] is False
    assert any(item.get("reason") in {"param-required", "required_param"} for item in held_before["held"]["skips"])
    param_id = next(
        item.get("i") or item.get("id") for item in held_before["held"]["skips"] if item.get("reason") in {"param-required", "required_param"}
    )
    assert second["success"] is False
    assert "pageAction" not in second["data"]
    assert any((item.get("i") or item.get("id")) == param_id for item in held_after["held"]["skips"])


def test_dashboard_anonymous_replace_keeps_user_param_skip(monkeypatch):
    briefs = _required_param_briefs()
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: prepare_dashboard_proposal(
            kwargs["proposal"], briefs, canvas=kwargs.get("canvas"), utterance=kwargs.get("utterance") or ""
        ),
    )
    config = _dashboard_config("搭建三个图表", "conv-f4-dash")
    with override_settings(CACHES=_locmem("f4-dash")):
        first = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    _anon_dashboard_chart("合法"),
                    _anon_dashboard_chart("待修", bad=True),
                    {"name": "缺参", "valueConfig": {"chartType": "single", "dataSource": 13, "selectedFields": ["total"]}},
                ],
            },
            "current",
            config,
        )
        held_before = recall_analysis_turn("conv-f4-dash", ACTOR)
        second = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": [_anon_dashboard_chart("合法"), _anon_dashboard_chart("待修")]},
            "current",
            config,
        )
        held_after = recall_analysis_turn("conv-f4-dash", ACTOR)
    assert first["success"] is False, first
    assert held_before and held_before.get("held"), first
    assert any(item.get("reason") in {"param-required", "required_param"} for item in held_before["held"]["skips"])
    param_id = next(
        item.get("i") or item.get("id") for item in held_before["held"]["skips"] if item.get("reason") in {"param-required", "required_param"}
    )
    assert second["success"] is False
    assert "pageAction" not in second["data"]
    assert any((item.get("i") or item.get("id")) == param_id for item in held_after["held"]["skips"])
    assert any(item.get("i") == param_id and item.get("role") == "param" for item in first["data"]["identities"])


def _assert_receipt_hides_held(result):
    turn = (result.get("data") or {}).get("turn") or {}
    assert "held" not in turn
    identities = result["data"].get("identities") or []
    assert identities
    assert all(set(item) <= {"i", "name", "role"} for item in identities)
    assert "valueConfig" not in json.dumps(identities, ensure_ascii=False)


def test_screen_hold_receipt_exposes_identities_for_partial_repair(monkeypatch):
    _patch_screen(monkeypatch)
    config = _screen_config("搭建两个图表", "conv-blackbox-screen-partial")
    with override_settings(CACHES=_locmem("blackbox-screen-partial")):
        first = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [
                    _anon_screen_chart("合法", "single", ["total"]),
                    _anon_screen_chart("待修", "bar", ["status", "total"], bad=True),
                ],
            },
            "current",
            config,
        )
        identities = {item["name"]: item for item in first["data"]["identities"]}
        pending_id = next(item["i"] for item in first["data"]["pending"] if item.get("name") == "待修")
        repair = _anon_screen_chart("待修", "bar", ["status", "total"])
        repair["id"] = pending_id
        second = prepare_screen_tool.func({"schemaVersion": "1.0", "items": [repair]}, "current", config)
    assert first["success"] is False
    _assert_receipt_hides_held(first)
    assert identities["合法"]["role"] == "held"
    assert identities["待修"]["role"] == "repair"
    assert identities["待修"]["i"] == pending_id
    assert second["success"] is True, second
    items = _delivered_screen_items(second)
    assert {item.get("title") for item in items} == {"合法", "待修"}
    assert len({item.get("id") for item in items}) == 2


def test_dashboard_hold_receipt_exposes_identities_for_full_resubmit(monkeypatch):
    _patch_dashboard(monkeypatch)
    config = _dashboard_config("搭建两个图表", "conv-blackbox-dash-full")
    with override_settings(CACHES=_locmem("blackbox-dash-full")):
        first = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": [_anon_dashboard_chart("合法"), _anon_dashboard_chart("待修", bad=True)]},
            "current",
            config,
        )
        identities = {item["name"]: item["i"] for item in first["data"]["identities"]}
        second = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    {**_anon_dashboard_chart("合法"), "i": identities["合法"]},
                    {**_anon_dashboard_chart("待修"), "i": identities["待修"]},
                ],
            },
            "current",
            config,
        )
    assert first["success"] is False
    _assert_receipt_hides_held(first)
    assert set(identities) == {"合法", "待修"}
    assert second["success"] is True, second
    layout = second["data"]["pageAction"]["value"]["proposal"]["layout"]
    assert [item["i"] for item in layout] == [identities["合法"], identities["待修"]]


def test_screen_new_id_cannot_repair_held_component(monkeypatch):
    _patch_screen(monkeypatch)
    config = _screen_config("搭建两个图表", "conv-unknown-id-screen")
    with override_settings(CACHES=_locmem("unknown-id-screen")):
        first = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [
                    _anon_screen_chart("合法", "single", ["total"]),
                    _anon_screen_chart("待修", "bar", ["status", "total"], bad=True),
                ],
            },
            "current",
            config,
        )
        pending_id = next(item["i"] for item in first["data"]["pending"] if item.get("name") == "待修")
        repair = _anon_screen_chart("待修", "bar", ["status", "total"])
        repair["id"] = "brand-new"
        second = prepare_screen_tool.func({"schemaVersion": "1.0", "items": [repair]}, "current", config)
        held = recall_analysis_turn("conv-unknown-id-screen", ACTOR)
    assert first["success"] is False
    assert second["success"] is False
    assert second["data"]["reason"] == "unknown_widget_id"
    assert second["data"]["failureClass"] == "repairable"
    assert any(item.get("i") == pending_id for item in second["data"]["pending"])
    assert all(item.get("id") != "brand-new" for item in held["held"]["proposal"]["items"])


def test_dashboard_new_id_cannot_repair_held_component(monkeypatch):
    _patch_dashboard(monkeypatch)
    config = _dashboard_config("搭建两个图表", "conv-unknown-id-dash")
    with override_settings(CACHES=_locmem("unknown-id-dash")):
        first = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": [_anon_dashboard_chart("合法"), _anon_dashboard_chart("待修", bad=True)]},
            "current",
            config,
        )
        pending_id = next(item["i"] for item in first["data"]["pending"] if item.get("name") == "待修")
        repair = _anon_dashboard_chart("待修")
        repair["i"] = "brand-new"
        second = prepare_dashboard_tool.func({"schemaVersion": "1.0", "layout": [repair]}, "current", config)
        held = recall_analysis_turn("conv-unknown-id-dash", ACTOR)
    assert first["success"] is False
    assert second["success"] is False
    assert second["data"]["reason"] == "unknown_widget_id"
    assert any(item.get("i") == pending_id for item in second["data"]["pending"])
    assert all(item.get("i") != "brand-new" for item in held["held"]["proposal"]["layout"])


def test_dashboard_omission_can_create_widget_with_new_id(monkeypatch):
    _patch_dashboard(monkeypatch)
    grant = {
        "grants": [{"target": "*", "fields": ["*"], "create": True}],
        "exclude": [],
        "values": {},
        "requirements": [{"id": "r1", "text": "主机总数"}, {"id": "r2", "text": "资源类型分布"}],
    }
    config = _dashboard_config("展示主机总数、资源类型分布", "conv-omit-new-id", grant=grant)
    with override_settings(CACHES=_locmem("omit-new-id")):
        first = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": [{"i": "trend", "name": "趋势", "valueConfig": {"chartType": "line", "dataSource": 11}}]},
            "current",
            config,
        )
        second = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    {"i": "hosts-new", "name": "主机总数", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]}},
                    {
                        "i": "dist-new",
                        "name": "资源类型分布",
                        "valueConfig": {"chartType": "pie", "dataSource": 11, "dimensionField": "status", "valueField": "total"},
                    },
                ],
            },
            "current",
            config,
        )
    assert first["success"] is True, first
    assert [item["i"] for item in first["data"]["pageAction"]["value"]["proposal"]["layout"]] == ["trend"]
    assert first["data"]["turn"]["requirementReview"]["complete"] is False
    assert (second.get("data") or {}).get("reason") == "already_delivered"
    assert "pageAction" not in (second.get("data") or {})


def test_screen_omission_can_create_widget_with_new_id(monkeypatch):
    _patch_screen(monkeypatch)
    grant = {
        "grants": [{"target": "*", "fields": ["*"], "create": True}],
        "exclude": [],
        "values": {},
        "requirements": [{"id": "r1", "text": "主机总数"}, {"id": "r2", "text": "资源类型分布"}],
    }
    config = _screen_config("展示主机总数、资源类型分布", "conv-omit-new-id-screen", grant=grant)
    with override_settings(CACHES=_locmem("omit-new-id-screen")):
        first = prepare_screen_tool.func(
            {"schemaVersion": "1.0", "items": [{"id": "banner", "kind": "titleFrame", "content": "概览", "preset": "hero-1"}]},
            "current",
            config,
        )
        hosts = _anon_screen_chart("主机总数", "single", ["total"])
        hosts["id"] = "hosts-new"
        dist = _anon_screen_chart("资源类型分布", "pie", ["status", "total"])
        dist["id"] = "dist-new"
        second = prepare_screen_tool.func({"schemaVersion": "1.0", "items": [hosts, dist]}, "current", config)
    assert first["success"] is False, first
    assert "pageAction" not in (first.get("data") or {})
    assert second["success"] is True, second
    ids = [item["id"] for item in _delivered_screen_items(second)]
    assert "hosts-new" in ids and "dist-new" in ids


def test_prepare_tool_descriptions_state_identity_rules():
    for text in (prepare_screen_tool.description, prepare_dashboard_tool.description):
        assert "首次新建组件可以省略编号" in text
        assert "沿用回执 identities 和 pending 里的编号" in text
        assert "已暂存合法组件不必重复提交" in text
        assert "优先只提交失败组件" in text
        assert "omission" in text
