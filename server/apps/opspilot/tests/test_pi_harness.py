"""Contract tests drive the pinned CLI against an offline, loopback-only model."""

import asyncio
import json
import threading
from contextlib import aclosing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from apps.opspilot.harness import pi_process, runner
from apps.opspilot.harness.events import Events
from apps.opspilot.harness.types import RunContext, RunRequest


@pytest.fixture
def endpoint():
    calls = []
    replies = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, self.headers, body))
            self.send_response(200)
            response = replies.pop(0)
            if callable(response):
                response(self)
                return
            self.send_header("Content-Type", "application/json" if isinstance(response, dict) else "text/event-stream")
            self.end_headers()
            self.wfile.write(json.dumps(response).encode() if isinstance(response, dict) else response)

        def log_message(self, *args):
            return

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", calls, replies
        finally:
            server.shutdown()
            thread.join()


def openai(text, name=None, **args):
    message = {"role": "assistant", "content": text}
    if name:
        message["tool_calls"] = [{"type": "function", "id": "call_" + name, "function": {"name": name, "arguments": json.dumps(args)}}]
    return {
        "id": "reply",
        "model": "test",
        "usage": {"prompt_tokens": 20, "completion_tokens": 4, "total_tokens": 24},
        "choices": [{"message": message, "finish_reason": "tool_calls" if name else "stop"}],
    }


class Session:
    evidence = ()
    terminal = None
    system_prompt = "你是运维助手。"
    tools = [
        {
            "name": "lookup",
            "description": "test lookup",
            "active": False,
            "parameters": {"type": "object", "properties": {"word": {"type": "string"}}, "required": ["word"]},
        }
    ]

    def __init__(self):
        self.config = {"configurable": {}}
        self.calls = []

    async def call(self, name, args, call_id):
        self.calls.append((name, args, call_id))
        return {"content": "host result"}


async def drive(request, session):
    queue = asyncio.Queue()
    result = []
    ctx = RunContext(request)
    async with asyncio.timeout(20):
        answer = await runner._drive(ctx, Events(ctx, queue), session)
    while not queue.empty():
        result.append(queue.get_nowait())
    return answer, result


@pytest.mark.asyncio
async def test_real_cli_discovers_calls_and_receives_result(endpoint, monkeypatch):
    url, calls, replies = endpoint
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-leak")
    replies.extend(
        [
            openai(None, "tool_search", query="lookup"),
            openai(None, "lookup", word="hi"),
            openai("完成"),
        ]
    )
    request = RunRequest(
        openai_api_base=url,
        openai_api_key="secret-sentinel",
        user_message="查询",
        model="bound-model",
        chat_history=[{"event": "user", "message": "earlier"}, {"event": "bot", "message": "prior"}],
    )
    session = Session()
    answer, events = await drive(request, session)
    assert answer == "完成"
    assert session.calls == [("lookup", {"word": "hi"}, "call_lookup")]
    assert len(calls) == 3
    for path, headers, payload in calls:
        assert path == "/chat/completions"
        assert headers["Authorization"] == "Bearer secret-sentinel"
        assert payload["model"] == "bound-model"
        assert "must-not-leak" not in str(payload) and "secret-sentinel" not in str(payload)
        assert sum(1 for message in payload["messages"] if message["content"] == "earlier") == 1
    assert {t["function"]["name"] for t in calls[0][2]["tools"]} == {"tool_search"}
    assert {t["function"]["name"] for t in calls[1][2]["tools"]} == {"tool_search", "lookup"}
    assert "host result" in str(calls[-1][2]["messages"][-1])
    assert sum(e.data["total_tokens"] for e in events if e.type == "usage") == 72
    assert [e.type for e in events if e.type.startswith("tool")] == ["tool_start", "tool_end"] * 2


@pytest.mark.asyncio
async def test_anthropic_json_roundtrip(endpoint):
    url, calls, replies = endpoint
    base = {"id": "msg_1", "model": "model", "role": "assistant", "type": "message", "usage": {"input_tokens": 5, "output_tokens": 4}}
    replies.extend(
        [
            {
                **base,
                "stop_reason": "tool_use",
                "content": [{"type": "tool_use", "id": "search", "name": "tool_search", "input": {"query": "lookup"}}],
            },
            {**base, "stop_reason": "tool_use", "content": [{"type": "tool_use", "id": "tool_1", "name": "lookup", "input": {"word": "ok"}}]},
            {**base, "stop_reason": "end_turn", "content": [{"type": "text", "text": "done"}]},
        ]
    )
    session = Session()
    request = RunRequest(
        protocol_type="anthropic", vendor_type="other", openai_api_base=url, openai_api_key="sentinel", user_message="hi", temperature=None
    )
    answer, events = await drive(request, session)
    assert answer == "done"
    assert session.calls == [("lookup", {"word": "ok"}, "tool_1")]
    assert calls[0][0] == "/v1/messages" and calls[0][1]["x-api-key"] == "sentinel"
    assert calls[0][2]["stream"] is False
    assert all("temperature" not in body for _, _, body in calls)
    assert {tool["name"] for tool in calls[1][2]["tools"]} == {"tool_search", "lookup"}
    assert "host result" in str(calls[2][2]["messages"][-1])


@pytest.mark.asyncio
async def test_cli_cancel_reaps_process_and_private_home(monkeypatch):
    observed = []
    spawn = asyncio.create_subprocess_exec

    async def capture(*args, **kwargs):
        proc = await spawn(*args, **kwargs)
        observed.append((proc, kwargs["cwd"], kwargs["env"]))
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", capture)
    monkeypatch.setenv("OPENAI_API_KEY", "host-only")
    ready = asyncio.Event()

    async def block(*args):
        ready.set()
        await asyncio.Event().wait()
        yield ""

    monkeypatch.setattr(runner, "stream_model", block)
    task = asyncio.create_task(drive(RunRequest(user_message="hi"), Session()))
    await asyncio.wait_for(ready.wait(), timeout=10)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    proc, cwd, env = observed[0]
    assert proc.returncode is not None
    assert not pi_process.Path(cwd).exists()
    assert "OPENAI_API_KEY" not in env


@pytest.mark.asyncio
async def test_platform_session_and_both_delivery_modes(endpoint):
    from apps.opspilot.harness.delivery import agui_stream, execute
    from apps.opspilot.services.pi_tools import ToolSession

    url, calls, replies = endpoint
    replies.extend([openai("最终答复"), openai("第二次")])
    request = RunRequest(openai_api_base=url, user_message="你好", thread_id="chat", system_message_prompt="以中文答复")
    async with ToolSession(request, Events(RunContext(request), asyncio.Queue()).custom) as session:
        assert session.terminal is None
    result = await execute(request)
    assert result.message == "最终答复"
    assert result.total_tokens == 24 and result.llm_call_count == 1
    frames = [frame async for frame in agui_stream(request)]
    data = [json.loads(f[5:]) for f in frames if f.startswith("data:")]
    assert "".join(e.get("delta", "") for e in data if e["type"] == "TEXT_MESSAGE_CONTENT") == "第二次"
    assert [e["type"] for e in data if e["type"].startswith("RUN_")] == ["RUN_STARTED", "RUN_FINISHED"]
    assert all("以中文答复" in str(body["messages"]) for _, _, body in calls)


