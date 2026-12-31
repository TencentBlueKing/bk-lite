"""画布提案投递后的收口、停止信号和兜底回复脱敏。"""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from langchain_core.messages import ToolMessage

from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest
from apps.opspilot.metis.llm.common.tool_failure import is_repairable_tool_failure, is_terminal_tool_failure
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard.canvas_closeout import (
    canvas_delivery_notice,
    canvas_proposal_delivered,
    tool_result_requests_stop,
    user_facing_planned_notice,
)
from apps.opspilot.services.pi_tools import ToolSession


def _tool(name, result):
    tool = MagicMock()
    tool.name = name
    tool.metadata = {}
    tool.ainvoke = AsyncMock(return_value=result)
    tool.invoke = MagicMock(return_value=result)
    return tool


def _delivered(prepare):
    surface = "screen" if prepare == "prepare_screen_proposal" else "dashboard"
    return json.dumps(
        {
            "success": True,
            "data": {
                "ok": True,
                "action": "stop",
                "delivered": True,
                "pageAction": {"name": f"{surface}_config_apply", "value": {"proposal": {"layout": [{"i": "hosts", "name": "主机总数"}]}}},
                "turn": {"delivered": True, "outcome": "prepared"},
            },
        },
        ensure_ascii=False,
    )


def _already_delivered():
    return json.dumps(
        {
            "success": False,
            "error": "这一次请求已经送过页面动作，不要再次投递。回复只能说明没有写入和原因。",
            "data": {"ok": False, "reason": "already_delivered", "action": "stop"},
            "_next_step_hint": "这一次请求已经送过页面动作，不要再次投递。不要调用方案工具。",
        },
        ensure_ascii=False,
    )


def _session(*, extra=None, tools=None):
    request = BasicLLMRequest(
        user_message="帮我搭建一个告警监控仪表盘",
        extra_config=extra or {"dashboard_canvas": {"dashboardId": "7", "mode": "edit", "widgets": []}},
        thread_id="thread-canvas-closeout",
        user_id="u1",
    )
    events = []

    async def emit(name, value):
        events.append((name, value))

    session = ToolSession(request, emit)
    session._loop = asyncio.get_running_loop()
    session.workspace = SimpleNamespace(
        offload=lambda call_id, content, limit, *, query=False: content if len(str(content)) <= 800 else str(content)[:800],
        result_path=lambda *_: None,
        sandbox=SimpleNamespace(_root=None),
    )
    for tool in tools or []:
        session._handlers[tool.name] = tool
    return session, events


def test_delivered_proposal_is_recognized_and_notice_stays_honest():
    prepare = "prepare_dashboard_proposal"
    message = ToolMessage(content=_delivered(prepare), name=prepare, tool_call_id="prepare-1")
    assert canvas_proposal_delivered([message]) is True
    notice = canvas_delivery_notice([message])
    assert "已交给当前页面" in notice
    assert "尚未确认应用" in notice
    assert "尚未保存" in notice
    assert "主机总数" in notice


def test_already_delivered_stop_is_limited_to_canvas_tools():
    assert tool_result_requests_stop(_already_delivered(), "prepare_dashboard_proposal") is True
    ordinary = json.dumps({"success": True, "action": "stop", "data": {"note": "业务字段"}}, ensure_ascii=False)
    assert tool_result_requests_stop(ordinary, "monitor_list_objects") is False


def test_canvas_notice_hides_raw_json_and_ordinary_failure_keeps_tool_name():
    dirty = json.dumps(
        {
            "success": False,
            "error": "组件字段不合法，已暂存其他合法组件，尚未送页面。",
            "data": {"ok": False, "reason": "unknown_field", "pending": [{"i": "alert_dist_card"}]},
            "_next_step_hint": "按 pending 改完再调用一次 prepare_dashboard_proposal。不要把这段提示给用户。",
        },
        ensure_ascii=False,
    )
    canvas = user_facing_planned_notice(dirty, delivered=False, canvas_related=True)
    assert "{" not in canvas
    assert "_next_step_hint" not in canvas
    assert "pending" not in canvas

    raw = '工具 monitor_list_objects 执行失败: {"error": "403 Forbidden"}'
    notice = user_facing_planned_notice(raw, delivered=False)
    assert "monitor_list_objects" in notice
    assert "403 Forbidden" in notice


