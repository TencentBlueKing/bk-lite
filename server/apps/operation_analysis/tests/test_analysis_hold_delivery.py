import json
import threading

import pytest
from django.test import override_settings

from apps.operation_analysis.services.analysis_ai_harness import (
    begin_analysis_request,
    claim_analysis_delivery,
    recall_analysis_turn,
    remember_analysis_turn,
    update_analysis_turn,
)
from apps.opspilot.metis.llm.common.tool_failure import (
    classify_tool_failure_kind,
    is_missing_tool_params_failure,
    is_non_replanable_tool_failure,
    is_tool_result_failure,
)
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import flush_held_analysis_delivery, prepare_dashboard_proposal

ACTOR = {"user": "alice", "team": 7}
GRANT = {"grants": [{"target": "*", "fields": ["*"], "create": True}], "exclude": [], "values": {}, "requirements": []}


def _locmem(name):
    return {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": name}}


def _config(message="搭建五个组件", conversation="conv-hold", token="req-1"):
    canvas = {
        "dashboardId": "7",
        "mode": "edit",
        "widgets": [],
        "canvasRevision": 1,
        "sessionEpoch": "e1",
        "requestTurn": 1,
    }
    return {
        "configurable": {
            "conversation_key": conversation,
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": message,
            "extra_config": {"dashboard_canvas": canvas},
            "analysis_write_grant": GRANT,
            "_analysis_request_token": token,
        }
    }


def _repairable(widget_id):
    return {
        "success": False,
        "error": "组件字段不合法，已暂存其他合法组件，尚未送页面。",
        "data": {
            "ok": False,
            "failureClass": "repairable",
            "reason": "unknown_field",
            "pending": [{"i": widget_id, "field": "selectedFields", "reason": "unknown_field", "allowedFields": ["value"]}],
        },
    }


@pytest.mark.parametrize("widget_id", ["rank", "401", "403"])
def test_repairable_failure_stays_replanable_for_widget_ids(widget_id):
    payload = _repairable(widget_id)
    wrapped = f"工具 prepare_dashboard_proposal 执行失败: {json.dumps(payload, ensure_ascii=False)}"
    assert is_tool_result_failure(payload)
    assert not is_non_replanable_tool_failure(payload)
    assert not is_non_replanable_tool_failure(wrapped)
    assert not is_missing_tool_params_failure(payload)
    assert classify_tool_failure_kind(payload) == "other"
    assert classify_tool_failure_kind('{"error": "401 Unauthorized"}') == "authn"
    assert is_non_replanable_tool_failure('{"error": "403 Forbidden"}')


def test_prepare_holds_legal_widgets_and_flush_delivers_once(monkeypatch):
    calls = {"n": 0}

    def fake_run(method, **kwargs):
        calls["n"] += 1
        layout = [
            {"i": "a", "name": "A"},
            {"i": "b", "name": "B"},
            {"i": "c", "name": "C"},
        ]
        if calls["n"] == 1:
            return {
                "ok": True,
                "proposal": {"schemaVersion": "1.0", "layout": layout},
                "skipped": [{"i": "d", "name": "D", "reason": "unknown_field", "field": "selectedFields", "allowedFields": ["value"]}],
            }
        return {
            "ok": True,
            "proposal": {"schemaVersion": "1.0", "layout": layout + [{"i": "d", "name": "D"}]},
            "skipped": [{"i": "e", "reason": "param-required"}],
        }

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    proposal = {"schemaVersion": "1.0", "layout": [{"i": "a", "name": "A"}]}
    with override_settings(CACHES=_locmem("hold-repair")):
        first = prepare_dashboard_proposal.func(proposal, "current", _config(conversation="conv-repair"))
        assert first["success"] is False
        assert first["data"]["failureClass"] == "repairable"
        assert "pageAction" not in first["data"]
        held = recall_analysis_turn("conv-repair", ACTOR)
        assert [item["i"] for item in held["held"]["proposal"]["layout"]] == ["a", "b", "c"]
        second = prepare_dashboard_proposal.func(proposal, "current", _config(conversation="conv-repair"))
        assert second["success"] is True
        assert [item["i"] for item in second["data"]["pageAction"]["value"]["proposal"]["layout"]] == ["a", "b", "c", "d"]
        assert flush_held_analysis_delivery(_config(conversation="conv-repair")) is None
        again = prepare_dashboard_proposal.func(proposal, "current", _config(conversation="conv-repair"))
        assert "pageAction" not in again.get("data", {})


def test_flush_delivers_held_widgets_when_repair_stops(monkeypatch):
    def fake_run(method, **kwargs):
        return {
            "ok": True,
            "proposal": {"schemaVersion": "1.0", "layout": [{"i": "a", "name": "A"}, {"i": "b", "name": "B"}, {"i": "c", "name": "C"}]},
            "skipped": [{"i": "d", "reason": "unknown_field", "allowedFields": ["value"]}],
        }

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    with override_settings(CACHES=_locmem("hold-flush")):
        first = prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": []}, "current", _config(conversation="conv-flush"))
        assert "pageAction" not in first["data"]
        flushed = flush_held_analysis_delivery(_config(conversation="conv-flush"))
        assert flushed["success"] is True
        assert [item["i"] for item in flushed["data"]["pageAction"]["value"]["proposal"]["layout"]] == ["a", "b", "c"]
        assert flushed["data"]["turn"]["proposalId"]
        assert flush_held_analysis_delivery(_config(conversation="conv-flush")) is None


def test_cancelled_request_does_not_flush(monkeypatch):
    def fake_run(method, **kwargs):
        return {
            "ok": True,
            "proposal": {"schemaVersion": "1.0", "layout": [{"i": "a", "name": "A"}]},
            "skipped": [{"i": "d", "reason": "unknown_field"}],
        }

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    with override_settings(CACHES=_locmem("hold-cancel")):
        prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": []}, "current", _config(conversation="conv-cancel"))
        prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": []}, "current", _config("停止", conversation="conv-cancel", token="req-2"))
        assert flush_held_analysis_delivery(_config("停止", conversation="conv-cancel", token="req-2")) is None


def test_older_task_cannot_overwrite_newer_task_under_concurrency():
    with override_settings(CACHES=_locmem("hold-race")):
        begin_analysis_request("conv-race", ACTOR, token="new", continued=False)
        remember_analysis_turn("conv-race", ACTOR, {"intent": "build", "surface": "dashboard", "outcome": "noted", "taskSeq": 2, "requestSeq": 2})
        started = threading.Barrier(2)
        results = []

        def writer(task_seq, token):
            started.wait()
            results.append(
                update_analysis_turn(
                    "conv-race",
                    ACTOR,
                    lambda current: {**(current or {}), "taskSeq": task_seq, "requestSeq": task_seq, "marker": token},
                )
            )

        threads = [threading.Thread(target=writer, args=(1, "old")), threading.Thread(target=writer, args=(3, "newer"))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        current = recall_analysis_turn("conv-race", ACTOR)
        assert current["taskSeq"] >= 2
        assert current.get("marker") != "old"


def test_prepare_and_flush_cannot_both_claim_the_same_request(monkeypatch):
    def fake_run(method, **kwargs):
        return {
            "ok": True,
            "proposal": {"schemaVersion": "1.0", "layout": [{"i": "a", "name": "A"}]},
            "skipped": [{"i": "d", "reason": "unknown_field"}],
        }

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    with override_settings(CACHES=_locmem("hold-dual")):
        prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": []}, "current", _config(conversation="conv-dual"))
        started = threading.Barrier(2)
        results = []

        def flush():
            started.wait()
            results.append(flush_held_analysis_delivery(_config(conversation="conv-dual")))

        def claim():
            started.wait()
            held = recall_analysis_turn("conv-dual", ACTOR)
            results.append(claim_analysis_delivery("conv-dual", ACTOR, held["proposalId"]))

        threads = [threading.Thread(target=flush), threading.Thread(target=claim)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        delivered = [item for item in results if item not in (None, False)]
        assert len(delivered) == 1
        assert flush_held_analysis_delivery(_config(conversation="conv-dual")) is None


def test_delivery_claim_allows_only_one_winner():
    with override_settings(CACHES=_locmem("hold-claim")):
        opened = begin_analysis_request("conv-claim", ACTOR, token="req", continued=False)
        winners = []
        started = threading.Barrier(2)

        def claim():
            started.wait()
            winners.append(claim_analysis_delivery("conv-claim", ACTOR, opened["proposalId"]))

        threads = [threading.Thread(target=claim), threading.Thread(target=claim)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert winners.count(True) == 1
        assert winners.count(False) == 1


async def test_session_repair_merges_with_the_original_held_proposal(monkeypatch):
    from unittest.mock import MagicMock

    from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest
    from apps.opspilot.services.pi_tools import ToolSession

    def fake_run(method, **kwargs):
        layout = kwargs["proposal"]["layout"]
        if len(layout) == 2:
            return {
                "ok": True,
                "proposal": {"schemaVersion": "1.0", "layout": layout[:1]},
                "skipped": [{"i": "b", "name": "B", "reason": "unknown_field", "field": "selectedFields", "allowedFields": ["value"]}],
            }
        return {"ok": True, "proposal": {"schemaVersion": "1.0", "layout": layout, "proposalId": "old", "taskSeq": 4}}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    key = "session-repair"
    config = _config(message="搭建两个组件", conversation=key)["configurable"]
    request = BasicLLMRequest(user_message=config["user_message"], extra_config=config["extra_config"], thread_id=key, user_id="alice", model="")
    with override_settings(CACHES=_locmem(key)):
        session = ToolSession(request, MagicMock())
        session.config["configurable"].update({k: v for k, v in config.items() if k != "_analysis_request_token"})
        session._handlers = {prepare_dashboard_proposal.name: prepare_dashboard_proposal}
        session._gate_canvas_tools()
        first = await prepare_dashboard_proposal.ainvoke(
            {"proposal": {"schemaVersion": "1.0", "layout": [{"i": "a", "name": "A"}, {"i": "b", "name": "B"}]}},
            config=session.config,
        )
        assert first["data"]["failureClass"] == "repairable"
        second = await prepare_dashboard_proposal.ainvoke(
            {"proposal": {"schemaVersion": "1.0", "layout": [{"i": "b", "name": "B"}]}},
            config=session.config,
        )
        value = second["data"]["pageAction"]["value"]
        assert [item["i"] for item in value["proposal"]["layout"]] == ["a", "b"]
        assert value["proposalId"] == first["data"]["turn"]["proposalId"] == value["proposal"]["proposalId"]
        assert value["taskSeq"] == value["proposal"]["taskSeq"] == 1
        other = ToolSession(request, MagicMock())
        other._handlers = {prepare_dashboard_proposal.name: prepare_dashboard_proposal}
        other._gate_canvas_tools()
        assert other.config["configurable"]["_analysis_request_token"] != session.config["configurable"]["_analysis_request_token"]
