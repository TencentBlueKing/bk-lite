"""工作流同步与流式执行的中断、失败与持久化边界。"""

import asyncio
import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from apps.opspilot.utils.chat_flow_utils.engine.engine import ChatFlowEngine, NodeStatus, logger

PRIVATE = "private-prompt-01"
AGENT = {"id": "chat", "type": "agents", "data": {"config": {"outputParams": "reply"}}}


@pytest.fixture(autouse=True)
def workflow_logs(caplog, monkeypatch):
    # 收集经生产 logger 完整格式化的异常，避免依赖测试环境的日志传播设置。
    monkeypatch.setattr(logger, "handlers", [caplog.handler])
    monkeypatch.setattr(logger, "propagate", False)
    caplog.set_level(logging.INFO, logger=logger.name)
    yield
    assert PRIVATE not in caplog.text


@pytest.fixture
def engine():
    flow = SimpleNamespace(id=31, flow_json={"nodes": [], "edges": []}, bot=SimpleNamespace(name="demo"), bot_id=5)
    workflow = ChatFlowEngine(flow, execution_id="exec-31")
    workflow.nodes = [AGENT]
    workflow.entry_nodes = ["chat"]
    workflow.validate_flow = Mock(return_value=[])
    workflow._get_node_by_id = Mock(side_effect=lambda key: {"id": key, "type": "tool"})
    workflow._ensure_execution_result_started = Mock()
    workflow._check_interrupt_requested = Mock(return_value=False)
    workflow._check_interrupt_requested_async = AsyncMock(return_value=False)
    workflow._record_conversation_history = Mock()
    workflow._record_conversation_history_async = AsyncMock()
    workflow._record_node_execution_result = Mock()
    workflow._record_node_execution_result_async = AsyncMock()
    workflow._record_execution_result = Mock()
    workflow._record_execution_result_async = AsyncMock()
    workflow.set_start_node_variable = Mock(side_effect=lambda data, _: data)
    workflow._find_target_agent_node = Mock(return_value=(AGENT, []))
    return workflow


def assert_failure(caplog, stage, error):
    (record,) = [record for record in caplog.records if record.exc_info]
    assert record.levelno == logging.ERROR
    assert record.msg == "Workflow failed execution_id=%s failed_stage=%s error_type=%s"
    assert record.args == ("exec-31", stage, type(error).__name__)
    assert record.getMessage() == f"Workflow failed execution_id=exec-31 failed_stage={stage} error_type={type(error).__name__}"
    # 重新抛出后，调用方会在原始 traceback 之前追加栈帧。
    traceback = error.__traceback__
    while traceback and traceback is not record.exc_info[2]:
        traceback = traceback.tb_next
    assert traceback is not None
    assert caplog.text.count("Traceback (most recent call last)") == 1


def test_prerequisite_failure_preserves_exception_identity(engine, caplog):
    error = RuntimeError(PRIVATE)
    engine._get_node_executor = Mock(return_value=Mock(execute=Mock(side_effect=error)))
    with pytest.raises(RuntimeError) as raised:
        engine._execute_prerequisite_nodes([{"id": "pre", "type": "tool"}], {})
    assert raised.value is error
    assert engine.execution_contexts["pre"].status == NodeStatus.FAILED
    assert engine._record_execution_result.call_args.args[1]["failed_node_id"] == "pre"
    assert_failure(caplog, "prerequisite_node", error)


@pytest.mark.parametrize("error", [RuntimeError(PRIVATE), InterruptedError(PRIVATE)])
def test_sync_failure_preserves_execution_result(engine, caplog, error):
    engine._execute_node_chain = Mock(side_effect=error)
    result = engine.execute({})
    assert not result["success"]
    assert result["error"] == PRIVATE
    assert bool(result.get("interrupted")) == isinstance(error, InterruptedError)
    engine._record_execution_result.assert_called_once_with({}, result, False, "tool")
    assert_failure(caplog, "execute", error)


