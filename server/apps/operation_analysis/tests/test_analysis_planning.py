"""固定用户输入，重放不同模型计划，验证最终对执行器可见的工具。"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from langchain_core.messages import AIMessage

from apps.operation_analysis.services.analysis_ai_harness import (
    ToolExecutionPlan,
    ToolExecutionStep,
    ainvoke_with_sampling,
    classify_analysis_turn,
    ensure_dashboard_prepare_follows_search,
)
from apps.opspilot.services.skill_channel_chat_service import _remember_dashboard_canvas, _remember_screen_canvas

SEARCH = "search_data_sources"
DASHBOARD = "prepare_dashboard_proposal"
SCREEN = "prepare_screen_proposal"
ASK = "request_user_choice"
ORIGIN = "resolve_dashboard_data_origin"
ANALYSIS = (SEARCH, DASHBOARD, SCREEN, ASK, ORIGIN)


def _answer(*steps):
    payload = {"steps": [{"objective": "模型给出的步骤", "tools": names} for names in steps]}
    return AIMessage(content=json.dumps(payload, ensure_ascii=False))


async def _replay(message, *steps, names=ANALYSIS, extra=None, max_steps=4):
    extra = extra or {}
    screen = isinstance(extra.get("screen_canvas"), dict)
    plan = ToolExecutionPlan(
        goal="本轮",
        steps=[ToolExecutionStep(objective="模型给出的步骤", tools=list(item)) for item in steps],
    )
    config = {
        "configurable": {
            "graph_request": SimpleNamespace(extra_config=extra, user_message=message),
            "user_message": message,
            "extra_config": extra,
        }
    }
    gated = ensure_dashboard_prepare_follows_search(
        plan,
        set(names),
        max_steps=max_steps,
        user_message=message,
        screen_canvas=screen,
        on_canvas=screen or isinstance(extra.get("dashboard_canvas"), dict),
        config=config,
    )
    return [step.tools for step in gated.steps]


@pytest.mark.parametrize(
    "message",
    [
        "当前仪表盘有几个组件？",
        "不要改标题，只告诉我当前标题是什么",
        "大屏背景怎么改？先别动",
        "不要创建仪表盘",
        "这个图表的标题是什么？",
        "不要删除 CPU 组件",
        "能不能告诉我如何设置大屏背景",
        "不要新增一个 MySQL 数据源",
        "不要改，先解释一下当前筛选",
        "不要创建仪表盘",
        "不要创建仪表盘，只看数据源目录",
    ],
)
async def test_read_only_does_not_prepare_a_canvas_or_acquire_a_source(message):
    assert classify_analysis_turn(message) == "read_only"
    assert await _replay(message, [SEARCH], [DASHBOARD, ORIGIN]) == [[SEARCH]]


@pytest.mark.parametrize("message", ["帮我导出这张仪表盘", "生成一份报表", "做一张网络拓扑", "创建报表给我看看", "做一份报表"])
async def test_unsupported_request_does_not_prepare_a_canvas(message):
    assert classify_analysis_turn(message) == "unsupported"
    assert await _replay(message, [SCREEN, ORIGIN]) == []
    assert await _replay(message, [SEARCH], [DASHBOARD]) == []


@pytest.mark.parametrize("message", ["把 CPU 标题改成故障", "把高度改成20", "只改标题为故障，不要修改数据源", "把主机改成柱状图", "把筛选改成今天"])
@pytest.mark.parametrize("canvas,expected", [({"dashboard_canvas": {"dashboardId": 7}}, DASHBOARD), ({"screen_canvas": {"screenId": 7}}, SCREEN)])
async def test_simple_edit_plan_is_independent_of_candidate(message, canvas, expected):
    for candidate in ([], [[SEARCH]], [[DASHBOARD]], [[SCREEN]], [[SEARCH, SCREEN, DASHBOARD]]):
        assert await _replay(message, *candidate, extra=canvas) == [[expected]]


async def test_new_chart_is_a_build_and_can_search_before_prepare():
    assert classify_analysis_turn("新建一个 CPU 折线图") == "build"
    canvas = {"dashboard_canvas": {"dashboardId": 7}}
    assert await _replay("新建一个 CPU 折线图", [SEARCH], extra=canvas) == [[SEARCH], [DASHBOARD]]


async def test_screen_write_steps_include_the_capability_tool():
    capability = "describe_screen_capability"
    names = (*ANALYSIS, capability)
    canvas = {"screen_canvas": {"screenId": 7}}
    settled = await _replay("把 CPU 标题改成故障", [SEARCH, ASK], [SCREEN], extra=canvas, names=names)
    assert capability in settled[-1] and SCREEN in settled[-1]
    built = await _replay("新建一个 CPU 折线图", [SEARCH], extra=canvas, names=names)
    assert SEARCH in built[0]
    assert capability not in built[0]
    assert capability in built[-1] and SCREEN in built[-1]
    redesigned = await _replay("重新设计这张大屏", [SEARCH], extra=canvas, names=names)
    assert capability in redesigned[-1] and SCREEN in redesigned[-1]
    dashboard = {"dashboard_canvas": {"dashboardId": 7}}
    dashboard_capability = "describe_dashboard_capability"
    dashboard_names = (*ANALYSIS, capability, dashboard_capability, "describe_datasource_capability")
    dashboard_steps = await _replay("把 CPU 标题改成故障", [SEARCH, ASK], extra=dashboard, names=dashboard_names)
    assert dashboard_capability in dashboard_steps[-1] and DASHBOARD in dashboard_steps[-1]
    assert capability not in dashboard_steps[-1]
    screen_steps = await _replay("把 CPU 标题改成故障", [SEARCH, ASK], [SCREEN], extra=canvas, names=dashboard_names)
    assert capability in screen_steps[-1] and SCREEN in screen_steps[-1]
    assert dashboard_capability not in screen_steps[-1]


@pytest.mark.parametrize(
    "surface,canvas_id,label,rows_key,compact_key,prepare",
    [("dashboard", 109, "仪表盘", "layout", "widgets", DASHBOARD), ("screen", 47, "大屏", "items", "items", SCREEN)],
)
async def test_page_context_ingest_and_planner_keep_the_current_surface(surface, canvas_id, label, rows_key, compact_key, prepare):
    """完整编辑态或仅有短名单时，两个采集器也只能识别当前画布。"""
    identity = {f"{surface}Id": canvas_id, "mode": "edit", "canvasRevision": 1, "sessionEpoch": "epoch", "requestTurn": 1}
    compact = {**identity, compact_key: []}
    capability = f"describe_{surface}_capability"
    other = "screen" if surface == "dashboard" else "dashboard"
    names = (*ANALYSIS, "describe_screen_capability", "describe_dashboard_capability")
    for full in (True, False):
        sections = [{"id": f"{surface}-canvas-targets", "content": json.dumps(compact)}]
        if full:
            sections.append({"id": f"{surface}-edit-state", "content": json.dumps({**identity, rows_key: []})})
        page = {"sections": sections}
        params = {}
        _remember_dashboard_canvas(params, page)
        _remember_screen_canvas(params, page)
        assert params[f"{surface}_canvas"][f"{surface}Id"] == canvas_id
        assert f"{other}_canvas" not in params, params
        steps = await _replay(f"帮我做一个 CMDB 模型概览{label}", [SEARCH], [capability], [prepare], extra=params, names=names)
        invoked = {tool for step in steps for tool in step}
        assert prepare in invoked and capability in invoked, (params, steps)
        assert f"prepare_{other}_proposal" not in invoked and f"describe_{other}_capability" not in invoked, (params, steps)
        assert "edit_state_too_long" not in params


async def test_settled_revise_collapses_to_the_current_canvas_tool():
    canvas = {"dashboard_canvas": {"dashboardId": 7}}
    assert await _replay("把 CPU 标题改成故障", [SEARCH, ASK], [SCREEN], extra=canvas) == [[DASHBOARD]]
    assert await _replay("柱状图开启叠加", [SEARCH, ASK], extra=canvas) == [[SEARCH, ASK], [DASHBOARD]]
    assert await _replay("把 CPU 和内存的标题都改成故障", [ASK], [DASHBOARD], extra=canvas) == [[ASK], [DASHBOARD]]


async def test_datasource_revision_can_still_search_before_prepare():
    canvas = {"dashboard_canvas": {"dashboardId": 7}}
    assert await _replay("把主机的数据源换成告警", [SEARCH], extra=canvas) == [[SEARCH], [DASHBOARD]]


async def test_choice_survives_a_full_plan():
    steps = await _replay("帮我搭建 CMDB 仪表盘", [SEARCH], [ASK], max_steps=2)
    assert steps == [[SEARCH], [ASK]]


async def test_missing_screen_tool_must_not_fall_back_to_dashboard():
    steps = await _replay("把标题改成故障", [DASHBOARD], names=(DASHBOARD,), extra={"screen_canvas": {"screenId": 7}})
    assert steps == []


async def test_unrelated_tool_plan_is_not_forced_to_ask_or_use_analysis():
    for names in (("search_logs", ASK), (*ANALYSIS, "search_logs")):
        assert await _replay("改一下", ["search_logs"], names=names) == [["search_logs"]]
        assert await _replay("把日志标题改成故障", ["search_logs"], names=names) == [["search_logs"]]


async def test_unlisted_chart_wording_keeps_the_planned_screen_prepare_tool():
    canvas = {"screen_canvas": {"screenId": 7, "selectedId": "pie"}}
    steps = await _replay("把这个图换一种更适合展示占比的形式", [SCREEN], extra=canvas)
    assert any(SCREEN in step for step in steps)
    blocked = await _replay("先别改", [SCREEN], extra=canvas)
    assert all(SCREEN not in step for step in blocked)


async def test_gateway_fallback_is_reused_during_real_planner_retry():
    primary = SimpleNamespace(ainvoke=AsyncMock(side_effect=RuntimeError("400 invalid temperature")))
    plain = SimpleNamespace(ainvoke=AsyncMock(side_effect=[AIMessage(content="not json"), _answer([SEARCH])]))
    fallback = Mock(return_value=plain)
    state = {"temperature": "lowered"}
    first = await ainvoke_with_sampling(primary, [], {}, fallback=fallback, state=state)
    second = await ainvoke_with_sampling(primary, [], {}, fallback=fallback, state=state)
    assert first.content == "not json"
    assert json.loads(second.content)["steps"][0]["tools"] == [SEARCH]
    assert primary.ainvoke.await_count == 1
    assert plain.ainvoke.await_count == 2
    assert fallback.call_count == 1
    assert state["temperature"] == "unchanged"