@pytest.mark.asyncio
async def test_tool_access_has_no_fallback():
    from apps.opspilot.harness.tools import ToolRegistry

    session = Session()
    registry = ToolRegistry(session)
    forbidden = await registry.call("lookup", {}, "a")
    assert forbidden["stop"] and not session.calls
    assert not json.loads((await registry.call("tool_search", {"query": "unknown"}, "b"))["content"])["tools"]
    assert (await registry.call("tool_search", {"query": "lookup"}, "c"))["active"]
    await registry.call("lookup", {"word": "ok"}, "d")
    assert (await registry.call("lookup", {"word": "ok"}, "d"))["stop"]
    assert len(session.calls) == 1


@pytest.mark.asyncio
async def test_abnormal_cli_exit_cannot_succeed(endpoint, monkeypatch):
    from apps.opspilot.harness.types import RunError

    monkeypatch.setattr(pi_process, "OPTIONS", ("--version",))
    with pytest.raises((RunError, ConnectionResetError)):
        await drive(RunRequest(user_message="hi"), Session())


@pytest.mark.asyncio
async def test_openai_sse_reasoning_images_and_budget(endpoint):
    url, calls, replies = endpoint
    response = openai(None, "lookup", word="query")
    choice = response["choices"][0]
    delta = choice.pop("message")
    delta["reasoning_content"] = "fixture reasoning"
    delta["tool_calls"][0]["index"] = 0
    choice.update(index=0, delta=delta)
    replies.extend([("data: " + json.dumps(response) + "\n\ndata: [DONE]\n\n").encode(), openai("verified")])
    image = "data:image/png;base64,aGk="
    session = Session()
    session.tools = [{**session.tools[0], "active": True}]
    req = RunRequest(
        openai_api_base=url,
        user_message="hi",
        max_output_tokens=45,
        max_tokens_budget=30,
        extra_config={"current_image_data": [image], "show_think": True},
    )
    answer, events = await drive(req, session)
    assert answer == "verified"
    assert [e.data["delta"] for e in events if e.type == "thinking"] == ["fixture reasoning"]
    assert calls[0][2]["max_tokens"] == 45
    assert calls[0][2]["messages"][-1]["content"][-1]["image_url"]["url"] == image
    assert any(m.get("reasoning_content") == "fixture reasoning" for m in calls[1][2]["messages"])
    assert "接近上限" in str(calls[1][2]["messages"][-1])


@pytest.mark.asyncio
async def test_budget_exhaustion_prevents_next_model_request(endpoint):
    url, calls, replies = endpoint
    replies.append(openai(None, "lookup", word="abc"))
    session = Session()
    session.tools = [{**session.tools[0], "active": True}]

    async def pause():
        return "budget reached"

    session.pause_budget = pause
    answer, _ = await drive(RunRequest(openai_api_base=url, user_message="hi", max_tokens_budget=24), session)
    assert len(calls) == 1 and answer == "budget reached"


@pytest.mark.asyncio
async def test_terminal_tool_stops_same_batch(endpoint):
    url, calls, replies = endpoint
    response = openai(None, "lookup", word="first")
    batch = response["choices"][0]["message"]["tool_calls"]
    batch.append({**batch[0], "id": "blocked"})
    replies.append(response)
    session = Session()
    session.tools = [{**session.tools[0], "active": True}]

    async def reject(*args):
        session.calls.append(args)
        session.terminal = "rejected"
        return {"content": "rejected", "error": True, "stop": True}

    session.call = reject
    answer, events = await drive(RunRequest(openai_api_base=url, user_message="hi"), session)
    assert len(calls) == 1 and answer == "rejected"
    assert [item[-1] for item in session.calls] == ["call_lookup"]
    assert [e.data["id"] for e in events if e.type == "tool_end"] == ["call_lookup"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("rejected", "state", "code", "notice"),
    [
        (False, "failed", "TOOL_FAILED", "工具访问受阻"),
        (True, "rejected", "APPROVAL_REJECTED", "未获批准"),
    ],
)
async def test_failed_tool_stop_does_not_finish_as_success(endpoint, monkeypatch, rejected, state, code, notice):
    from unittest.mock import AsyncMock

    from langchain_core.tools import tool

    from apps.opspilot.harness.delivery import agui_stream, execute
    from apps.opspilot.services import pi_tools

    url, calls, replies = endpoint
    invoked = []

    @tool
    def lookup():
        """Query a restricted test resource."""
        invoked.append(True)
        return '{"error":"authentication failed"}'

    monkeypatch.setattr(pi_tools.ToolsLoader, "load_tools", lambda *args: [lookup])
    monkeypatch.setattr(pi_tools, "wait_for_approval", AsyncMock(return_value={"decision": "reject"}))
    monkeypatch.setattr("apps.opspilot.utils.execution_interrupt._check_interrupt_in_database_async", AsyncMock(return_value=False))
    request = RunRequest(
        openai_api_base=url,
        user_message="查询资源",
        thread_id="test",
        tools_servers=[{"name": "lookup", "url": "langchain:lookup"}],
        approval_config={"enabled": rejected},
    )
    for _ in range(2):
        replies.extend([openai(None, "tool_search", query="lookup"), openai(None, "lookup")])
    result = await execute(request)
    events = [json.loads(frame[5:]) async for frame in agui_stream(request) if frame.startswith("data:")]
    assert len(calls) == 4 and invoked == ([] if rejected else [True, True])
    assert result.state == state and notice in result.message
    assert result.llm_call_count == 2 and result.total_tokens == 48
    assert [e["type"] for e in events if e["type"].startswith("RUN_")] == ["RUN_STARTED", "RUN_ERROR"]
    assert events[-1]["code"] == code and events[-1]["message"] == result.message
    assert "authentication failed" not in result.message


