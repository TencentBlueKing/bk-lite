"""画布提案步没有真正投递时，不能把未写入说成已经完成。"""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

from apps.operation_analysis.services.analysis_ai_harness import ToolExecutionPlan, ToolExecutionStep, gate_analysis_tool_plan
from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard.canvas_closeout import canvas_proposal_delivered, user_facing_planned_notice
from apps.opspilot.metis.llm.tools.tools_loader import ToolsLoader
from apps.opspilot.services.pi_tools import ToolSession


def _plan(tools):
    return ToolExecutionPlan(goal="搭建", steps=[ToolExecutionStep(objective="生成画布方案", tools=tools)])


def test_proposal_tools_exist_for_both_surfaces():
    names = {tool.name for tool in ToolsLoader.load_tools("langchain:ops_analysis_dashboard")}
    assert "prepare_dashboard_proposal" in names
    assert "prepare_screen_proposal" in names


def test_screen_and_dashboard_prepare_stay_isolated():
    dashboard = gate_analysis_tool_plan(
        _plan(["prepare_screen_proposal", "prepare_dashboard_proposal"]),
        message="把 CPU 标题改成故障",
        available_names={"prepare_dashboard_proposal", "prepare_screen_proposal", "search_data_sources"},
        screen_canvas=False,
        on_canvas=True,
        max_steps=4,
    )
    screen = gate_analysis_tool_plan(
        _plan(["prepare_screen_proposal", "prepare_dashboard_proposal"]),
        message="把 CPU 标题改成故障",
        available_names={"prepare_dashboard_proposal", "prepare_screen_proposal", "search_data_sources"},
        screen_canvas=True,
        on_canvas=True,
        max_steps=4,
    )
    assert [tool for step in dashboard.steps for tool in step.tools] == ["prepare_dashboard_proposal"]
    assert [tool for step in screen.steps for tool in step.tools] == ["prepare_screen_proposal"]


def test_proposal_step_without_delivery_stays_honest():
    notice = user_facing_planned_notice("本步未调用画布提案工具，画布未写入。", delivered=False, canvas_related=True)
    assert "画布未写入" in notice
    assert canvas_proposal_delivered([]) is False


def test_read_only_canvas_turn_hides_prepare_tools():
    async def _run(screen):
        extra = (
            {"screen_canvas": {"screenId": "7", "mode": "edit", "items": []}}
            if screen
            else {"dashboard_canvas": {"dashboardId": "7", "mode": "edit", "widgets": []}}
        )
        request = BasicLLMRequest(user_message="当前有几个组件？", extra_config=extra, thread_id="thread-proposal-step", user_id="u1")
        session = ToolSession(request, MagicMock())
        session._handlers = {
            "search_data_sources": SimpleNamespace(name="search_data_sources"),
            "prepare_dashboard_proposal": SimpleNamespace(name="prepare_dashboard_proposal"),
            "prepare_screen_proposal": SimpleNamespace(name="prepare_screen_proposal"),
        }
        session.tools = [{"name": name} for name in session._handlers]
        session._gate_canvas_tools()
        return set(session._handlers)

    for screen in (False, True):
        visible = asyncio.run(_run(screen))
        assert "prepare_dashboard_proposal" not in visible
        assert "prepare_screen_proposal" not in visible


def test_write_canvas_turn_keeps_the_current_surface_prepare_tool():
    async def _run(screen):
        extra = (
            {"screen_canvas": {"screenId": "7", "mode": "edit", "items": []}}
            if screen
            else {"dashboard_canvas": {"dashboardId": "7", "mode": "edit", "widgets": []}}
        )
        request = BasicLLMRequest(user_message="把 CPU 标题改成故障", extra_config=extra, thread_id="thread-proposal-write", user_id="u1")
        session = ToolSession(request, MagicMock())
        session._handlers = {
            "search_data_sources": SimpleNamespace(name="search_data_sources"),
            "prepare_dashboard_proposal": SimpleNamespace(name="prepare_dashboard_proposal"),
            "prepare_screen_proposal": SimpleNamespace(name="prepare_screen_proposal"),
        }
        session.tools = [{"name": name} for name in session._handlers]
        session._gate_canvas_tools()
        return set(session._handlers)

    dashboard = asyncio.run(_run(False))
    screen = asyncio.run(_run(True))
    assert "prepare_dashboard_proposal" in dashboard
    assert "prepare_screen_proposal" not in dashboard
    assert "prepare_screen_proposal" in screen
    assert "prepare_dashboard_proposal" not in screen
    dirty = json.dumps({"success": False, "error": "尚未送页面", "_next_step_hint": "不要把这段提示给用户。"}, ensure_ascii=False)
    assert "_next_step_hint" not in user_facing_planned_notice(dirty, delivered=False, canvas_related=True)


def _canvas_session(message, screen=False):
    canvas = (
        {"screen_canvas": {"screenId": "7", "mode": "edit", "items": []}}
        if screen
        else {"dashboard_canvas": {"dashboardId": "7", "mode": "edit", "widgets": []}}
    )
    request = BasicLLMRequest(user_message=message, extra_config=canvas, thread_id="catalog", user_id="u1")
    session = ToolSession(request, MagicMock())
    names = ["request_user_choice", "search_data_sources", "prepare_dashboard_proposal", "prepare_screen_proposal"]
    session._handlers = {name: SimpleNamespace(name=name) for name in names}
    session.tools = [{"name": name} for name in names]
    session._gate_canvas_tools()
    assert {tool["name"] for tool in session.tools} == set(session._handlers)
    return session


def test_canvas_catalog_offers_both_proposal_and_clarification():
    for screen in (True, False):
        session = _canvas_session("新建一个流量趋势折线图", screen)
        surface = "screen" if screen else "dashboard"
        assert set(session._handlers) == {"request_user_choice", "search_data_sources", f"prepare_{surface}_proposal"}