def test_truncated_repairable_receipt_with_widget_403_is_not_a_permission_error():
    payload = {
        "success": False,
        "error": "组件字段不合法，已暂存其他合法组件，尚未送页面。",
        "data": {
            "ok": False,
            "reason": "unknown_field",
            "pending": [{"i": "403", "field": "selectedFields", "reason": "unknown_field", "allowedFields": ["value"], "detail": "x" * 900}],
            "failureClass": "repairable",
        },
    }
    dirty = json.dumps(payload, ensure_ascii=False)
    truncated = dirty[:800]
    assert len(dirty) > 800
    assert is_repairable_tool_failure(dirty) is True
    assert is_terminal_tool_failure(dirty) is False
    assert is_terminal_tool_failure(truncated) is False
    assert is_terminal_tool_failure('{"error": "403 Forbidden"}') is True


def test_ordinary_tool_action_stop_does_not_end_the_session():
    async def _run():
        stop_payload = json.dumps({"success": True, "action": "stop", "data": {"note": "业务字段"}}, ensure_ascii=False)
        session, _ = _session(
            extra={},
            tools=[_tool("monitor_list_objects", stop_payload), _tool("monitor_list_hosts", '{"success": true, "data": [{"id": "h1"}]}')],
        )
        first = await session._record_result(
            "monitor_list_objects",
            {},
            "obj-1",
            ToolMessage(content=stop_payload, name="monitor_list_objects", tool_call_id="obj-1"),
        )
        second = await session._record_result(
            "monitor_list_hosts",
            {},
            "host-1",
            ToolMessage(content='{"success": true, "data": [{"id": "h1"}]}', name="monitor_list_hosts", tool_call_id="host-1"),
        )
        assert first["stop"] is False
        assert second["stop"] is False
        assert session.terminal is None

    asyncio.run(_run())


def test_canvas_stop_signal_ends_recovery_after_delivery():
    async def _run():
        prepare = "prepare_dashboard_proposal"
        session, _ = _session(tools=[_tool(prepare, _delivered(prepare))])
        session.business.replay = None
        session.business.interrupt_on = {}
        delivered = await session._record_result(
            prepare,
            {},
            "prepare-1",
            ToolMessage(content=_delivered(prepare), name=prepare, tool_call_id="prepare-1"),
        )
        stopped = await session._call(prepare, {}, "prepare-2")
        notice = session.finalize_answer("还可以继续查主机。")
        assert delivered["error"] is False
        assert delivered["stop"] is False
        assert canvas_proposal_delivered(session.messages) is True
        assert stopped["stop"] is False
        assert session.terminal is None
        assert "没有写入画布" not in notice
        assert "尚未确认应用" in notice
        assert "尚未保存" in notice
        assert "主机总数" in notice
        assert notice == session._canvas_notice
        assert "还可以继续查主机。" not in notice

    asyncio.run(_run())


def test_pure_canvas_closeout_ignores_analysis_lookup_tools():
    async def _run():
        prepare = "prepare_dashboard_proposal"
        search = '{"success": true, "data": {"sources": [{"id": 18, "name": "CMDB"}]}}'
        session, _ = _session(
            tools=[_tool("search_data_sources", search), _tool(prepare, _delivered(prepare))],
        )
        session.business.replay = None
        session.business.interrupt_on = {}
        looked_up = await session._call("search_data_sources", {}, "search-1")
        delivered = await session._record_result(
            prepare,
            {},
            "prepare-1",
            ToolMessage(content=_delivered(prepare), name=prepare, tool_call_id="prepare-1"),
        )
        notice = session.finalize_answer("方案已经配好，可以保存。")
        assert looked_up["error"] is False
        assert delivered["stop"] is False
        assert notice == session._canvas_notice
        assert "尚未确认应用" in notice
        assert "方案已经配好，可以保存。" not in notice

    asyncio.run(_run())


def test_independent_tool_before_canvas_keeps_both_answers():
    async def _run():
        prepare = "prepare_dashboard_proposal"
        hosts = '{"success": true, "data": [{"id": "host-a"}]}'
        session, _ = _session(tools=[_tool("monitor_list_hosts", hosts), _tool(prepare, _delivered(prepare))])
        session.business.replay = None
        session.business.interrupt_on = {}
        listed = await session._call("monitor_list_hosts", {}, "host-1")
        delivered = await session._record_result(
            prepare,
            {},
            "prepare-1",
            ToolMessage(content=_delivered(prepare), name=prepare, tool_call_id="prepare-1"),
        )
        notice = session.finalize_answer("主机 host-a 当前在线。")
        assert listed["error"] is False
        assert delivered["stop"] is False
        assert "尚未确认应用" in notice
        assert "主机 host-a 当前在线。" in notice

    asyncio.run(_run())