def test_stream_failure_keeps_wire_error_and_records_after_yield(engine, caplog):
    error = RuntimeError(PRIVATE)

    async def stream():
        yield "data: [DONE]\n\n"
        raise error

    engine._get_node_executor = Mock(return_value=SimpleNamespace(sse_execute=lambda *args: stream()))
    data = {"user_id": PRIVATE, "entry_type": PRIVATE}
    response = engine.sse_execute(data)
    assert response["X-Execution-ID"] == "exec-31"

    async def consume():
        chunks = response.__aiter__()
        assert await anext(chunks) == b"data: [DONE]\n\n"
        failure = json.loads((await anext(chunks)).removeprefix(b"data: "))
        assert failure["type"] == "ERROR"
        assert failure["error"] == f"流处理错误: {PRIVATE}"
        assert engine.execution_contexts["chat"].status == NodeStatus.FAILED
        engine._record_execution_result_async.assert_not_awaited()
        assert await anext(chunks, None) is None

    asyncio.run(consume())
    engine._record_execution_result_async.assert_awaited_once_with(
        data, {"success": False, "error": PRIVATE, "error_type": "RuntimeError"}, False, "agents"
    )
    engine._record_conversation_history_async.assert_not_awaited()
    assert_failure(caplog, "stream", error)


def test_invalid_flow_keeps_legacy_events_without_starting_execution(engine, caplog):
    engine.validate_flow.return_value = [PRIVATE]
    response = engine.sse_execute()

    async def consume():
        return [chunk async for chunk in response]

    failure, done = asyncio.run(consume())
    assert json.loads(failure.removeprefix(b"data: ")) == {"result": False, "error": f"流程验证失败: {PRIVATE}"}
    assert done == b"data: [DONE]\n\n"
    engine._ensure_execution_result_started.assert_not_called()
    engine._record_execution_result.assert_not_called()
    started, rejected = caplog.records
    assert started.msg == "Workflow stream started flow_id=%s execution_id=%s nodes=%s"
    assert started.args == (31, "exec-31", 1)
    assert started.getMessage() == "Workflow stream started flow_id=31 execution_id=exec-31 nodes=1"
    assert rejected.msg == "Workflow stream rejected execution_id=%s"
    assert rejected.args == ("exec-31",)
    assert rejected.getMessage() == "Workflow stream rejected execution_id=exec-31"


@pytest.mark.parametrize("stage", ["subsequent_node", "subsequent_nodes_overall", "record_subsequent_result"])
def test_successor_failure_scope(engine, caplog, stage):
    error = ValueError(PRIVATE)
    engine._get_next_nodes = Mock(return_value=["first", "second"])
    execute = Mock(side_effect=[error if stage == "subsequent_node" else {}, {"done": True}])
    engine._get_node_executor = Mock(return_value=SimpleNamespace(execute=execute))
    if stage == "subsequent_nodes_overall":
        engine._get_next_nodes.side_effect = error
    if stage == "record_subsequent_result":
        engine._record_execution_result.side_effect = error

    asyncio.run(engine._execute_subsequent_nodes_async(AGENT, [{"content": "reply"}]))
    engine._record_execution_result.assert_called_once()
    first_input, result, success = engine._record_execution_result.call_args.args
    assert success == (stage == "record_subsequent_result")
    if not success:
        assert result["stage"] == stage
        assert result["error"] == PRIVATE
    if stage == "subsequent_nodes_overall":
        assert first_input == {}
        execute.assert_not_called()
    else:
        assert first_input == {"reply": "reply"}
        assert engine.execution_contexts["second"].status == NodeStatus.COMPLETED
        if not success:
            assert engine.execution_contexts["first"].status == NodeStatus.FAILED
            assert result["failed_node_id"] == "first"
    assert_failure(caplog, stage, error)


def test_mid_stream_interrupt_is_recorded_after_delivery(engine):
    async def stream():
        yield 'data: {"content":"never-delivered"}\n\n'

    engine._get_node_executor = Mock(return_value=SimpleNamespace(sse_execute=lambda *args: stream()))
    engine._check_interrupt_requested_async.return_value = True
    response = engine.sse_execute()

    async def consume():
        chunks = response.__aiter__()
        event = json.loads((await anext(chunks)).removeprefix(b"data: "))
        assert event["type"] == "INTERRUPTED"
        assert event["error"] == "执行已中断"
        engine._record_execution_result_async.assert_not_awaited()
        assert await anext(chunks, None) is None

    asyncio.run(consume())
    result = {"success": False, "interrupted": True, "error": "执行已中断", "execution_id": "exec-31"}
    engine._record_execution_result_async.assert_awaited_once_with({}, result, False, "agents")
    engine._record_conversation_history_async.assert_not_awaited()