def test_chat_uses_provider_sampling_on_every_model_call(endpoint, mocker):
    from types import SimpleNamespace

    from apps.opspilot.enum import SkillTypeChoices
    from apps.opspilot.services.chat_service import ChatService

    url, calls, replies = endpoint
    model = SimpleNamespace(
        pk=1,
        openai_api_base=url,
        openai_api_key="sentinel",
        model_name="haro-1m",
        protocol_type="openai",
        vendor_id=None,
        context_window_tokens=128000,
    )
    mocker.patch("apps.opspilot.services.chat_service.LLMModel.objects.get", return_value=model)
    replies.extend([openai(None, "tool_search", query="lookup"), openai("完成")])
    result, _, _ = ChatService.invoke_chat(
        {
            "llm_model": 1,
            "skill_type": SkillTypeChoices.BASIC_TOOL,
            "skill_prompt": "运维助手",
            "user_id": 1,
            "user_message": "查找可用工具",
            "chat_history": [],
            "temperature": 0.2,
        }
    )
    assert result["success"] and result["message"] == "完成"
    assert len(calls) == 2
    assert all("temperature" not in body for _, _, body in calls)


@pytest.mark.parametrize("state,code", [("failed", "TOOL_FAILED"), ("rejected", "APPROVAL_REJECTED"), ("waiting_user", None)])
def test_chat_service_keeps_non_streaming_outcome_and_usage(mocker, state, code):
    from apps.opspilot.harness.types import RunResult
    from apps.opspilot.services.chat_service import ChatService

    mocker.patch("apps.opspilot.services.chat_service.LLMModel.objects.get")
    mocker.patch.object(ChatService, "format_chat_server_kwargs", return_value=({}, {}, {}))
    response = RunResult(state=state, message="操作说明", total_tokens=23, llm_call_count=1)
    mocker.patch("apps.opspilot.services.chat_service.execute", return_value=response)
    result, _, _ = ChatService.invoke_chat({"llm_model": 1, "skill_type": "test"})
    assert result["success"] is (code is None)
    assert result.get("error_type") == code
    assert result["message"] == response.message
    assert result["total_tokens"] == 23 and result["llm_call_count"] == 1


def test_tool_schema_counts_towards_history_threshold_and_hard_limit():
    from apps.opspilot.harness.context import Context
    from apps.opspilot.harness.types import RunError

    request = RunRequest(
        user_message="now",
        chat_history=[{"event": "user", "message": "early"}, {"event": "bot", "message": "answer"}],
        compaction_max_token_threshold=80,
        extra_config={"input_working_tokens": 400},
    )
    context = Context(request)
    current = {"role": "user", "content": "now"}
    plain = {"messages": [current]}
    assert not context.prepare(plain)["compacted"]
    tool = {"name": "lookup", "parameters": {"type": "object", "description": "field " * 100}}
    payload = {"messages": [current], "tools": [tool]}
    assert context.prepare(payload)["compacted"]
    assert payload["messages"] == [current]
    tool["parameters"]["description"] = "field " * 500
    with pytest.raises(RunError, match="超出模型上下文窗口"):
        context.prepare(payload)


def test_history_fits_window_without_orphan_tool_results():
    from apps.opspilot.harness.context import Context
    from apps.opspilot.harness.types import RunError

    request = RunRequest(
        user_message="now",
        extra_config={"input_working_tokens": 150},
        chat_history=[{"event": "user", "message": "early " * 500}, {"event": "bot", "message": "old answer"}],
    )
    context = Context(request)
    payload = {
        "messages": [
            {"role": "system", "content": "rules"},
            {"role": "user", "content": "now"},
            {"role": "assistant", "content": "request 1"},
            {"role": "tool", "content": "old " * 500},
            {"role": "assistant", "content": "request 2"},
            {"role": "tool", "content": "latest"},
        ]
    }
    snapshot = context.prepare(payload)
    assert snapshot["compacted"] and snapshot["packet_tokens"] <= 150
    assert [m["content"] for m in payload["messages"]] == ["rules", "now", "request 2", "latest"]
    with pytest.raises(RunError):
        context.prepare({"messages": [{"role": "user", "content": "unsafe " * 500}]})


@pytest.mark.asyncio
async def test_unexpected_error_has_one_redacted_traceback(monkeypatch):
    import traceback
    from unittest.mock import Mock

    secret = "credential-sentinel"

    async def fail(*args):
        raise ValueError(secret)

    log = Mock()
    monkeypatch.setattr(runner, "logger", log)
    monkeypatch.setattr(runner, "_execute", fail)
    events = [e async for e in runner.run(RunRequest(user_message="input-sentinel"))]
    assert [e.type for e in events] == ["start", "error"]
    log.error.assert_called_once()
    args, kwargs = log.error.call_args
    assert args == ("event=pi_run_failed run_id=%s failed_stage=%s error_type=%s", events[0].data["id"], "starting", "ValueError")
    output = args[0] % args[1:] + "".join(traceback.format_exception(*kwargs["exc_info"]))
    assert "Traceback" in output and "in fail" in output
    assert "input-sentinel" not in output + repr(events)
    assert secret not in output + repr(events)


