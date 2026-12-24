from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

pytestmark = pytest.mark.unit


def _make_node(skill_capabilities: list[str], execution_id: str | None = None):
    """直接构造一个 BusinessTools 风格的 stub,只塞 _extra_config 和 capability 集合。

    BusinessTools.__init__ 很重(建 LLM/工具),这里走 minimal 路径:
    走 BusinessTools.__new__ 跳过 __init__,只装 _emit_report_event 用得到的属性。
    """
    from types import SimpleNamespace

    from apps.opspilot.services.pi_tools import BusinessTools

    node = BusinessTools.__new__(BusinessTools)
    node._skill_package_capabilities = set(skill_capabilities)
    node._extra_config = SimpleNamespace(
        matched_skill_packages=[],
        execution_id=execution_id,
    )
    return node


def test_session_does_not_expose_internal_repair_workflow_tools():
    node = _make_node(skill_capabilities=["config_analysis_report", "repair_diff_report"])
    node.tools = []
    node.tools = []

    with patch.object(node, "_build_knowledge_retrieve_tool", return_value=None):
        tools = node.collect(object())

    names = {tool.name for tool in tools}
    assert "request_user_choice" not in names
    assert names.isdisjoint({"generate_repair_report", "report_config_diff"})


@pytest.mark.parametrize("capability", ["config_analysis_report", "repair_diff_report"])
def test_session_does_not_expose_repair_workflow_tools_for_single_capability(capability):
    node = _make_node(skill_capabilities=[capability])
    node.tools = []
    node.tools = []

    with patch.object(node, "_build_knowledge_retrieve_tool", return_value=None):
        tools = node.collect(object())

    names = {tool.name for tool in tools}
    assert "request_user_choice" not in names
    assert names.isdisjoint({"generate_repair_report", "report_config_diff"})


@pytest.mark.asyncio
async def test_pending_analysis_deterministically_runs_choice_then_repair_report():
    from langchain_core.messages import ToolMessage

    node = _make_node(skill_capabilities=["config_analysis_report", "repair_diff_report"])
    choice_tool = MagicMock()
    choice_tool.ainvoke = AsyncMock(return_value="用户回答: 按问题类别聚合。请继续执行。")
    choice_tool._request_choice_func = MagicMock()
    repair_tool = MagicMock()
    repair_tool.ainvoke = AsyncMock(return_value="已生成修复对比报告")
    messages = [
        ToolMessage(
            name="analyze_deployment_configurations",
            tool_call_id="analysis-1",
            content=(
                '{"cluster_name":"Kubernetes - 1","problematic":1,'
                '"issues_detail":[{"severity":"high","issue":"未配置资源限制","count":1,"workloads":["api"]}],'
                '"_deployments_full":[{"name":"api","namespace":"default","issues":["未配置资源限制"]}]}'
            ),
        )
    ]

    with (
        patch.object(node, "_build_choice_tool", return_value=choice_tool),
        patch.object(node, "_build_bulk_repair_tool", return_value=repair_tool) as build_repair,
    ):
        handled = await node._run_pending_k8s_repair_workflow(messages, {"configurable": {"execution_id": "exec-1"}}, output_messages=[])

    assert handled is True
    choice_tool.ainvoke.assert_not_awaited()
    build_repair.assert_not_called()


def test_find_pending_analysis_ignores_dangling_choice_tool_call():
    """调用上限留下未完成的 request_user_choice AI tool_call 时，仍应进入确定性修复闭环。"""
    from langchain_core.messages import AIMessage, ToolMessage

    from apps.opspilot.metis.llm.chain.report_renderers.k8s import find_pending_k8s_analysis_choice

    messages = [
        ToolMessage(
            name="analyze_deployment_configurations",
            tool_call_id="analysis-dangling",
            content=(
                '{"cluster_name":"Kubernetes - 2","problematic":60,"issues_detail":[{"severity":"high","issue":"缺探针","count":59,"workloads":[]}]}'
            ),
        ),
        AIMessage(
            content="issues_detail 被截断了",
            tool_calls=[
                {
                    "name": "request_user_choice",
                    "args": {"question": "请选择命名空间"},
                    "id": "choice-dangling",
                    "type": "tool_call",
                }
            ],
        ),
    ]
    pending = find_pending_k8s_analysis_choice(messages)
    assert pending is not None
    assert pending["problematic"] == 60


