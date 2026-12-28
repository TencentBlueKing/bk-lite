"""第二批审查反例：请求身份、取消、暂存和跨轮续接。"""

from django.test import override_settings

from apps.operation_analysis.services.analysis_ai_harness import (
    ToolExecutionPlan,
    ToolExecutionStep,
    analysis_turn_update,
    begin_analysis_request,
    claim_analysis_delivery,
    ensure_dashboard_prepare_follows_search,
    recall_analysis_turn,
    remember_analysis_turn,
    resolve_analysis_turn,
)
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import flush_held_analysis_delivery, prepare_dashboard_proposal

ACTOR = {"user": "alice", "team": 7}
GRANT = {"grants": [{"target": "*", "fields": ["*"], "create": True}], "exclude": [], "values": {}, "requirements": []}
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


def _config(message="搭建五个组件", conversation="conv-b2", token="req-1", widgets=None):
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
            "analysis_write_grant": GRANT,
            "_analysis_request_token": token,
        }
    }


def test_late_request_cannot_become_the_newest_task():
    with override_settings(CACHES=_locmem("b2-late-begin")):
        first = begin_analysis_request("conv-late-begin", ACTOR, token="a", continued=False)
        second = begin_analysis_request("conv-late-begin", ACTOR, token="b", continued=False)
        late = begin_analysis_request("conv-late-begin", ACTOR, token="a", continued=False)
        current = recall_analysis_turn("conv-late-begin", ACTOR)
    assert second["taskSeq"] == first["taskSeq"] + 1
    assert late["proposalId"] == second["proposalId"]
    assert current["requestToken"] == "b"
    assert current["taskSeq"] == second["taskSeq"]


def test_old_result_cannot_borrow_the_current_request_identity():
    with override_settings(CACHES=_locmem("b2-borrow")):
        begin_analysis_request("conv-borrow", ACTOR, token="new", continued=False)
        current = recall_analysis_turn("conv-borrow", ACTOR)
        remember_analysis_turn("conv-borrow", ACTOR, {"intent": "build", "surface": "dashboard", "outcome": "prepared", "marker": "old"})
        kept = recall_analysis_turn("conv-borrow", ACTOR)
    assert kept["proposalId"] == current["proposalId"]
    assert kept.get("marker") != "old"


def test_stale_request_cannot_overwrite_the_newer_request_in_the_same_task():
    with override_settings(CACHES=_locmem("b2-same-task")):
        first = begin_analysis_request("conv-same-task", ACTOR, token="req-1", continued=False)
        remember_analysis_turn("conv-same-task", ACTOR, {**first, "intent": "build", "awaiting": True, "surface": "dashboard"})
        second = begin_analysis_request("conv-same-task", ACTOR, token="req-2", continued=True)
        remember_analysis_turn(
            "conv-same-task",
            ACTOR,
            {**first, "intent": "build", "outcome": "prepared", "marker": "late-first"},
        )
        kept = recall_analysis_turn("conv-same-task", ACTOR)
    assert kept["proposalId"] == second["proposalId"]
    assert kept.get("marker") != "late-first"


def test_cancel_without_prepare_invalidates_held_delivery(monkeypatch):
    def fake_run(method, **kwargs):
        return {
            "ok": True,
            "proposal": {"schemaVersion": "1.0", "layout": [{"i": "a", "name": "A"}, {"i": "b", "name": "B"}, {"i": "c", "name": "C"}]},
            "skipped": [{"i": "d", "reason": "unknown_field", "allowedFields": ["value"]}],
        }

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    with override_settings(CACHES=_locmem("b2-cancel-plan")):
        prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": []}, "current", _config(conversation="conv-cancel-plan"))
        resolved = resolve_analysis_turn("停止。", on_canvas=True, prior=recall_analysis_turn("conv-cancel-plan", ACTOR), surface="dashboard")
        update = analysis_turn_update(resolved, recall_analysis_turn("conv-cancel-plan", ACTOR), surface="dashboard")
        remember_analysis_turn("conv-cancel-plan", ACTOR, update)
        late_flush = flush_held_analysis_delivery(_config("停止。", conversation="conv-cancel-plan", token="req-1"))
        current_flush = flush_held_analysis_delivery(_config("停止。", conversation="conv-cancel-plan", token="req-2"))
        current = recall_analysis_turn("conv-cancel-plan", ACTOR)
        late_prepare = prepare_dashboard_proposal.func(
            {"schemaVersion": "1.0", "layout": [{"i": "a", "name": "A"}]},
            "current",
            _config(conversation="conv-cancel-plan", token="req-1"),
        )
    assert resolved.get("ended") == "cancel"
    assert current.get("cancelled") is True
    assert late_flush is None
    assert current_flush is None
    assert "pageAction" not in (late_prepare.get("data") or {})