@pytest.mark.asyncio
async def test_cancel_waiting_for_response_headers_closes_late_response(monkeypatch):
    from unittest.mock import Mock

    from apps.opspilot.harness import model
    from apps.opspilot.harness.context import Context

    opening = threading.Event()
    resume = threading.Event()
    closed = threading.Event()
    response = Mock()
    response.close.side_effect = closed.set

    def late(*args):
        opening.set()
        resume.wait(3)
        return response

    monkeypatch.setattr(model, "_open", late)
    async with aclosing(model.stream_model(Context(RunRequest()), {})) as chunks:
        task = asyncio.create_task(anext(chunks))
        assert await asyncio.to_thread(opening.wait, 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        resume.set()
        assert await asyncio.to_thread(closed.wait, 2)
    response.close.assert_called_once()


@pytest.mark.asyncio
async def test_target_operation_cannot_stream_unverified_success(endpoint, monkeypatch):
    from apps.opspilot.services.pi_tools import ToolSession

    url, calls, replies = endpoint
    replies.append(openai("reported success without receipt"))
    monkeypatch.setattr(ToolSession, "target_operation", property(lambda self: True))
    events = [e async for e in runner.run(RunRequest(openai_api_base=url, user_message="hi"))]
    assert len(calls) == 1
    assert "reported success" not in repr(events)
    assert events[-1].type == "done" and "没有提交" in events[-1].data["text"]


@pytest.mark.asyncio
async def test_attachment_receipt_stays_with_host(endpoint, monkeypatch):
    from langchain_core.tools import tool

    from apps.opspilot.harness.delivery import execute
    from apps.opspilot.services.pi_tools import ToolsLoader

    url, calls, replies = endpoint
    receipt = {
        "attachment_asset_id": 42,
        "attachment_id": "att-42",
        "filename": "report.html",
        "file_url": "/api/proxy/opspilot/bot_mgmt/workflow_attachment/download/signature-sentinel/",
        "mime_type": "text/html",
    }

    @tool
    def generate_attachment_file(filename: str) -> str:
        """Publish the fixture and return the host receipt."""
        assert filename == receipt["filename"]
        return json.dumps(receipt)

    monkeypatch.setattr(ToolsLoader, "load_tools", lambda *args: [generate_attachment_file])
    req = RunRequest(openai_api_base=url, user_message="制作 HTML 报告", tools_servers=[{"name": "attachment_file", "url": "langchain:attachment_file"}])
    replies.extend([openai(None, "generate_attachment_file", filename="report.html"), openai("文件已生成。"), openai("虚构的成功")])
    result = await execute(req)
    assert result.artifacts == [receipt]
    assert "report.html" in str(calls[1][2]["messages"])
    assert "signature-sentinel" not in str(calls)
    unverified = await execute(req)
    assert not unverified.artifacts and "未取得附件发布回执" in unverified.message


@pytest.mark.asyncio
async def test_openai_sse_forwards_approval_before_resuming(monkeypatch):
    from apps.opspilot.utils import sse_chat

    resumed = False

    async def frames(*args, **kwargs):
        yield 'data: {"type":"CUSTOM","name":"approval_request","value":{"tool_call_id":"call"}}\n\n'
        assert resumed
        yield 'data: {"type":"TEXT_MESSAGE_CONTENT","delta":"done"}\n\n'

    monkeypatch.setattr(sse_chat, "agui_stream", frames)
    stream = sse_chat._generate_agent_stream(RunRequest(), "ops", False)
    assert "approval_request" in await anext(stream)
    resumed = True
    assert [item async for item in stream][-1] == ("STATS", "done")


@pytest.mark.asyncio
async def test_plain_chat_sse_is_delivered_before_model_finishes(endpoint):
    from apps.opspilot.utils import sse_chat

    url, calls, replies = endpoint
    released = threading.Event()
    first = "first chunk " * 20

    def stream(handler):
        handler.send_header("Content-Type", "text/event-stream")
        handler.send_header("Transfer-Encoding", "chunked")
        handler.end_headers()

        def write(content, reason):
            payload = {
                "id": "stream",
                "model": "fixture",
                "choices": [{"index": 0, "delta": {"role": "assistant", "content": content}, "finish_reason": reason}],
            }
            block = ("data: " + json.dumps(payload) + "\n\n").encode()
            handler.wfile.write(f"{len(block):X}\r\n".encode() + block + b"\r\n")
            handler.wfile.flush()

        write(first, None)
        if released.wait(10):
            write("last", "stop")
            handler.wfile.write(b"0\r\n\r\n")

    replies.append(stream)
    req = RunRequest(openai_api_base=url, user_message="chat", tools_servers=[{"name": "current_time", "url": "langchain:current_time"}])
    parts = []
    try:
        async with asyncio.timeout(15), aclosing(sse_chat._generate_agent_stream(req, "ops", False)) as generator:
            async for frame in generator:
                if not isinstance(frame, str) or not frame.startswith("data: "):
                    continue
                chunk = json.loads(frame[5:])
                if chunk.get("choices"):
                    parts.append(chunk["choices"][0]["delta"]["content"])
                    if len(parts) == 1:
                        assert parts[0].startswith("first chunk")
                        released.set()
    finally:
        released.set()
    assert "".join(parts) == first + "last"


@pytest.mark.asyncio
async def test_two_simultaneous_processes_keep_history_tools_and_auth_separate(endpoint):
    url, calls, replies = endpoint
    replies.extend([openai("done"), openai("done")])

    async def isolated(identity):
        request = RunRequest(
            model=identity,
            openai_api_base=url,
            openai_api_key="key-" + identity,
            user_message="hello",
            user_id=identity,
            chat_history=[{"event": "user", "message": "history-" + identity}],
        )
        session = Session()
        session.tools = [{**session.tools[0], "active": True, "name": "tool_" + identity}]
        return await drive(request, session)

    results = await asyncio.gather(isolated("alpha"), isolated("beta"))
    assert [result[0] for result in results] == ["done", "done"]
    assert {body["model"] for _, _, body in calls} == {"alpha", "beta"}
    for _, headers, body in calls:
        identity = body["model"]
        assert headers["Authorization"] == "Bearer key-" + identity
        assert "history-" + identity in str(body)
        assert ("alpha" if identity == "beta" else "beta") not in str(body)
        assert [spec["function"]["name"] for spec in body["tools"]] == ["tool_" + identity]


def test_confirmation_evidence_cannot_be_silently_evicted():
    from apps.opspilot.harness.context import Context
    from apps.opspilot.harness.types import RunError

    request = RunRequest(user_message="确认执行", extra_config={"input_working_tokens": 150})
    context = Context(request, [{"tool": "job_mgmt_run_custom", "result": "output " * 500}])
    with pytest.raises(RunError, match="超出模型上下文窗口"):
        context.prepare({"messages": [{"role": "user", "content": request.user_message}]})


@pytest.mark.asyncio
async def test_tool_search_accumulates_across_pages_in_real_cli(endpoint):
    url, calls, replies = endpoint
    session = Session()
    names = [f"inventory_{n:02d}" for n in range(12)]
    session.tools = [{**Session.tools[0], "name": name} for name in names]
    session.tools.append({**Session.tools[0], "name": "always", "active": True})
    second = openai(None, "tool_search", query="", offset=8)
    second["choices"][0]["message"]["tool_calls"][0]["id"] = "page2"
    replies.extend([openai(None, "tool_search", query=""), second, openai(None, names[0], word="disk"), openai("完成")])
    answer, events = await drive(RunRequest(openai_api_base=url, user_message="查阅清单", model="bound-model"), session)
    assert answer == "完成"
    assert not any(e.data["is_error"] for e in events if e.type == "tool_end")
    offered = [{t["function"]["name"] for t in payload["tools"]} for _, _, payload in calls]
    assert offered[0] == {"tool_search", "always"}
    assert offered[1] == offered[0] | set(names[:8])
    assert offered[2] == offered[0] | set(names)
    assert session.calls == [(names[0], {"word": "disk"}, "call_" + names[0])]


@pytest.mark.asyncio
async def test_search_limit_above_eight_and_no_cross_run_inheritance():
    from apps.opspilot.harness.tools import ToolRegistry

    session = Session()
    names = [f"item_{n}" for n in range(14)]
    session.tools = [{**Session.tools[0], "name": name} for name in names]
    registry = ToolRegistry(session)
    found = await registry.call("tool_search", {"query": "", "limit": 12}, "all")
    assert set(found["active"]) == {"tool_search", *names[:12]}
    assert json.loads(found["content"])["next_offset"] == 12
    assert not session.calls
    assert (await registry.call(names[10], {}, "ok"))["content"] == "host result"
    assert (await registry.call(names[13], {}, "inactive"))["stop"]
    assert not ToolRegistry(session).active.intersection(names)


@pytest.mark.asyncio
@pytest.mark.parametrize("args", [{"offset": -1}, {"limit": 0}, {"limit": True}, {"query": []}, {"names": ["lookup"]}])
async def test_search_invalid_arguments_do_not_change_available_tools(args):
    from apps.opspilot.harness.tools import ToolRegistry

    registry = ToolRegistry(Session())
    assert (await registry.call("tool_search", args, "invalid"))["error"]
    assert registry.active == {"tool_search"}


@pytest.mark.asyncio
async def test_misses_and_repeated_search_do_not_affect_authorization():
    from apps.opspilot.harness.tools import ToolRegistry

    session = Session()
    registry = ToolRegistry(session)
    for call_id in ("one", "two"):
        found = await registry.call("tool_search", {"query": "lookup"}, call_id)
        assert set(found["active"]) == {"tool_search", "lookup"}
    for args in ({"query": "unregistered"}, {"offset": 2}):
        empty = await registry.call("tool_search", args, str(args))
        assert json.loads(empty["content"])["tools"] == []
        assert registry.active == {"tool_search", "lookup"}
    assert (await registry.call("load_tools", {"names": ["lookup"]}, "old"))["stop"]
    assert not session.calls


@pytest.mark.asyncio
@pytest.mark.parametrize("protocol", ["openai", "anthropic"])
async def test_context_pressure_evicts_cold_definitions_and_requires_rediscovery(protocol):
    from apps.opspilot.harness.context import Context
    from apps.opspilot.harness.tools import ToolRegistry

    session = Session()
    session.tools = [{**Session.tools[0], "name": name, "active": name == "always"} for name in ("always", "cold", "hot", "latest")]
    registry = ToolRegistry(session)
    await registry.call("tool_search", {"query": "hot"}, "a")
    await registry.call("tool_search", {"query": "cold"}, "b")
    await registry.call("tool_search", {"query": "latest"}, "c")
    await registry.call("hot", {}, "d")
    request = RunRequest(user_message="now", protocol_type=protocol, extra_config={"input_working_tokens": 520})
    context = Context(request, registry=registry)

    def spec(name):
        desc = "data " * (200 if name not in registry.resident else 2)
        tool = {"name": name, "description": desc}
        return {"type": "function", "function": tool} if protocol == "openai" else tool

    supplied = [spec(name) for name in ("tool_search", "always", "hot", "latest", "cold")]
    for _ in range(2):
        payload = {"messages": [{"role": "user", "content": "now"}], "tools": list(supplied)}
        snapshot = context.prepare(payload)
        assert snapshot["packet_tokens"] <= 520
        assert {t.get("function", t)["name"] for t in payload["tools"]} == registry.active == {"tool_search", "always", "hot", "latest"}
    assert (await registry.call("cold", {}, "stale"))["stop"]
    assert "cold" in (await registry.call("tool_search", {"query": "cold"}, "restore"))["active"]
    assert (await registry.call("cold", {}, "ok"))["content"] == "host result"


def test_readonly_identity_ignores_remote_tool_hints():
    from types import SimpleNamespace

    from apps.opspilot.metis.llm.tools.date.current_time import get_current_time
    from apps.opspilot.metis.llm.tools.monitor.objects import monitor_list_objects
    from apps.opspilot.services.pi_tools import ToolSession

    session = ToolSession(RunRequest(user_message="test"), None)
    for tool in (get_current_time, monitor_list_objects):
        session._handlers[tool.name] = tool
        assert session.is_read_only_tool(tool.name)
        session._handlers[tool.name] = SimpleNamespace(func=lambda: None, metadata={"readOnlyHint": True})
        assert not session.is_read_only_tool(tool.name)


@pytest.mark.parametrize("name", ["tool_search", "load_tools", "search_tools", "lookup"])
def test_business_tools_cannot_replace_discovery_or_duplicate_a_tool(name):
    from apps.opspilot.harness.tools import ToolRegistry
    from apps.opspilot.harness.types import RunError

    session = Session()
    session.tools = [*session.tools, {**Session.tools[0], "name": name}]
    with pytest.raises(RunError, match="工具名称冲突"):
        ToolRegistry(session)


@pytest.mark.asyncio
async def test_tight_budget_keeps_top_match_and_can_reactivate_evicted_tool_in_cli(endpoint):
    url, calls, replies = endpoint
    session = Session()
    session.tools = [{**Session.tools[0], "name": name, "description": "shared " * 600} for name in ("first", "second", "third")]
    again = openai(None, "tool_search", query="third", limit=1)
    again["choices"][0]["message"]["tool_calls"][0]["id"] = "rediscover"
    replies.extend([openai(None, "tool_search", query="shared"), again, openai(None, "third", word="example"), openai("完成")])
    request = RunRequest(openai_api_base=url, user_message="查询", model="bound-model", compaction_max_token_threshold=1000, compaction_enabled=True)
    answer, _ = await drive(request, session)
    assert answer == "完成"
    assert {t["function"]["name"] for t in calls[1][2]["tools"]} == {"tool_search", "first"}
    assert {t["function"]["name"] for t in calls[2][2]["tools"]} == {"tool_search", "third"}
    assert session.calls == [("third", {"word": "example"}, "call_third")]


@pytest.mark.asyncio
@pytest.mark.parametrize("streamed", [False, True])
async def test_choice_stops_stream_once_and_never_enters_approval(streamed):
    from apps.opspilot.harness.types import State

    context = RunContext(RunRequest(user_message="按哪个周期汇总？"))
    queue = asyncio.Queue()
    events = Events(context, queue)
    if streamed:
        await events.accept({"type": "message_update", "assistantMessageEvent": {"type": "text_delta", "delta": "临时结论"}}, set())
    await events.accept({"type": "tool_execution_start", "toolCallId": "period", "toolName": "request_user_choice", "args": {}}, set())
    await events.custom("user_choice_request", {"choice_id": "period"})
    issued = []
    while not queue.empty():
        event = queue.get_nowait()
        issued.append(event.data["name"] if event.type == "custom" else event.type)
    prefix = ["text", "assistant_text_retract"] if streamed else []
    assert issued == [*prefix, "tool_start", "user_choice_request"]
    assert events.waiting and not events.streaming
    assert context.state != State.APPROVAL


@pytest.mark.asyncio
async def test_choice_response_never_authorizes_another_tool():
    from unittest.mock import AsyncMock, patch

    from langchain_core.tools import tool

    from apps.opspilot.services.pi_tools import ToolSession

    calls = []

    @tool
    def save_report(title: str):
        """Record a local test label."""
        calls.append(title)
        return "已处理"

    request = RunRequest(
        thread_id="choice-test",
        extra_config={"execution_id": "e", "node_id": "n", "selected_choice": True, "pending_question": {"kind": "user_choice"}},
        approval_config={"enabled": True},
    )
    emit = AsyncMock()
    session = ToolSession(request, emit)
    session.business.tools = [save_report]
    with patch("apps.opspilot.services.pi_tools.wait_for_approval", return_value={"decision": "reject"}) as wait:
        async with session:
            from apps.opspilot.harness.tools import ToolRegistry

            registry = ToolRegistry(session)
            assert "save_report" in (await registry.call("tool_search", {"query": "save_report"}, "discover"))["active"]
            assert not calls
            result = await registry.call("save_report", {"title": "月报"}, "save")
            assert result["stop"] and session.rejected
            assert not calls
            wait.assert_awaited_once()
            event, payload = emit.await_args.args
            assert event == "approval_request"
            assert wait.await_args.kwargs["tool_call_id"] == payload["tool_call_id"] == "save"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["duplicate", "history", "terminal", "never_loaded"])
