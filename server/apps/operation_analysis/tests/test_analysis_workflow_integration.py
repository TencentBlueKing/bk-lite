"""生产函数串联：规划门禁、准备、收口、AG-UI 事件和下一轮回执。"""

import asyncio
import json

from django.test import override_settings

from apps.operation_analysis.services.analysis_ai_harness import (
    ToolExecutionPlan,
    ToolExecutionStep,
    analysis_turn_update,
    ensure_dashboard_prepare_follows_search,
    prior_turn_text,
    recall_analysis_turn,
    remember_analysis_turn,
    resolve_analysis_turn,
)
from apps.opspilot.harness import delivery
from apps.opspilot.harness.types import RunEvent
from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import (
    flush_held_analysis_delivery,
    flush_held_analysis_tool_message,
    prepare_dashboard_proposal,
    prepare_screen_proposal,
)
from apps.opspilot.tests.test_agui_stream import _parse_sse_payloads

ACTOR = {"user": "alice", "team": 7}
GRANT_CREATE = {"grants": [{"target": "*", "fields": ["*"], "create": True}], "exclude": [], "values": {}, "requirements": []}
TITLE_GRANT = {"grants": [{"target": "host", "fields": ["name"]}], "exclude": [], "values": {}, "requirements": []}
HOST = {
    "i": "host",
    "name": "主机总数",
    "h": 8,
    "valueConfig": {"chartType": "single", "dataSource": 1, "selectedFields": ["value"]},
}
SCREEN_HOST = {
    "id": "host",
    "kind": "widget",
    "title": "主机总数",
    "h": 80,
    "valueConfig": {"chartType": "single", "dataSource": 1, "selectedFields": ["value"]},
}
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


def _locmem(name):
    return {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": name}}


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
                    "widgets": list(widgets if widgets is not None else [dict(HOST)]),
                    "canvasRevision": 1,
                    "sessionEpoch": "e1",
                    "requestTurn": 1,
                }
            },
            "analysis_write_grant": grant or TITLE_GRANT,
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


def _agui_types(message):
    async def run(_request):
        yield RunEvent("start", {"id": "run-flush"})
        yield RunEvent("custom", {"name": "host_tool_start", "value": {"id": message.tool_call_id, "name": message.name, "args": {}}})
        yield RunEvent(
            "custom",
            {"name": "host_tool_end", "value": {"id": message.tool_call_id, "name": message.name, "content": message.content, "is_error": False}},
        )
        yield RunEvent("done", {"text": "方案已交给当前页面，请确认后再保存。"})

    async def collect():
        return _parse_sse_payloads([frame async for frame in delivery.agui_stream(BasicLLMRequest(), None)])

    original = delivery.run
    delivery.run = run
    try:
        payloads = asyncio.run(collect())
    finally:
        delivery.run = original
    return [item["type"] for item in payloads], payloads


def test_planner_prepare_and_page_action_rename_an_existing_dashboard_widget(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {"ok": True, "proposal": {"schemaVersion": "1.0", "layout": [{"i": "host", "name": "服务器总数"}]}},
    )
    message = "把主机总数的标题改成服务器总数。"
    config = _dashboard_config(message, "conv-int-title")
    with override_settings(CACHES=_locmem("int-title")):
        plan = ToolExecutionPlan(goal="改标题", steps=[ToolExecutionStep(objective="改标题", tools=["prepare_dashboard_proposal"])])
        ensure_dashboard_prepare_follows_search(plan, NAMES, max_steps=4, user_message=message, on_canvas=True, config=config)
        stored = recall_analysis_turn("conv-int-title", ACTOR)
        resolved = resolve_analysis_turn(
            message,
            on_canvas=True,
            prior=stored,
            canvas=config["configurable"]["extra_config"]["dashboard_canvas"],
            surface="dashboard",
        )
        result = prepare_dashboard_proposal.func(
            {"schemaVersion": "1.0", "layout": [{"i": "host", "name": "服务器总数"}]},
            "current",
            config,
        )
        turn = recall_analysis_turn("conv-int-title", ACTOR)
        without_receipt = prior_turn_text(turn, canvas=config["configurable"]["extra_config"]["dashboard_canvas"], surface="dashboard")
        with_receipt = prior_turn_text(
            turn,
            canvas={
                **config["configurable"]["extra_config"]["dashboard_canvas"],
                "widgets": [{**HOST, "name": "服务器总数"}],
                "lastWrite": {"proposalId": result["data"]["turn"]["proposalId"], "outcome": "applied"},
            },
            surface="dashboard",
        )
    assert resolved.get("continued") is False
    assert result["success"] is True, result
    action = result["data"]["pageAction"]["value"]
    assert action["proposal"]["layout"] == [{"i": "host", "name": "服务器总数"}]
    assert action["proposalId"]
    assert action["taskSeq"]
    assert action["baseRevision"] == 1
    assert action["sessionEpoch"] == "e1"
    assert action["grant"]["grants"][0]["fields"] == ["name"]
    assert "pageReceipt" in without_receipt and "absent" in without_receipt
    assert "applied" in with_receipt