def test_planner_cancel_without_prepare_marks_the_request_cancelled(monkeypatch):
    def fake_run(method, **kwargs):
        return {
            "ok": True,
            "proposal": {"schemaVersion": "1.0", "layout": [{"i": "a", "name": "A"}]},
            "skipped": [{"i": "d", "reason": "unknown_field"}],
        }

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    message = "停止。"
    config = _config(message, conversation="conv-planner-stop", token="req-2")
    with override_settings(CACHES=_locmem("b2-planner-stop")):
        prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": []}, "current", _config(conversation="conv-planner-stop", token="req-1"))
        plan = ToolExecutionPlan(goal="停止", steps=[ToolExecutionStep(objective="停止", tools=["prepare_dashboard_proposal"])])
        ensure_dashboard_prepare_follows_search(plan, NAMES, max_steps=4, user_message=message, on_canvas=True, config=config)
        current = recall_analysis_turn("conv-planner-stop", ACTOR)
        flushed = flush_held_analysis_delivery(_config(message, conversation="conv-planner-stop", token="req-1"))
    assert current.get("cancelled") is True
    assert flushed is None


def test_repair_keeps_user_pending_item_and_delivers_legal_widgets(monkeypatch):
    calls = {"n": 0}

    def fake_run(method, **kwargs):
        calls["n"] += 1
        legal = [{"i": "a", "name": "A"}, {"i": "b", "name": "B"}, {"i": "c", "name": "C"}]
        if calls["n"] == 1:
            return {
                "ok": True,
                "proposal": {"schemaVersion": "1.0", "layout": legal},
                "skipped": [
                    {"i": "d", "name": "D", "reason": "unknown_field", "field": "selectedFields", "allowedFields": ["value"]},
                    {"i": "e", "name": "E", "reason": "param-required", "field": "limit"},
                ],
            }
        return {"ok": True, "proposal": {"schemaVersion": "1.0", "layout": [{"i": "d", "name": "D"}]}, "skipped": []}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    with override_settings(CACHES=_locmem("b2-five")):
        first = prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": []}, "current", _config(conversation="conv-five"))
        second = prepare_dashboard_proposal.func(
            {"schemaVersion": "1.0", "layout": [{"i": "d", "name": "D"}]}, "current", _config(conversation="conv-five")
        )
        held = recall_analysis_turn("conv-five", ACTOR)
        again = prepare_dashboard_proposal.func(
            {"schemaVersion": "1.0", "layout": [{"i": "d", "name": "D"}]}, "current", _config(conversation="conv-five")
        )
    assert first["success"] is False
    assert second["success"] is True, second
    layout = [item["i"] for item in second["data"]["pageAction"]["value"]["proposal"]["layout"]]
    assert layout == ["a", "b", "c", "d"]
    pending_ids = {item.get("i") for item in (held.get("skips") or []) if isinstance(item, dict)}
    gap_text = " ".join(str(item) for item in (held.get("gaps") or []))
    assert "e" in pending_ids or "E" in gap_text
    assert "pageAction" not in (again.get("data") or {})


def test_flush_keeps_user_pending_item_when_repair_stops(monkeypatch):
    def fake_run(method, **kwargs):
        return {
            "ok": True,
            "proposal": {"schemaVersion": "1.0", "layout": [{"i": "a", "name": "A"}, {"i": "b", "name": "B"}, {"i": "c", "name": "C"}]},
            "skipped": [
                {"i": "d", "name": "D", "reason": "unknown_field", "allowedFields": ["value"]},
                {"i": "e", "name": "E", "reason": "param-required", "field": "limit"},
            ],
        }

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    with override_settings(CACHES=_locmem("b2-flush-pending")):
        prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": []}, "current", _config(conversation="conv-flush-pending"))
        flushed = flush_held_analysis_delivery(_config(conversation="conv-flush-pending"))
        current = recall_analysis_turn("conv-flush-pending", ACTOR)
        again = flush_held_analysis_delivery(_config(conversation="conv-flush-pending"))
    assert [item["i"] for item in flushed["data"]["pageAction"]["value"]["proposal"]["layout"]] == ["a", "b", "c"]
    pending_ids = {item.get("i") for item in (current.get("skips") or []) if isinstance(item, dict)}
    gap_text = " ".join(str(item) for item in (current.get("gaps") or []))
    assert "e" in pending_ids or "E" in gap_text
    assert again is None