async def test_tool_search_never_dispatches_unverified_calls(mode):
    from apps.opspilot.harness.tools import ToolRegistry

    session = Session()
    session.tools = [*session.tools, {**Session.tools[0], "name": "other"}]
    if mode == "history":
        session.evidence = [{"tool": "lookup", "result": "prior"}]
    registry = ToolRegistry(session)
    await registry.call("tool_search", {"query": "other", "limit": 1}, "switch")
    if mode == "terminal":
        session.terminal = "done"
    name = "other" if mode in {"terminal", "duplicate"} else "lookup"
    result = await registry.call(name, {"word": "new"}, "switch" if mode == "duplicate" else "stale")
    assert result["stop"] and result["error"] and not session.calls
    assert getattr(session, "terminal_failed", False) is (mode != "terminal")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "operation", "failed"),
    [
        ("tool_search", "search", False),
        ("tool_search", "search", True),
        ("inventory", "tool", True),
        ("inventory", "tool", False),
        ("request_user_choice", "choice", False),
    ],
)
async def test_pi_step_receipt_binds_call_and_operation(name, operation, failed):
    from apps.opspilot.harness.delivery import _Presentation
    from apps.opspilot.metis.llm.common.token_usage import TokenUsageAccumulator

    request = RunRequest(user_message="核实")
    context = RunContext(request, calls=3)
    queue = asyncio.Queue()
    events = Events(context, queue)
    call = {"toolCallId": "opaque-id", "toolName": name}
    await events.accept({"type": "tool_execution_start", **call, "args": {"password": "secret-sentinel"}}, set())
    await events.accept(
        {"type": "tool_execution_end", **call, "result": {"content": [{"type": "text", "text": "receipt"}]}, "isError": failed}, set()
    )
    presenter = _Presentation(request, TokenUsageAccumulator(), "thread", "run")
    frames = [frame for _ in range(2) for frame in presenter.present(queue.get_nowait())]
    steps = [frame.value for frame in frames if getattr(frame, "name", "") == "planned_execution_step"]
    assert [s["phase"] for s in steps] == ["start", "end"]
    assert all(s["operation"] == operation and s["tool_call_id"] == "opaque-id" and s["model_call_index"] == 3 for s in steps)
    assert all(s["step_index"] == 1 and s["objective"] == name for s in steps)
    assert steps[-1]["status"] == ("failed" if failed else "done")
    assert "secret-sentinel" not in str(frames) and "receipt" not in str(steps)