def test_planner_prepare_renames_an_existing_screen_widget(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {
            "ok": True,
            "proposal": {"schemaVersion": "1.0", "screenId": "s1", "items": [{"id": "host", "kind": "widget", "title": "服务器总数"}]},
        },
    )
    message = "把主机总数的标题改成服务器总数。"
    config = _screen_config(message, "conv-int-screen")
    with override_settings(CACHES=_locmem("int-screen")):
        plan = ToolExecutionPlan(goal="改标题", steps=[ToolExecutionStep(objective="改标题", tools=["prepare_screen_proposal"])])
        ensure_dashboard_prepare_follows_search(plan, NAMES, max_steps=4, user_message=message, screen_canvas=True, on_canvas=True, config=config)
        result = prepare_screen_proposal.func(
            {"schemaVersion": "1.0", "screenId": "current", "items": [{"id": "host", "kind": "widget", "title": "服务器总数"}]},
            "current",
            config,
        )
    assert result["success"] is True, result
    action = result["data"]["pageAction"]
    assert action["name"] == "screen_config_apply"
    assert action["value"]["proposal"]["items"][0]["title"] == "服务器总数"
    assert action["value"]["proposalId"]
    assert action["value"]["sessionEpoch"] == "e1"


def test_five_widget_repair_flush_emits_agui_and_continues_only_the_missing_item(monkeypatch):
    calls = {"n": 0}

    def fake_run(method, **kwargs):
        calls["n"] += 1
        legal = [
            {"i": "a", "name": "A", "valueConfig": {"chartType": "single", "dataSource": 1, "selectedFields": ["value"]}},
            {"i": "b", "name": "B", "valueConfig": {"chartType": "single", "dataSource": 1, "selectedFields": ["value"]}},
            {"i": "c", "name": "C", "valueConfig": {"chartType": "single", "dataSource": 1, "selectedFields": ["value"]}},
        ]
        if calls["n"] == 1:
            return {
                "ok": True,
                "proposal": {"schemaVersion": "1.0", "layout": legal},
                "skipped": [
                    {"i": "d", "name": "D", "reason": "unknown_field", "field": "selectedFields", "allowedFields": ["value"]},
                    {"i": "e", "name": "E", "reason": "param-required", "field": "limit"},
                ],
            }
        if calls["n"] == 2:
            return {
                "ok": True,
                "proposal": {
                    "schemaVersion": "1.0",
                    "layout": legal + [{"i": "d", "name": "D", "valueConfig": {"chartType": "single", "dataSource": 1, "selectedFields": ["value"]}}],
                },
                "skipped": [{"i": "e", "name": "E", "reason": "param-required", "field": "limit"}],
            }
        return {
            "ok": True,
            "proposal": {
                "schemaVersion": "1.0",
                "layout": [{"i": "e", "name": "E", "valueConfig": {"chartType": "single", "dataSource": 1, "selectedFields": ["value"]}}],
            },
            "skipped": [],
        }

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    first_config = _dashboard_config("搭建五个组件", "conv-int-five", widgets=[], grant=GRANT_CREATE)
    with override_settings(CACHES=_locmem("int-five")):
        first = prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": []}, "current", first_config)
        second = prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": [{"i": "d", "name": "D"}]}, "current", first_config)
        first_turn = recall_analysis_turn("conv-int-five", ACTOR)
        flushed_again = flush_held_analysis_delivery(first_config)
        applied = [
            {"i": "a", "name": "A"},
            {"i": "b", "name": "B"},
            {"i": "c", "name": "C"},
            {"i": "d", "name": "D"},
        ]
        follow = "E 的返回条数设为 10"
        follow_config = _dashboard_config(follow, "conv-int-five", token="req-2", widgets=applied, grant=GRANT_CREATE)
        plan = ToolExecutionPlan(goal="补参", steps=[ToolExecutionStep(objective="补参", tools=["prepare_dashboard_proposal"])])
        ensure_dashboard_prepare_follows_search(plan, NAMES, max_steps=4, user_message=follow, on_canvas=True, config=follow_config)
        third = prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": [{"i": "e", "name": "E"}]}, "current", follow_config)
        second_turn = recall_analysis_turn("conv-int-five", ACTOR)
        late = prepare_dashboard_proposal.func(
            {"schemaVersion": "1.0", "layout": applied},
            "current",
            _dashboard_config("搭建五个组件", "conv-int-five", token="req-1", widgets=applied, grant=GRANT_CREATE),
        )
        next_text = prior_turn_text(
            first_turn,
            canvas={
                "dashboardId": "7",
                "widgets": applied,
                "lastWrite": {
                    "proposalId": first_turn["proposalId"],
                    "outcome": "partial",
                    "appliedIds": [{"submittedId": item["i"], "appliedId": item["i"]} for item in applied],
                },
            },
            surface="dashboard",
        )
    assert first["success"] is False
    assert first["data"]["failureClass"] == "repairable"
    assert "pageAction" not in first["data"]
    assert second["success"] is True, second
    assert [item["i"] for item in second["data"]["pageAction"]["value"]["proposal"]["layout"]] == ["a", "b", "c", "d"]
    pending_ids = {item.get("i") for item in (first_turn.get("skips") or []) if isinstance(item, dict)}
    gap_text = " ".join(str(item) for item in (first_turn.get("gaps") or []))
    assert "e" in pending_ids or "E" in gap_text
    assert flushed_again is None
    assert third["success"] is True, third
    assert [item["i"] for item in third["data"]["pageAction"]["value"]["proposal"]["layout"]] == ["e"]
    assert second_turn["taskSeq"] == first_turn["taskSeq"]
    assert second_turn["proposalId"] != first_turn["proposalId"]
    assert "pageAction" not in (late.get("data") or {})
    assert "partial" in next_text