def test_follow_up_only_adds_the_missing_widget(monkeypatch):
    calls = {"n": 0}

    def fake_run(method, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return {
                "ok": True,
                "proposal": {
                    "schemaVersion": "1.0",
                    "layout": [{"i": "a", "name": "A"}, {"i": "b", "name": "B"}, {"i": "c", "name": "C"}, {"i": "d", "name": "D"}],
                },
                "skipped": [{"i": "e", "name": "E", "reason": "param-required", "field": "limit"}],
            }
        return {"ok": True, "proposal": {"schemaVersion": "1.0", "layout": [{"i": "e", "name": "E"}]}, "skipped": []}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    applied = [{"i": "a", "name": "A"}, {"i": "b", "name": "B"}, {"i": "c", "name": "C"}, {"i": "d", "name": "D"}]
    with override_settings(CACHES=_locmem("b2-follow")):
        first = prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": []}, "current", _config(conversation="conv-follow"))
        first_turn = recall_analysis_turn("conv-follow", ACTOR)
        follow = "E 的返回条数设为 10"
        follow_config = _config(follow, conversation="conv-follow", token="req-2", widgets=applied)
        plan = ToolExecutionPlan(goal="补参", steps=[ToolExecutionStep(objective="补参", tools=["prepare_dashboard_proposal"])])
        ensure_dashboard_prepare_follows_search(plan, NAMES, max_steps=4, user_message=follow, on_canvas=True, config=follow_config)
        second = prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": [{"i": "e", "name": "E"}]}, "current", follow_config)
        second_turn = recall_analysis_turn("conv-follow", ACTOR)
        late = prepare_dashboard_proposal.func(
            {"schemaVersion": "1.0", "layout": applied}, "current", _config(conversation="conv-follow", token="req-1", widgets=applied)
        )
    assert first["success"] is True
    assert [item["i"] for item in first["data"]["pageAction"]["value"]["proposal"]["layout"]] == ["a", "b", "c", "d"]
    assert second["success"] is True, second
    assert [item["i"] for item in second["data"]["pageAction"]["value"]["proposal"]["layout"]] == ["e"]
    assert second_turn["taskSeq"] == first_turn["taskSeq"]
    assert second_turn["proposalId"] != first_turn["proposalId"]
    assert "pageAction" not in (late.get("data") or {})


def test_prepare_and_flush_still_claim_only_once(monkeypatch):
    def fake_run(method, **kwargs):
        return {
            "ok": True,
            "proposal": {"schemaVersion": "1.0", "layout": [{"i": "a", "name": "A"}]},
            "skipped": [{"i": "d", "reason": "unknown_field"}],
        }

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    with override_settings(CACHES=_locmem("b2-claim")):
        prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": []}, "current", _config(conversation="conv-claim"))
        held = recall_analysis_turn("conv-claim", ACTOR)
        claimed = claim_analysis_delivery("conv-claim", ACTOR, held["proposalId"])
        flushed = flush_held_analysis_delivery(_config(conversation="conv-claim"))
    assert claimed is True
    assert flushed is None


def test_organization_switch_does_not_read_the_previous_hold(monkeypatch):
    def fake_run(method, **kwargs):
        return {
            "ok": True,
            "proposal": {"schemaVersion": "1.0", "layout": [{"i": "a", "name": "A"}]},
            "skipped": [{"i": "d", "reason": "unknown_field"}],
        }

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    with override_settings(CACHES=_locmem("b2-org")):
        prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": []}, "current", _config(conversation="conv-org"))
        other = recall_analysis_turn("conv-org", {"user": "alice", "team": 8})
        current = recall_analysis_turn("conv-org", ACTOR)
    assert current.get("held")
    assert other is None


def test_new_task_and_canvas_switch_invalidate_the_previous_hold(monkeypatch):
    def fake_run(method, **kwargs):
        return {
            "ok": True,
            "proposal": {"schemaVersion": "1.0", "layout": [{"i": "a", "name": "A"}]},
            "skipped": [{"i": "d", "reason": "unknown_field"}],
        }

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    with override_settings(CACHES=_locmem("b2-switch")):
        prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": []}, "current", _config(conversation="conv-switch", token="req-1"))
        begin_analysis_request("conv-switch", ACTOR, token="req-2", continued=False)
        flushed = flush_held_analysis_delivery(_config("另外做一张新图", conversation="conv-switch", token="req-1"))
        current = recall_analysis_turn("conv-switch", ACTOR)
    assert flushed is None
    assert current["requestToken"] == "req-2"
    assert current.get("held") in (None, {})