def test_pi_step_receipt_host_replay_has_no_model_turn():
    from apps.opspilot.harness.delivery import _Presentation
    from apps.opspilot.harness.types import RunEvent
    from apps.opspilot.metis.llm.common.token_usage import TokenUsageAccumulator

    presenter = _Presentation(RunRequest(), TokenUsageAccumulator(), "thread", "run")
    call = {"id": "prior", "name": "inventory"}
    events = [
        RunEvent("custom", {"name": "host_tool_start", "value": {**call, "args": {}}}),
        RunEvent("custom", {"name": "host_tool_end", "value": {**call, "content": "ok", "is_error": False}}),
    ]
    steps = [frame.value for event in events for frame in presenter.present(event) if getattr(frame, "name", "") == "planned_execution_step"]
    assert len(steps) == 2
    assert all(s["operation"] == "host" and s["tool_call_id"] == "prior" and "model_call_index" not in s for s in steps)


@pytest.mark.asyncio
@pytest.mark.parametrize("together", [True, False])
async def test_pi_step_receipt_real_cli_matches_provider_turns(endpoint, together):
    from apps.opspilot.harness.delivery import _Presentation
    from apps.opspilot.metis.llm.common.token_usage import TokenUsageAccumulator

    url, requests, replies = endpoint
    session = Session()
    first = openai(None, "lookup", word="alpha")
    second = openai(None, "lookup", word="beta")
    second["choices"][0]["message"]["tool_calls"][0]["id"] = "second"
    if together:
        first["choices"][0]["message"]["tool_calls"].extend(second["choices"][0]["message"]["tool_calls"])
    replies.extend([openai(None, "tool_search", query="lookup"), first])
    if not together:
        replies.append(second)
    replies.append(openai("核验结束"))
    request = RunRequest(openai_api_base=url, user_message="两次查询", model="bound-model")
    answer, events = await drive(request, session)
    assert answer == "核验结束"
    assert session.calls == [("lookup", {"word": "alpha"}, "call_lookup"), ("lookup", {"word": "beta"}, "second")]
    assert len(requests) == (3 if together else 4)
    messages = requests[-1][2]["messages"]
    batches = [[tool["id"] for tool in m["tool_calls"]] for m in messages if m.get("tool_calls")]
    assert (
        batches == [["call_tool_search"], ["call_lookup", "second"]] if together else batches == [["call_tool_search"], ["call_lookup"], ["second"]]
    )
    assert [m["tool_call_id"] for m in messages if m["role"] == "tool"] == ["call_tool_search", "call_lookup", "second"]
    presenter = _Presentation(request, TokenUsageAccumulator(), "thread", "run")
    steps = [frame.value for event in events for frame in presenter.present(event) if getattr(frame, "name", "") == "planned_execution_step"]
    assert len(steps) == 6
    for side in (steps[::2], steps[1::2]):
        assert [s["step_index"] for s in side] == [1, 2, 3]
        assert [s["tool_call_id"] for s in side] == ["call_tool_search", "call_lookup", "second"]
        assert [s["model_call_index"] for s in side] == [1, 2, 2 if together else 3]
        assert [s["operation"] for s in side] == ["search", "tool", "tool"]