def test_later_independent_tool_continues_after_canvas_delivery():
    async def _run():
        prepare = "prepare_dashboard_proposal"
        hosts = '{"success": true, "data": [{"id": "h1"}]}'
        session, _ = _session(tools=[_tool(prepare, _delivered(prepare)), _tool("monitor_list_hosts", hosts)])
        session.business.replay = None
        session.business.interrupt_on = {}
        delivered = await session._record_result(
            prepare,
            {},
            "prepare-1",
            ToolMessage(content=_delivered(prepare), name=prepare, tool_call_id="prepare-1"),
        )
        continued = await session._call("monitor_list_hosts", {}, "host-1")
        assert delivered["stop"] is False
        assert continued["stop"] is False
        assert continued["error"] is False
        assert session.terminal is None
        notice = session.finalize_answer("主机 host-a 当前在线。")
        assert "主机总数" in notice
        assert "尚未确认应用" in notice
        assert "尚未保存" in notice
        assert "主机 host-a 当前在线。" in notice

    asyncio.run(_run())


def test_later_independent_failure_is_not_swallowed_by_prior_delivery():
    async def _run():
        prepare = "prepare_dashboard_proposal"
        host_fail = json.dumps({"success": False, "error": "主机查询失败"}, ensure_ascii=False)
        session, _ = _session(tools=[_tool(prepare, _delivered(prepare)), _tool("monitor_list_hosts", host_fail)])
        session.business.replay = None
        session.business.interrupt_on = {}
        delivered = await session._record_result(
            prepare,
            {},
            "prepare-1",
            ToolMessage(content=_delivered(prepare), name=prepare, tool_call_id="prepare-1"),
        )
        failed = await session._call("monitor_list_hosts", {}, "host-1")
        assert delivered["stop"] is False
        assert failed["error"] is True
        assert failed["stop"] is False
        assert session.terminal is None
        notice = session.finalize_answer("主机查询失败，请稍后重试。")
        assert "尚未确认应用" in notice
        assert "尚未保存" in notice
        assert "主机查询失败，请稍后重试。" in notice

    asyncio.run(_run())


def test_canvas_repairable_failure_ignores_unrelated_argument_changes():
    async def _run():
        prepare = "prepare_dashboard_proposal"
        receipt = json.dumps(
            {
                "success": False,
                "error": "组件字段不合法，已暂存其他合法组件，尚未送页面。",
                "data": {
                    "ok": False,
                    "failureClass": "repairable",
                    "reason": "unknown_field",
                    "pending": [{"i": "d", "field": "selectedFields", "reason": "unknown_field"}],
                },
            },
            ensure_ascii=False,
        )
        session, _ = _session(tools=[_tool(prepare, receipt)])
        first = await session._record_result(
            prepare,
            {"proposal": {"layout": [{"i": "d", "x": 0, "color": "red"}]}},
            "prepare-1",
            ToolMessage(content=receipt, name=prepare, tool_call_id="prepare-1"),
        )
        second = await session._record_result(
            prepare,
            {"proposal": {"layout": [{"i": "d", "x": 8, "color": "blue"}]}},
            "prepare-2",
            ToolMessage(content=receipt, name=prepare, tool_call_id="prepare-2"),
        )
        assert first["stop"] is False
        assert second["stop"] is True
        assert session.terminal_failed is True
        assert session.terminal == "相同工具调用重复失败，已停止执行。"

    asyncio.run(_run())


def test_invoke_failure_keeps_the_tool_name():
    async def _run():
        tool = _tool("monitor_list_objects", "unused")
        tool.ainvoke = AsyncMock(side_effect=RuntimeError("boom"))
        session, _ = _session(extra={}, tools=[tool])
        session.business.replay = None
        session.business.interrupt_on = {}
        result = await session._call("monitor_list_objects", {}, "obj-1")
        assert result["error"] is True
        assert "monitor_list_objects" in result["content"]

    asyncio.run(_run())


def test_canvas_receipt_is_not_offloaded_away_from_page_action():
    async def _run():
        prepare = "prepare_dashboard_proposal"
        payload = _delivered(prepare) + (" " * 900)
        session, _ = _session(tools=[_tool(prepare, payload)])
        result = await session._record_result(
            prepare,
            {},
            "prepare-1",
            ToolMessage(content=payload, name=prepare, tool_call_id="prepare-1"),
        )
        assert "pageAction" in result["content"]
        assert canvas_proposal_delivered(session.messages) is True

    asyncio.run(_run())