def test_held_flush_emits_prepare_tool_agui_events_once(monkeypatch):
    def fake_run(method, **kwargs):
        return {
            "ok": True,
            "proposal": {"schemaVersion": "1.0", "layout": [{"i": "a", "name": "A"}, {"i": "b", "name": "B"}, {"i": "c", "name": "C"}]},
            "skipped": [{"i": "d", "reason": "unknown_field", "allowedFields": ["value"]}],
        }

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    config = _dashboard_config("搭建五个组件", "conv-int-flush", widgets=[], grant=GRANT_CREATE)
    with override_settings(CACHES=_locmem("int-flush")):
        prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": []}, "current", config)
        message = flush_held_analysis_tool_message(config)
        again = flush_held_analysis_tool_message(config)
        types, payloads = _agui_types(message)
        payload = json.loads(message.content)
    assert message.name == "prepare_dashboard_proposal"
    assert str(message.tool_call_id).startswith("analysis-flush-")
    assert again is None
    assert "TOOL_CALL_START" in types
    assert "TOOL_CALL_RESULT" in types
    start = next(item for item in payloads if item["type"] == "TOOL_CALL_START")
    assert start["toolCallName"] == "prepare_dashboard_proposal"
    assert [item["i"] for item in payload["data"]["pageAction"]["value"]["proposal"]["layout"]] == ["a", "b", "c"]


def test_cancel_stops_late_prepare_and_flush(monkeypatch):
    def fake_run(method, **kwargs):
        return {
            "ok": True,
            "proposal": {"schemaVersion": "1.0", "layout": [{"i": "a", "name": "A"}]},
            "skipped": [{"i": "d", "reason": "unknown_field"}],
        }

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    config = _dashboard_config("搭建五个组件", "conv-int-cancel", widgets=[], grant=GRANT_CREATE)
    with override_settings(CACHES=_locmem("int-cancel")):
        prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": []}, "current", config)
        prior = recall_analysis_turn("conv-int-cancel", ACTOR)
        resolved = resolve_analysis_turn("停止。", on_canvas=True, prior=prior, surface="dashboard")
        remember_analysis_turn("conv-int-cancel", ACTOR, analysis_turn_update(resolved, prior, surface="dashboard"))
        late = prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": [{"i": "a", "name": "A"}]}, "current", config)
        flushed = flush_held_analysis_delivery(config)
        current = recall_analysis_turn("conv-int-cancel", ACTOR)
    assert resolved.get("ended") == "cancel"
    assert "pageAction" not in (late.get("data") or {})
    assert flushed is None
    assert current.get("cancelled") is True
    assert current.get("held") in (None, {})