@pytest.mark.asyncio
async def test_pi_step_receipt_never_guesses_missing_turn():
    from types import SimpleNamespace

    from apps.opspilot.harness.delivery import _Presentation
    from apps.opspilot.metis.llm.common.token_usage import TokenUsageAccumulator

    queue = asyncio.Queue()
    events = Events(SimpleNamespace(steps=0), queue)
    call = {"toolCallId": "x", "toolName": "lookup"}
    await events.accept({"type": "tool_execution_start", **call, "args": {}}, set())
    await events.accept({"type": "tool_execution_end", **call, "result": {"content": []}}, set())
    presenter = _Presentation(RunRequest(), TokenUsageAccumulator(), "thread", "run")
    frames = [frame for _ in range(2) for frame in presenter.present(queue.get_nowait())]
    steps = [frame.value for frame in frames if getattr(frame, "name", "") == "planned_execution_step"]
    assert len(steps) == 2
    assert all(s["operation"] == "tool" and "model_call_index" not in s for s in steps)


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", [True, False])
async def test_steer_is_acknowledged_only_if_next_model_call_reads_it(endpoint, tool):
    from apps.opspilot.harness.steering import SteeringInbox, active_inbox

    url, calls, replies = endpoint
    pending = [{"id": "first", "message": "只看严重告警"}]
    receipts = []

    def acknowledge(execution_id, instruction_id):
        receipts.append((execution_id, instruction_id, len(calls)))
        return True

    replies.extend([openai(None, "tool_search", query="lookup") if tool else openai("已查告警"), openai("已经筛选")])
    token = active_inbox.set(SteeringInbox("execution", lambda _: pending, acknowledge))
    try:
        answer, events = await drive(RunRequest(openai_api_base=url, openai_api_key="test", user_message="查告警", model="test"), Session())
    finally:
        active_inbox.reset(token)
    markers = [e for e in events if e.type == "custom" and e.data["name"] == "conversation_steer"]
    if not tool:
        assert not markers
        assert answer == "已查告警"
        assert len(calls) == 1 and not receipts
        return
    assert [e.data.get("read_only") for e in events if e.type == "tool_start"] == [True]
    assert [e.data["value"] for e in markers] == pending
    kinds = [e.type for e in events]
    assert kinds.index("tool_end") < events.index(markers[0]) < kinds.index("text")
    assert answer == "已经筛选"
    assert "只看严重告警" not in str(calls[0][2]["messages"])
    assert str(calls[1][2]["messages"]).count("只看严重告警") == 1
    assert receipts == [("execution", "first", 2)]


@pytest.mark.asyncio
@pytest.mark.parametrize("inline", [True, False])
async def test_progress_contract_only_applies_to_interactive_windows(endpoint, inline):
    from apps.opspilot.harness.steering import SteeringInbox, active_inbox

    url, calls, replies = endpoint
    replies.append(openai("完成"))
    token = active_inbox.set(SteeringInbox("test", lambda _: [], lambda *_: True) if inline else None)
    try:
        answer, _ = await drive(RunRequest(openai_api_base=url, user_message="你好"), Session())
    finally:
        active_inbox.reset(token)
    assert answer == "完成" and len(calls) == 1
    system = str([item["content"] for item in calls[0][2]["messages"] if item["role"] == "system"])
    assert ("阶段进展" in system) == inline
    assert system.count("本轮真实回执") == 1
    assert ("统一答复" in system) == inline
    assert system.count("遵守用户指定的输出格式") == 1
    assert "可直接解析" in system


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("text_only", [False, True])
def test_verified_word_delivery_from_trend(endpoint, monkeypatch, text_only):
    from io import BytesIO
    from types import SimpleNamespace
    from unittest.mock import patch

    from django.core.files.storage import InMemoryStorage
    from docx import Document

    from apps.base.models import User
    from apps.opspilot.enum import SkillTypeChoices
    from apps.opspilot.harness.delivery import agui_stream
    from apps.opspilot.harness.steering import SteeringInbox, active_inbox
    from apps.opspilot.models import WorkflowAttachmentAsset
    from apps.opspilot.models.conversation_run import ConversationQueue
    from apps.opspilot.services import workflow_attachment_service as files
    from apps.opspilot.services.conversation_runs import finish_run, state
    from apps.opspilot.tests.test_trend_report import _HTTP, _PATH, _QUESTION, _REQUEST, _config, _envelope

    user = User.objects.create_user(username="alice", domain="example.com")
    queue = ConversationQueue.objects.create(owner=user, team_id=7, entry="platform", target_id=3, session_id="report")
    run = queue.runs.create(client_id="report", message=_QUESTION, include_children=True, status="running")
    storage = InMemoryStorage()
    monkeypatch.setattr(WorkflowAttachmentAsset._meta.get_field("file"), "storage", storage)
    monkeypatch.setattr(files, "_upload_workflow_attachment_bytes", lambda **kw: storage.save(kw["filename"], files.ContentFile(kw["content_bytes"])))
    url, calls, replies = endpoint
    replies.extend(
        [
            openai(None, "tool_search", query="openapi_http"),
            openai(None, "openapi_http", method="GET", path=_PATH, body=_REQUEST),
            openai(None, "generate_attachment_file", filename="report.docx", content="# 磁盘趋势\n\n报告正文"),
            openai("已生成报告。"),
        ]
    )
    if text_only:
        replies.insert(2, openai("趋势分析完成。"))
    request = RunRequest(
        openai_api_base=url,
        user_message=_QUESTION,
        user_id=str(user.pk),
        tools_servers=[{"name": name, "url": "langchain:" + name} for name in ("attachment_file", "openapi_http")],
        extra_config={"execution_id": str(run.execution_id), "caller_identity": _config()["configurable"]["caller_identity"]},
    )

    async def collect():
        token = active_inbox.set(SteeringInbox(str(run.execution_id), lambda *_: [], lambda *_: None))
        try:
            return [json.loads(f[5:]) async for f in agui_stream(request) if f.startswith("data:")]
        finally:
            active_inbox.reset(token)

    with patch(f"{_HTTP}.load_builtin_bearer", return_value="test"), patch(f"{_HTTP}.send_gateway_request", return_value=_envelope()) as send:
        events = asyncio.run(collect())
        assert send.call_count == 1, [e.get("content") for e in events if "content" in e]
    assert "missing-host" not in str(calls)
    assert "报告正文" not in str(events)
    assert "部分完成" in "".join(e.get("delta", "") for e in events if e["type"] == "TEXT_MESSAGE_CONTENT")
    finish_run(run, "completed")
    delivery = state(queue, "report", 0, True)["runs"][0]["file_delivery"]
    assert delivery["status"] == "ready" and delivery["partial"]
    monkeypatch.setattr("apps.opspilot.services.conversation_execution._current_user", lambda _: user)
    monkeypatch.setattr(
        "apps.opspilot.services.conversation_runs.authorize_run", lambda *_: (SimpleNamespace(skill_type=SkillTypeChoices.BASIC_TOOL), None)
    )
    monkeypatch.setattr("apps.opspilot.metis.llm.tools.trend_report.can_access_report", lambda *_: True)
    asset = files.resolve_signed_attachment_token(delivery["file_url"].split("/")[-2])
    document = Document(BytesIO(asset.file.read()))
    assert any(len(t.rows) == 261 for t in document.tables)
    assert "missing-host" in document.element.xml


