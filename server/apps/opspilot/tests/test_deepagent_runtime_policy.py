import io
import json
import logging
import traceback
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import StructuredTool

from apps.core.logger import SafeLogException, opspilot_logger
from apps.opspilot.metis.llm.agent.tool_execution_planner import CompletedExecutionStep, ToolExecutionPlanner
from apps.opspilot.metis.llm.chain import node as planned_node
from apps.opspilot.metis.llm.chain.deepagent_assembly import DeepAgentAssemblyMixin
from apps.opspilot.metis.llm.chain.node import PLANNED_EXECUTION_RECURSION_LIMIT
from apps.opspilot.metis.llm.chain.planned_agent import create_planned_agent
from apps.opspilot.metis.llm.common.token_usage import TokenUsageAccumulator
from apps.opspilot.metis.llm.middleware.token_usage import TokenUsageTrackingMiddleware
from apps.opspilot.metis.llm.middleware.tool_runtime import AttachmentStepFinishMiddleware, SkillExecutionGuardMiddleware, ToolVisibilityMiddleware
from apps.opspilot.services.python_sandbox.result_backend import build_result_backend
from apps.opspilot.services.python_sandbox.runtime import PythonSandbox

_TOOL_SECRET_SENTINEL = "kubeconfig-hunter2-not-for-logs"


@contextmanager
def _capture_opspilot_formatted_logs():
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    opspilot_logger.addHandler(handler)
    try:
        yield output
    finally:
        opspilot_logger.removeHandler(handler)


pytestmark = pytest.mark.unit


def _tool(name, description=None):
    def _run():
        return name

    return StructuredTool.from_function(
        func=_run,
        name=name,
        description=description or f"{name} description",
    )


def _request(tools, messages=None):
    return ModelRequest(
        model=SimpleNamespace(),
        messages=messages or [HumanMessage(content="K8s Warning Failed on Pod/ns/pod-1")],
        system_prompt=None,
        tool_choice=None,
        tools=tools,
        response_format=None,
        state={},
        runtime=SimpleNamespace(),
        model_settings={},
    )


def test_skills_only_visibility_keeps_execute_when_fs_hidden():
    """回归：纯技能步必须把 execute 放进 always_visible。

    只从 hidden discard 不够——allow_unregistered_tools=False 时模型会看到 0 工具，
    只能空谈「需要域配置」而不会真正跑脚本。
    """
    execute = _tool("execute")
    read_file = _tool("read_file")
    write_todos = _tool("write_todos")
    middleware = ToolVisibilityMiddleware(
        business_tools=[],
        active_tools=[],
        always_visible_tools={"execute"},
        hidden_tools={"write_todos", "task"},
        allow_unregistered_tools=False,
    )
    visible = []

    def _handler(request):
        visible.append([tool.name for tool in request.tools])
        return ModelResponse(result=[AIMessage(content="ok")])

    middleware.wrap_model_call(_request([execute, read_file, write_todos]), _handler)
    assert visible == [["execute"]]


def test_visibility_wrap_tool_call_blocks_hidden_fs_tools():
    middleware = ToolVisibilityMiddleware(
        business_tools=[],
        active_tools=[],
        always_visible_tools={"execute"},
        hidden_tools={"write_todos", "task"},
        allow_unregistered_tools=False,
    )
    called = {"n": 0}

    def handler(req):
        called["n"] += 1
        return "EXECUTED"

    req = SimpleNamespace(tool_call={"name": "read_file", "args": {"file_path": "/skills/ad-domain-ops/SKILL.md"}, "id": "c1"})
    result = middleware.wrap_tool_call(req, handler)
    assert called["n"] == 0
    assert result.status == "error"
    assert "不可用" in result.content
    assert "[OPSPILOT_POLICY]" in result.content
    assert "execute 本步技能脚本" in result.content


def test_visibility_wrap_tool_call_blocks_unplanned_business_tool():
    list_pods = _tool("list_pods")
    middleware = ToolVisibilityMiddleware(
        business_tools=[list_pods],
        active_tools=[list_pods],
        always_visible_tools={"request_user_choice"},
        hidden_tools={"write_todos", "task", "execute"},
        allow_unregistered_tools=False,
    )
    called = {"n": 0}

    def handler(req):
        called["n"] += 1
        return "EXECUTED"

    req = SimpleNamespace(tool_call={"name": "delete_pod", "args": {}, "id": "c1"})
    result = middleware.wrap_tool_call(req, handler)
    assert called["n"] == 0
    assert result.status == "error"
    assert "[OPSPILOT_POLICY]" in result.content
    assert "业务工具" in result.content
    assert "execute `/skills/" not in result.content
    from apps.opspilot.metis.llm.agent.tool_execution_planner import is_tool_result_failure

    assert not is_tool_result_failure(result.content, result.status)


def test_skill_guard_blocks_read_file_and_strips_tools_after_fail_then_probe():
    execute = _tool("execute")
    read_file = _tool("read_file")
    guard = SkillExecutionGuardMiddleware(enabled=True)
    fail = ToolMessage(
        content="ldap timeout\n[OPSPILOT_SKILL_RESULT] 脚本失败。最多修正参数后重试 1 次。",
        tool_call_id="e1",
        name="execute",
    )
    probe = ToolMessage(
        content="[OPSPILOT_SKILL_RESULT] 禁止 read_file/ls/grep 扫技能包。",
        tool_call_id="r1",
        name="read_file",
        status="error",
    )
    called = {"n": 0}

    def handler(req):
        called["n"] += 1
        return "EXECUTED"

    blocked = guard.wrap_tool_call(
        SimpleNamespace(
            tool_call={"name": "read_file", "args": {"file_path": "SKILL.md"}, "id": "c2"},
            state={"messages": [fail]},
        ),
        handler,
    )
    assert called["n"] == 0
    assert "禁止 read_file" in blocked.content

    allowed = SkillExecutionGuardMiddleware(enabled=True, readable_skill_ids={"disk"})
    seen = {"n": 0}

    def allow_handler(req):
        seen["n"] += 1
        return "READ"

    result = allowed.wrap_tool_call(
        SimpleNamespace(
            tool_call={"name": "read_file", "args": {"file_path": "/skills/disk/references/rule.md"}, "id": "c3"},
            state={"messages": []},
        ),
        allow_handler,
    )
    assert seen["n"] == 1
    assert result == "READ"

    visible = []

    def model_handler(request):
        visible.append([tool.name for tool in request.tools])
        return ModelResponse(result=[AIMessage(content="ok")])

    guard.wrap_model_call(_request([execute, read_file], messages=[HumanMessage(content="查用户"), fail, probe]), model_handler)
    assert visible == [["read_file"]]


def test_skill_guard_allows_one_script_retry_after_failure():
    guard = SkillExecutionGuardMiddleware(enabled=True)
    fail = ToolMessage(
        content="timed out\n[OPSPILOT_SKILL_RESULT] 脚本失败。最多修正参数后重试 1 次。",
        tool_call_id="e1",
        name="execute",
    )
    called = {"n": 0}

    def handler(req):
        called["n"] += 1
        return "EXECUTED"

    retry = SimpleNamespace(
        tool_call={
            "name": "execute",
            "args": {"command": "python3 /skills/ad-domain-ops/scripts/ad_search.py --query '*' --attrs sAMAccountName"},
            "id": "e2",
        },
        state={"messages": [fail]},
    )
    assert guard.wrap_tool_call(retry, handler) == "EXECUTED"
    assert called["n"] == 1

    cat = SimpleNamespace(
        tool_call={"name": "execute", "args": {"command": "cat /skills/ad-domain-ops/SKILL.md"}, "id": "e3"},
        state={"messages": [fail]},
    )
    denied = guard.wrap_tool_call(cat, handler)
    assert called["n"] == 1
    assert "不要再用" in denied.content

    listing = SimpleNamespace(
        tool_call={"name": "execute", "args": {"command": "ls -la /skills/ad-domain-ops/scripts/"}, "id": "e4"},
        state={"messages": [fail]},
    )
    denied_ls = guard.wrap_tool_call(listing, handler)
    assert called["n"] == 1
    assert "不要再用" in denied_ls.content


def test_skill_guard_stops_immediately_on_auth_script_failure():
    """凭据失败与业务工具同一套分型：第一次 execute 后禁止再跑脚本。"""
    guard = SkillExecutionGuardMiddleware(enabled=True)
    fail = ToolMessage(
        content='{"ok":false,"error":"invalid credentials"}\n[OPSPILOT_SKILL_RESULT] 脚本失败。最多修正参数后重试 1 次。',
        tool_call_id="e1",
        name="execute",
    )
    called = {"n": 0}

    def handler(req):
        called["n"] += 1
        return "EXECUTED"

    retry = SimpleNamespace(
        tool_call={
            "name": "execute",
            "args": {"command": "python3 /skills/ad-domain-ops/scripts/ad_search.py --query '*' --attrs sAMAccountName"},
            "id": "e2",
        },
        state={"messages": [fail]},
    )
    denied = guard.wrap_tool_call(retry, handler)
    assert called["n"] == 0
    assert "不要再调用工具" in denied.content or "OPSPILOT_SKILL_STOP" in denied.content


def test_tool_exception_middleware_returns_error_tool_message():
    from apps.opspilot.metis.llm.middleware.tool_runtime import ToolExceptionAsResultMiddleware

    middleware = ToolExceptionAsResultMiddleware()

    def boom(_req):
        raise Exception("无法加载 Kubernetes 配置: Invalid base64-encoded string. 请检查 kubeconfig 配置内容或集群连接。")

    req = SimpleNamespace(tool_call={"name": "diagnose_kubernetes_pod_issues", "id": "c1", "args": {}})
    result = middleware.wrap_tool_call(req, boom)
    assert isinstance(result, ToolMessage)
    assert result.status == "error"
    assert result.tool_call_id == "c1"
    assert "无法加载 Kubernetes 配置" in result.content
    assert "Invalid base64" in result.content


def test_tool_timeout_middleware_returns_error_on_slow_sync_call():
    import time

    from apps.opspilot.metis.llm.middleware.tool_runtime import ToolTimeoutMiddleware

    middleware = ToolTimeoutMiddleware(timeout_seconds=0.05)

    def slow(_req):
        time.sleep(0.5)
        return ToolMessage(content="ok", tool_call_id="c1", name="slow_tool")

    req = SimpleNamespace(tool_call={"name": "slow_tool", "id": "c1", "args": {}})
    result = middleware.wrap_tool_call(req, slow)
    assert isinstance(result, ToolMessage)
    assert result.status == "error"
    assert result.tool_call_id == "c1"
    assert result.name == "slow_tool"
    assert "超时" in result.content


@pytest.mark.asyncio
async def test_tool_timeout_middleware_returns_error_on_slow_async_call():
    import asyncio

    from apps.opspilot.metis.llm.middleware.tool_runtime import ToolTimeoutMiddleware

    middleware = ToolTimeoutMiddleware(timeout_seconds=0.05)

    async def slow(_req):
        await asyncio.sleep(0.5)
        return ToolMessage(content="ok", tool_call_id="c2", name="slow_async")

    req = SimpleNamespace(tool_call={"name": "slow_async", "id": "c2", "args": {}})
    result = await middleware.awrap_tool_call(req, slow)
    assert isinstance(result, ToolMessage)
    assert result.status == "error"
    assert result.tool_call_id == "c2"
    assert "超时" in result.content


@pytest.mark.asyncio
async def test_tool_timeout_middleware_passes_through_fast_async_call():
    from apps.opspilot.metis.llm.middleware.tool_runtime import ToolTimeoutMiddleware

    middleware = ToolTimeoutMiddleware(timeout_seconds=2.0)

    async def fast(_req):
        return ToolMessage(content="done", tool_call_id="c3", name="fast_tool", status="success")

    req = SimpleNamespace(tool_call={"name": "fast_tool", "id": "c3", "args": {}})
    result = await middleware.awrap_tool_call(req, fast)
    assert isinstance(result, ToolMessage)
    assert result.content == "done"
    assert result.status == "success"


def test_tool_invoke_timeout_seconds_defaults_and_rejects_unlimited(monkeypatch):
    from apps.opspilot.metis.llm.middleware.tool_runtime import tool_invoke_timeout_seconds

    monkeypatch.delenv("TOOL_INVOKE_TIMEOUT", raising=False)
    assert tool_invoke_timeout_seconds() == 300.0
    monkeypatch.setenv("TOOL_INVOKE_TIMEOUT", "0")
    assert tool_invoke_timeout_seconds() == 300.0
    monkeypatch.setenv("TOOL_INVOKE_TIMEOUT", "120")
    assert tool_invoke_timeout_seconds() == 120.0


def test_tool_exception_middleware_logs_once_without_exception_payload(caplog):
    from apps.opspilot.metis.llm.middleware.tool_runtime import ToolExceptionAsResultMiddleware

    middleware = ToolExceptionAsResultMiddleware()
    original = TypeError(f"cannot pickle '_thread.lock' object {_TOOL_SECRET_SENTINEL}")

    def boom(_req):
        raise original

    req = SimpleNamespace(tool_call={"name": "resolve_k8s_target_from_alert", "id": "c1", "args": {}})
    caplog.set_level(logging.ERROR, logger="opspilot")
    with _capture_opspilot_formatted_logs() as output:
        result = middleware.wrap_tool_call(req, boom)
    rendered = output.getvalue()

    assert isinstance(result, ToolMessage)
    assert result.status == "error"
    assert result.tool_call_id == "c1"
    assert result.name == "resolve_k8s_target_from_alert"
    assert _TOOL_SECRET_SENTINEL in result.content
    owned = [
        rec
        for rec in caplog.records
        if rec.name == "opspilot"
        and rec.levelno == logging.ERROR
        and rec.exc_info
        and rec.msg == "event=agent_tool_failed failed_stage=tool_call error_type=%s tool_name=%s"
    ]
    assert len(owned) == 1
    rec = owned[0]
    assert rec.args == ("TypeError", "resolve_k8s_target_from_alert")
    message = rec.getMessage()
    assert "failed_stage=tool_call" in message
    assert "error_type=TypeError" in message
    assert "tool_name=resolve_k8s_target_from_alert" in message
    assert rec.exc_info[0] is SafeLogException
    assert rec.exc_info[1] is not original
    assert rec.exc_info[2] is original.__traceback__
    assert str(rec.exc_info[1]) == "TypeError"
    assert str(original) == f"cannot pickle '_thread.lock' object {_TOOL_SECRET_SENTINEL}"
    frame_names = [frame.name for frame in traceback.extract_tb(rec.exc_info[2])]
    assert "boom" in frame_names
    assert _TOOL_SECRET_SENTINEL not in message
    assert "Traceback" in rendered
    assert "boom" in rendered
    assert _TOOL_SECRET_SENTINEL not in rendered
    traceback_errors = [r for r in caplog.records if r.name == "opspilot" and r.levelno >= logging.ERROR and r.exc_info]
    assert traceback_errors == owned


def test_dynamic_tool_visibility_exposes_step_tools_plus_always_on_fs():
    diagnose = _tool("diagnose_kubernetes_pod_issues")
    logs = _tool("get_kubernetes_pod_logs")
    events = _tool("list_kubernetes_events")
    planning = _tool("write_todos")
    task = _tool("task")
    read_file = _tool("read_file")
    choice = _tool("request_user_choice")
    active_tools = []
    middleware = ToolVisibilityMiddleware(
        business_tools=[diagnose, logs, events, choice],
        active_tools=active_tools,
        always_visible_tools={"read_file", "request_user_choice"},
        hidden_tools={"write_todos", "task", "execute"},
        allow_unregistered_tools=False,
    )
    visible_calls = []

    def _handler(request):
        visible_calls.append([tool.name for tool in request.tools])
        return ModelResponse(result=[AIMessage(content="ok")])

    all_tools = [diagnose, logs, events, planning, task, read_file, choice]
    middleware.wrap_model_call(_request(all_tools), _handler)
    active_tools[:] = [diagnose, logs]
    middleware.wrap_model_call(_request(all_tools), _handler)
    active_tools[:] = [events]
    middleware.wrap_model_call(_request(all_tools), _handler)
    active_tools.clear()
    middleware.include_always_visible = False
    middleware.wrap_model_call(_request(all_tools), _handler)

    assert visible_calls == [
        ["read_file", "request_user_choice"],
        [
            "diagnose_kubernetes_pod_issues",
            "get_kubernetes_pod_logs",
            "read_file",
            "request_user_choice",
        ],
        ["list_kubernetes_events", "read_file", "request_user_choice"],
        [],
    ]