@pytest.mark.asyncio
async def test_pending_repair_writes_markers_so_second_pass_is_noop():
    from langchain_core.messages import ToolMessage

    node = _make_node(skill_capabilities=["config_analysis_report", "repair_diff_report"])
    choice_tool = MagicMock()
    choice_tool.ainvoke = AsyncMock(return_value="用户回答: 全部一次性展示。请继续。")
    choice_tool._request_choice_func = MagicMock()
    repair_tool = MagicMock()
    repair_tool.ainvoke = AsyncMock(return_value='{"message":"ok","items":[]}')
    messages = [
        ToolMessage(
            name="analyze_deployment_configurations",
            tool_call_id="analysis-markers",
            content=(
                '{"cluster_name":"Kubernetes - 2","problematic":1,'
                '"issues_detail":[{"severity":"high","issue":"缺探针","count":1,"workloads":["api"]}],'
                '"_deployments_full":[{"name":"api","namespace":"default","issues":["缺探针"]}]}'
            ),
        )
    ]
    output = []

    with (
        patch.object(node, "_build_choice_tool", return_value=choice_tool),
        patch.object(node, "_build_bulk_repair_tool", return_value=repair_tool),
    ):
        first = await node._run_pending_k8s_repair_workflow(
            messages,
            {"configurable": {"execution_id": "exec-markers", "thread_id": "markers"}},
            output_messages=output,
        )
        second = await node._run_pending_k8s_repair_workflow(
            messages + output,
            {"configurable": {"execution_id": "exec-markers", "thread_id": "markers"}},
            output_messages=output,
        )

    assert first is True
    assert second is False
    assert {getattr(message, "name", None) for message in output if getattr(message, "type", "") == "tool"} == {"request_user_choice"}
    assert any("请选择修复展示方式" in str(getattr(message, "content", "")) for message in output)
    choice_tool.ainvoke.assert_not_awaited()


@pytest.mark.asyncio
async def test_pending_analysis_uses_full_details_from_runnable_config_cache():
    from langchain_core.messages import ToolMessage

    node = _make_node(skill_capabilities=["config_analysis_report", "repair_diff_report"])
    choice_tool = MagicMock()
    choice_tool.ainvoke = AsyncMock(return_value="全部一次性展示")
    choice_tool._request_choice_func = MagicMock()
    repair_tool = MagicMock()
    repair_tool.ainvoke = AsyncMock(return_value="已生成修复对比报告")
    deployments = [{"name": "api", "namespace": "default", "issues": ["未配置资源限制"]}]
    messages = [
        ToolMessage(
            name="analyze_deployment_configurations",
            tool_call_id="analysis-large",
            content=(
                '{"cluster_name":"Kubernetes - 1","problematic":1,'
                '"issues_detail":[{"severity":"high","issue":"未配置资源限制",'
                '"count":1,"workloads":["api"]}]}'
            ),
        )
    ]
    config = {"configurable": {"execution_id": "exec-large"}}

    with (
        patch(
            "apps.opspilot.metis.llm.chain.repair_report.take_k8s_analysis_details",
            return_value=deployments,
        ),
        patch.object(node, "_build_choice_tool", return_value=choice_tool),
        patch.object(node, "_build_bulk_repair_tool", return_value=repair_tool) as build_repair,
    ):
        handled = await node._run_pending_k8s_repair_workflow(messages, config)

    assert handled is True
    build_repair.assert_not_called()


