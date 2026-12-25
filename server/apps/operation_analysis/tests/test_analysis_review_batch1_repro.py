"""第一批审查反例：先复现，再改成回归。"""

from django.test import override_settings

from apps.operation_analysis.services.analysis_ai_harness import (
    ToolExecutionPlan,
    ToolExecutionStep,
    begin_analysis_request,
    ensure_dashboard_prepare_follows_search,
    recall_analysis_turn,
    remember_analysis_turn,
    resolve_analysis_turn,
)
from apps.operation_analysis.services.analysis_write_grant import apply_write_grant, independent_keep_ids, obtain_write_grant
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal, prepare_screen_proposal

ACTOR = {"user": "alice", "team": 7}
LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "batch1-repro"}}
TITLE_GRANT = {"grants": [{"target": "host", "fields": ["name"]}], "exclude": [], "values": {}, "requirements": []}
HOST = {"i": "host", "name": "主机总数", "h": 8, "valueConfig": {"chartType": "single", "dataSource": 1}}
SCREEN_HOST = {"id": "host", "kind": "widget", "title": "主机总数", "h": 80, "valueConfig": {"chartType": "single", "dataSource": 1}}
NAMES = {
    "search_data_sources",
    "prepare_dashboard_proposal",
    "prepare_screen_proposal",
    "request_user_choice",
    "resolve_dashboard_data_origin",
    "describe_datasource_capability",
    "describe_dashboard_capability",
    "describe_screen_capability",
}


def _dashboard_config(message, conversation, token="req-1"):
    return {
        "configurable": {
            "conversation_key": conversation,
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": message,
            "extra_config": {
                "dashboard_canvas": {
                    "dashboardId": "7",
                    "mode": "edit",
                    "widgets": [dict(HOST)],
                    "canvasRevision": 1,
                    "sessionEpoch": "e1",
                    "requestTurn": 1,
                }
            },
            "analysis_write_grant": TITLE_GRANT,
            "_analysis_request_token": token,
        }
    }


def _screen_config(message, conversation, token="req-1"):
    return {
        "configurable": {
            "conversation_key": conversation,
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": message,
            "extra_config": {
                "screen_canvas": {
                    "screenId": "s1",
                    "mode": "edit",
                    "items": [dict(SCREEN_HOST)],
                    "canvasRevision": 1,
                    "sessionEpoch": "e1",
                    "requestTurn": 1,
                }
            },
            "analysis_write_grant": {"grants": [{"target": "host", "fields": ["title"]}], "exclude": [], "values": {}, "requirements": []},
            "_analysis_request_token": token,
        }
    }


def test_direct_prepare_can_rename_an_existing_widget(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {"ok": True, "proposal": {"schemaVersion": "1.0", "layout": [{"i": "host", "name": "服务器总数"}]}},
    )
    with override_settings(CACHES=LOCMEM):
        result = prepare_dashboard_proposal.func(
            {"schemaVersion": "1.0", "layout": [{"i": "host", "name": "服务器总数"}]},
            "current",
            _dashboard_config("把主机总数的标题改成服务器总数。", "conv-direct"),
        )
    assert result["success"] is True
    assert result["data"]["pageAction"]["value"]["proposal"]["layout"] == [{"i": "host", "name": "服务器总数"}]


def test_planner_gate_then_prepare_still_renames_an_existing_widget(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {"ok": True, "proposal": {"schemaVersion": "1.0", "layout": [{"i": "host", "name": "服务器总数"}]}},
    )
    message = "把主机总数的标题改成服务器总数。"
    config = _dashboard_config(message, "conv-planner")
    with override_settings(CACHES={**LOCMEM, "default": {**LOCMEM["default"], "LOCATION": "batch1-planner"}}):
        plan = ToolExecutionPlan(goal="改标题", steps=[ToolExecutionStep(objective="改标题", tools=["prepare_dashboard_proposal"])])
        ensure_dashboard_prepare_follows_search(
            plan,
            NAMES,
            max_steps=4,
            user_message=message,
            on_canvas=True,
            config=config,
        )
        stored = recall_analysis_turn("conv-planner", ACTOR)
        resolved = resolve_analysis_turn(
            message, on_canvas=True, prior=stored, canvas=config["configurable"]["extra_config"]["dashboard_canvas"], surface="dashboard"
        )
        result = prepare_dashboard_proposal.func(
            {"schemaVersion": "1.0", "layout": [{"i": "host", "name": "服务器总数"}]},
            "current",
            config,
        )
    assert stored and stored.get("awaiting") is True
    assert resolved.get("continued") is False, resolved
    assert result["success"] is True, result
    assert result["data"]["pageAction"]["value"]["proposal"]["layout"] == [{"i": "host", "name": "服务器总数"}]