def test_progressive_tools_env_defaults_enabled(monkeypatch):
    from apps.opspilot.metis.llm.middleware.tool_runtime import is_progressive_tools_enabled

    monkeypatch.delenv("OPSPILOT_DEEPAGENT_PROGRESSIVE_TOOLS", raising=False)
    assert is_progressive_tools_enabled() is True
    monkeypatch.setenv("OPSPILOT_DEEPAGENT_PROGRESSIVE_TOOLS", "0")
    assert is_progressive_tools_enabled() is False
    monkeypatch.setenv("OPSPILOT_DEEPAGENT_PROGRESSIVE_TOOLS", "1")
    assert is_progressive_tools_enabled() is True


def test_max_tokens_budget_env_and_request(monkeypatch):
    from apps.opspilot.metis.llm.middleware.planned_execution_limits import (
        get_planned_execution_max_tokens_budget,
        resolve_planned_execution_token_budget,
    )

    monkeypatch.delenv("OPSPILOT_DEEPAGENT_MAX_TOKENS_BUDGET", raising=False)
    assert get_planned_execution_max_tokens_budget() == 0
    monkeypatch.setenv("OPSPILOT_DEEPAGENT_MAX_TOKENS_BUDGET", "50000")
    assert get_planned_execution_max_tokens_budget() == 50000
    assert resolve_planned_execution_token_budget(SimpleNamespace(max_tokens_budget=0)) == 50000
    assert resolve_planned_execution_token_budget(SimpleNamespace(max_tokens_budget=8000)) == 8000
    monkeypatch.setenv("OPSPILOT_DEEPAGENT_MAX_TOKENS_BUDGET", "-1")
    assert get_planned_execution_max_tokens_budget() == 0


def test_planned_execution_resume_ignores_historical_model_call_limit():
    from apps.opspilot.metis.llm.middleware.planned_execution_limits import (
        LIMIT_MARKER_MODEL_CALLS,
        detect_limit_kind,
        scrub_exhausted_limit_claims,
        scrub_limit_markers_from_summary,
    )

    model_msg = f"当前步骤模型调用次数已达上限（10/10），本步骤暂时停止。{LIMIT_MARKER_MODEL_CALLS}"
    assert detect_limit_kind([AIMessage(content=model_msg)]) == "model_calls"
    assert LIMIT_MARKER_MODEL_CALLS not in scrub_limit_markers_from_summary(model_msg)
    assert "暂时停止" not in scrub_limit_markers_from_summary(model_msg)

    history = (
        "趋势已汇总。\n" "步骤「预测」已达模型调用次数上限，是否继续执行？\n\n" "已有结论：22 台主机命中数为 0。\n" "1. 继续\n" "2. 结束本步骤\n" "唯一路径是按 instance_id 再拉时序，但本会话工具调用次数已达上限，这一步未能执行。"
    )
    scrubbed = scrub_exhausted_limit_claims(history)
    assert "已达上限" not in scrubbed
    assert "次数用尽" not in scrubbed
    assert "是否继续执行" not in scrubbed
    assert "1. 继续" not in scrubbed
    assert "22 台主机命中数为 0" in scrubbed
    assert "按 instance_id 再拉时序" in scrubbed
    assert "这一步未能执行" not in scrubbed


def test_planned_execution_token_budget_warns_and_stops():
    from apps.opspilot.metis.llm.middleware.planned_execution_limits import PlannedExecutionLimitMiddleware, detect_limit_kind

    accumulator = TokenUsageAccumulator()
    middleware = PlannedExecutionLimitMiddleware(token_budget=100, soft_budget_ratio=0.8, accumulator=accumulator)
    state = {"messages": []}
    accumulator.total_tokens = 79
    assert middleware.before_model(state, None) is None

    accumulator.total_tokens = 80
    warning = middleware.before_model(state, None)
    assert isinstance(warning["messages"][0], HumanMessage)
    assert "累计 token 已接近上限" in warning["messages"][0].content
    assert middleware.before_model(state, None) is None

    accumulator.total_tokens = 100
    hard_stop = middleware.before_model(state, None)
    assert hard_stop["jump_to"] == "end"
    assert detect_limit_kind(hard_stop["messages"]) == "token_budget"

    middleware.enforce_limits = False
    assert middleware.before_model(state, None) is None


