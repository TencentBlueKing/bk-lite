"""暂存合法组件后，修复停止时仍把方案交给当前页面。"""

import asyncio
import json
from types import SimpleNamespace

import pytest
from django.test import override_settings

from apps.operation_analysis.services.analysis_ai_harness import begin_analysis_request, hold_analysis_proposal, recall_analysis_turn
from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest
from apps.opspilot.metis.llm.common.tool_failure import is_repairable_tool_failure, is_terminal_tool_failure
from apps.opspilot.services.pi_tools import ToolSession

IDENTITY = {"username": "alice", "domain": "default", "team_id": 7, "include_children": False}
ACTOR = {"user": "alice", "team": 7}
TOKEN = "planner-flush-token"
GRANT = {"grants": [{"target": "*", "fields": ["*"], "create": True}], "exclude": [], "values": {}, "requirements": []}


def _locmem(name):
    return {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": name}}


def _repairable(widget_id="401", reason="unknown_field"):
    return json.dumps(
        {
            "success": False,
            "error": "组件字段不合法，已暂存其他合法组件，尚未送页面。",
            "data": {
                "ok": False,
                "failureClass": "repairable",
                "reason": reason,
                "pending": [{"i": widget_id, "field": "selectedFields", "reason": reason, "allowedFields": ["value"]}],
            },
        },
        ensure_ascii=False,
    )


def _seed_hold(conversation, token=TOKEN):
    opened = begin_analysis_request(conversation, ACTOR, token=token, continued=False)
    hold_analysis_proposal(
        conversation,
        ACTOR,
        {
            "proposalId": opened["proposalId"],
            "surface": "dashboard",
            "target": "7",
            "proposal": {"schemaVersion": "1.0", "layout": [{"i": "a", "name": "A"}, {"i": "b", "name": "B"}, {"i": "c", "name": "C"}]},
            "grant": GRANT,
            "skips": [{"i": "d", "reason": "unknown_field"}, {"i": "e", "reason": "param-required"}],
            "identity": {"taskSeq": opened["taskSeq"], "baseRevision": 1, "sessionEpoch": "e1", "requestTurn": 1},
            "instruction": "搭建五个组件",
            "intent": "build",
        },
    )
    return opened


def _session(conversation):
    request = BasicLLMRequest(
        user_message="搭建五个组件",
        extra_config={
            "dashboard_canvas": {"dashboardId": 7, "mode": "edit", "canvasRevision": 1, "sessionEpoch": "e1", "requestTurn": 1},
            "conversation_key": conversation,
            "caller_identity": IDENTITY,
            "_analysis_request_token": TOKEN,
        },
        thread_id=conversation,
        user_id="alice",
    )
    events = []

    async def emit(name, value):
        events.append((name, value))

    session = ToolSession(request, emit)
    session._loop = asyncio.get_running_loop()
    session.config["configurable"].update(
        conversation_key=conversation,
        caller_identity=IDENTITY,
        extra_config=request.extra_config,
        graph_request=request,
        _analysis_request_token=TOKEN,
    )
    session.workspace = SimpleNamespace(
        offload=lambda call_id, content, limit, *, query=False: content,
        result_path=lambda *_: None,
        sandbox=SimpleNamespace(_root=None),
    )
    return session, events


@pytest.mark.parametrize("widget_id", ["rank", "401", "403"])
def test_repairable_prepare_failure_stays_replanable(widget_id):
    payload = _repairable(widget_id)
    wrapped = f"工具 prepare_dashboard_proposal 执行失败: {payload}"
    assert is_repairable_tool_failure(payload) is True
    assert is_repairable_tool_failure(wrapped) is True
    assert is_terminal_tool_failure(payload) is False
    assert is_terminal_tool_failure(wrapped) is False


def test_planner_flushes_held_widgets_when_repair_stops():
    conversation = "conv-planner-flush"
    with override_settings(CACHES=_locmem("planner-flush")):
        _seed_hold(conversation)

        async def _run():
            session, events = _session(conversation)
            answer = session.finalize_answer("还要再改。")
            return session, events, answer

        session, events, answer = asyncio.run(_run())
        flushed = [payload for name, payload in events if name == "host_tool_end"]
        assert flushed
        payload = json.loads(flushed[0]["content"])
        assert payload["success"] is True
        assert [item["i"] for item in payload["data"]["pageAction"]["value"]["proposal"]["layout"]] == ["a", "b", "c"]
        start = next(payload for name, payload in events if name == "host_tool_start")
        assert start["name"] == "prepare_dashboard_proposal"
        assert "已交给当前页面" in answer
        assert recall_analysis_turn(conversation, ACTOR)["delivered"] is True
        assert session.finalize_answer(answer) == answer


def test_cancelled_request_does_not_flush_from_planner():
    conversation = "conv-planner-cancel"
    with override_settings(CACHES=_locmem("planner-cancel")):
        opened = _seed_hold(conversation)
        begin_analysis_request(conversation, ACTOR, token=TOKEN, continued=True, cancelled=True)

        async def _run():
            session, events = _session(conversation)
            session.finalize_answer("已取消。")
            return events

        events = asyncio.run(_run())
        assert [payload for name, payload in events if name == "host_tool_end"] == []
        current = recall_analysis_turn(conversation, ACTOR)
        assert current["cancelled"] is True
        assert current["proposalId"] == opened["proposalId"]


def test_repeat_repairable_failure_still_allows_flush():
    conversation = "conv-planner-repeat"
    with override_settings(CACHES=_locmem("planner-repeat")):
        _seed_hold(conversation)
        assert is_repairable_tool_failure(_repairable("401")) is True

        async def _run():
            session, events = _session(conversation)
            session.finalize_answer("还要再改。")
            return events

        events = asyncio.run(_run())
        payload = json.loads(next(item["content"] for name, item in events if name == "host_tool_end"))
        assert [item["i"] for item in payload["data"]["pageAction"]["value"]["proposal"]["layout"]] == ["a", "b", "c"]


def test_timeout_flush_emits_held_canvas_tool_events():
    conversation = "conv-planner-timeout"
    with override_settings(CACHES=_locmem("planner-timeout")):
        _seed_hold(conversation)

        async def _run():
            session, events = _session(conversation)
            session.flush_held_canvas_delivery()
            return events

        events = asyncio.run(_run())
        names = [name for name, _ in events]
        assert "host_tool_start" in names
        assert "host_tool_end" in names
        payload = json.loads(next(item["content"] for name, item in events if name == "host_tool_end"))
        assert payload["success"] is True
        assert [item["i"] for item in payload["data"]["pageAction"]["value"]["proposal"]["layout"]] == ["a", "b", "c"]
        assert recall_analysis_turn(conversation, ACTOR)["delivered"] is True


def test_timeout_flush_maps_to_tool_call_events():
    from ag_ui.encoder import EventEncoder

    from apps.opspilot.harness.delivery import _Presentation
    from apps.opspilot.harness.types import RunEvent, RunRequest
    from apps.opspilot.metis.llm.common.token_usage import TokenUsageAccumulator

    conversation = "conv-planner-timeout-wire"
    with override_settings(CACHES=_locmem("planner-timeout-wire")):
        _seed_hold(conversation)

        async def _run():
            session, events = _session(conversation)
            session.flush_held_canvas_delivery()
            return events

        events = asyncio.run(_run())
        display = _Presentation(RunRequest(), TokenUsageAccumulator(), "dashboard", "run-id")
        wire = []
        for name, payload in events:
            if name not in {"host_tool_start", "host_tool_end"}:
                continue
            kind = "tool_start" if name == "host_tool_start" else "tool_end"
            wire.extend(EventEncoder().encode(message) for message in display.present(RunEvent(kind, {**payload, "host_replay": True})))
        joined = "".join(wire)
        assert "TOOL_CALL_START" in joined
        assert "TOOL_CALL_RESULT" in joined
        assert "prepare_dashboard_proposal" in joined


@pytest.mark.asyncio
async def test_report_timeout_keeps_analysis_failed_copy(monkeypatch):
    from apps.opspilot.harness import runner
    from apps.opspilot.harness.types import RunContext, RunRequest

    class FakeSession:
        terminal = None
        terminal_failed = False
        analysis_prefix = ""
        target_operation = False
        expects_file = True
        workspace = None
        rejected = False

        def __init__(self, request, emit):
            self.request = request

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        def analysis_failed(self):
            return "作业 #42 已返回，分析超时。回复「继续」可沿用这份回执。"

        def finalize_answer(self, text):
            raise AssertionError("timeout must not rewrite analysis_failed copy")

        def flush_held_canvas_delivery(self):
            raise AssertionError("report timeout has no canvas hold to flush")

    async def boom(*_args, **_kwargs):
        raise TimeoutError

    monkeypatch.setattr("apps.opspilot.services.pi_tools.ToolSession", FakeSession)
    monkeypatch.setattr(runner, "_drive", boom)
    request = RunRequest(user_message="分析这份报告")
    events = runner.Events(runner.RunContext(request), asyncio.Queue())
    result = await runner._execute(RunContext(request), events)
    assert result.data["text"] == "作业 #42 已返回，分析超时。回复「继续」可沿用这份回执。"


@pytest.mark.asyncio
async def test_job_receipt_timeout_keeps_analysis_failed_copy(monkeypatch):
    from apps.opspilot.harness import runner
    from apps.opspilot.harness.types import RunContext, RunRequest
    from apps.opspilot.services.pi_tools import ToolSession
    from apps.opspilot.services.tool_policies.job_confirmation import ConfirmedToolCall

    async def enter(self):
        self._loop = asyncio.get_running_loop()
        replay = ConfirmedToolCall("job_mgmt_query", {"task_id": 9}, user_requests=("分析作业回执",))
        replay.analyzing_receipt = True
        replay.analysis_prefix = "作业 #9 已返回。"
        replay.receipt_summary = "作业 #9 主机输出正常。"
        self.business.replay = replay
        self.analysis_prefix = replay.analysis_prefix
        self.workspace = SimpleNamespace(has_ppt=False, close=lambda publish=True: asyncio.sleep(0))
        return self

    async def leave(self, *exc):
        return False

    async def boom(*_args, **_kwargs):
        raise TimeoutError

    monkeypatch.setattr(ToolSession, "__aenter__", enter)
    monkeypatch.setattr(ToolSession, "__aexit__", leave)
    monkeypatch.setattr(runner, "_drive", boom)
    request = RunRequest(user_message="分析作业回执")
    events = runner.Events(runner.RunContext(request), asyncio.Queue())
    result = await runner._execute(RunContext(request), events)
    expected = "作业 #9 已返回。\n\n作业 #9 主机输出正常。\n\n分析超时，请查看作业回执。"
    assert result.data["text"] == expected
    assert result.data["text"].count("作业 #9 已返回。") == 1


@pytest.mark.asyncio
async def test_canvas_timeout_flushes_before_run_error(monkeypatch):
    from apps.opspilot.harness import runner
    from apps.opspilot.harness.types import RunContext, RunError, RunRequest

    flushed = []

    class FakeSession:
        terminal = None
        analysis_prefix = ""
        target_operation = False
        expects_file = False
        workspace = None
        rejected = False

        def __init__(self, request, emit):
            self.request = request

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        def analysis_failed(self):
            return ""

        def finalize_answer(self, text):
            raise AssertionError("ordinary canvas timeout must not call finalize_answer")

        def flush_held_canvas_delivery(self):
            flushed.append(True)

    async def boom(*_args, **_kwargs):
        raise TimeoutError

    monkeypatch.setattr("apps.opspilot.services.pi_tools.ToolSession", FakeSession)
    monkeypatch.setattr(runner, "_drive", boom)
    request = RunRequest(user_message="搭建仪表盘", extra_config={"dashboard_canvas": {"dashboardId": 7, "mode": "edit", "widgets": []}})
    events = runner.Events(runner.RunContext(request), asyncio.Queue())
    with pytest.raises(RunError, match="智能体执行超时"):
        await runner._execute(RunContext(request), events)
    assert flushed == [True]


async def test_proposal_repairs_progress_until_the_same_gap_repeats():
    from langchain_core.messages import ToolMessage

    session, _ = _session("repair-progress")
    name = "prepare_dashboard_proposal"
    for n, widget_id in enumerate(("first", "second", "third", "third")):
        text = _repairable(widget_id)
        result = ToolMessage(name=name, content=text, tool_call_id=str(n))
        response = session._tool_response(name, {"proposal": {"layout": [{"i": widget_id}]}}, result, text)
        assert response["error"]
        assert response["stop"] == (n == 3)