@pytest.mark.asyncio
async def test_completed_choice_deterministically_continues_to_repair_report():
    """下一轮命中修复展示标记时直接生成报告，不再提问。"""
    from types import SimpleNamespace

    node = _make_node(skill_capabilities=["config_analysis_report", "repair_diff_report"])
    choice_tool = MagicMock()
    choice_tool.ainvoke = AsyncMock()
    repair_tool = MagicMock()
    repair_tool.ainvoke = AsyncMock(return_value='{"items":[{"name":"api"}]}')
    graph_request = SimpleNamespace(
        user_message="按工作负载聚合",
        extra_config={
            "pending_question": {
                "kind": "k8s_repair_mode",
                "k8s_analysis": {
                    "deployments": [{"name": "api", "namespace": "prod", "issues": ["未配置存活探针"]}],
                    "cluster_name": "Kubernetes - 2",
                    "problematic": 60,
                },
            }
        },
    )

    with (
        patch.object(node, "_build_bulk_repair_tool", return_value=repair_tool),
        patch.object(node, "_aemit_report_event", new=AsyncMock()),
    ):
        handled = await node._run_pending_k8s_repair_workflow(
            [],
            {"configurable": {"execution_id": "exec-choice-complete", "graph_request": graph_request}},
        )

    assert handled is True
    choice_tool.ainvoke.assert_not_awaited()
    repair_tool.ainvoke.assert_awaited_once()
    assert repair_tool.ainvoke.await_args.args[0]["group_by"] == "target"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("choice", "expected_type", "expected_target_labels"),
    [
        ("全部一次性展示", "All", {"全部（60 个目标）"}),
        ("按空间聚合", "Scope", {"production（30 个目标）", "staging（30 个目标）"}),
        ("按风险等级聚合", "Severity", {"高危（60 个目标）"}),
    ],
)
async def test_sixty_object_choice_emits_one_repair_diff_event_from_full_cache(
    choice,
    expected_type,
    expected_target_labels,
):
    """60 对象选择完成后必须从完整缓存生成且只推送一张修复对比卡。"""
    from langchain_core.messages import AIMessage, ToolMessage

    from apps.opspilot.utils.pending_question import store_k8s_analysis_details

    execution_id = f"exec-sixty-repair-event-{expected_type.lower()}"
    deployments = [
        {
            "name": f"scan-fixture-{index:03d}",
            "namespace": "production" if index % 2 else "staging",
            "issues": [f"未设置资源限制-{issue_index}" for issue_index in range(5)],
            "config_analysis": {},
        }
        for index in range(60)
    ]
    store_k8s_analysis_details(execution_id, deployments)
    node = _make_node(skill_capabilities=["config_analysis_report", "repair_diff_report"])
    messages = [
        ToolMessage(
            name="analyze_deployment_configurations",
            tool_call_id="analysis-sixty",
            content=(
                '{"cluster_name":"Kubernetes - 2","problematic":60,'
                '"issues_detail":[{"severity":"high","issue":"未设置资源限制",'
                '"count":60,"workloads":["scan-fixture-001 (production)"]}]}'
            ),
        ),
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "request_user_choice",
                    "args": {"question": "请选择修复展示方式"},
                    "id": "choice-sixty",
                    "type": "tool_call",
                }
            ],
        ),
        ToolMessage(
            name="request_user_choice",
            tool_call_id="choice-sixty",
            content=f"用户回答: {choice}。请根据用户的回答继续执行下一步操作，不要停止。",
        ),
    ]

    async def _pipeline(_, config):
        return await node._run_pending_k8s_repair_workflow(messages, config)

    from types import SimpleNamespace

    graph_request = SimpleNamespace(
        user_message=choice,
        extra_config={
            "pending_question": {
                "kind": "k8s_repair_mode",
                "k8s_analysis": {
                    "deployments": deployments,
                    "cluster_name": "Kubernetes - 2",
                    "problematic": 60,
                },
            }
        },
    )
    report_events = []
    download_events = []

    async def emit(name, data):
        if name == "repair_diff_report":
            report_events.append(data)
        if name == "report_file_download":
            download_events.append(data)

    await _pipeline({}, {"configurable": {"execution_id": execution_id, "graph_request": graph_request, "pi_emit": emit}})
    assert len(report_events) == 1
    assert len(download_events) == 1
    assert download_events[0]["filename"].endswith(".docx")
    assert download_events[0]["content_base64"]
    assert {item["workload_type"] for item in report_events[0]["items"]} == {expected_type}
    assert {item["workload_name"] for item in report_events[0]["items"]} == expected_target_labels


@pytest.mark.asyncio
async def test_slow_docx_generation_still_emits_download_for_severity_choice():
    """下载报告是双 capability 闭环必达结果，不能因固定 5 秒阈值静默丢失。"""
    import time

    from langchain_core.messages import AIMessage, ToolMessage

    from apps.opspilot.utils.pending_question import store_k8s_analysis_details

    execution_id = "exec-slow-severity-download"
    store_k8s_analysis_details(
        execution_id,
        [{"name": "api", "namespace": "production", "issues": ["未设置资源限制"]}],
    )
    node = _make_node(skill_capabilities=["config_analysis_report", "repair_diff_report"])
    messages = [
        ToolMessage(
            name="analyze_deployment_configurations",
            tool_call_id="analysis-slow-download",
            content=(
                '{"cluster_name":"Kubernetes - 2","problematic":1,'
                '"issues_detail":[{"severity":"high","issue":"未设置资源限制",'
                '"count":1,"workloads":["api (production)"]}]}'
            ),
        ),
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "request_user_choice",
                    "args": {"question": "请选择修复展示方式"},
                    "id": "choice-slow-download",
                    "type": "tool_call",
                }
            ],
        ),
        ToolMessage(
            name="request_user_choice",
            tool_call_id="choice-slow-download",
            content="用户回答: 按风险等级聚合。请继续。",
        ),
    ]

    def _slow_generate_docx(_):
        time.sleep(5.1)
        return b"docx"

    async def _pipeline(_, config):
        return await node._run_pending_k8s_repair_workflow(messages, config)

    from types import SimpleNamespace

    graph_request = SimpleNamespace(
        user_message="按风险等级聚合",
        extra_config={
            "pending_question": {
                "kind": "k8s_repair_mode",
                "k8s_analysis": {
                    "deployments": [{"name": "api", "namespace": "production", "issues": ["未设置资源限制"]}],
                    "cluster_name": "Kubernetes - 2",
                    "problematic": 1,
                },
            }
        },
    )
    event_names = []
    with patch(
        "apps.opspilot.metis.llm.tools.kubernetes.report_generator.generate_k8s_report_docx",
        side_effect=_slow_generate_docx,
    ):

        async def emit(name, data):
            event_names.append(name)

        await _pipeline({}, {"configurable": {"execution_id": execution_id, "graph_request": graph_request, "pi_emit": emit}})
    assert "repair_diff_report" in event_names
    assert "report_file_download" in event_names


@pytest.mark.asyncio
async def test_pending_analysis_does_not_run_workflow_for_single_capability():
    node = _make_node(skill_capabilities=["config_analysis_report"])

    handled = await node._run_pending_k8s_repair_workflow([], {"configurable": {}})

    assert handled is False