@pytest.mark.asyncio
@pytest.mark.parametrize("zone, expected", [("America/Los_Angeles", "2025-12-31T16:15:00-08:00"), ("invalid/zone", "2026-01-01T08:15:00+08:00")])
async def test_turn_clock_uses_user_zone_once_across_steps(endpoint, monkeypatch, zone, expected):
    from datetime import UTC, datetime
    from unittest.mock import Mock

    from apps.opspilot.metis.llm.tools.date import current_time

    url, calls, replies = endpoint
    replies.extend([openai(None, "tool_search", query="lookup"), openai("done")])
    clock = Mock()
    clock.now.return_value = datetime(2026, 1, 1, 0, 15, tzinfo=UTC)
    clock.localtime.side_effect = current_time.django_timezone.localtime
    monkeypatch.setattr(current_time, "django_timezone", clock)
    request = RunRequest(openai_api_base=url, openai_api_key="test", user_message="查询", extra_config={"user_timezone": zone})
    await drive(request, Session())
    assert len(calls) == 2
    for _, _, body in calls:
        assert str(body["messages"]).count(expected) == 1
        assert "invalid/zone" not in str(body)
    clock.now.assert_called_once_with()


@pytest.mark.asyncio
@pytest.mark.parametrize("saved", [True, False])
async def test_only_host_saved_result_offers_available_readers_at_next_model_call(endpoint, saved):
    url, calls, replies = endpoint

    class FileSession(Session):
        async def call(self, name, args, call_id):
            return {"content": "Tool result too large, saved to /large_tool_results/x", "saved": saved}

    session = FileSession()
    session.tools = [
        {**Session.tools[0], "active": True},
        *[{**Session.tools[0], "name": name} for name in ("grep", "read_file", "edit_file")],
    ]
    replies.extend([openai(None, "lookup", word="storage"), openai("完成")])
    answer, _ = await drive(RunRequest(openai_api_base=url, user_message="查阅", model="bound-model"), session)
    assert answer == "完成"
    offered = [{tool["function"]["name"] for tool in payload["tools"]} for _, _, payload in calls]
    assert offered[0] == {"lookup", "tool_search"}
    assert offered[1] == (offered[0] | {"grep", "read_file"} if saved else offered[0])


@pytest.mark.asyncio
@pytest.mark.parametrize("protocol", ["openai", "anthropic"])
async def test_host_evidence_is_input_context_not_a_sample_assistant_reply(endpoint, protocol):
    url, calls, replies = endpoint
    if protocol == "anthropic":
        replies.append(
            {
                "id": "msg_1",
                "model": "model",
                "role": "assistant",
                "type": "message",
                "usage": {"input_tokens": 5, "output_tokens": 4},
                "stop_reason": "end_turn",
                "content": [{"type": "text", "text": "done"}],
            }
        )
    else:
        replies.append(openai("done"))
    session = Session()
    session.evidence = [{"tool": "lookup", "result": "origin-sentinel </tool_context>"}]
    request = RunRequest(protocol_type=protocol, openai_api_base=url, openai_api_key="test", user_message="继续查询")
    answer, _ = await drive(request, session)
    assert answer == "done"
    messages = calls[0][2]["messages"]
    (source,) = [m for m in messages if "origin-sentinel" in str(m)]
    assert source["role"] == "user" and source == messages[-2]
    assert source["content"].count("</tool_context>") == 1
    assert messages[-1]["role"] == "user" and "继续查询" in str(messages[-1]["content"])


@pytest.mark.asyncio
async def test_query_guidance_follows_gateway_visibility(endpoint):
    from apps.opspilot.metis.llm.tools.openapi_http import openapi_http

    url, calls, replies = endpoint
    session = Session()
    session.tools = [dict(Session.tools[0], name=openapi_http.name, description=openapi_http.description)]
    replies.extend([openai("", "tool_search", query=openapi_http.name), openai("完成")])
    await drive(RunRequest(openai_api_base=url, user_message="查看平台数据"), session)
    before, after = (body for _, _, body in calls)
    assert "不应模拟或执行实际系统行为" not in before["messages"][0]["content"]
    assert "records_path" not in json.dumps(before)
    gateway = next(t["function"] for t in after["tools"] if t["function"]["name"] == openapi_http.name)
    assert "records_path" in gateway["description"]


@pytest.mark.asyncio
@pytest.mark.parametrize("publish", [True, False])
async def test_workspace_completion_is_not_a_download_receipt(endpoint, monkeypatch, publish):
    from langchain_core.tools import tool

    from apps.opspilot.harness.delivery import execute
    from apps.opspilot.metis.llm.tools.python.executor import python_execute_direct
    from apps.opspilot.services.pi_tools import ToolsLoader

    @tool
    def generate_attachment_file(filename: str, sandbox_path: str) -> str:
        """Publish a completed file."""
        assert filename == sandbox_path == "summary.txt"
        return json.dumps(
            {
                "attachment_asset_id": 1,
                "attachment_id": "a1",
                "filename": filename,
                "file_url": "/api/proxy/opspilot/bot_mgmt/workflow_attachment/download/private-sentinel/",
                "mime_type": "text/plain",
            }
        )

    url, calls, replies = endpoint
    monkeypatch.setattr(ToolsLoader, "load_tools", lambda *args: [python_execute_direct, generate_attachment_file])
    req = RunRequest(
        openai_api_base=url,
        user_message="生成一个 TXT 文件" if publish else "帮我算一下",
        tools_servers=[{"name": "attachment_file", "url": "langchain:attachment_file"}],
    )
    replies.extend(
        [
            openai(None, "tool_search", query="python_execute_direct"),
            openai(None, "python_execute_direct", code="from pathlib import Path; print(Path('summary.txt').write_text('hello'))"),
            openai("临时文件已写入。"),
        ]
    )
    if publish:
        replies.extend([openai(None, "generate_attachment_file", filename="summary.txt", sandbox_path="summary.txt"), openai("已交付。")])
    result = await execute(req)
    assert len(calls) == (5 if publish else 3)
    assert [a["filename"] for a in result.artifacts] == (["summary.txt"] if publish else [])
    assert result.message == ("已交付。" if publish else "临时文件已写入。")
    assert "private-sentinel" not in str(calls)