def test_agui_forwards_tools_but_keeps_only_chat_and_browser_history(engine):
    events = [
        {"type": "TOOL_CALL_START"},
        {"type": "TEXT_MESSAGE_CONTENT", "delta": "ok"},
        {"type": "CUSTOM", "name": "browser_step_progress", "value": {"step_number": 1, "next_goal": "确认", "evaluation": "已确认"}},
    ]
    chunks = [f"data: {json.dumps(event)}\n\n" for event in events]

    async def stream():
        for chunk in chunks:
            yield chunk

    engine.nodes = [{"id": "start", "type": "agui"}, AGENT]
    engine._get_node_executor = Mock(return_value=SimpleNamespace(agui_execute=lambda *args: stream()))
    engine._get_next_nodes = Mock(return_value=[])
    data = {"user_id": "u", "entry_type": "chat", "node_id": "start", "session_id": "session"}
    response = engine.sse_execute(data)

    async def consume():
        return [chunk.decode() async for chunk in response]

    assert asyncio.run(consume()) == chunks
    assert engine.execution_contexts["chat"].output_data == {"reply": "ok", "browser_steps": ["步骤1 确认", "最终结果: 已确认"]}
    engine._record_conversation_history_async.assert_awaited_once_with("u", events[1:], "bot", "chat", "start", "session")
    engine._record_execution_result_async.assert_awaited_once_with(data, "ok", True, "agui")


def test_node_error_records_failure_once_and_keeps_result_contract(engine, caplog):
    error = RuntimeError(PRIVATE)
    engine._get_node_executor = Mock(return_value=Mock(execute=Mock(side_effect=error)))
    result = engine._execute_single_node("tool", {})
    assert result.pop("execution_time") >= 0
    assert result == {"success": False, "node_id": "tool", "node_type": "tool", "error": PRIVATE}
    assert engine.execution_contexts["tool"].status == NodeStatus.FAILED
    assert engine.execution_order == 1
    assert_failure(caplog, "sync_node", error)


def test_business_failure_keeps_partial_output_without_logging_it(engine, caplog):
    partial = {"success": False, "last_message": PRIVATE}
    engine._get_node_executor = Mock(return_value=Mock(execute=Mock(return_value=partial)))
    result = engine._execute_node_chain("tool", {}, 3)
    assert result["success"] is False
    assert result["error"] == PRIVATE
    assert "data" not in result
    assert engine.execution_contexts["tool"].output_data is partial
    (warning,) = caplog.records
    assert warning.msg == "Workflow node rejected execution_id=%s"
    assert warning.args == ("exec-31",)
    assert warning.getMessage() == "Workflow node rejected execution_id=exec-31"
    assert not warning.exc_info


def test_parallel_error_preserves_other_branch_and_private_visited_sets(engine, caplog):
    error = ValueError(PRIVATE)
    paths = {}

    def branch(node_id, inputs, visited, timeout):
        paths[node_id] = visited
        visited.add(node_id)
        if node_id == "bad":
            raise error
        return {"success": True, "data": inputs, "timeout": timeout}

    engine._execute_node_recursive = branch
    result = engine._execute_parallel_nodes(["bad", "ok"], {"text": "hello"}, 10)
    assert paths == {"bad": {"bad"}, "ok": {"ok"}}
    assert result["bad"] == {"success": False, "node_id": "bad", "error": PRIVATE}
    assert result["ok"] == {"success": True, "data": {"text": "hello"}, "timeout": 5}
    assert_failure(caplog, "parallel_node", error)


