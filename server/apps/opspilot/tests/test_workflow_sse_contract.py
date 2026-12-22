"""工作流流式执行的中断、失败与持久化边界。"""

import asyncio
import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from apps.opspilot.utils.chat_flow_utils.engine.engine import ChatFlowEngine, NodeStatus, logger

PRIVATE = "private-prompt-01"
AGENT = {"id": "chat", "type": "agents", "data": {"config": {"outputParams": "reply"}}}


@pytest.fixture
def engine(caplog, monkeypatch):
    # 收集经生产 logger 完整格式化的异常，避免依赖测试环境的日志传播设置。
    monkeypatch.setattr(logger, "handlers", [caplog.handler])
    monkeypatch.setattr(logger, "propagate", False)
    caplog.set_level(logging.INFO, logger=logger.name)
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
    yield workflow
    assert PRIVATE not in caplog.text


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
