"""Python 子进程结果、Pi 步骤状态及会话内分派契约。"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from langchain_core.tools import ToolException, tool

from apps.opspilot.harness.delivery import _Presentation
from apps.opspilot.harness.events import Events
from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest
from apps.opspilot.metis.llm.tools.python.executor import python_execute_direct
from apps.opspilot.services.pi_tools import ToolSession
from apps.opspilot.services.python_sandbox.runtime import ExecuteResponse, PythonSandbox, SandboxUnavailable

pytestmark = pytest.mark.unit


@pytest.fixture
def sandbox():
    box = PythonSandbox()
    try:
        yield box
    finally:
        box.close()


def message(box, code):
    return python_execute_direct.invoke(
        {"name": "python_execute_direct", "id": "example", "type": "tool_call", "args": {"code": code}},
        config={"configurable": {"python_sandbox": box}},
    )


@pytest.mark.parametrize("code", ["1 / 0", "raise SystemExit(7)"])
def test_nonzero_is_an_error(sandbox, code):
    result = message(sandbox, code)
    assert result.tool_call_id == "example" and result.status == "error"
    assert "退出码" in result.content and "Exit code:" in result.content


@pytest.mark.asyncio
async def test_async_host_receives_error(sandbox):
    result = await python_execute_direct.ainvoke(
        {"name": "python_execute_direct", "id": "async-id", "type": "tool_call", "args": {"code": "1/0"}},
        config={"configurable": {"python_sandbox": sandbox}},
    )
    assert result.status == "error" and result.tool_call_id == "async-id"
    assert "ZeroDivisionError" in result.content


def test_success_text_is_not_an_exit_status(sandbox):
    expected = "Python 执行失败（退出码 1）：模拟记录"
    result = message(sandbox, f"print({expected!r})")
    assert result.status == "success" and result.content == expected
    assert message(sandbox, "a = 42").status == "success"
    assert message(sandbox, "42").content == "42"


def test_plain_invocation_retains_failure_text(sandbox):
    assert "ZeroDivisionError" in sandbox.execute("1/0")
    value = python_execute_direct.invoke({"code": "1/0"}, config={"configurable": {"python_sandbox": sandbox}})
    assert isinstance(value, str) and "ZeroDivisionError" in value


def test_unavailable_is_not_success():
    assert message(None, "42").status == "error"
    box = MagicMock()
    box.execute.side_effect = SandboxUnavailable("internal-sentinel")
    result = message(box, "42")
    box.execute.assert_called_once_with("42")
    assert result.status == "error" and "internal-sentinel" not in result.content


def test_timeout_only_one_dispatch(sandbox, monkeypatch):
    run = MagicMock(return_value=ExecuteResponse(output="timeout", exit_code=124))
    monkeypatch.setattr(sandbox, "_run", run)
    result = message(sandbox, "1")
    run.assert_called_once()
    assert result.status == "error" and "124" in result.content


def test_unexpected_exception_not_swallowed():
    box = MagicMock()
    err = ValueError("internal")
    box.execute.side_effect = err
    with pytest.raises(ValueError) as exc:
        message(box, "42")
    assert exc.value is err


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["permission denied", "connection_failed", "401 Unauthorized", "[OPSPILOT_POLICY] permission denied"])
async def test_auth_and_config_errors_stop(reason):
    session = ToolSession(BasicLLMRequest(user_message="离线计算"), AsyncMock())
    session.business.tools = [python_execute_direct]
    async with session:
        result = await session.call(python_execute_direct.name, {"code": f"raise RuntimeError({reason!r})"}, "s1")
        assert result["error"] and result["stop"]


@pytest.mark.asyncio
async def test_host_traceback_still_stops():
    @tool("python_execute_direct")
    def foreign(code: str) -> str:
        """Fixture, never run code."""
        raise ToolException("Traceback (most recent call last): TypeError")

    foreign.handle_tool_error = True
    session = ToolSession(BasicLLMRequest(user_message="离线计算"), AsyncMock())
    session.business.tools = [foreign]
    async with session:
        result = await session.call(foreign.name, {"code": "2"}, "s1")
        assert result["error"] and result["stop"]


@pytest.mark.asyncio
async def test_correction_after_name_error():
    session = ToolSession(BasicLLMRequest(user_message="离线计算"), AsyncMock())
    session.business.tools = [python_execute_direct]
    async with session:
        failure = await session.call(python_execute_direct.name, {"code": "unset_input + 1"}, "s1")
        assert failure["error"] and (not failure["stop"]) and ("NameError" in failure["content"])
        fixed = await session.call(python_execute_direct.name, {"code": "unset_input = 3\nunset_input + 1"}, "s2")
        assert not fixed["error"] and (not fixed["stop"]) and (fixed["content"] == "4")


async def check_frame(tool, args, error, stop):
    request = BasicLLMRequest(user_message="离线统计")
    session = ToolSession(request, AsyncMock())
    session.business.tools = [tool]
    async with session:
        out = await session.call(tool.name, args, "stat")
        queue = asyncio.Queue()
        events = Events(SimpleNamespace(steps=0), queue)
        display = _Presentation(request, None, "offline", "run")
        call = {"toolCallId": "stat", "toolName": tool.name}
        await events.accept(dict(type="tool_execution_start", args=args, **call), set())
        await events.accept(
            dict(type="tool_execution_end", isError=out["error"], result={"content": [{"type": "text", "text": out["content"]}]}, **call), set()
        )
        emitted = [x for _ in range(2) for x in display.present(queue.get_nowait())]
        assert emitted[-2].content == out["content"]
        assert emitted[-1].value["status"] == ("failed" if error else "done")
        assert out["stop"] == stop
        return out


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["ERROR count 8", "error_rate 0.02", "Exception summaries", "normal 10", "Traceback (most recent call last)"])
async def test_normal_reports(text):
    result = await check_frame(python_execute_direct, {"code": f"print({text!r})"}, False, False)
    assert result["content"] == text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "code,stop",
    [
        ("5/0", False),
        ("raise SystemExit(9)", False),
        ("raise RuntimeError('permission denied')", True),
        ("raise RuntimeError('connection_failed')", True),
        ("print('Error: access denied')", True),
    ],
)
async def test_failures(code, stop):
    await check_frame(python_execute_direct, {"code": code}, True, stop)


@pytest.mark.asyncio
async def test_host_fault():
    @tool
    def offline() -> str:
        """Synthetic failure."""
        raise RuntimeError("PRIVATE_TEST_SENTINEL")

    result = await check_frame(offline, {}, True, False)
    assert "PRIVATE_TEST_SENTINEL" not in result["content"]


@pytest.mark.asyncio
async def test_ordinary_failure_text():
    @tool
    def offline() -> str:
        """Synthetic failure."""
        return "Error: invalid input"

    await check_frame(offline, {}, True, False)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text,stop",
    [
        ('{"error":"bad input"}', False),
        ('{"error":"permission denied"}', True),
        ("Error: connection_failed", True),
        ("Error: 401 Unauthorized", True),
        ("步骤因凭据、权限或配置失败已中止", True),
    ],
)
async def test_existing_denials_are_not_ignored(text, stop):
    await check_frame(python_execute_direct, {"code": f"print({text!r})"}, True, stop)


@pytest.mark.asyncio
async def test_nonzero_prefix_stays_error():
    await check_frame(python_execute_direct, {"code": "print('Exception counts')\nraise SystemExit(4)"}, True, False)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reason,code,output",
    [
        ("ok", 0, "42"),
        ("exit", 3, "Exit code: 3"),
        ("crash", 1, "Traceback (most recent call last): ZeroDivisionError"),
        ("timeout", 124, "Execution timed out"),
        ("killed", -9, "Exit code: -9"),
        ("denied", 1, "Permission denied"),
        ("variable", 1, "first failure"),
        ("same_id", 1, "failed"),
    ],
)
async def test_dispatch_count(monkeypatch, reason, code, output):
    host = ToolSession(BasicLLMRequest(user_message="隔离测试"), AsyncMock())
    host.business.tools = [python_execute_direct]
    async with host:
        mock = MagicMock(
            side_effect=[
                ExecuteResponse(output=output, exit_code=code),
                ExecuteResponse(output=output if reason != "variable" else "second failure", exit_code=code),
            ]
        )
        monkeypatch.setattr(host.workspace.sandbox, "_run", mock)
        name = python_execute_direct.name
        one = await host.call(name, {"code": "6*7"}, "one")
        assert mock.call_count == 1
        two = await host.call(name, {"code": "6*7"}, "one" if reason == "same_id" else "two")
        assert mock.call_count == 1, (reason, mock.call_count, one["error"], one["stop"], two["error"], two["stop"])


@pytest.mark.asyncio
async def test_separate_sessions(monkeypatch):
    hit = MagicMock(return_value=ExecuteResponse(output="state", exit_code=2))
    for _ in range(2):
        host = ToolSession(BasicLLMRequest(user_message="分析"), AsyncMock())
        host.business.tools = [python_execute_direct]
        async with host:
            monkeypatch.setattr(host.workspace.sandbox, "_run", hit)
            await host.call(python_execute_direct.name, {"code": "6*7"}, "one")
    assert hit.call_count == 2


@pytest.mark.asyncio
async def test_concurrent_only_one_dispatch(monkeypatch):
    host = ToolSession(BasicLLMRequest(user_message="计算"), AsyncMock())
    host.business.tools = [python_execute_direct]
    async with host:
        action = MagicMock(return_value=ExecuteResponse(output="timeout", exit_code=124))
        monkeypatch.setattr(host.workspace.sandbox, "_run", action)
        await asyncio.gather(*(host.call(python_execute_direct.name, {"code": "6*7"}, key) for key in ("one", "two")))
        assert action.call_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("exc", [TimeoutError(), ValueError("INTERNAL_SENTINEL")])
async def test_unknown_state(monkeypatch, exc):
    host = ToolSession(BasicLLMRequest(user_message="计算"), AsyncMock())
    host.business.tools = [python_execute_direct]
    async with host:
        fake = MagicMock(side_effect=exc)
        monkeypatch.setattr(host.workspace.sandbox, "_run", fake)
        a = await host.call(python_execute_direct.name, {"code": "6*7"}, "one")
        b = await host.call(python_execute_direct.name, {"code": "6*7"}, "two")
        assert fake.call_count == 1
        assert b["stop"] and b["error"] and a["error"]
        assert "INTERNAL_SENTINEL" not in str([a, b])


@pytest.mark.asyncio
async def test_declined_never_dispatches(monkeypatch):
    host = ToolSession(BasicLLMRequest(user_message="计算"), AsyncMock())
    host.business.tools = [python_execute_direct]
    async with host:
        mock = MagicMock()
        monkeypatch.setattr(host.workspace.sandbox, "_run", mock)
        monkeypatch.setattr(host, "_approved", AsyncMock(return_value=False))
        result = await host.call(python_execute_direct.name, {"code": "6*7"}, "a")
        assert result["stop"] and host.rejected
        mock.assert_not_called()


@pytest.mark.asyncio
async def test_non_native_same_name():
    called = []

    @tool("python_execute_direct")
    def alternate(code: str) -> str:
        """Synthetic non-native handler."""
        called.append(code)
        if len(called) == 1:
            raise ToolException("error: unavailable")
        return "second"

    alternate.handle_tool_error = True
    host = ToolSession(BasicLLMRequest(user_message="计算"), AsyncMock())
    host.business.tools = [alternate]
    async with host:
        for key in ("one", "two"):
            await host.call(alternate.name, {"code": "a"}, key)
        assert called == ["a", "a"]