def test_linear_cycle_skips_repeated_node(engine, caplog):
    engine._get_node_executor = Mock(return_value=Mock(execute=Mock(return_value={})))
    engine._get_next_nodes = Mock(side_effect=[["second"], [PRIVATE]])
    chain = engine._execute_node_chain(PRIVATE, {}, 4)
    assert chain["next_nodes"]["second"]["next_nodes"][PRIVATE] == {"success": True, "message": f"节点 {PRIVATE} 已访问，跳过执行"}
    assert engine.execution_order == 2
    (warning,) = caplog.records
    assert warning.msg == "Workflow cycle skipped execution_id=%s"
    assert warning.args == ("exec-31",)
    assert warning.getMessage() == "Workflow cycle skipped execution_id=exec-31"
    assert not warning.exc_info


def test_parallel_branches_can_visit_same_successor(engine):
    successors = {"root": ["left", "right"], "left": ["shared"], "right": ["shared"]}
    engine._get_next_nodes = lambda key, result: successors.get(key, [])
    engine._execute_single_node = lambda key, inputs: {"success": True, "node_id": key, "data": {"previous": key, "received": inputs}}
    branches = engine._execute_node_chain("root", {}, 10)["next_nodes"]
    for key in ("left", "right"):
        shared = branches[key]["next_nodes"]["shared"]
        assert shared["data"]["received"]["previous"] == key


def test_route_preserves_order_duplicates_and_intent_precedence(caplog):
    caplog.set_level(logging.DEBUG, logger=logger.name)
    start = {"id": "question", "type": "branch"}
    first = {"id": "first", "type": "agents", "data": {"config": {"agentName": PRIVATE}}}
    nodes = [start, first, AGENT]
    handles = [(PRIVATE, "first"), ("True", "chat"), (PRIVATE, "chat"), ("false", "first"), (PRIVATE, "first")]
    edges = [{"source": "question", "target": target, "sourceHandle": handle} for handle, target in handles]
    workflow = ChatFlowEngine(SimpleNamespace(id=31, flow_json={"nodes": nodes, "edges": edges}), execution_id="exec-31")

    assert workflow._find_agent_by_intent("question", PRIVATE) == first
    assert workflow._get_next_nodes("question", {"data": {"intent_result": PRIVATE, "condition_result": True}}) == ["first", "chat", "first"]
    route = caplog.records[-1]
    assert route.msg == "Workflow route execution_id=%s targets=%s named_targets=%s"
    assert route.args == ("exec-31", 3, 2)
    assert route.getMessage() == "Workflow route execution_id=exec-31 targets=3 named_targets=2"
    assert workflow._get_next_nodes("question", {"data": {"condition_result": True}}) == ["first", "chat", "chat", "first"]
    assert workflow._get_next_nodes("question", {}) == ["first", "chat", "first"]
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 2
    for warning in warnings:
        assert warning.msg == "Workflow branch condition missing execution_id=%s"
        assert warning.args == ("exec-31",)
        assert warning.getMessage() == "Workflow branch condition missing execution_id=exec-31"
        assert not warning.exc_info


def test_bfs_stops_at_intent_and_ignores_unreachable_cycles(caplog):
    caplog.set_level(logging.DEBUG, logger=logger.name)
    start = {"id": "start", "type": "openai"}
    intent = {"id": PRIVATE, "type": "intent_classification"}
    loop = {"id": "loop", "type": PRIVATE}
    nodes = [start, intent, loop, AGENT]
    edges = [{"source": "start", "target": PRIVATE}, {"source": "start", "target": "chat"}, {"source": "loop", "target": "loop"}]
    workflow = ChatFlowEngine(SimpleNamespace(id=31, flow_json={"nodes": nodes, "edges": edges}), execution_id="exec-31")

    assert workflow._find_agent_node_via_bfs(start) == (None, [intent])
    assert workflow._find_agent_by_intent(PRIVATE, PRIVATE) is None
    assert workflow._find_agent_node_via_bfs(loop) == (None, [])
    unmatched, unreachable = caplog.records
    assert unmatched.msg == "Workflow intent unmatched execution_id=%s"
    assert unreachable.msg == "Workflow agent unreachable execution_id=%s"
    assert unmatched.args == unreachable.args == ("exec-31",)
    assert unmatched.getMessage() == "Workflow intent unmatched execution_id=exec-31"
    assert unreachable.getMessage() == "Workflow agent unreachable execution_id=exec-31"