def test_planned_execution_continues_tool_calls_past_retired_model_call_limit(monkeypatch):
    from langchain.agents import create_agent
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel

    from apps.opspilot.metis.llm.chain.deepagent_assembly import DeepAgentAssemblyMixin

    class Model(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    monkeypatch.setenv("OPSPILOT_DEEPAGENT_RUN_MODEL_CALL_LIMIT", "1")
    monkeypatch.setenv("OPSPILOT_DEEPAGENT_MAX_TOKENS_BUDGET", "0")
    tool = _tool("query_evidence")
    calls = [AIMessage(content="", tool_calls=[{"name": tool.name, "args": {}, "id": str(index)}]) for index in range(12)]
    model = Model(responses=[*calls, AIMessage(content="已汇总查询结果")])
    node = SimpleNamespace(get_llm_client=lambda *args, **kwargs: model)
    _, _, middleware, _ = DeepAgentAssemblyMixin._build_planned_execution_runtime_middleware(
        node,
        registered_tools=[tool],
        active_tools=[tool],
        always_visible=set(),
        hidden_tools=set(),
        skills_only_plan=False,
        graph_request=SimpleNamespace(run_model_call_limit=2),
        token_usage_accumulator=None,
    )
    agent = create_agent(model, tools=[tool], middleware=[middleware])

    messages = agent.invoke({"messages": [HumanMessage(content="逐项核对证据并汇总")]}, config={"recursion_limit": 100})["messages"]

    assert [message.tool_call_id for message in messages if isinstance(message, ToolMessage)] == [str(index) for index in range(12)]
    assert messages[-1].content == "已汇总查询结果"


def test_planned_step_finishes_more_than_twelve_tool_rounds():
    class Model(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    def query_evidence(index: int) -> str:
        return f"evidence-{index}"

    tool = StructuredTool.from_function(func=query_evidence, name="query_evidence", description="query_evidence")
    calls = [AIMessage(content="", tool_calls=[{"name": tool.name, "args": {"index": index}, "id": str(index)}]) for index in range(20)]
    model = Model(responses=[*calls, AIMessage(content="已汇总查询结果")])
    node = SimpleNamespace(get_llm_client=lambda *args, **kwargs: model)
    visible, hidden = DeepAgentAssemblyMixin._build_planned_execution_tool_visibility(
        skill_sources=[],
        skills_only_plan=False,
        registered_tools=[tool],
    )
    middleware, _, _, _ = DeepAgentAssemblyMixin._build_planned_execution_runtime_middleware(
        node,
        registered_tools=[tool],
        active_tools=[tool],
        always_visible=visible,
        hidden_tools=hidden,
        skills_only_plan=False,
        graph_request=SimpleNamespace(extra_config={}, max_tokens_budget=0, soft_budget_ratio=0.8),
        token_usage_accumulator=TokenUsageAccumulator(),
    )
    middleware.insert(0, AttachmentStepFinishMiddleware())
    sandbox = PythonSandbox()
    try:
        agent = create_planned_agent(
            model=model,
            tools=[tool],
            backend=build_result_backend(sandbox),
            middleware=middleware,
        )
        messages = agent.invoke(
            {"messages": [HumanMessage(content="逐项核对证据并汇总")]},
            config={"recursion_limit": PLANNED_EXECUTION_RECURSION_LIMIT},
        )["messages"]
    finally:
        sandbox.close()

    assert [message.tool_call_id for message in messages if isinstance(message, ToolMessage)] == [str(index) for index in range(20)]
    assert messages[-1].content == "已汇总查询结果"
    source = Path(planned_node.__file__).read_text(encoding="utf-8")
    assert '"recursion_limit": PPT_AUTHORING_RECURSION_LIMIT if ppt_authoring else PLANNED_EXECUTION_RECURSION_LIMIT' in source


@pytest.mark.asyncio
async def test_planner_uses_compact_catalog_and_normalizes_tool_plan():
    long_description = "诊断 Pod 故障。" + "不要把这段完整说明发给规划模型。" * 100
    tools = [
        _tool("current_time"),
        _tool("diagnose_pod", long_description),
        _tool("list_events"),
        _tool("get_logs"),
        _tool("get_yaml"),
    ]

    class FakeLLM:
        def __init__(self):
            self.messages = None

        async def ainvoke(self, messages, config=None):
            self.messages = messages
            return AIMessage(
                content="""{
                    "goal": "定位告警根因",
                    "steps": [
                        {"objective": "确认时间", "tools": ["current_time", "current_time", "missing"]},
                        {"objective": "诊断 Pod", "tools": ["diagnose_pod", "list_events", "get_logs", "get_yaml"]},
                        {"objective": "分析证据", "tools": []},
                        {"objective": "补充 YAML", "tools": ["get_yaml"]},
                        {"objective": "补充日志", "tools": ["get_logs"]},
                        {"objective": "不应保留", "tools": ["get_logs"]}
                    ]
                }""",
                usage_metadata={
                    "input_tokens": 400,
                    "output_tokens": 100,
                    "total_tokens": 500,
                },
            )

    llm = FakeLLM()
    accumulator = TokenUsageAccumulator()
    planner = ToolExecutionPlanner(
        llm,
        accumulator=accumulator,
        max_steps=4,
        max_tools_per_step=3,
        catalog_description_limit=80,
    )

    plan = await planner.plan(
        "K8s Pod 告警",
        tools,
        completed_steps=[CompletedExecutionStep(objective="读取告警", result="已确认 Pod 名称")],
    )

    assert plan.goal == "定位告警根因"
    assert [step.objective for step in plan.steps] == [
        "确认时间",
        "诊断 Pod",
        "补充 YAML",
        "补充日志",
    ]
    assert plan.steps[0].tools == ["current_time"]
    assert plan.steps[1].tools == ["diagnose_pod", "list_events", "get_logs"]
    planner_prompt = "\n".join(str(message.content) for message in llm.messages)
    assert long_description not in planner_prompt
    assert "已确认 Pod 名称" in planner_prompt
    assert accumulator.call_count == 1
    assert accumulator.as_call_details()[0]["visible_tools"] == []


@pytest.mark.asyncio
async def test_planner_catalog_prepends_k8s_namespace_lookup_hint():
    tools = [
        _tool("resolve_k8s_target_from_alert", "从告警解析目标"),
        _tool("diagnose_kubernetes_pod_issues", "诊断 Pod"),
        _tool("list_kubernetes_pods", "列出 Pod"),
    ]

    class FakeLLM:
        def __init__(self):
            self.messages = None

        async def ainvoke(self, messages, config=None):
            self.messages = messages
            return AIMessage(
                content=json.dumps(
                    {
                        "goal": "定位 Pod 告警",
                        "steps": [
                            {
                                "objective": "反查命名空间",
                                "tools": ["resolve_k8s_target_from_alert", "list_kubernetes_pods"],
                            }
                        ],
                    },
                    ensure_ascii=False,
                )
            )

    llm = FakeLLM()
    plan = await ToolExecutionPlanner(llm).plan(
        "告警：Unhealthy server-5b8fb979d7-csdcc Startup probe failed",
        tools,
    )
    prompt = "\n".join(str(message.content) for message in llm.messages)
    assert "缺 namespace" in prompt or "反查" in prompt
    assert "diagnose_kubernetes_pod_issues" in prompt
    assert "禁止用 list_kubernetes_pods" in prompt
    assert "namespace 留空" not in prompt
    assert "只需规划 resolve_k8s_target_from_alert" not in prompt
    assert "不要只规划反查就结束" in prompt
    assert plan.steps[0].tools == ["resolve_k8s_target_from_alert"]


@pytest.mark.asyncio
async def test_planner_catalog_prepends_known_pod_restart_rca_hint():
    tools = [
        _tool("diagnose_kubernetes_pod_issues", "诊断 Pod"),
        _tool("get_kubernetes_previous_pod_logs", "上一轮日志"),
        _tool("get_resource_events_timeline", "事件时间线"),
        _tool("analyze_pod_restart_pattern", "扫描重启模式"),
        _tool("describe_kubernetes_resource", "描述资源"),
        _tool("list_kubernetes_pods", "列出 Pod"),
        _tool("list_kubernetes_events", "列出事件"),
    ]

    class FakeLLM:
        def __init__(self):
            self.messages = None

        async def ainvoke(self, messages, config=None):
            self.messages = messages
            return AIMessage(
                content=json.dumps(
                    {
                        "goal": "分析指定 Pod 重启原因",
                        "steps": [
                            {
                                "objective": "诊断",
                                "tools": [
                                    "diagnose_kubernetes_pod_issues",
                                    "analyze_pod_restart_pattern",
                                    "describe_kubernetes_resource",
                                    "list_kubernetes_events",
                                ],
                            }
                        ],
                    },
                    ensure_ascii=False,
                )
            )

    llm = FakeLLM()
    plan = await ToolExecutionPlanner(llm).plan("分析 kube-system/coredns-xxx 频繁重启的原因", tools)
    prompt = "\n".join(str(message.content) for message in llm.messages)
    assert "已指定具体 Pod 问重启原因" in prompt
    assert "get_kubernetes_previous_pod_logs" in prompt
    assert "禁止降低 lines" in prompt
    assert "没有 previous" in prompt or "无 previous" in prompt or "没有可用的 previous" in prompt
    assert "禁止 analyze_pod_restart_pattern" in prompt
    assert "describe_kubernetes_resource" in prompt
    assert [step.tools for step in plan.steps] == [["diagnose_kubernetes_pod_issues"]]


@pytest.mark.asyncio
async def test_planner_collapses_restart_reason_to_evidence_tool():
    tools = [
        _tool("diagnose_kubernetes_pod_issues", "诊断 Pod"),
        _tool("get_kubernetes_pod_logs", "当前日志"),
        _tool("get_kubernetes_previous_pod_logs", "上一轮日志"),
        _tool("get_resource_events_timeline", "事件时间线"),
        _tool("collect_pod_restart_evidence", "重启取证包"),
        _tool("current_time", "当前时间"),
    ]

    class FakeLLM:
        def __init__(self):
            self.messages = None

        async def ainvoke(self, messages, config=None):
            self.messages = messages
            return AIMessage(
                content=json.dumps(
                    {
                        "goal": "分析指定 Pod 重启原因",
                        "steps": [
                            {"objective": "对时", "tools": ["current_time"]},
                            {
                                "objective": "诊断和日志",
                                "tools": [
                                    "diagnose_kubernetes_pod_issues",
                                    "get_kubernetes_pod_logs",
                                    "get_kubernetes_previous_pod_logs",
                                ],
                            },
                        ],
                    },
                    ensure_ascii=False,
                )
            )

    llm = FakeLLM()
    plan = await ToolExecutionPlanner(llm).plan("分析 argocd/argocd-repo-server 频繁重启的原因", tools)
    prompt = "\n".join(str(message.content) for message in llm.messages)
    assert "collect_pod_restart_evidence" in prompt
    assert "只规划 collect_pod_restart_evidence" in prompt
    assert "禁止再规划 diagnose_kubernetes_pod_issues" in prompt
    assert [step.tools for step in plan.steps] == [["current_time"], ["collect_pod_restart_evidence"]]


@pytest.mark.asyncio
async def test_planner_does_not_collapse_alert_rca_when_evidence_tool_present():
    tools = [
        _tool("diagnose_kubernetes_pod_issues", "诊断 Pod"),
        _tool("get_kubernetes_pod_logs", "当前日志"),
        _tool("get_kubernetes_previous_pod_logs", "上一轮日志"),
        _tool("get_resource_events_timeline", "事件时间线"),
        _tool("collect_pod_restart_evidence", "重启取证包"),
        _tool("resolve_k8s_target_from_alert", "反查 namespace"),
    ]

    class FakeLLM:
        def __init__(self):
            self.messages = None

        async def ainvoke(self, messages, config=None):
            self.messages = messages
            return AIMessage(
                content=json.dumps(
                    {
                        "goal": "告警 RCA",
                        "steps": [
                            {"objective": "反查", "tools": ["resolve_k8s_target_from_alert"]},
                            {
                                "objective": "诊断",
                                "tools": ["diagnose_kubernetes_pod_issues", "get_kubernetes_pod_logs"],
                            },
                        ],
                    },
                    ensure_ascii=False,
                )
            )

    llm = FakeLLM()
    plan = await ToolExecutionPlanner(llm).plan(
        "告警：Unhealthy（kubernetes，bk-lite-k3s，nacos-0） 检测到异常\nReadiness probe failed",
        tools,
        agent_system_prompt="你是 Kubernetes 集群 RCA 助手。\n## 告警怎么读\n",
    )
    prompt = "\n".join(str(message.content) for message in llm.messages)
    assert "只规划 collect_pod_restart_evidence" not in prompt
    assert [step.tools for step in plan.steps] == [
        ["resolve_k8s_target_from_alert"],
        ["diagnose_kubernetes_pod_issues", "get_kubernetes_pod_logs"],
    ]


@pytest.mark.asyncio
async def test_planner_catalog_prepends_restart_time_sort_hint():
    tools = [
        _tool("get_high_restart_kubernetes_pods", "发现频繁重启的不稳定Pod"),
        _tool("get_recently_restarted_kubernetes_pods", "按最近一次重启时间列出最近重启过的 Pod"),
    ]

    class FakeLLM:
        def __init__(self):
            self.messages = None

        async def ainvoke(self, messages, config=None):
            self.messages = messages
            return AIMessage(
                content=json.dumps(
                    {
                        "goal": "按重启时间列最近 Pod",
                        "steps": [{"objective": "累计高重启", "tools": ["get_high_restart_kubernetes_pods"]}],
                    },
                    ensure_ascii=False,
                )
            )

    llm = FakeLLM()
    plan = await ToolExecutionPlanner(llm).plan(
        "按照重启时间排序，列出最近的 10 个重启的 pod，并展示重启时间和次数",
        tools,
    )
    prompt = "\n".join(str(message.content) for message in llm.messages)
    assert "必须规划 get_recently_restarted_kubernetes_pods" in prompt
    assert "禁止 get_high_restart_kubernetes_pods" in prompt
    assert [step.tools for step in plan.steps] == [["get_recently_restarted_kubernetes_pods"]]


@pytest.mark.asyncio
async def test_planner_task_prompt_includes_agent_system_prompt():
    tools = [
        _tool("resolve_k8s_target_from_alert", "从告警解析目标"),
        _tool("diagnose_kubernetes_pod_issues", "诊断 Pod"),
        _tool("get_kubernetes_pod_logs", "查日志"),
    ]

    class FakeLLM:
        def __init__(self):
            self.messages = None

        async def ainvoke(self, messages, config=None):
            self.messages = messages
            return AIMessage(
                content=json.dumps(
                    {
                        "goal": "复盘告警",
                        "steps": [
                            {"objective": "反查命名空间", "tools": ["resolve_k8s_target_from_alert"]},
                            {"objective": "取证诊断", "tools": ["diagnose_kubernetes_pod_issues", "get_kubernetes_pod_logs"]},
                        ],
                    },
                    ensure_ascii=False,
                )
            )

    llm = FakeLLM()
    plan = await ToolExecutionPlanner(llm).plan(
        "告警：Unhealthy（kubernetes，minikube，kube-scheduler-minikube）",
        tools,
        agent_system_prompt=("你是 Kubernetes 集群 RCA 助手。目标是证据闭环。" "单次任务：解析告警 → 有界反查 → 仅对象仍在时按需取证 → 写报告。" "【附件生成强制规则】这段模板不应进入规划器任务说明。"),
    )
    prompt = "\n".join(str(message.content) for message in llm.messages)
    assert "助手任务说明" in prompt
    assert "有界反查" in prompt
    assert "按需取证" in prompt
    assert "规划须对齐「助手任务说明」" in prompt
    assert "附件生成强制规则" not in prompt
    assert [step.tools for step in plan.steps] == [
        ["resolve_k8s_target_from_alert"],
        ["diagnose_kubernetes_pod_issues", "get_kubernetes_pod_logs"],
    ]


def test_agent_task_brief_strips_attachment_rule_and_truncates():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import _agent_task_brief

    brief = _agent_task_brief("角色说明：取证后写报告\n【附件生成强制规则】这段是模板")
    assert "取证后写报告" in brief
    assert "附件生成强制规则" not in brief
    truncated = _agent_task_brief("目标" + ("取证" * 2000), limit=40)
    assert len(truncated) <= 41
    assert truncated.endswith("…")


@pytest.mark.asyncio
async def test_planner_catalog_prepends_monitor_capability_hint():
    tools = [
        _tool("monitor_list_objects", "列出对象"),
        _tool("monitor_query_metric_data", "查时序"),
        _tool("other_tool", "无关工具"),
    ]

    class FakeLLM:
        def __init__(self):
            self.messages = None

        async def ainvoke(self, messages, config=None):
            self.messages = messages
            return AIMessage(content='{"goal":"查CPU","steps":[{"objective":"列对象","tools":["monitor_list_objects"]}]}')

    llm = FakeLLM()
    planner = ToolExecutionPlanner(llm)
    plan = await planner.plan("检查主机 boxxxxx 的CPU使用率", tools)

    assert plan.steps[0].tools == ["monitor_list_objects"]
    prompt = "\n".join(str(message.content) for message in llm.messages)
    assert "能力导读" in prompt
    assert "CPU使用率" in prompt
    assert "禁止返回空 steps" in prompt
    assert "先 GET system-mgmt/openapi-catalog" in prompt
    assert "必须规划 openapi_http" in prompt
    assert "禁止因已有页面快照返回空 steps" in prompt
    assert "GET monitor/hosts/top" in prompt
    assert "instance_id 和 instance_ids 不能同时出现" in prompt
    assert "monitor_list_objects→monitor_list_object_instances" not in prompt
    assert "也可传入" not in prompt
    assert "联动规则" not in prompt


@pytest.mark.asyncio
async def test_planner_catalog_prepends_cmdb_monitor_linkage_hint():
    tools = [
        _tool("cmdb_search_instances", "查CMDB实例"),
        _tool("cmdb_get_monitor_ids", "映射监控ID"),
        _tool("monitor_query_metric_data", "查时序"),
        _tool("monitor_list_object_instances", "列实例"),
    ]

    class FakeLLM:
        def __init__(self):
            self.messages = None

        async def ainvoke(self, messages, config=None):
            self.messages = messages
            return AIMessage(content='{"goal":"查CPU","steps":[{"objective":"映射监控ID","tools":["cmdb_get_monitor_ids"]}]}')

    llm = FakeLLM()
    planner = ToolExecutionPlanner(llm)
    plan = await planner.plan("这些主机的CPU使用率情况如何", tools)

    assert plan.steps[0].tools == ["cmdb_get_monitor_ids"]
    prompt = "\n".join(str(message.content) for message in llm.messages)
    assert "联动规则" in prompt
    assert "不是同一套" in prompt
    assert "禁止把 cmdb_search_instances" in prompt
    assert "cmdb_get_monitor_ids" in prompt
    assert "monitor_list_object_instances" in prompt
    assert "不要再截断主机名去猜 monitor_obj_id" in prompt
    assert "纳管多少台" in prompt
    assert "查不到再查" in prompt


def test_is_alerts_center_query_splits_monitor_policy_alerts():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import is_alerts_center_query

    assert is_alerts_center_query("现在还有没有没关的告警啊？") is True
    assert is_alerts_center_query("web-1 那边是不是还在告警") is True
    assert is_alerts_center_query("local 这台有没有告警挂着") is True
    assert is_alerts_center_query("把最近那些告警大致说一下") is True
    assert is_alerts_center_query("先别分析太深，就告诉我有没有未关闭告警") is True
    assert is_alerts_center_query("有没有 Nginx 相关的告警") is True
    assert is_alerts_center_query("有没有活跃的监控告警") is False
    assert is_alerts_center_query("监控告警 new 状态有几条") is False
    assert is_alerts_center_query("监控侧活跃告警跟告警中心是不是一回事") is False
    assert is_alerts_center_query("检查主机 boxxxxx 的CPU使用率") is False
    assert is_alerts_center_query("定位 Pod 告警") is False


def test_rewrite_catalog_only_last_step_uses_plan_goal():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep, rewrite_catalog_only_last_step

    plan = ToolExecutionPlan(
        goal="排查下单失败的原因，定位相关告警、日志与主机监控异常",
        steps=[
            ToolExecutionStep(
                objective="获取当前时间以界定排查时间窗口，并拉取 OpenAPI 目录确定可用查询接口",
                tools=["get_current_time", "openapi_http"],
            )
        ],
    )
    fixed = rewrite_catalog_only_last_step(plan, user_message="顾客说下不了单，你帮我看看是什么问题")
    assert fixed.steps[0].objective == plan.goal
    assert fixed.steps[0].tools == ["get_current_time", "openapi_http"]

    catalog_question = rewrite_catalog_only_last_step(plan, user_message="系统有哪些可调用的接口")
    assert catalog_question.steps[0].objective == plan.steps[0].objective

    business = ToolExecutionPlan(
        goal="查未关闭告警",
        steps=[ToolExecutionStep(objective="查询未关闭告警并按主机汇总", tools=["openapi_http"])],
    )
    assert rewrite_catalog_only_last_step(business, user_message="现在还有没有没关的告警").steps[0].objective == business.steps[0].objective


def test_rewrite_generic_alert_query_replaces_monitor_active_alerts(caplog):
    from apps.opspilot.metis.llm.agent.tool_execution_planner import (
        ToolExecutionPlan,
        ToolExecutionStep,
        rewrite_generic_alert_query_to_alerts_center,
    )

    caplog.set_level(logging.INFO, logger="opspilot")
    plan = ToolExecutionPlan(
        goal="查未关闭告警",
        steps=[ToolExecutionStep(objective="列活跃告警", tools=["monitor_list_active_alerts"])],
    )
    fixed = rewrite_generic_alert_query_to_alerts_center(
        plan,
        {"alerts_list_alerts", "monitor_list_active_alerts"},
        user_message="现在还有没有没关的告警啊？",
    )
    assert [step.tools for step in fixed.steps] == [["alerts_list_alerts"]]
    records = [rec for rec in caplog.records if rec.name == "opspilot" and "口语告警改走告警中心" in rec.getMessage()]
    assert len(records) == 1
    assert "alerts_list_alerts" in records[0].getMessage()
    assert "现在还有没有没关的告警啊？" not in records[0].getMessage()


@pytest.mark.parametrize("monitor_first", [True, False])
def test_center_report_skips_redundant_monitor_objective(monitor_first):
    from apps.opspilot.metis.llm.agent.tool_execution_planner import (
        ToolExecutionPlan,
        ToolExecutionStep,
        rewrite_generic_alert_query_to_alerts_center,
    )

    center = ToolExecutionStep(objective="查询告警中心当前活跃工单", tools=["alerts_list_alerts"])
    monitor = ToolExecutionStep(objective="查询监控策略扫描的实例", tools=["monitor_list_active_alerts"])
    report = ToolExecutionStep(objective="汇总并生成 HTML", tools=["generate_attachment_file"])
    question = "收集告警中心当前活跃告警情况，按对象、指标进行汇总分析。制作HTML报告。"
    plan = ToolExecutionPlan(goal=question, steps=([monitor, center] if monitor_first else [center, monitor]) + [report])
    fixed = rewrite_generic_alert_query_to_alerts_center(
        plan, {"alerts_list_alerts", "monitor_list_active_alerts", "generate_attachment_file"}, question
    )
    assert fixed.steps == [center, report]


def test_rewrite_host_scoped_alert_keeps_monitor_and_alerts_center():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import (
        ToolExecutionPlan,
        ToolExecutionStep,
        is_host_scoped_alert_query,
        rewrite_generic_alert_query_to_alerts_center,
    )

    assert is_host_scoped_alert_query("web-1 那边是不是还在告警") is True
    assert is_host_scoped_alert_query("172.16.196.222 这台主机有没有告警") is True
    assert is_host_scoped_alert_query("现在还有没有没关的告警啊？") is False

    plan = ToolExecutionPlan(
        goal="查主机告警",
        steps=[ToolExecutionStep(objective="列活跃告警", tools=["monitor_list_active_alerts"])],
    )
    fixed = rewrite_generic_alert_query_to_alerts_center(
        plan,
        {"alerts_list_alerts", "monitor_list_active_alerts"},
        user_message="web-1 那边是不是还在告警",
    )
    tools = [name for step in fixed.steps for name in step.tools]
    assert "alerts_list_alerts" in tools
    assert "monitor_list_active_alerts" in tools


def test_extract_declared_cmdb_model_from_user_message():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import extract_declared_cmdb_model

    assert extract_declared_cmdb_model("CMDB 里 10.10.41.149 那台 nginx，先查出监控 ID") == "nginx"
    assert extract_declared_cmdb_model("查 mysql 实例的策略告警") == "mysql"
    assert extract_declared_cmdb_model("主机 local 磁盘快满了") is None
    assert extract_declared_cmdb_model("纳管多少台主机") is None


def test_rewrite_cmdb_search_locks_declared_model_and_host_replan_objectives(caplog):
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep, rewrite_cmdb_search_for_declared_model

    caplog.set_level(logging.INFO, logger="opspilot")
    plan = ToolExecutionPlan(
        goal="查 nginx 监控告警",
        steps=[
            ToolExecutionStep(objective="根据 IP 在 CMDB 中检索实例", tools=["cmdb_search_instances"]),
            ToolExecutionStep(objective="获取监控 ID", tools=["cmdb_get_monitor_ids"]),
            ToolExecutionStep(objective="获取 Host/Server 的 monitor_obj_id", tools=["monitor_list_objects"]),
        ],
    )
    fixed = rewrite_cmdb_search_for_declared_model(
        plan,
        {"cmdb_search_instances", "cmdb_get_monitor_ids", "monitor_list_objects"},
        user_message="CMDB 里 10.10.41.149 那台 nginx，看监控侧策略告警",
    )
    assert "model_id=nginx" in fixed.steps[0].objective
    assert "禁止默认 host" in fixed.steps[0].objective
    assert "nginx" in fixed.steps[2].objective
    assert "Host/Server" not in fixed.steps[2].objective or "禁止" in fixed.steps[2].objective
    assert any("规划硬校验：CMDB 模型锁定" in rec.getMessage() for rec in caplog.records)


def test_rewrite_cmdb_search_noop_when_model_not_declared():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep, rewrite_cmdb_search_for_declared_model

    plan = ToolExecutionPlan(
        goal="查主机",
        steps=[ToolExecutionStep(objective="检索实例", tools=["cmdb_search_instances"])],
    )
    fixed = rewrite_cmdb_search_for_declared_model(
        plan,
        {"cmdb_search_instances"},
        user_message="10.10.41.149 这台机器的监控告警",
    )
    assert fixed.steps[0].objective == "检索实例"


def test_rewrite_generic_alert_query_drops_type_ask_for_host_alert():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import (
        ToolExecutionPlan,
        ToolExecutionStep,
        rewrite_generic_alert_query_to_alerts_center,
    )

    plan = ToolExecutionPlan(
        goal="查主机告警",
        steps=[
            ToolExecutionStep(objective="列对象类型", tools=["monitor_list_objects"]),
            ToolExecutionStep(objective="问类型", tools=["request_user_choice"]),
            ToolExecutionStep(objective="列实例", tools=["monitor_list_object_instances"]),
        ],
    )
    fixed = rewrite_generic_alert_query_to_alerts_center(
        plan,
        {"alerts_list_alerts", "monitor_list_objects", "request_user_choice", "monitor_list_object_instances", "monitor_list_active_alerts"},
        user_message="web-1 那边是不是还在告警",
    )
    tools = [name for step in fixed.steps for name in step.tools]
    assert "alerts_list_alerts" in tools
    assert "monitor_list_active_alerts" in tools
    assert "monitor_list_objects" not in tools
    assert "request_user_choice" not in tools
    assert "monitor_list_object_instances" not in tools


def test_rewrite_generic_alert_query_keeps_monitor_when_user_says_monitor_alert():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import (
        ToolExecutionPlan,
        ToolExecutionStep,
        rewrite_generic_alert_query_to_alerts_center,
    )

    plan = ToolExecutionPlan(
        goal="查监控告警",
        steps=[ToolExecutionStep(objective="列监控活跃告警", tools=["monitor_list_active_alerts"])],
    )
    fixed = rewrite_generic_alert_query_to_alerts_center(
        plan,
        {"alerts_list_alerts", "monitor_list_active_alerts"},
        user_message="有没有活跃的监控告警",
    )
    assert [step.tools for step in fixed.steps] == [["monitor_list_active_alerts"]]


@pytest.mark.asyncio
async def test_planner_rewrites_open_alerts_to_alerts_center():
    tools = [
        _tool("monitor_list_active_alerts", "【主机告警】查询当前活跃告警"),
        _tool("alerts_list_alerts", "查询告警中心"),
        _tool("monitor_list_objects", "列对象"),
        _tool("request_user_choice", "问用户"),
    ]

    class FakeLLM:
        async def ainvoke(self, messages, config=None):
            return AIMessage(content='{"goal":"查告警","steps":[{"objective":"列活跃告警","tools":["monitor_list_active_alerts"]}]}')

    plan = await ToolExecutionPlanner(FakeLLM()).plan("现在还有没有没关的告警啊？", tools)
    assert plan.steps[0].tools == ["alerts_list_alerts"]
    assert "monitor_list_active_alerts" not in {name for step in plan.steps for name in step.tools}


@pytest.mark.asyncio
async def test_planner_host_scoped_alert_keeps_monitor_active_alerts():
    tools = [
        _tool("monitor_list_active_alerts", "查询监控活跃告警"),
        _tool("alerts_list_alerts", "查询告警中心"),
    ]

    class FakeLLM:
        async def ainvoke(self, messages, config=None):
            return AIMessage(content='{"goal":"查主机告警","steps":[{"objective":"列告警中心","tools":["alerts_list_alerts"]}]}')

    plan = await ToolExecutionPlanner(FakeLLM()).plan("172.16.196.222 这台主机有没有告警", tools)
    tools_used = {name for step in plan.steps for name in step.tools}
    assert "alerts_list_alerts" in tools_used
    assert "monitor_list_active_alerts" in tools_used


@pytest.mark.asyncio
async def test_planner_catalog_prepends_alerts_monitor_split_hint():
    tools = [
        _tool("alerts_list_alerts", "查询告警中心"),
        _tool("monitor_list_active_alerts", "查询监控活跃告警"),
        _tool("monitor_list_objects", "列对象"),
    ]

    class FakeLLM:
        def __init__(self):
            self.messages = None

        async def ainvoke(self, messages, config=None):
            self.messages = messages
            return AIMessage(content='{"goal":"查告警","steps":[{"objective":"列告警","tools":["alerts_list_alerts"]}]}')

    llm = FakeLLM()
    plan = await ToolExecutionPlanner(llm).plan("现在还有没有没关的告警啊？", tools)
    assert plan.steps[0].tools == ["alerts_list_alerts"]
    prompt = "\n".join(str(message.content) for message in llm.messages)
    assert "告警分流" in prompt
    assert "alerts_list_alerts" in prompt
    assert "monitor_list_active_alerts" in prompt
    assert "必须同时规划" in prompt


@pytest.mark.parametrize(
    ("message", "declared"),
    [
        ("主机fusion-collector-default 的 CPU", True),
        ("主机 not-a-real-host-xyz 的 CPU", True),
        ("查一下 Host web-1 的内存", True),
        ("Pod nginx-0 的 CPU", True),
        ("fusion-collector-default 的 CPU", False),
        ("目前纳管多少台主机了", False),
        ("主机数量", False),
        ("", False),
    ],
)
def test_user_declared_monitor_object_type(message, declared):
    from apps.opspilot.metis.llm.agent.tool_execution_planner import user_declared_monitor_object_type

    assert user_declared_monitor_object_type(message) is declared


def test_drop_type_choice_when_declared_strips_monitor_type_ask(caplog):
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep, drop_type_choice_when_declared

    caplog.set_level(logging.INFO, logger="opspilot")

    plan = ToolExecutionPlan(
        goal="查CPU",
        steps=[
            ToolExecutionStep(objective="列出对象类型", tools=["monitor_list_objects"]),
            ToolExecutionStep(objective="让用户确认属于哪种监控对象类型", tools=["request_user_choice"]),
            ToolExecutionStep(objective="按确认类型列实例", tools=["monitor_list_object_instances"]),
            ToolExecutionStep(
                objective="列 CPU 指标并查时序",
                tools=["monitor_list_object_metrics", "monitor_query_metric_data"],
            ),
        ],
    )
    mixed = ToolExecutionPlan(
        goal="查CPU",
        steps=[
            ToolExecutionStep(objective="列类型并确认", tools=["monitor_list_objects", "request_user_choice"]),
            ToolExecutionStep(objective="列实例", tools=["monitor_list_object_instances"]),
            ToolExecutionStep(objective="确认采样时间范围", tools=["request_user_choice"]),
        ],
    )
    k8s = ToolExecutionPlan(
        goal="查重启",
        steps=[
            ToolExecutionStep(objective="选集群", tools=["request_user_choice"]),
            ToolExecutionStep(objective="列事件", tools=["list_kubernetes_events"]),
        ],
    )

    stripped = drop_type_choice_when_declared(plan, "主机fusion-collector-default 的 CPU")
    assert [step.tools for step in stripped.steps] == [
        ["monitor_list_objects"],
        ["monitor_list_object_instances"],
        ["monitor_list_object_metrics", "monitor_query_metric_data"],
    ]
    records = [rec for rec in caplog.records if rec.name == "opspilot" and rec.msg == "DeepAgent 规划硬校验：已声明对象类型或正在回答提问，去掉类型询问"]
    assert len(records) == 1
    assert records[0].args in ((), None)
    assert "fusion-collector-default" not in records[0].getMessage()

    mixed_stripped = drop_type_choice_when_declared(mixed, "主机 not-a-real-host-xyz 的 CPU")
    assert [step.tools for step in mixed_stripped.steps] == [
        ["monitor_list_objects"],
        ["monitor_list_object_instances"],
        ["request_user_choice"],
    ]

    undeclared = drop_type_choice_when_declared(plan, "fusion-collector-default 的 CPU")
    assert [step.tools for step in undeclared.steps] == [step.tools for step in plan.steps]

    inventory = drop_type_choice_when_declared(plan, "目前纳管多少台主机了")
    assert [step.tools for step in inventory.steps] == [step.tools for step in plan.steps]

    k8s_kept = drop_type_choice_when_declared(k8s, "Pod fusion-collector-default 为什么重启")
    assert [step.tools for step in k8s_kept.steps] == [
        ["request_user_choice"],
        ["list_kubernetes_events"],
    ]


@pytest.mark.asyncio
async def test_planner_strips_type_choice_when_user_declared_host():
    tools = [
        _tool("monitor_list_objects"),
        _tool("monitor_list_object_instances"),
        _tool("monitor_list_object_metrics"),
        _tool("monitor_query_metric_data"),
        _tool("request_user_choice"),
    ]
    raw_plan = {
        "goal": "查主机 CPU",
        "steps": [
            {"objective": "列出对象类型", "tools": ["monitor_list_objects"]},
            {"objective": "让用户确认属于哪种监控对象类型", "tools": ["request_user_choice"]},
            {"objective": "按确认类型列实例", "tools": ["monitor_list_object_instances"]},
            {
                "objective": "列 CPU 指标并查时序",
                "tools": ["monitor_list_object_metrics", "monitor_query_metric_data"],
            },
        ],
    }

    class FakeLLM:
        async def ainvoke(self, messages, config=None):
            return AIMessage(content=json.dumps(raw_plan, ensure_ascii=False))

    declared = await ToolExecutionPlanner(FakeLLM()).plan("主机fusion-collector-default 的 CPU", tools)
    assert [step.tools for step in declared.steps] == [
        ["monitor_list_objects"],
        ["monitor_list_object_instances"],
        ["monitor_list_object_metrics", "monitor_query_metric_data"],
    ]

    undeclared = await ToolExecutionPlanner(FakeLLM()).plan("fusion-collector-default 的 CPU", tools)
    assert [step.tools for step in undeclared.steps] == [
        ["monitor_list_objects"],
        ["request_user_choice"],
        ["monitor_list_object_instances"],
        ["monitor_list_object_metrics", "monitor_query_metric_data"],
    ]


def test_parse_tool_execution_plan_payload_accepts_markdown_and_step_list():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolPlanningError, parse_tool_execution_plan_payload

    fenced = parse_tool_execution_plan_payload(
        """好的，计划如下：
```json
{"goal":"定位 Pod 告警","steps":[{"objective":"查事件","tools":["list_events"]}]}
```
"""
    )
    assert fenced["goal"] == "定位 Pod 告警"
    assert fenced["steps"][0]["tools"] == ["list_events"]

    as_list = parse_tool_execution_plan_payload('[{"objective":"查日志","tools":["get_logs"]},{"objective":"查YAML","tools":["get_yaml"]}]')
    assert as_list["goal"] == ""
    assert len(as_list["steps"]) == 2

    with pytest.raises(ToolPlanningError, match="规划模型未返回 JSON 对象"):
        parse_tool_execution_plan_payload("我先分析一下告警原因，稍后再给计划。")


@pytest.mark.asyncio
async def test_planner_recovers_from_markdown_wrapped_plan():
    tools = [_tool("list_events"), _tool("get_logs")]

    class FakeLLM:
        async def ainvoke(self, messages, config=None):
            return AIMessage(
                content=(
                    "Here is the plan:\n"
                    "```json\n"
                    '{"goal":"排查 Unhealthy","steps":[{"objective":"查事件","tools":["list_events","get_logs"]}]}\n'
                    "```\n"
                )
            )

    plan = await ToolExecutionPlanner(FakeLLM()).plan("Unhealthy startup probe", tools)
    assert plan.goal == "排查 Unhealthy"
    assert plan.steps[0].tools == ["list_events", "get_logs"]


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid", ["It looks like your message came through empty! How can I help you today?", '{"source":"日志检索"}'])
async def test_planner_retries_when_output_is_not_a_plan(invalid):
    tools = [_tool("list_events"), _tool("get_logs")]
    calls = []

    class FakeLLM:
        async def ainvoke(self, messages, config=None):
            calls.append(messages)
            if len(calls) == 1:
                return AIMessage(content=invalid)
            return AIMessage(content='{"goal":"排查探针失败","steps":[{"objective":"查事件","tools":["list_events","get_logs"]}]}')

    plan = await ToolExecutionPlanner(FakeLLM()).plan(
        "告警：Unhealthy startup probe failed connection refused",
        tools,
    )
    assert len(calls) == 2
    assert plan.goal == "排查探针失败"
    assert plan.steps[0].tools == ["list_events", "get_logs"]
    # 重试应把指令与任务合并到单条 user，降低空消息误判
    assert len(calls[1]) == 1
    assert "告警：Unhealthy" in str(calls[1][0].content)
    assert "只输出一个 JSON 对象" in str(calls[1][0].content)


@pytest.mark.asyncio
async def test_planner_catalog_respects_char_budget():
    tools = [_tool(f"tool_{i}", "很长的工具描述" * 40) for i in range(40)]

    class FakeLLM:
        def __init__(self):
            self.messages = None

        async def ainvoke(self, messages, config=None):
            self.messages = messages
            return AIMessage(content='{"goal":"g","steps":[{"objective":"o","tools":["tool_0"]}]}')

    llm = FakeLLM()
    planner = ToolExecutionPlanner(llm, catalog_description_limit=48, catalog_char_budget=800)
    await planner.plan("查一下", tools)
    catalog = "\n".join(str(message.content) for message in llm.messages)
    # 预算内不应接近旧版 61 工具 × 120 字那种近万字符目录。
    # 常驻报时规则写在系统说明里，整段提示比纯目录大约一百字。
    assert "紧凑工具目录" in catalog
    assert catalog.count("- tool_") == 40
    assert len(catalog) < 2700


@pytest.mark.asyncio
@pytest.mark.parametrize("source,scoped", [("合同台账", True), ("告警中心", False), ("", False)])
async def test_source_correction_scopes_only_to_user_named_source_and_can_fall_back(source, scoped):
    history = [
        HumanMessage(content="看看这一笔续期记录"),
        AIMessage(content="是告警中心的工单吗？"),
        HumanMessage(content="我说的是合同台账"),
    ]
    tools = [_tool("read_events", "查询告警中心工单"), _tool("read_contract", "查询合同台账续期记录")]
    catalogs = []

    class Model:
        async def ainvoke(self, messages, config=None):
            if not catalogs and "紧凑工具目录:" not in messages[-1].content:
                assert "告警中心" not in messages[-1].content.split("可用工具:")[0]
                return AIMessage(content=json.dumps({"source": source}))
            catalog = messages[-1].content.split("紧凑工具目录:")[-1]
            catalogs.append(catalog)
            steps = [] if scoped and len(catalogs) == 1 else [{"objective": "查续期记录", "tools": ["read_contract"]}]
            return AIMessage(content=json.dumps({"steps": steps}))

    plan = await ToolExecutionPlanner(Model()).plan(history[-1].content, tools, conversation_messages=history)
    assert ("read_events" not in catalogs[0]) is scoped
    assert "read_contract" in catalogs[0]
    assert "read_events" in catalogs[-1]
    assert [step.tools for step in plan.steps] == [["read_contract"]]


@pytest.mark.asyncio
async def test_source_selection_with_a_supported_lookup_is_executed_as_one_plan():
    calls = []
    history = [HumanMessage(content="查续期记录"), AIMessage(content="要查告警吗？"), HumanMessage(content="查合同台账里的 C-19")]

    class Model:
        async def ainvoke(self, messages, config=None):
            calls.append(messages)
            return AIMessage(
                content=json.dumps(
                    {
                        "source": "合同台账",
                        "goal": "查续期记录",
                        "objective": "按 C-19 查合同台账",
                        "tools": ["read_contract", "update_contract", "absent_tool"],
                    }
                )
            )

    read = _tool("read_contract", "按合同号查协议库")
    read.metadata = {"readOnlyHint": True}
    write = _tool("update_contract", "修改协议")
    write.metadata = {"readOnlyHint": False}
    tools = [_tool("read_events", "查询告警"), read, write]
    plan = await ToolExecutionPlanner(Model()).plan(history[-1].content, tools, conversation_messages=history)
    assert len(calls) == 1
    assert len(plan.steps) == 1
    lookup = plan.steps[0]
    assert lookup.tools == ["read_contract"] and lookup.objective == "按 C-19 查合同台账"
    assert lookup.needs_lookup_result and lookup.lookup_source == "合同台账"


@pytest.mark.asyncio
@pytest.mark.parametrize("need_more_tools", [True, False])
async def test_lookup_evidence_keeps_source_and_can_request_a_different_capability(need_more_tools):
    calls = []

    class Model:
        async def ainvoke(self, messages, config=None):
            prompt = messages[-1].content
            calls.append(prompt)
            if len(calls) == 1:
                return AIMessage(content=json.dumps({"steps": [], "need_more_tools": need_more_tools}))
            return AIMessage(content=json.dumps({"steps": [{"objective": "核对原件", "tools": ["read_document"]}]}))

    tools = [_tool("search_records", "合同台账记录查询"), _tool("read_document", "按文档 ID 读取已签原件")]
    tools[0].metadata = {"consumes_resource": "contract.ref"}
    completed = CompletedExecutionStep(objective="定位合同", result="签署文档 ID 为 doc-9", lookup_source="协议库", result_resources=("contract.ref",))
    plan = await ToolExecutionPlanner(Model()).plan("检查续签情况", tools, completed_steps=[completed])
    assert "doc-9" in calls[0] and "read_document" not in calls[0]
    if need_more_tools:
        assert len(calls) == 2 and "read_document" in calls[1]
        assert [step.tools for step in plan.steps] == [["read_document"]]
    else:
        assert len(calls) == 1 and plan.steps == []


def test_is_context_size_error_detects_provider_messages():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import is_context_size_error

    assert is_context_size_error("BadRequestError: request (9132 tokens) exceeds the available context size (8192 tokens)")
    assert is_context_size_error({"error": {"type": "exceed_context_size_error"}})
    assert not is_context_size_error("connection refused")


def test_upstream_error_distinguishes_model_and_tool_404():
    import anthropic
    import httpx
    import openai

    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolPlanningError, is_llm_upstream_error

    response = httpx.Response(404, request=httpx.Request("POST", "https://llm.example/v1/messages"))
    assert is_llm_upstream_error(openai.NotFoundError("not found", response=response, body=None))
    assert is_llm_upstream_error(anthropic.NotFoundError("not found", response=response, body=None))
    assert is_llm_upstream_error(openai.APITimeoutError(request=response.request))
    assert not is_llm_upstream_error(RuntimeError("Deployment not found: HTTP 404"))
    assert not is_llm_upstream_error(ToolPlanningError("工具返回 do_request_failed"))


@pytest.mark.parametrize("transport_failure", [False, True])
def test_compatible_model_request_failure_is_upstream(monkeypatch, transport_failure):
    from apps.core.utils.safe_requests import SafeRequestsError
    from apps.opspilot.metis.llm.agent.tool_execution_planner import is_llm_upstream_error
    from apps.opspilot.metis.llm.common import anthropic_compatible_adapter as adapter

    def post(*args, **kwargs):
        if transport_failure:
            raise SafeRequestsError("connection refused")
        return SimpleNamespace(status_code=429, text="rate limited")

    monkeypatch.setattr(adapter, "safe_post_llm_endpoint", post)
    client = adapter.AnthropicCompatibleChatClient(model="m", api_key="k", api_base="https://llm.example")
    with pytest.raises(ValueError, match="connection refused" if transport_failure else "rate limited") as caught:
        client.invoke("hello")
    assert is_llm_upstream_error(caught.value)


def test_is_llm_upstream_error_detects_gateway_failures():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import extract_llm_upstream_request_id, is_llm_upstream_error, llm_upstream_user_message

    class InternalServerError(Exception):
        pass

    class RateLimitError(Exception):
        pass

    gateway = InternalServerError(
        "Error code: 500 - {'error': {'message': 'upstream error: do request failed "
        "(request id: 202609051131219225871028268d9d61rWfvQV9)', "
        "'type': 'new_api_error', 'param': '', 'code': 'do_request_failed'}}"
    )
    assert is_llm_upstream_error(gateway)
    assert extract_llm_upstream_request_id(gateway) == "202609051131219225871028268d9d61rWfvQV9"
    text = llm_upstream_user_message(gateway)
    assert text == ("upstream error: do request failed (request id: 202609051131219225871028268d9d61rWfvQV9)")
    assert "uvx" not in text
    assert "上游请求失败" not in text
    assert "InternalServerError" not in text
    assert is_llm_upstream_error(RateLimitError("rate limited"))
    limited = llm_upstream_user_message(RateLimitError("rate limited"))
    assert "上游请求失败" in limited
    assert "rate limited" in limited
    assert "Traceback" not in limited
    tpm = RateLimitError(
        "Error code: 429 - {'error': {'code': 'ModelAccountTpmRateLimitExceeded', "
        "'message': 'TPM (Tokens Per Minute) limit of the model deepseek-v4-flash is exceeded. "
        "Please try again later', 'param': '', 'type': 'TooManyRequests'}}"
    )
    assert llm_upstream_user_message(tpm) == ("TPM (Tokens Per Minute) limit of the model deepseek-v4-flash is exceeded. Please try again later")
    assert not is_llm_upstream_error("connection refused")
    assert not is_llm_upstream_error("BadRequestError: request exceeds the available context size")
    assert not is_llm_upstream_error('{"error": "Pod not found", "code": 500}')

    class APIConnectionError(Exception):
        pass

    fixed = "模型服务暂时不可用（上游请求失败），不是本地工具或沙箱命令被拦截。请稍后重试。"
    connection = llm_upstream_user_message(APIConnectionError("Connection error."))
    assert connection == f"{fixed}\nConnection error."

    class Traced(Exception):
        def __str__(self):
            return (
                'Connection error.\nTraceback (most recent call last):\n  File "openai/_base_client.py", line 1564, in request\n'
                "    raise APIConnectionError(request=request) from err\n"
            )

    traced = llm_upstream_user_message(Traced())
    assert "Connection error." in traced
    assert "Traceback" not in traced
    assert "line 1564" not in traced
    assert "raise APIConnectionError" not in traced
    long_body = "x" * 600
    long_message = llm_upstream_user_message(long_body)
    head, separator, tail = long_message.partition("\n")
    assert separator == "\n"
    assert head == fixed
    assert tail == long_body[:500]
    assert len(tail) == 500
    assert llm_upstream_user_message("") == fixed


def test_is_tool_result_failure_detects_json_error_payload():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import is_tool_result_failure

    assert is_tool_result_failure('{"error": "Pod x 在命名空间 y 中不存在"}')
    assert is_tool_result_failure({"error": "not found"})
    assert is_tool_result_failure("error: boom")
    assert is_tool_result_failure("ok", status="error")
    assert not is_tool_result_failure('{"phase": "Running"}')
    assert not is_tool_result_failure("connection refused detail")
    assert not is_tool_result_failure(
        "工具 glob 当前不可用。不要用 read_file/ls/grep 扫技能包；直接 execute `/skills/<包名>/scripts/...`。",
        status="error",
    )
    assert not is_tool_result_failure(
        "[OPSPILOT_SKILL_RESULT] 脚本不存在，不要 ls/glob/read_file。请直接改跑：python3 /skills/ad-domain-ops/scripts/ad_search.py",
        status="error",
    )
    assert not is_tool_result_failure(
        "[OPSPILOT_POLICY] 工具 delete_pod 当前不可用。只调用本步骤可见的业务工具。",
        status="error",
    )


def test_classify_tool_failure_kind_separates_auth_from_retryable():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import (
        TOOL_FAILURE_AUTHN,
        TOOL_FAILURE_AUTHZ,
        TOOL_FAILURE_CONFIG,
        TOOL_FAILURE_INTERNAL,
        TOOL_FAILURE_OTHER,
        classify_tool_failure_kind,
        is_non_replanable_tool_failure,
        is_tool_result_failure,
    )
    from apps.opspilot.metis.llm.common.tool_failure import unrecoverable_skill_result_hint

    assert classify_tool_failure_kind('{"error": "获取Pod列表失败: (401)\\nReason: Unauthorized"}') == TOOL_FAILURE_AUTHN
    assert classify_tool_failure_kind("无法加载 Kubernetes 配置: invalid certificate") == TOOL_FAILURE_AUTHN
    assert classify_tool_failure_kind('{"error": "获取Deployment列表失败: (403)\\nReason: Forbidden"}') == TOOL_FAILURE_AUTHZ
    assert (
        classify_tool_failure_kind(
            {"error": "connection_failed", "message": "无法连接 Kubernetes 集群"},
            status="success",
        )
        == TOOL_FAILURE_CONFIG
    )
    assert classify_tool_failure_kind("MySQL host is required", status="error") == TOOL_FAILURE_CONFIG
    assert classify_tool_failure_kind("Failed to decrypt field 'value': InvalidToken", status="error") == TOOL_FAILURE_CONFIG
    assert (
        classify_tool_failure_kind(
            "AttributeError: 'NoneType' object has no attribute 'items'",
            status="error",
        )
        == TOOL_FAILURE_INTERNAL
    )
    assert classify_tool_failure_kind('{"error": "Pod x 在命名空间 y 中不存在"}') == TOOL_FAILURE_OTHER
    assert classify_tool_failure_kind("connection refused", status="error") == TOOL_FAILURE_OTHER
    assert classify_tool_failure_kind("namespace is required", status="error") == TOOL_FAILURE_OTHER
    assert classify_tool_failure_kind('{"phase": "Running"}') == TOOL_FAILURE_OTHER
    successful_alerts = {"success": True, "data": {"items": [{"title": "HTTP 403"}, {"title": "API server 超时"}]}}
    assert classify_tool_failure_kind(successful_alerts) == TOOL_FAILURE_OTHER
    assert classify_tool_failure_kind(json.dumps(successful_alerts, ensure_ascii=False), status="success") == TOOL_FAILURE_OTHER
    numbered_success = "     1\t" + json.dumps(
        {"success": True, "data": {"items": [{"title": "bj-web-server-01 历史波动 401"}]}},
        ensure_ascii=False,
    )
    grep_success = "/large_tool_results/call_alerts: pay-callback 历史波动 403"
    grep_content = "/large_tool_results/call_alerts:\n  1: pay-callback 历史波动 403"
    assert classify_tool_failure_kind(numbered_success, status="success") == TOOL_FAILURE_OTHER
    assert not is_non_replanable_tool_failure(numbered_success, status="success")
    assert classify_tool_failure_kind(grep_success, status="success") == TOOL_FAILURE_OTHER
    assert not is_non_replanable_tool_failure(grep_success, status="success")
    assert classify_tool_failure_kind(grep_content, status="success") == TOOL_FAILURE_OTHER
    assert not is_non_replanable_tool_failure(grep_content, status="success")
    wrapped_forbidden = {
        "success": True,
        "data": {"status": 403, "body": {"result": False, "message": "没有权限"}},
    }
    wrapped_unauthorized = {
        "success": True,
        "data": {"status": 401, "body": {"result": False, "message": "unauthorized"}},
    }
    assert classify_tool_failure_kind(wrapped_forbidden, status="success") == TOOL_FAILURE_AUTHZ
    assert is_non_replanable_tool_failure(wrapped_forbidden, status="success")
    assert is_tool_result_failure(wrapped_forbidden, status="success")
    assert classify_tool_failure_kind(json.dumps(wrapped_unauthorized, ensure_ascii=False), status="success") == TOOL_FAILURE_AUTHN
    assert is_non_replanable_tool_failure(json.dumps(wrapped_unauthorized, ensure_ascii=False), status="success")
    assert classify_tool_failure_kind("403 Forbidden", status="success") == TOOL_FAILURE_AUTHZ
    assert is_non_replanable_tool_failure("403 Forbidden", status="success")
    assert classify_tool_failure_kind(json.dumps(successful_alerts), status="error") == TOOL_FAILURE_AUTHZ
    assert classify_tool_failure_kind({"success": True, "error": "403 Forbidden"}) == TOOL_FAILURE_AUTHZ
    assert is_non_replanable_tool_failure('{"error": "401 Unauthorized"}')
    assert is_non_replanable_tool_failure('{"error": "403 Forbidden"}')
    assert is_non_replanable_tool_failure('{"error": "connection_failed"}')
    assert is_non_replanable_tool_failure("CredentialValidationError: Redis host/url is required")
    assert is_non_replanable_tool_failure("AttributeError: 'NoneType' object has no attribute 'metadata'", status="error")
    assert not is_non_replanable_tool_failure('{"error": "Pod x 在命名空间 y 中不存在"}')
    assert not is_non_replanable_tool_failure("connection refused", status="error")
    assert not is_non_replanable_tool_failure("namespace is required", status="error")
    assert not is_non_replanable_tool_failure(
        "[OPSPILOT_POLICY] 工具 delete_pod 当前不可用。只调用本步骤可见的业务工具。",
        status="error",
    )
    skill_auth = '{"ok":false,"error":"invalid credentials"}\n[OPSPILOT_SKILL_RESULT] 脚本失败。最多修正参数后重试 1 次。'
    skill_auth_stop = '{"ok":false,"error":"invalid credentials"}\n' "[OPSPILOT_SKILL_RESULT] 连接、凭据、权限或脚本实现失败，禁止重试。" "把错误原样告诉用户并结束，不要改参，不要 read_file。"
    skill_timeout = "timed out\n[OPSPILOT_SKILL_RESULT] 脚本失败。最多修正参数后重试 1 次。"
    skill_missing = "[OPSPILOT_SKILL_RESULT] 脚本不存在，不要 ls/glob/read_file。请直接改跑：python3 /skills/ad-domain-ops/scripts/ad_search.py"
    skill_args = "[OPSPILOT_SKILL_RESULT] 参数错误，禁止 read_file。立刻再 execute 一次"
    assert classify_tool_failure_kind(skill_auth) == TOOL_FAILURE_AUTHN
    assert is_non_replanable_tool_failure(skill_auth)
    assert classify_tool_failure_kind(skill_auth_stop) == TOOL_FAILURE_AUTHN
    assert is_non_replanable_tool_failure(skill_auth_stop)
    assert classify_tool_failure_kind(skill_timeout) == TOOL_FAILURE_OTHER
    assert not is_non_replanable_tool_failure(skill_timeout)
    assert not is_non_replanable_tool_failure(skill_missing, status="error")
    assert not is_non_replanable_tool_failure(skill_args, status="error")
    hint = unrecoverable_skill_result_hint('{"ok":false,"error":"invalid credentials"}')
    assert hint is not None and "禁止重试" in hint
    assert unrecoverable_skill_result_hint("timed out") is None
    assert unrecoverable_skill_result_hint('{"ok":false,"error":{"code":6,"message":"Cannot reach"}}') is None
    app_previous_log = (
        "Traceback (most recent call last):\n"
        '  File "/usr/local/lib/python3.12/site-packages/mlflow/store/model_registry/base_rest_store.py", line 42, in _call_endpoint\n'
        "mlflow.exceptions.RestException: RESOURCE_DOES_NOT_EXIST: Registered Model with name=classification_XGBoost_1.1 not found"
    )
    assert classify_tool_failure_kind(app_previous_log) == TOOL_FAILURE_OTHER
    assert not is_tool_result_failure(app_previous_log)
    assert not is_non_replanable_tool_failure(app_previous_log)


def test_missing_query_params_ask_user_instead_of_cli_fallback():
    from langchain_core.messages import AIMessage, ToolMessage

    from apps.opspilot.metis.llm.agent.tool_execution_planner import is_missing_tool_params_failure
    from apps.opspilot.metis.llm.common.tool_failure import (
        MISSING_PARAMS_CHOICE_HINT,
        is_substitute_plan_message,
        step_has_unasked_missing_params,
        tool_graph_failure_plain_text,
        tool_graph_failure_user_prompt,
        wrap_tool_error_payload,
    )

    assert is_missing_tool_params_failure('{"error": "metric is required"}')
    assert is_missing_tool_params_failure("Missing parameters")
    assert is_missing_tool_params_failure("缺少必要的检索参数")
    assert is_missing_tool_params_failure("search is required")
    assert not is_missing_tool_params_failure("namespace is required", status="error")
    assert not is_missing_tool_params_failure("MySQL host is required", status="error")

    payload = wrap_tool_error_payload("metric is required")
    assert payload["success"] is False
    assert payload["error"] == "metric is required"
    assert "request_user_choice" in payload["_next_step_hint"]
    assert "uvx" in payload["_next_step_hint"]
    assert wrap_tool_error_payload("nope") == {"success": False, "error": "nope"}

    missing = ToolMessage(content='{"error": "metric is required"}', name="monitor_query_metric_data", tool_call_id="c1")
    uvx_reply = AIMessage(content="建议采用替代方案：uvx fusion-monitor --target fusion-")
    choice = ToolMessage(content="请求选项无效", name="request_user_choice", tool_call_id="c2", status="error")
    assert step_has_unasked_missing_params([missing, uvx_reply])
    assert step_has_unasked_missing_params([missing, choice])

    failed_search = ToolMessage(
        content=(
            '{"success": true, "data": {"status": 400, "body": {"result": false, "code": "SCHEMA_INVALID", '
            '"message": "log_group_id: 该字段是必填项。; start: 该字段是必填项。; end: 该字段是必填项。"}}}'
        ),
        name="openapi_http",
        tool_call_id="search-1",
    )
    retry_call = AIMessage(
        content="",
        tool_calls=[{"id": "search-2", "name": "openapi_http", "args": {"method": "GET", "path": "log/search", "body": {"log_group_id": "default"}}}],
    )
    retry_ok = ToolMessage(
        content='{"success": true, "data": {"status": 200, "body": {"result": true, "data": {"items": [], "limit": 100}}}}',
        name="openapi_http",
        tool_call_id="search-2",
    )
    failed_call = AIMessage(
        content="",
        tool_calls=[{"id": "search-1", "name": "openapi_http", "args": {"method": "GET", "path": "log/search"}}],
    )
    other_ok = ToolMessage(
        content='{"success": true, "data": {"status": 200, "body": {"result": true, "data": {"items": []}}}}',
        name="openapi_http",
        tool_call_id="groups-1",
    )
    other_call = AIMessage(
        content="",
        tool_calls=[{"id": "groups-1", "name": "openapi_http", "args": {"method": "GET", "path": "log/groups"}}],
    )
    assert not step_has_unasked_missing_params([failed_call, failed_search, retry_call, retry_ok])
    assert step_has_unasked_missing_params([failed_call, failed_search, other_call, other_ok])
    assert is_substitute_plan_message(uvx_reply)
    assert not is_substitute_plan_message(choice)

    missing_exc = ValueError("Missing parameters")
    prompt = tool_graph_failure_user_prompt(missing_exc)
    assert "request_user_choice" in prompt
    assert "禁止编造" in prompt
    assert "并给出可执行的替代方案" not in prompt
    assert "uvx" not in tool_graph_failure_plain_text(missing_exc)
    sandbox_exc = PermissionError("command not in whitelist")
    assert "uvx" in tool_graph_failure_user_prompt(sandbox_exc)
    assert MISSING_PARAMS_CHOICE_HINT in prompt


def test_resolve_planned_execution_compact_limits_scales_with_working_budget():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import (
        planned_execution_compact_limits_for_request,
        resolve_planned_execution_compact_limits,
    )

    assert resolve_planned_execution_compact_limits() == (1500, 1000)
    assert resolve_planned_execution_compact_limits(input_working_tokens=None) == (1500, 1000)
    assert resolve_planned_execution_compact_limits(input_working_tokens=0) == (1500, 1000)
    assert resolve_planned_execution_compact_limits(input_working_tokens=6800) == (1500, 1000)

    tool_chars, ai_chars = resolve_planned_execution_compact_limits(input_working_tokens=186_000)
    assert tool_chars == 37_200
    assert ai_chars == 27_352
    assert tool_chars > 1500
    assert ai_chars > 1000

    request = SimpleNamespace(
        extra_config={"input_working_tokens": 186_000},
        message_trim_config={"max_single_message_tokens": 37_200},
    )
    assert planned_execution_compact_limits_for_request(request) == (37_200, 27_352)
    assert planned_execution_compact_limits_for_request(SimpleNamespace(extra_config={})) == (1500, 1000)


def test_compact_planned_execution_messages_truncates_tool_and_ai_text():
    from langchain_core.messages import AIMessage, ToolMessage

    from apps.opspilot.metis.llm.agent.tool_execution_planner import compact_planned_execution_messages
    from apps.opspilot.metis.llm.common.tool_input import tool_input_request, user_input_artifact
    from apps.opspilot.utils.pending_question import TERMINAL_CHOICE_METADATA, messages_include_terminal_choice

    question = "请选择要查询的指标"
    messages = [
        ToolMessage(content="t" * 5000, tool_call_id="c1", name="lookup", artifact=user_input_artifact(question, ["CPU", "内存"])),
        AIMessage(content="a" * 3000, response_metadata={TERMINAL_CHOICE_METADATA: "card-id"}),
        AIMessage(content="keep tool call", tool_calls=[{"id": "1", "name": "x", "args": {}}]),
    ]
    out = compact_planned_execution_messages(messages, max_tool_chars=120, max_ai_chars=80)
    assert len(out[0].content) <= 120
    assert out[0].content.endswith("...(truncated)")
    assert tool_input_request(out[0]) == {"question": question, "options": ["CPU", "内存"]}
    assert len(out[1].content) <= 80
    assert messages_include_terminal_choice([out[1]])
    assert out[2].content == "keep tool call"


def test_compact_openapi_page_keeps_later_row_titles():
    import json

    from langchain_core.messages import ToolMessage

    from apps.opspilot.metis.llm.agent.tool_execution_planner import compact_planned_execution_messages

    items = [
        {
            "alert_id": f"DRILL-{index:04d}",
            "title": f"host-{index} 下单失败",
            "content": "连接数据库超时，" + ("详情" * 30),
            "status": "pending",
            "level": "Error",
        }
        for index in range(20)
    ]
    payload = {
        "success": True,
        "data": {
            "status": 200,
            "body": {"result": True, "data": {"count": 51, "page": 1, "page_size": 20, "items": items}},
        },
    }
    raw = json.dumps(payload, ensure_ascii=False)
    assert len(raw) > 1500
    out = compact_planned_execution_messages(
        [ToolMessage(content=raw, tool_call_id="c1", name="openapi_http")],
        max_tool_chars=1500,
    )
    parsed = json.loads(out[0].content)
    assert len(out[0].content) <= 1500
    assert parsed["coverage"]["total"] == 51
    assert [row["title"] for row in parsed["index"]][:3] == [
        "host-0 下单失败",
        "host-1 下单失败",
        "host-2 下单失败",
    ]
    assert "host-19 下单失败" in out[0].content


def test_compact_openapi_limit_list_keeps_host_index():
    import json

    from langchain_core.messages import ToolMessage

    from apps.opspilot.metis.llm.agent.tool_execution_planner import compact_planned_execution_messages

    items = [
        {
            "message": f"checkout failed on web-{index} " + ("detail " * 40),
            "fields": {"level": "ERROR", "app": "checkout-web", "host": f"web-{index}"},
            "truncated": False,
            "time": "2026-12-21T10:00:00Z",
        }
        for index in range(100)
    ]
    payload = {
        "success": True,
        "data": {"status": 200, "body": {"result": True, "data": {"limit": 100, "items": items}}},
    }
    raw = json.dumps(payload, ensure_ascii=False)
    assert len(raw) > 37200
    out = compact_planned_execution_messages(
        [ToolMessage(content=raw, tool_call_id="c1", name="openapi_http")],
        max_tool_chars=37200,
    )
    parsed = json.loads(out[0].content)
    assert len(out[0].content) <= 37200
    assert parsed["coverage"]["truncated"] is True
    assert parsed["coverage"]["limit"] == 100
    assert [row["host"] for row in parsed["index"]] == [f"web-{index}" for index in range(100)]


def test_compact_pod_logs_keeps_tail_error_and_forbids_retry():
    from langchain_core.messages import ToolMessage

    from apps.opspilot.metis.llm.agent.tool_execution_planner import compact_planned_execution_messages

    body = ("INFO heartbeat " + ("x" * 40) + "\n") * 80 + "ERROR boom RESOURCE_DOES_NOT_EXIST"
    out = compact_planned_execution_messages(
        [ToolMessage(content=body, tool_call_id="c1", name="get_kubernetes_pod_logs")],
        max_tool_chars=180,
        max_ai_chars=80,
    )
    text = out[0].content
    assert len(text) <= 180
    assert "RESOURCE_DOES_NOT_EXIST" in text
    assert "禁止" in text
    assert not text.endswith("...(truncated)")


def test_compact_pod_restart_evidence_keeps_previous_tail():
    import json

    from langchain_core.messages import ToolMessage

    from apps.opspilot.metis.llm.agent.tool_execution_planner import compact_planned_execution_messages

    payload = {
        "pod_name": "px",
        "namespace": "ns",
        "clock": {"finished_at": "2026-09-04T05:00:00+00:00", "started_at": "2026-09-04T05:01:00+00:00"},
        "last_state": {"reason": "Error", "exit_code": 1},
        "events": [{"reason": "BackOff", "message": "x" * 400}],
        "logs": {
            "previous_tail": {"available": True, "content": ("INFO " + "y" * 80 + "\n") * 40 + "ERROR boom RESOURCE_DOES_NOT_EXIST"},
            "current_tail": {"skipped": True},
            "current_head": {"skipped": True},
        },
        "missing": [],
    }
    out = compact_planned_execution_messages(
        [ToolMessage(content=json.dumps(payload, ensure_ascii=False), tool_call_id="c1", name="collect_pod_restart_evidence")],
        max_tool_chars=1800,
        max_ai_chars=80,
    )
    parsed = json.loads(out[0].content)
    assert parsed["clock"]["finished_at"].startswith("2026-09-04T05:00:00")
    assert "RESOURCE_DOES_NOT_EXIST" in parsed["logs"]["previous_tail"]["content"]


def test_compact_execute_skill_json_keeps_all_entries_under_budget():
    """AD 列举结果被 1500 字预算压缩后仍应保留全部 sAMAccountName。"""
    import json

    from langchain_core.messages import ToolMessage

    from apps.opspilot.metis.llm.agent.tool_execution_planner import compact_planned_execution_messages

    entries = []
    for index in range(10):
        entries.append(
            {
                "sAMAccountName": f"user{index:02d}",
                "displayName": f"User {index:02d}",
                "mail": f"user{index:02d}@bktest.com.cn",
                "distinguishedName": f"CN=User{index:02d},CN=Users,DC=bktest,DC=com,DC=cn",
                "userAccountControl": 512,
                "description": "很长的描述" * 40,
                "lastLogonTimestamp": "2026-08-13 09:59:33.351587+00:00",
                "whenCreated": "2024-05-24 01:27:18+00:00",
                "whenChanged": "2026-08-13 09:59:33+00:00",
                "userPrincipalName": f"user{index:02d}@bktest.com.cn",
                "department": [],
                "title": [],
            }
        )
    payload = {
        "ok": True,
        "data": {
            "type": "user",
            "query": "*",
            "base_dn": "DC=bktest,DC=com,DC=cn",
            "count": 10,
            "entries": entries,
        },
    }
    raw = json.dumps(payload, ensure_ascii=False, indent=2)
    assert len(raw) > 1500
    out = compact_planned_execution_messages(
        [ToolMessage(content=raw, tool_call_id="c1", name="execute")],
        max_tool_chars=1500,
    )
    parsed = json.loads(out[0].content)
    assert parsed["ok"] is True
    assert parsed["data"]["count"] == 10
    assert len(parsed["data"]["entries"]) == 10
    names = [(item.get("sAMAccountName") if isinstance(item, dict) else item) for item in parsed["data"]["entries"]]
    assert names[0] == "user00"
    assert names[4] == "user04"
    assert names[9] == "user09"


def test_compact_analyze_deployment_keeps_parseable_issues_detail_under_budget():
    """60 对象分析结果被模型侧压缩后仍须可 JSON 解析，且保留 issues_detail。"""
    import json

    from langchain_core.messages import ToolMessage

    from apps.opspilot.metis.llm.agent.tool_execution_planner import compact_planned_execution_messages

    issues_detail = [
        {
            "severity": "high",
            "issue": f"未配置探针-{index}",
            "count": 59,
            "workloads": [f"scan-fixture-{i:03d} (bk-lite-scan-fixtures)" for i in range(59)],
        }
        for index in range(12)
    ]
    payload = {
        "cluster_name": "Kubernetes - 2",
        "total": 60,
        "healthy": 0,
        "problematic": 60,
        "issues_detail": issues_detail,
        "_report_emitted_capability": "config_analysis_report",
        "_next_step_hint": "结构化配置检查报告已通过界面卡片展示。",
        "_deployments_full": [{"name": f"d-{i}", "namespace": "ns", "issues": ["x"]} for i in range(60)],
    }
    raw = json.dumps(payload, ensure_ascii=False)
    assert len(raw) > 1500

    out = compact_planned_execution_messages(
        [ToolMessage(content=raw, tool_call_id="a1", name="analyze_deployment_configurations")],
        max_tool_chars=1500,
    )
    compact = json.loads(out[0].content)
    assert compact["problematic"] == 60
    assert compact.get("issues_detail")
    assert compact.get("_deployments_full_omitted") is True
    assert "不要因 workloads 列表缩短而重跑" in compact["_next_step_hint"]
    assert len(out[0].content) <= 1500


def test_colocate_mlops_predict_with_monitor_query():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import (
        _MLOPS_MONITOR_LINK_HINT,
        ToolExecutionPlan,
        ToolExecutionStep,
        colocate_mlops_predict_with_monitor_query,
    )

    plan = ToolExecutionPlan(
        goal="预测磁盘",
        steps=[
            ToolExecutionStep(objective="查询磁盘时序", tools=["monitor_list_object_metrics", "monitor_query_metric_data"]),
            ToolExecutionStep(objective="把查询结果交给预测", tools=["mlops_predict_timeseries"]),
        ],
    )
    fixed = colocate_mlops_predict_with_monitor_query(
        plan,
        {"monitor_list_object_metrics", "monitor_query_metric_data", "mlops_predict_timeseries"},
        max_tools_per_step=4,
    )
    assert len(fixed.steps) == 1
    assert fixed.steps[0].tools == [
        "monitor_list_object_metrics",
        "monitor_query_metric_data",
        "mlops_predict_timeseries",
    ]
    assert "禁止把监控点写入 data" in fixed.steps[0].objective
    assert "原样复制" in _MLOPS_MONITOR_LINK_HINT


def test_enforce_list_metrics_with_query_keeps_catalog_visible():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep, enforce_list_metrics_with_query

    plan = ToolExecutionPlan(
        goal="查CPU",
        steps=[ToolExecutionStep(objective="查询时序", tools=["monitor_query_metric_data"])],
    )
    fixed = enforce_list_metrics_with_query(
        plan,
        {"monitor_list_object_metrics", "monitor_query_metric_data"},
        max_tools_per_step=4,
    )
    assert fixed.steps[0].tools == ["monitor_list_object_metrics", "monitor_query_metric_data"]

    already = ToolExecutionPlan(
        goal="查CPU",
        steps=[
            ToolExecutionStep(
                objective="列指标并查询",
                tools=["monitor_list_object_metrics", "monitor_query_metric_data"],
            )
        ],
    )
    unchanged = enforce_list_metrics_with_query(
        already,
        {"monitor_list_object_metrics", "monitor_query_metric_data"},
        max_tools_per_step=4,
    )
    assert unchanged.steps[0].tools == ["monitor_list_object_metrics", "monitor_query_metric_data"]


@pytest.mark.asyncio
async def test_planner_injects_list_metrics_into_query_only_step():
    tools = [
        _tool("monitor_list_object_metrics", "列指标"),
        _tool("monitor_query_metric_data", "查时序"),
    ]

    class FakeLLM:
        async def ainvoke(self, messages, config=None):
            return AIMessage(content='{"goal":"查CPU","steps":[{"objective":"查询时序","tools":["monitor_query_metric_data"]}]}')

    plan = await ToolExecutionPlanner(FakeLLM()).plan("查 fusion-collector 的CPU", tools)
    assert plan.steps[0].tools[0] == "monitor_list_object_metrics"
    assert "monitor_query_metric_data" in plan.steps[0].tools


def test_enforce_k8s_namespace_lookup_first_prepends_resolve_step():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep, enforce_k8s_namespace_lookup_first

    plan = ToolExecutionPlan(
        goal="RCA",
        steps=[ToolExecutionStep(objective="诊断 Pod", tools=["diagnose_kubernetes_pod_issues"])],
    )
    fixed = enforce_k8s_namespace_lookup_first(
        plan,
        {
            "resolve_k8s_target_from_alert",
            "diagnose_kubernetes_pod_issues",
            "get_kubernetes_pod_logs",
        },
        max_steps=4,
    )
    assert fixed.steps[0].tools == ["resolve_k8s_target_from_alert"]
    assert fixed.steps[1].tools == ["diagnose_kubernetes_pod_issues"]

    with_prep = ToolExecutionPlan(
        goal="RCA",
        steps=[
            ToolExecutionStep(objective="确认时间", tools=["current_time"]),
            ToolExecutionStep(objective="诊断 Pod", tools=["diagnose_kubernetes_pod_issues"]),
        ],
    )
    fixed_mid = enforce_k8s_namespace_lookup_first(
        with_prep,
        {"resolve_k8s_target_from_alert", "current_time", "diagnose_kubernetes_pod_issues"},
        max_steps=4,
    )
    assert [step.tools for step in fixed_mid.steps] == [
        ["current_time"],
        ["resolve_k8s_target_from_alert"],
        ["diagnose_kubernetes_pod_issues"],
    ]


def test_enforce_k8s_namespace_lookup_strips_cluster_wide_scans():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep, enforce_k8s_namespace_lookup_first

    packed = ToolExecutionPlan(
        goal="RCA",
        steps=[
            ToolExecutionStep(
                objective="定位 Pod",
                tools=["resolve_k8s_target_from_alert", "list_kubernetes_pods", "list_kubernetes_events"],
            )
        ],
    )
    fixed_packed = enforce_k8s_namespace_lookup_first(
        packed,
        {
            "resolve_k8s_target_from_alert",
            "list_kubernetes_pods",
            "list_kubernetes_events",
            "diagnose_kubernetes_pod_issues",
        },
        max_steps=4,
    )
    assert [step.tools for step in fixed_packed.steps] == [["resolve_k8s_target_from_alert"]]

    scanned = ToolExecutionPlan(
        goal="RCA",
        steps=[
            ToolExecutionStep(objective="扫全集群", tools=["list_kubernetes_pods", "list_kubernetes_events"]),
            ToolExecutionStep(objective="诊断 Pod", tools=["diagnose_kubernetes_pod_issues"]),
        ],
    )
    fixed_scanned = enforce_k8s_namespace_lookup_first(
        scanned,
        {
            "resolve_k8s_target_from_alert",
            "list_kubernetes_pods",
            "list_kubernetes_events",
            "diagnose_kubernetes_pod_issues",
        },
        max_steps=4,
    )
    assert [step.tools for step in fixed_scanned.steps] == [
        ["resolve_k8s_target_from_alert"],
        ["diagnose_kubernetes_pod_issues"],
    ]


def test_enforce_k8s_namespace_lookup_skips_resolve_after_cluster_discovery(caplog):
    import logging

    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep, enforce_k8s_namespace_lookup_first

    caplog.set_level(logging.INFO, logger="opspilot")
    plan = ToolExecutionPlan(
        goal="统计今天重启",
        steps=[
            ToolExecutionStep(objective="找高频重启", tools=["get_high_restart_kubernetes_pods"]),
            ToolExecutionStep(objective="事件时间线", tools=["get_resource_events_timeline"]),
        ],
    )
    fixed = enforce_k8s_namespace_lookup_first(
        plan,
        {
            "resolve_k8s_target_from_alert",
            "get_high_restart_kubernetes_pods",
            "get_resource_events_timeline",
        },
        max_steps=4,
    )
    assert [step.tools for step in fixed.steps] == [
        ["get_high_restart_kubernetes_pods"],
        ["get_resource_events_timeline"],
    ]
    records = [rec for rec in caplog.records if rec.name == "opspilot" and rec.msg.startswith("DeepAgent 规划硬校验：前置发现工具已带 namespace，跳过插入反查")]
    assert len(records) == 1
    assert records[0].args == (["get_high_restart_kubernetes_pods"],)
    assert "get_high_restart_kubernetes_pods" in records[0].getMessage()


def test_drop_cluster_scan_tools_for_known_pod_diagnose():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import (
        ToolExecutionPlan,
        ToolExecutionStep,
        drop_cluster_scan_tools_for_known_pod_diagnose,
    )

    plan = ToolExecutionPlan(
        goal="分析指定 Pod 重启",
        steps=[
            ToolExecutionStep(
                objective="诊断",
                tools=["diagnose_kubernetes_pod_issues", "list_kubernetes_events", "describe_kubernetes_resource"],
            ),
            ToolExecutionStep(objective="扫集群", tools=["analyze_pod_restart_pattern", "list_kubernetes_pods"]),
            ToolExecutionStep(objective="上一轮日志", tools=["get_kubernetes_previous_pod_logs"]),
        ],
    )
    fixed = drop_cluster_scan_tools_for_known_pod_diagnose(plan)
    assert [step.tools for step in fixed.steps] == [
        ["diagnose_kubernetes_pod_issues"],
        ["get_kubernetes_previous_pod_logs"],
    ]

    mixed = ToolExecutionPlan(
        goal="先巡检再诊断",
        steps=[
            ToolExecutionStep(objective="高重启名单", tools=["get_high_restart_kubernetes_pods"]),
            ToolExecutionStep(objective="诊断", tools=["diagnose_kubernetes_pod_issues"]),
        ],
    )
    kept = drop_cluster_scan_tools_for_known_pod_diagnose(mixed)
    assert [step.tools for step in kept.steps] == [
        ["get_high_restart_kubernetes_pods"],
        ["diagnose_kubernetes_pod_issues"],
    ]


def test_collapse_known_pod_restart_to_evidence_tool_only_for_restart_reason():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import (
        ToolExecutionPlan,
        ToolExecutionStep,
        collapse_known_pod_restart_to_evidence_tool,
        is_pod_restart_reason_query,
    )

    available = {
        "current_time",
        "resolve_k8s_target_from_alert",
        "diagnose_kubernetes_pod_issues",
        "get_kubernetes_pod_logs",
        "get_kubernetes_previous_pod_logs",
        "get_resource_events_timeline",
        "collect_pod_restart_evidence",
    }
    noisy = ToolExecutionPlan(
        goal="分析重启",
        steps=[
            ToolExecutionStep(objective="对时", tools=["current_time"]),
            ToolExecutionStep(objective="反查", tools=["resolve_k8s_target_from_alert"]),
            ToolExecutionStep(objective="诊断", tools=["diagnose_kubernetes_pod_issues"]),
            ToolExecutionStep(objective="当前日志", tools=["get_kubernetes_pod_logs"]),
            ToolExecutionStep(objective="上一轮日志", tools=["get_kubernetes_previous_pod_logs"]),
            ToolExecutionStep(objective="事件", tools=["get_resource_events_timeline"]),
        ],
    )
    restart_q = "分析 argocd/argocd-repo-server-f6d44484c-kkss8 频繁重启的原因"
    assert is_pod_restart_reason_query(restart_q) is True
    collapsed = collapse_known_pod_restart_to_evidence_tool(noisy, available, user_message=restart_q)
    assert [step.tools for step in collapsed.steps] == [
        ["current_time"],
        ["resolve_k8s_target_from_alert"],
        ["collect_pod_restart_evidence"],
    ]

    alert_q = "告警：Unhealthy（kubernetes，bk-lite-k3s，nacos-0） 检测到异常\nReadiness probe failed"
    assert is_pod_restart_reason_query(alert_q) is False
    kept_alert = collapse_known_pod_restart_to_evidence_tool(noisy, available, user_message=alert_q)
    assert [step.tools for step in kept_alert.steps] == [step.tools for step in noisy.steps]

    rca_prompt = "你是 Kubernetes 集群 RCA 助手。\n## 告警怎么读\n"
    kept_prompt = collapse_known_pod_restart_to_evidence_tool(
        noisy,
        available,
        user_message="这个 Pod 为什么重启",
        agent_system_prompt=rca_prompt,
    )
    assert [step.tools for step in kept_prompt.steps] == [step.tools for step in noisy.steps]

    assert is_pod_restart_reason_query("看看 argocd-repo-server 当前日志") is False
    assert is_pod_restart_reason_query("按重启时间列出最近 10 个重启的 Pod") is False
    assert is_pod_restart_reason_query("巡检 Deployment 探针配置") is False
    kept_logs = collapse_known_pod_restart_to_evidence_tool(
        noisy,
        available,
        user_message="看看 argocd-repo-server 当前日志",
    )
    assert [step.tools for step in kept_logs.steps] == [step.tools for step in noisy.steps]

    for list_q in ("列出频繁重启的 Pod", "哪些 Pod 频繁重启", "有 CrashLoopBackOff"):
        assert is_pod_restart_reason_query(list_q) is False
        kept_list = collapse_known_pod_restart_to_evidence_tool(noisy, available, user_message=list_q)
        assert [step.tools for step in kept_list.steps] == [step.tools for step in noisy.steps]
        assert all("collect_pod_restart_evidence" not in (step.tools or []) for step in kept_list.steps)

    empty = ToolExecutionPlan(goal="名单", steps=[])
    inserted = collapse_known_pod_restart_to_evidence_tool(empty, available, user_message="列出频繁重启的 Pod")
    assert inserted.steps == []
    assert is_pod_restart_reason_query("分析 Deployment 的重启策略") is False
    assert is_pod_restart_reason_query("帮我分析一下重启") is False
    assert is_pod_restart_reason_query("集群里有很多 CrashLoopBackOff 怎么办") is False
    assert is_pod_restart_reason_query("这个 Pod 为什么重启") is True
    collapsed_deixis = collapse_known_pod_restart_to_evidence_tool(noisy, available, user_message="这个 Pod 为什么重启")
    assert [step.tools for step in collapsed_deixis.steps] == [
        ["current_time"],
        ["resolve_k8s_target_from_alert"],
        ["collect_pod_restart_evidence"],
    ]


def test_rewrite_high_restart_to_recent_for_time_sort():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import (
        ToolExecutionPlan,
        ToolExecutionStep,
        rewrite_high_restart_to_recent_for_time_sort,
    )

    available = {"get_high_restart_kubernetes_pods", "get_recently_restarted_kubernetes_pods"}
    plan = ToolExecutionPlan(
        goal="按重启时间列最近 Pod",
        steps=[ToolExecutionStep(objective="找高频重启", tools=["get_high_restart_kubernetes_pods"])],
    )
    fixed = rewrite_high_restart_to_recent_for_time_sort(
        plan,
        available,
        user_message="按照重启时间排序，列出最近的 10 个重启的 pod，并展示重启时间和次数",
    )
    assert [step.tools for step in fixed.steps] == [["get_recently_restarted_kubernetes_pods"]]

    count_only = rewrite_high_restart_to_recent_for_time_sort(
        plan,
        available,
        user_message="找出累计重启次数很高的不稳定 Pod",
    )
    assert [step.tools for step in count_only.steps] == [["get_high_restart_kubernetes_pods"]]

    mixed = ToolExecutionPlan(
        goal="先名单再诊断",
        steps=[
            ToolExecutionStep(objective="高重启名单", tools=["get_high_restart_kubernetes_pods"]),
            ToolExecutionStep(objective="诊断", tools=["diagnose_kubernetes_pod_issues"]),
        ],
    )
    kept = rewrite_high_restart_to_recent_for_time_sort(
        mixed,
        available | {"diagnose_kubernetes_pod_issues"},
        user_message="按照重启时间排序，列出最近的 10 个重启的 pod",
    )
    assert [step.tools for step in kept.steps] == [
        ["get_high_restart_kubernetes_pods"],
        ["diagnose_kubernetes_pod_issues"],
    ]


def test_enforce_k8s_namespace_lookup_first_prepends_for_previous_logs():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep, enforce_k8s_namespace_lookup_first

    plan = ToolExecutionPlan(
        goal="上一轮日志",
        steps=[ToolExecutionStep(objective="取 previous 日志", tools=["get_kubernetes_previous_pod_logs"])],
    )
    fixed = enforce_k8s_namespace_lookup_first(
        plan,
        {"resolve_k8s_target_from_alert", "get_kubernetes_previous_pod_logs"},
        max_steps=4,
    )
    assert [step.tools for step in fixed.steps] == [
        ["resolve_k8s_target_from_alert"],
        ["get_kubernetes_previous_pod_logs"],
    ]


def test_drop_k8s_followup_steps_after_unresolved_target():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionStep, drop_k8s_followup_steps_after_unresolved_target

    kept = drop_k8s_followup_steps_after_unresolved_target(
        [
            ToolExecutionStep(objective="诊断", tools=["diagnose_kubernetes_pod_issues"]),
            ToolExecutionStep(objective="反查", tools=["resolve_k8s_target_from_alert"]),
            ToolExecutionStep(objective="写报告", tools=["generate_attachment_file"]),
        ]
    )
    assert [step.tools for step in kept] == [["generate_attachment_file"]]


def test_drop_alternative_inventory_followups_skips_monitor_after_cmdb_hit():
    from langchain_core.messages import ToolMessage

    from apps.opspilot.metis.llm.agent.tool_execution_planner import (
        ToolExecutionStep,
        drop_alternative_inventory_followups,
        step_has_host_inventory_data,
    )

    cmdb_hit = [
        ToolMessage(
            content='{"success": true, "data": [{"name": "fusion-collector", "inst_uuid": "u1"}]}',
            name="cmdb_search_instances",
            tool_call_id="cmdb-1",
        )
    ]
    assert step_has_host_inventory_data(cmdb_hit, ["cmdb_search_instances"])
    skipped = drop_alternative_inventory_followups(
        current_tools=["cmdb_search_instances"],
        pending_steps=[
            ToolExecutionStep(objective="若CMDB无数据则查监控", tools=["monitor_list_objects"]),
            ToolExecutionStep(objective="列出监控主机", tools=["monitor_list_object_instances"]),
        ],
        messages=cmdb_hit,
    )
    assert skipped == []

    empty = [
        ToolMessage(
            content='{"success": true, "data": []}',
            name="cmdb_search_instances",
            tool_call_id="cmdb-empty",
        )
    ]
    pending = [ToolExecutionStep(objective="查监控", tools=["monitor_list_object_instances"])]
    assert (
        drop_alternative_inventory_followups(
            current_tools=["cmdb_search_instances"],
            pending_steps=pending,
            messages=empty,
        )
        == pending
    )


def test_drop_alternative_inventory_followups_keeps_metric_chain():
    from langchain_core.messages import ToolMessage

    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionStep, drop_alternative_inventory_followups

    cmdb_hit = [
        ToolMessage(
            content='{"success": true, "data": [{"inst_uuid": "u1", "monitor_id": "m1"}]}',
            name="cmdb_search_instances",
            tool_call_id="cmdb-1",
        )
    ]
    pending = [
        ToolExecutionStep(objective="查CPU", tools=["monitor_query_metric_data"]),
    ]
    assert (
        drop_alternative_inventory_followups(
            current_tools=["cmdb_search_instances"],
            pending_steps=pending,
            messages=cmdb_hit,
        )
        == pending
    )


def test_merge_replanned_pending_steps_keeps_uncovered_followups():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionStep, merge_replanned_pending_steps

    merged = merge_replanned_pending_steps(
        [ToolExecutionStep(objective="获取集群节点列表", tools=["list_kubernetes_nodes"])],
        [
            ToolExecutionStep(objective="检查 PVC", tools=["check_pvc_capacity"]),
            ToolExecutionStep(objective="评估业务影响", tools=["list_kubernetes_events"]),
        ],
    )
    assert [step.tools for step in merged] == [
        ["list_kubernetes_nodes"],
        ["check_pvc_capacity"],
        ["list_kubernetes_events"],
    ]


def test_merge_replanned_pending_steps_skips_already_covered_followups():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionStep, merge_replanned_pending_steps

    merged = merge_replanned_pending_steps(
        [
            ToolExecutionStep(objective="检查存储", tools=["check_pvc_capacity", "list_kubernetes_events"]),
        ],
        [
            ToolExecutionStep(objective="检查存储", tools=["check_pvc_capacity"]),
            ToolExecutionStep(objective="评估业务影响", tools=["list_kubernetes_events"]),
        ],
    )
    assert [step.objective for step in merged] == ["检查存储", "评估业务影响"]


@pytest.mark.asyncio
async def test_planner_normalize_hard_enforces_namespace_lookup():
    tools = [
        _tool("resolve_k8s_target_from_alert", "反查"),
        _tool("diagnose_kubernetes_pod_issues", "诊断"),
    ]

    class FakeLLM:
        async def ainvoke(self, messages, config=None):
            return AIMessage(
                content=json.dumps(
                    {
                        "goal": "定位",
                        "steps": [{"objective": "直接诊断", "tools": ["diagnose_kubernetes_pod_issues"]}],
                    },
                    ensure_ascii=False,
                )
            )

    plan = await ToolExecutionPlanner(FakeLLM()).plan("Unhealthy server-xxx", tools)
    assert plan.steps[0].tools == ["resolve_k8s_target_from_alert"]
    assert plan.steps[1].tools == ["diagnose_kubernetes_pod_issues"]


@pytest.mark.asyncio
async def test_planner_keeps_use_skills_sentinel_when_packages_present():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import USE_SKILLS_TOOL_NAME

    tools = [_tool("shell", "执行命令")]
    packages = [{"name": "kubernetes-specialist", "description": "排查 K8s Pod / Event"}]

    class FakeLLM:
        def __init__(self):
            self.messages = None

        async def ainvoke(self, messages, config=None):
            self.messages = messages
            return AIMessage(
                content=json.dumps(
                    {
                        "goal": "按技能排查",
                        "steps": [{"objective": "读取技能并执行", "tools": [USE_SKILLS_TOOL_NAME]}],
                    },
                    ensure_ascii=False,
                )
            )

    llm = FakeLLM()
    plan = await ToolExecutionPlanner(llm).plan("用 k8s 技能排查 Pod", tools, skill_packages=packages)
    assert plan.steps[0].tools == [USE_SKILLS_TOOL_NAME]
    prompt = "\n".join(str(message.content) for message in llm.messages)
    assert "可用技能包" in prompt
    assert "kubernetes-specialist" in prompt
    assert USE_SKILLS_TOOL_NAME in prompt


@pytest.mark.asyncio
async def test_planner_drops_use_skills_without_packages():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import USE_SKILLS_TOOL_NAME

    tools = [_tool("shell", "执行命令")]

    class FakeLLM:
        async def ainvoke(self, messages, config=None):
            return AIMessage(
                content=json.dumps(
                    {
                        "goal": "闲聊",
                        "steps": [{"objective": "误挂技能", "tools": [USE_SKILLS_TOOL_NAME]}],
                    },
                    ensure_ascii=False,
                )
            )

    plan = await ToolExecutionPlanner(FakeLLM()).plan("你好", tools, skill_packages=[])
    assert plan.steps == []


@pytest.mark.asyncio
async def test_empty_plan_names_skill_forces_runtime():
    """用户点名要用技能做事，规划器交回空步骤时仍要进入技能运行时。"""
    from apps.opspilot.metis.llm.agent.tool_execution_planner import USE_SKILLS_TOOL_NAME

    packages = [{"name": "slack-gif-creator", "description": "做 Slack 表情动图", "triggers": ["slack-gif-creator"]}]

    class FakeLLM:
        async def ainvoke(self, messages, config=None):
            return AIMessage(content=json.dumps({"goal": "制作表情", "steps": []}, ensure_ascii=False))

    message = "请用 Slack GIF 技能做一张 128×128 的表情动画。画一个圆从左边滚到右边，大约 1 秒，保存成 gif。"
    plan = await ToolExecutionPlanner(FakeLLM()).plan(message, [], skill_packages=packages)
    assert [step.tools for step in plan.steps] == [[USE_SKILLS_TOOL_NAME, "generate_attachment_file"]]

    delivered = await ToolExecutionPlanner(FakeLLM()).plan(message, [_tool("generate_attachment_file")], skill_packages=packages)
    assert [step.tools for step in delivered.steps] == [[USE_SKILLS_TOOL_NAME, "generate_attachment_file"]]

    short = await ToolExecutionPlanner(FakeLLM()).plan("用 slack 生成一个转圈的 gif，1秒左右即可", [], skill_packages=packages)
    assert [step.tools for step in short.steps] == [[USE_SKILLS_TOOL_NAME, "generate_attachment_file"]]

    greeting = await ToolExecutionPlanner(FakeLLM()).plan("你好", [], skill_packages=packages)
    assert greeting.steps == []

    weather = await ToolExecutionPlanner(FakeLLM()).plan("今天天气怎么样", [], skill_packages=packages)
    assert weather.steps == []


def test_attachment_step_produced_file_requires_download_url():
    from langchain_core.messages import ToolMessage

    from apps.opspilot.metis.llm.agent.tool_execution_planner import attachment_step_produced_file
    from apps.opspilot.metis.llm.tools.resident_builtins import looks_like_attachment_file_task

    prose = [AIMessage(content="已完成 v1.1 重新生成：主机磁盘资源_v1.1.docx")]
    skipped = [
        ToolMessage(
            content='{"skipped": true, "message": "本轮已生成文件"}',
            name="generate_attachment_file",
            tool_call_id="1",
        )
    ]
    created = [
        ToolMessage(
            content='{"filename": "主机磁盘资源_v1.1.docx", "file_url": "/api/v1/workflow_attachment/download/x"}',
            name="generate_attachment_file",
            tool_call_id="2",
        )
    ]
    history = [{"role": "assistant", "content": "报告已写好。\n已生成文件：主机磁盘资源_v1.0.docx"}]
    assert looks_like_attachment_file_task("文档没有论据，需加入表格展示所有主机的均值和预测峰值", conversation_messages=history) is True
    assert attachment_step_produced_file(prose) is False
    assert attachment_step_produced_file(skipped) is False
    assert attachment_step_produced_file(created) is True


def test_enforce_generate_attachment_file_injects_when_empty_plan():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import (
        GENERATE_ATTACHMENT_FILE_TOOL_NAME,
        ToolExecutionPlan,
        _ensure_forced_steps,
        collect_generated_attachment_filenames,
        conversation_has_generated_attachment,
    )
    from apps.opspilot.metis.llm.tools.resident_builtins import forced_resident_steps, looks_like_attachment_file_task

    assert looks_like_attachment_file_task("RC 数据", "你是月报生成器，输出 .md 文件") is False
    assert looks_like_attachment_file_task("你好", "月报生成器") is False
    assert looks_like_attachment_file_task("现在几点了", "【附件生成】才调用 generate_attachment_file") is False
    assert looks_like_attachment_file_task("写一份运维月报", "普通助手") is True
    assert looks_like_attachment_file_task("文件内容是什么") is False
    assert looks_like_attachment_file_task("这个上传的 txt 讲了什么") is False
    assert looks_like_attachment_file_task("生成一个excel文件") is True
    assert looks_like_attachment_file_task("请制作 HTML 报告") is True
    assert looks_like_attachment_file_task("讲解如何制作 HTML 报告") is False
    revision = "报告中要有表格展示每个主机的概况"
    assert looks_like_attachment_file_task(revision) is False
    prior_file = [{"name": "generate_attachment_file", "content": '{"filename":"报告.docx","file_url":"/api/proxy/x"}'}]
    assert looks_like_attachment_file_task(revision, conversation_messages=prior_file) is True
    assert looks_like_attachment_file_task("文件内容是什么", conversation_messages=prior_file) is False
    prose_history = [
        {"role": "system", "content": "文件名用 .pptx"},
        {"role": "assistant", "content": "已生成 Word 报告：主机磁盘资源未来7天风险趋势分析报告.docx"},
        {"role": "user", "content": revision},
    ]
    linked_history = [
        {
            "role": "assistant",
            "content": (
                "已生成 Word 报告：主机磁盘资源未来7天风险趋势分析报告.docx "
                "file_url=/api/proxy/opspilot/bot_mgmt/workflow_attachment/download/tok/ "
                "filename=主机磁盘资源未来7天风险趋势分析报告.docx"
            ),
        },
    ]
    assert looks_like_attachment_file_task(revision, conversation_messages=prose_history) is True
    assert looks_like_attachment_file_task(revision, conversation_messages=linked_history) is True
    assert looks_like_attachment_file_task(revision, conversation_messages=[{"role": "system", "content": "文件名用 .pptx"}]) is False
    example_history = [
        {"role": "assistant", "content": "例如可以把结果存成 月报.docx，这次先看正文。比如 data.xlsx 也只是举例。"},
    ]
    assert looks_like_attachment_file_task(revision, conversation_messages=example_history) is False
    font_edit = "重点介绍广州各区美食，字体这些调整下，统一用微软雅黑字体"
    assert looks_like_attachment_file_task(font_edit) is False
    assert looks_like_attachment_file_task(font_edit, conversation_messages=prose_history) is True
    assert looks_like_attachment_file_task(font_edit, conversation_messages=linked_history) is True
    assert looks_like_attachment_file_task("现在还有没有没关的告警", conversation_messages=linked_history) is False
    visible_history = [AIMessage(content="已生成 Word 报告：主机磁盘资源未来7天风险趋势分析报告.docx")]
    assert conversation_has_generated_attachment(prose_history) is True
    assert collect_generated_attachment_filenames(prose_history) == ["主机磁盘资源未来7天风险趋势分析报告.docx"]
    assert looks_like_attachment_file_task(font_edit, conversation_messages=visible_history) is True
    assert collect_generated_attachment_filenames(visible_history) == ["主机磁盘资源未来7天风险趋势分析报告.docx"]
    assert conversation_has_generated_attachment(example_history) is False
    assert collect_generated_attachment_filenames(example_history) == []
    assert collect_generated_attachment_filenames(prior_file) == ["报告.docx"]
    revised = _ensure_forced_steps(
        ToolExecutionPlan(goal="改报告", steps=[]),
        forced_resident_steps(revision, {GENERATE_ATTACHMENT_FILE_TOOL_NAME}, conversation_messages=prior_file),
        max_steps=4,
    )
    assert revised.steps[0].tools == [GENERATE_ATTACHMENT_FILE_TOOL_NAME]

    fixed = _ensure_forced_steps(
        ToolExecutionPlan(goal="写月报", steps=[]),
        forced_resident_steps("请把 2026-06 运维月报导出成 md 文件", {GENERATE_ATTACHMENT_FILE_TOOL_NAME}),
        max_steps=4,
    )
    assert len(fixed.steps) == 1
    assert fixed.steps[0].tools == [GENERATE_ATTACHMENT_FILE_TOOL_NAME]


@pytest.mark.asyncio
async def test_planner_forces_attachment_tool_when_model_returns_empty_steps():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import GENERATE_ATTACHMENT_FILE_TOOL_NAME

    tools = [_tool(GENERATE_ATTACHMENT_FILE_TOOL_NAME, "生成可下载附件")]

    class FakeLLM:
        def __init__(self):
            self.messages = None

        async def ainvoke(self, messages, config=None):
            self.messages = messages
            return AIMessage(content='{"goal":"写月报","steps":[]}')

    llm = FakeLLM()
    plan = await ToolExecutionPlanner(llm).plan(
        "请把 2026-06 运维月报导出成 md 文件",
        tools,
        agent_system_prompt="你是助手",
    )
    assert plan.steps
    assert GENERATE_ATTACHMENT_FILE_TOOL_NAME in plan.steps[0].tools
    prompt = "\n".join(str(message.content) for message in llm.messages)
    assert "generate_attachment_file" in prompt
    assert "询问已有或上传文件的内容时不要规划" in prompt


@pytest.mark.asyncio
async def test_planner_aligns_use_skills_to_declared_source_tool():
    """技能包声明 source_tool 后，纯 __use_skills__ 步应对齐到业务工具。"""
    from apps.opspilot.metis.llm.agent.tool_execution_planner import (
        ANALYZE_DEPLOYMENT_CONFIGURATIONS_TOOL_NAME,
        USE_SKILLS_TOOL_NAME,
        ToolExecutionPlanner,
    )

    tools = [_tool(ANALYZE_DEPLOYMENT_CONFIGURATIONS_TOOL_NAME, "分析 Deployment 配置")]
    skill_packages = [
        {
            "name": "kubernetes-configuration",
            "description": "K8s 配置检查",
            "capabilities": ["config_analysis_report", "repair_diff_report"],
            "reports": {
                "config_analysis": {
                    "source_tool": ANALYZE_DEPLOYMENT_CONFIGURATIONS_TOOL_NAME,
                    "event": "config_analysis_report",
                }
            },
        }
    ]

    class FakeLLM:
        async def ainvoke(self, messages, config=None):
            return AIMessage(content=('{"goal":"检查配置","steps":[{"objective":"按技能包检查","tools":["' + USE_SKILLS_TOOL_NAME + '"]}]}'))

    plan = await ToolExecutionPlanner(FakeLLM()).plan(
        "使用技能查看 k8s 集群下所有的工作负载有没有配置问题",
        tools,
        skill_packages=skill_packages,
    )
    assert plan.steps
    assert plan.steps[0].tools == [ANALYZE_DEPLOYMENT_CONFIGURATIONS_TOOL_NAME]
    assert USE_SKILLS_TOOL_NAME not in plan.steps[0].tools


def test_enforce_source_tool_rewrites_bare_use_skills_only():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import (
        ANALYZE_DEPLOYMENT_CONFIGURATIONS_TOOL_NAME,
        USE_SKILLS_TOOL_NAME,
        ToolExecutionPlan,
        ToolExecutionStep,
        enforce_skill_report_source_tools,
    )

    plan = ToolExecutionPlan(
        goal="检查配置",
        steps=[ToolExecutionStep(objective="读技能包", tools=[USE_SKILLS_TOOL_NAME])],
    )
    fixed = enforce_skill_report_source_tools(
        plan,
        {ANALYZE_DEPLOYMENT_CONFIGURATIONS_TOOL_NAME, USE_SKILLS_TOOL_NAME},
        skill_packages=[{"capabilities": ["config_analysis_report"]}],
    )
    assert fixed.steps[0].tools == [ANALYZE_DEPLOYMENT_CONFIGURATIONS_TOOL_NAME]


def test_enforce_source_tool_does_not_inject_when_plan_has_business_tools():
    """有列表等业务工具时只去掉哨兵，不硬塞 analyze。"""
    from apps.opspilot.metis.llm.agent.tool_execution_planner import (
        ANALYZE_DEPLOYMENT_CONFIGURATIONS_TOOL_NAME,
        USE_SKILLS_TOOL_NAME,
        ToolExecutionPlan,
        ToolExecutionStep,
        enforce_skill_report_source_tools,
    )

    plan = ToolExecutionPlan(
        goal="列工作负载",
        steps=[
            ToolExecutionStep(objective="列出 Deployment", tools=["list_kubernetes_deployments", USE_SKILLS_TOOL_NAME]),
        ],
    )
    fixed = enforce_skill_report_source_tools(
        plan,
        {
            ANALYZE_DEPLOYMENT_CONFIGURATIONS_TOOL_NAME,
            USE_SKILLS_TOOL_NAME,
            "list_kubernetes_deployments",
        },
        skill_packages=[{"capabilities": ["config_analysis_report"]}],
    )
    assert fixed.steps == [
        ToolExecutionStep(objective="列出 Deployment", tools=["list_kubernetes_deployments"]),
    ]


def test_token_usage_middleware_records_each_model_call_and_visible_tools():
    accumulator = TokenUsageAccumulator()
    middleware = TokenUsageTrackingMiddleware(accumulator)
    request = _request(
        [
            _tool("diagnose_kubernetes_pod_issues"),
            _tool("list_kubernetes_events"),
        ]
    )
    responses = iter(
        [
            AIMessage(
                content="调用诊断工具",
                usage_metadata={
                    "input_tokens": 1200,
                    "output_tokens": 80,
                    "total_tokens": 1280,
                },
            ),
            AIMessage(
                content="根因分析完成",
                usage_metadata={
                    "input_tokens": 1800,
                    "output_tokens": 220,
                    "total_tokens": 2020,
                },
            ),
        ]
    )

    def _handler(_request):
        return ModelResponse(result=[next(responses)])

    middleware.wrap_model_call(request, _handler)
    middleware.wrap_model_call(request, _handler)

    assert accumulator.as_openai_usage() == {
        "prompt_tokens": 3000,
        "completion_tokens": 300,
        "total_tokens": 3300,
    }
    assert accumulator.call_count == 2
    assert accumulator.as_call_details() == [
        {
            "call_index": 1,
            "prompt_tokens": 1200,
            "completion_tokens": 80,
            "total_tokens": 1280,
            "reported": True,
            "visible_tool_count": 2,
            "visible_tools": [
                "diagnose_kubernetes_pod_issues",
                "list_kubernetes_events",
            ],
        },
        {
            "call_index": 2,
            "prompt_tokens": 1800,
            "completion_tokens": 220,
            "total_tokens": 2020,
            "reported": True,
            "visible_tool_count": 2,
            "visible_tools": [
                "diagnose_kubernetes_pod_issues",
                "list_kubernetes_events",
            ],
        },
    ]


@pytest.mark.asyncio
async def test_planner_confirmation_uses_conversation_window_instead_of_current_utterance_only():
    """启用对话窗口后，确认承接必须按历史任务重新规划，不能只看本轮「确认」。"""
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlanner, render_planning_conversation

    tools = [_tool("monitor_list_object_instances", "列出主机"), _tool("monitor_query_metric_data", "查时序")]
    history = [
        HumanMessage(content="基于历史监控数据分析所有主机未来7天磁盘会不会爆满"),
        AIMessage(content="需要重新调用 monitor_list_object_instances 获取全部 instance_id 后再查 disk_used_percent。"),
        HumanMessage(content="确认"),
    ]
    rendered = render_planning_conversation(history, current_user_message="确认")
    assert "未来7天" in rendered
    assert "monitor_list_object_instances" in rendered
    assert "用户: 确认" not in rendered

    class FakeLLM:
        def __init__(self):
            self.prompts = []

        async def ainvoke(self, messages, config=None):
            prompt = "\n".join(str(message.content) for message in messages)
            self.prompts.append(prompt)
            if len(self.prompts) == 1:
                return AIMessage(content=json.dumps({"goal": "确认", "steps": []}, ensure_ascii=False))
            return AIMessage(
                content=json.dumps(
                    {
                        "goal": "继续查磁盘风险",
                        "steps": [
                            {"objective": "列出主机实例", "tools": ["monitor_list_object_instances"]},
                            {"objective": "查询磁盘使用率", "tools": ["monitor_query_metric_data"]},
                        ],
                    },
                    ensure_ascii=False,
                )
            )

    llm = FakeLLM()
    plan = await ToolExecutionPlanner(llm).plan("确认", tools, conversation_messages=history)
    assert [step.tools for step in plan.steps] == [
        ["monitor_list_object_instances"],
        ["monitor_query_metric_data"],
    ]
    assert "近期会话" in llm.prompts[0]
    assert "未来7天" in llm.prompts[0]
    assert "禁止空 steps" in llm.prompts[1]


@pytest.mark.asyncio
async def test_planner_without_history_still_treats_bare_confirmation_as_empty():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlanner

    tools = [_tool("monitor_query_metric_data", "查时序")]

    class FakeLLM:
        async def ainvoke(self, messages, config=None):
            return AIMessage(content=json.dumps({"goal": "确认", "steps": []}, ensure_ascii=False))

    plan = await ToolExecutionPlanner(FakeLLM()).plan("确认", tools)
    assert plan.steps == []