def test_planner_gate_then_prepare_still_renames_an_existing_screen_widget(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {
            "ok": True,
            "proposal": {"schemaVersion": "1.0", "screenId": "s1", "items": [{"id": "host", "kind": "widget", "title": "服务器总数"}]},
        },
    )
    message = "把主机总数的标题改成服务器总数。"
    config = _screen_config(message, "conv-screen")
    with override_settings(CACHES={**LOCMEM, "default": {**LOCMEM["default"], "LOCATION": "batch1-screen"}}):
        plan = ToolExecutionPlan(goal="改标题", steps=[ToolExecutionStep(objective="改标题", tools=["prepare_screen_proposal"])])
        ensure_dashboard_prepare_follows_search(
            plan,
            NAMES,
            max_steps=4,
            user_message=message,
            screen_canvas=True,
            on_canvas=True,
            config=config,
        )
        result = prepare_screen_proposal.func(
            {"schemaVersion": "1.0", "screenId": "current", "items": [{"id": "host", "kind": "widget", "title": "服务器总数"}]},
            "current",
            config,
        )
    assert result["success"] is True, result
    assert result["data"]["pageAction"]["value"]["proposal"]["items"][0]["title"] == "服务器总数"


def test_second_request_does_not_reuse_the_previous_open_grant():
    canvas = {"dashboardId": "7", "widgets": [dict(HOST)], "canvasRevision": 1, "sessionEpoch": "e1", "requestTurn": 1}
    with override_settings(CACHES={**LOCMEM, "default": {**LOCMEM["default"], "LOCATION": "batch1-grant"}}):
        first = begin_analysis_request("conv-grant", ACTOR, token="req-1", continued=False)
        remember_analysis_turn(
            "conv-grant",
            ACTOR,
            {
                **first,
                "intent": "build",
                "awaiting": False,
                "surface": "dashboard",
                "grant": {"grants": [{"target": "*", "fields": ["*"], "create": True}], "exclude": [], "values": {}, "requirements": []},
            },
        )
        second = begin_analysis_request("conv-grant", ACTOR, token="req-2", continued=False)
        found = obtain_write_grant(
            "只把主机总数的标题改成服务器总数",
            canvas,
            surface="dashboard",
            config={"configurable": {}},
            prior=second,
        )
    assert found is None or found["grants"][0]["fields"] != ["*"]


def test_create_grant_does_not_edit_an_existing_widget():
    written = apply_write_grant(
        {"schemaVersion": "1.0", "layout": [{"i": "host", "valueConfig": {"dataSource": 9}}, {"i": "new-1", "name": "新图"}]},
        {"grants": [{"target": "*", "fields": ["*"], "create": True}], "exclude": [], "values": {}, "requirements": []},
        surface="dashboard",
        canvas={"widgets": [dict(HOST)]},
        utterance="再加一张图",
    )
    assert all(item.get("i") != "host" or "valueConfig" not in item for item in written["layout"])
    assert any(item.get("i") == "new-1" for item in written["layout"])


def test_limit_grant_keeps_the_other_query_params():
    canvas = {
        "widgets": [
            {
                "i": "rank",
                "name": "排行",
                "valueConfig": {
                    "chartType": "topN",
                    "dataSource": 9,
                    "dataSourceParams": [{"name": "limit", "value": 10}, {"name": "model", "value": "host"}],
                },
            }
        ]
    }
    written = apply_write_grant(
        {
            "schemaVersion": "1.0",
            "layout": [{"i": "rank", "valueConfig": {"dataSourceParams": [{"name": "limit", "value": 20}, {"name": "model", "value": "mysql"}]}}],
        },
        {"grants": [{"target": "rank", "fields": ["dataSourceParams"]}], "exclude": [], "values": {"rank": {"limit": 20}}, "requirements": []},
        surface="dashboard",
        canvas=canvas,
        utterance="只把显示数量改成 20。",
    )
    params = {item["name"]: item["value"] for item in written["layout"][0]["valueConfig"]["dataSourceParams"]}
    assert params == {"limit": 20, "model": "host"}


def test_prompt_shaped_values_still_enforce_the_granted_height():
    written = apply_write_grant(
        {"schemaVersion": "1.0", "layout": [{"i": "cpu", "h": 10}]},
        {"grants": [{"target": "cpu", "fields": ["h"]}], "exclude": [], "values": {"h": 20}, "requirements": []},
        surface="dashboard",
        canvas={"widgets": [{"i": "cpu", "name": "CPU", "h": 8}]},
        utterance="高度改成 20",
    )
    assert written["layout"] == []


def test_keep_covers_both_named_widgets():
    canvas = {
        "widgets": [
            {"i": "cpu", "name": "CPU"},
            {"i": "mem", "name": "内存"},
        ]
    }
    independent_keep_ids("只调整 CPU 和内存颜色，不要删除它们。", canvas, "dashboard")
    named = independent_keep_ids("只改颜色，不要删除 CPU 和内存。", canvas, "dashboard")
    assert named == {"cpu", "mem"}
    assert independent_keep_ids("只调整 CPU 和内存颜色，不要删除它们。", canvas, "dashboard") == {"cpu", "mem"}
