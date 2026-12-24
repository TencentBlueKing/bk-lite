import asyncio
import json

import pytest

from apps.opspilot.harness import delivery
from apps.opspilot.harness.types import RunEvent
from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest
from apps.opspilot.metis.llm.common.token_usage import TokenUsageAccumulator


def _parse_sse_payloads(lines):
    return [json.loads(line[6:]) for line in lines if line.startswith("data: ")]


@pytest.mark.parametrize("late_stop", [False, True])
def test_skill_test_stop_does_not_interrupt_next_turn_in_same_thread(mocker, late_stop):
    from django.core.cache.backends.locmem import LocMemCache

    from apps.opspilot.models.model_provider_mgmt import LLMModel, ModelVendor
    from apps.opspilot.utils.agui_chat import stream_agui_chat
    from apps.opspilot.utils.execution_interrupt import get_interrupt_request, request_interrupt

    cache = LocMemCache(f"stop-next-turn-{late_stop}", {})
    cache.clear()
    mocker.patch("apps.opspilot.utils.execution_interrupt.cache", cache)
    mocker.patch("apps.opspilot.utils.pending_question.cache", cache)
    model = LLMModel(
        model="gpt-4o", vendor=ModelVendor(vendor_type="openai", protocol_type="openai", api_base="https://model.invalid", api_key="test")
    )
    mocker.patch("apps.opspilot.utils.agui_chat.LLMModel.objects.get", return_value=model)
    mocker.patch("apps.opspilot.utils.agui_chat.try_commit_conversation_skill_package", return_value=None)
    mocker.patch("apps.opspilot.utils.agui_chat._log_and_update_tokens_agui")
    # Real cache and watch; only the database fallback and model provider are external substitutes.
    mocker.patch("apps.opspilot.utils.execution_interrupt._check_interrupt_in_database_async", return_value=False)
    requests = []

    def build(**kwargs):
        request = BasicLLMRequest(**kwargs)
        requests.append(request)
        return request

    async def answer(request):
        yield RunEvent("start", {"id": "answer"})
        yield RunEvent("done", {"text": "今天是星期三"})

    mocker.patch("apps.opspilot.utils.agui_chat.RunRequest", side_effect=build)
    mocker.patch.object(delivery, "run", answer)

    def start_turn(**extra):
        params = {
            "thread_id": "same-debug-conversation",
            "user_id": "alice",
            "user_message": "今天星期几",
            "chat_history": [],
            "skill_prompt": "",
            "skill_type": 1,
            "tools": [],
            "llm_model": 1,
            **extra,
        }
        return stream_agui_chat(params, "测试智能体", {}, "127.0.0.1", params["user_message"])

    async def collect(response):
        return _parse_sse_payloads([frame.decode() async for frame in response.streaming_content if frame.startswith(b"data: {")])

    first = start_turn()
    second = start_turn() if late_stop else None
    request_interrupt(first["X-Execution-ID"])
    first_events = asyncio.run(collect(first))
    assert any(event.get("code") == "INTERRUPTED" for event in first_events)
    second = second if second is not None else start_turn()
    second_events = asyncio.run(collect(second))
    assert not [event for event in second_events if event.get("type") == "RUN_ERROR"], second_events
    assert any(event.get("type") == "RUN_FINISHED" for event in second_events)
    assert "今天是星期三" in "".join(event.get("delta", "") for event in second_events)
    assert first["X-Execution-ID"] != second["X-Execution-ID"]
    assert requests[0].thread_id == requests[1].thread_id == "same-debug-conversation"
    assert requests[1].extra_config["execution_id"] == second["X-Execution-ID"]
    # Keep the first run's stop marker, so a delayed tool still observes its cancellation.
    assert get_interrupt_request(first["X-Execution-ID"]) is not None


def test_agui_stop_header_preserves_explicit_execution_identity():
    from apps.opspilot.utils.agui_chat import stream_agui_chat

    params = {"thread_id": "conversation", "execution_id": "caller-owned-run"}
    response = stream_agui_chat(params, "test", {}, "127.0.0.1", "test")
    assert response["X-Execution-ID"] == "caller-owned-run"
    assert params["thread_id"] == "conversation"


def test_agui_allocates_distinct_runs_without_a_thread_even_in_same_millisecond(mocker):
    from apps.opspilot.utils.agui_chat import stream_agui_chat

    mocker.patch("apps.opspilot.utils.agui_chat.time.time", return_value=1_700_000_000)
    first = stream_agui_chat({}, "test", {}, "127.0.0.1", "test")
    second = stream_agui_chat({}, "test", {}, "127.0.0.1", "test")
    assert first["X-Execution-ID"] != second["X-Execution-ID"]


def _script(monkeypatch, *events):
    async def run(_request):
        yield RunEvent("start", {"id": "run-42"})
        for kind, data in events:
            yield RunEvent(kind, data)

    monkeypatch.setattr(delivery, "run", run)


async def _collect(request=None, usage=None):
    return _parse_sse_payloads([f async for f in delivery.agui_stream(request or BasicLLMRequest(), usage)])


@pytest.mark.asyncio
@pytest.mark.parametrize("show", [True, False])
async def test_streamed_text_and_reasoning_are_not_replayed(monkeypatch, show):
    _script(
        monkeypatch,
        ("thinking", {"delta": "analysis"}),
        ("text", {"delta": "one"}),
        ("text", {"delta": " two"}),
        ("usage", {"input_tokens": 9, "output_tokens": 2, "total_tokens": 11}),
        ("done", {"text": "one two"}),
    )
    events = await _collect(BasicLLMRequest(extra_config={"show_think": show}))
    assert [e["delta"] for e in events if e["type"] == "THINKING_TEXT_MESSAGE_CONTENT"] == (["analysis"] if show else [])
    assert [e["delta"] for e in events if e["type"] == "TEXT_MESSAGE_CONTENT"] == ["one two"]
    assert events[0]["type"] == "RUN_STARTED" and events[-1]["type"] == "RUN_FINISHED"
    assert events[0]["runId"] == events[-1]["runId"] == "run-42"


@pytest.mark.asyncio
@pytest.mark.parametrize("tag,close", [("<tool_call>", "</tool_call>"), ("<|tool_call>", "<|tool_call>"), ("<|tool_call|>", "<|tool_call|>")])
async def test_cross_chunk_phantom_tool_call(monkeypatch, tag, close):
    parts = ["prefix", tag[:5], tag[5:] + "call:analyze", "result" + close, "end"]
    _script(monkeypatch, *(("text", {"delta": part}) for part in parts), ("done", {"text": "".join(parts)}))
    events = await _collect()
    assert "".join(e.get("delta", "") for e in events) == "prefixend"


@pytest.mark.asyncio
async def test_tool_order_receipt_and_retract(monkeypatch):
    tool = {"id": "id-7", "name": "job_mgmt_read"}
    usage = TokenUsageAccumulator()
    _script(
        monkeypatch,
        ("text", {"delta": "long" * 55}),
        ("custom", {"name": "assistant_text_retract", "value": {}}),
        ("usage", {"input_tokens": 9, "output_tokens": 2, "total_tokens": 11, "visible_tools": ["job_mgmt_read"]}),
        ("tool_start", {**tool, "args": {"nested": [{"password": "sensitive-secret"}]}}),
        ("custom", {"name": "planned_execution_activity", "value": {"task_id": 73, "activity": "drafting"}}),
        ("custom", {"name": "job_script_output", "value": {"task_id": 73, "tool_call_id": "id-7"}}),
        ("tool_end", {**tool, "content": '{"task_id":73}', "is_error": False}),
        ("usage", {"input_tokens": 5, "output_tokens": 4, "total_tokens": 9}),
        ("done", {"text": "已完成"}),
    )
    events = await _collect(usage=usage)
    assert "sensitive-secret" not in str(events)
    assert [e["value"]["message_id"] for e in events if e.get("name") == "assistant_text_retract"] == [
        next(e["messageId"] for e in events if e["type"] == "TEXT_MESSAGE_START")
    ]
    assert [e["toolCallId"] for e in events if e["type"].startswith("TOOL_CALL_")] == ["id-7"] * 4
    steps = [e["value"] for e in events if e.get("name") == "planned_execution_step"]
    assert [s["phase"] for s in steps] == ["start", "end"]
    assert all(s["step_index"] == 1 and "total_steps" not in s for s in steps)
    assert next(e["value"]["step_index"] for e in events if e.get("name") == "planned_execution_activity") == 1
    assert next(e["value"]["tool_call_id"] for e in events if e.get("name") == "job_script_output") == "id-7"
    assert usage.call_count == 2 and usage.total_tokens == 20
    assert usage.calls[0].visible_tools == ("job_mgmt_read",)
    assert events[-3]["delta"] == "已完成"


@pytest.mark.asyncio
async def test_execute_retains_browser_usage_and_truncation(monkeypatch):
    _script(
        monkeypatch,
        ("custom", {"name": "browser_step_progress", "value": {"step_number": 2, "next_goal": "load", "evaluation": "ok"}}),
        ("usage", {"input_tokens": 9, "output_tokens": 2, "total_tokens": 11}),
        ("done", {"text": "hello", "finish_reason": "length"}),
    )
    response = await delivery.execute(BasicLLMRequest())
    assert response.message == "hello" and response.browser_steps == ["step2 load", "最终结果: ok"]
    assert response.output_truncated and response.llm_call_count == 1 and response.total_tokens == 11


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["error", "cancelled"])
async def test_no_finish_on_error_or_cancel(monkeypatch, kind):
    _script(monkeypatch, (kind, {"message": "failed"}))
    events = await _collect()
    assert [e["type"] for e in events if e["type"].startswith("RUN_")] == ["RUN_STARTED", "RUN_ERROR"]
    with pytest.raises(RuntimeError, match="failed"):
        await delivery.execute(BasicLLMRequest())


@pytest.mark.asyncio
@pytest.mark.parametrize("timeout", [True, False])
async def test_idle_keepalive_and_close_release_run(monkeypatch, timeout):
    closed = asyncio.Event()

    async def blocked(request):
        try:
            yield RunEvent("start", {"id": "run-42"})
            await asyncio.Event().wait()
        finally:
            closed.set()

    monkeypatch.setattr(delivery, "run", blocked)
    monkeypatch.setattr(delivery, "SSE_KEEPALIVE_INTERVAL_SECONDS", 0.02)
    monkeypatch.setattr(delivery, "agui_run_deadline_seconds", lambda: 0.1 if timeout else None)
    frames = delivery.agui_stream(BasicLLMRequest())
    async with asyncio.timeout(2):
        async for frame in frames:
            if not timeout and "waiting_model" in frame:
                await frames.aclose()
                break
        if timeout:
            assert "AGUI_RUN_DEADLINE" in frame
        await closed.wait()


@pytest.mark.asyncio
async def test_openai_sse_keeps_only_final_tool_reply_and_reports_errors(monkeypatch):
    from apps.opspilot.utils.sse_chat import _generate_agent_stream

    req = BasicLLMRequest(tools_servers=[{"name": "inventory"}])
    _script(
        monkeypatch,
        ("text", {"delta": "prelude" * 20}),
        ("custom", {"name": "assistant_text_retract", "value": {}}),
        ("done", {"text": "real reply"}),
    )
    frames = [frame async for frame in _generate_agent_stream(req, "test", False)]
    assert "prelude" not in str(frames)
    assert frames[-1] == ("STATS", "real reply")
    _script(monkeypatch, ("error", {"message": "model unavailable"}))
    frames = [frame async for frame in _generate_agent_stream(req, "test", False)]
    errors = [e for e in _parse_sse_payloads(frames) if e.get("error_code")]
    assert len(errors) == 1 and errors[0]["choices"][0]["delta"]["content"] == "model unavailable"


@pytest.mark.asyncio
async def test_resumed_host_tool_and_choice_are_bound_to_actual_step(monkeypatch):
    tool = {"id": "resume", "name": "job_mgmt_read"}
    _script(
        monkeypatch,
        ("custom", {"name": "host_tool_start", "value": {**tool, "args": {}}}),
        ("custom", {"name": "user_choice_request", "value": {"choice_id": "pick"}}),
        ("custom", {"name": "host_tool_end", "value": {**tool, "content": "waiting", "is_error": False}}),
        ("done", {"text": "please confirm"}),
    )
    events = await _collect()
    assert [event["value"]["status"] for event in events if event.get("name") == "planned_execution_step" and event["value"]["phase"] == "end"] == [
        "awaiting_user_choice"
    ]
    assert [event["toolCallId"] for event in events if event["type"] == "TOOL_CALL_RESULT"] == ["resume"]


@pytest.mark.asyncio
async def test_sse_history_and_usage_are_persisted_before_close(monkeypatch):
    from django.utils.asyncio import async_unsafe

    from apps.opspilot.utils import sse_chat

    _script(
        monkeypatch,
        ("usage", {"input_tokens": 5, "output_tokens": 3, "total_tokens": 8}),
        ("done", {"text": "result"}),
    )
    saved = []

    @async_unsafe
    def record(ip, skill, result, *args, **kwargs):
        saved.append(result)

    monkeypatch.setattr(sse_chat, "_prepare_stream_prerequisites", lambda params: {})
    monkeypatch.setattr(sse_chat, "insert_skill_log", record)
    frames = [frame async for frame in sse_chat.create_stream_generator({}, "ops", {}, "127.0.0.1", "test", 1)]
    assert "result" in str(frames)
    assert len(saved) == 1
    assert saved[0]["llm_call_count"] == 1
    assert saved[0]["usage"] == {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8}
    assert saved[0]["choices"][0]["message"]["content"] == "result"


@pytest.mark.asyncio
@pytest.mark.parametrize("channel", ["sse", "agui", "platform"])
async def test_http_disconnect_cancels_active_turn(monkeypatch, channel):
    from apps.core.asgi import _should_stop_on_client_disconnect, _stop_on_disconnect
    from apps.opspilot.services import skill_channel_chat_service as platform
    from apps.opspilot.utils import agui_chat, sse_chat

    entered = asyncio.Event()
    closed = asyncio.Event()

    async def blocked(request):
        yield RunEvent("start", {"id": "disconnect"})
        try:
            entered.set()
            await asyncio.Event().wait()
        finally:
            closed.set()

    monkeypatch.setattr(delivery, "run", blocked)
    if channel == "sse":
        monkeypatch.setattr(sse_chat, "_prepare_stream_prerequisites", lambda params: {})
        response = sse_chat.stream_chat({}, "skill", {}, None, "test")
    else:
        monkeypatch.setattr(agui_chat, "_prepare_agui_chat_kwargs", lambda params: {})
        monkeypatch.setattr(agui_chat, "try_commit_conversation_skill_package", lambda *args, **kwargs: None)
        response = agui_chat.stream_agui_chat({}, "skill", {}, None, "test")
        if channel == "platform":
            monkeypatch.setattr(platform, "assemble_assistant_persist_content", lambda events: "")
            response = platform._wrap_stream_persist_assistant(response, 42)

    assert _should_stop_on_client_disconnect(response, object())
    disconnect = asyncio.Event()

    async def consume():
        async for _ in _stop_on_disconnect(response._iterator, disconnect):
            pass

    async with asyncio.timeout(5):
        consumer = asyncio.create_task(consume())
        await entered.wait()
        disconnect.set()
        await consumer
    assert closed.is_set()


@pytest.mark.asyncio
@pytest.mark.parametrize("background", [True, False])
async def test_inline_activity_keeps_tool_introductions_out_of_model_history(monkeypatch, background):
    from apps.opspilot.harness.events import Events
    from apps.opspilot.harness.steering import SteeringInbox, active_inbox
    from apps.opspilot.harness.types import RunContext
    from apps.opspilot.services.skill_channel_chat_service import assemble_assistant_persist_content, visible_assistant_text

    async def run(request):
        queue = asyncio.Queue()
        recorder = Events(RunContext(request), queue)
        yield RunEvent("start", {"id": "run-42"})
        for idx, deltas in enumerate((["我会先查询。"], ["范围已确认，", "接下来会生成报告。", "<tool_call>phantom</tool_call>"])):
            await recorder.accept({"type": "message_update", "assistantMessageEvent": {"type": "thinking_delta", "delta": "hidden"}}, set())
            for delta in deltas:
                await recorder.accept({"type": "message_update", "assistantMessageEvent": {"type": "text_delta", "delta": delta}}, set())
            tool = {"toolCallId": str(idx), "toolName": "generate_attachment_file" if idx else "search_tools"}
            await recorder.accept({"type": "tool_execution_start", **tool, "args": {"api_key": "sensitive"}}, set())
            content = '{"filename":"summary.pdf","file_url":"/files/123"}' if idx else "success"
            result = {"content": [{"type": "text", "text": content}]}
            await recorder.accept({"type": "tool_execution_end", **tool, "result": result}, set())
            while not queue.empty():
                yield queue.get_nowait()
        yield RunEvent("text", {"delta": "撤回" * 60})
        yield RunEvent("custom", {"name": "assistant_text_retract", "value": {}})
        yield RunEvent("done", {"text": "已完成"})

    monkeypatch.setattr(delivery, "run", run)
    token = active_inbox.set(SteeringInbox("test", lambda _: [], lambda *_: True) if background else None)
    try:
        events = await _collect()
    finally:
        active_inbox.reset(token)
    stored = assemble_assistant_persist_content([{"type": "CUSTOM", "name": "user_message_saved"}, *events])
    assert all(item not in stored for item in ("phantom", "hidden", "sensitive"))
    retracts = [event["value"]["message_id"] for event in events if event.get("name") == "assistant_text_retract"]
    if not background:
        assert len(retracts) == 2 and "我会先查询。" not in stored
        assert "timestamp" not in events[0]
        return
    assert 1_000_000_000_000 < events[0]["timestamp"] <= events[-1]["timestamp"]
    assert len(retracts) == 1
    visible = [
        event.get("delta") or event.get("toolCallName")
        for event in events
        if event["type"] in ("TEXT_MESSAGE_CONTENT", "TOOL_CALL_START") and event.get("messageId") not in retracts
    ]
    assert visible == ["我会先查询。", "search_tools", "范围已确认，", "接下来会生成报告。", "generate_attachment_file", "已完成"]
    assert visible_assistant_text(stored) == "已完成\n已生成文件：summary.pdf"


@pytest.mark.asyncio
async def test_inline_activity_separates_an_intermediate_answer_when_steered(monkeypatch):
    from apps.opspilot.harness.events import Events
    from apps.opspilot.harness.steering import SteeringInbox, active_inbox
    from apps.opspilot.harness.types import RunContext
    from apps.opspilot.services.skill_channel_chat_service import assemble_assistant_persist_content, visible_assistant_text

    async def run(request):
        queue = asyncio.Queue()
        recorder = Events(RunContext(request), queue)
        yield RunEvent("start", {"id": "progress"})
        for text in ("已核对两项。", "两项均可用。"):
            await recorder.accept({"type": "turn_start"}, set())
            await recorder.accept({"type": "message_update", "assistantMessageEvent": {"type": "text_delta", "delta": text}}, set())
            while not queue.empty():
                yield queue.get_nowait()
        yield RunEvent("done", {"text": "两项均可用。"})

    monkeypatch.setattr(delivery, "run", run)
    token = active_inbox.set(SteeringInbox("test", lambda _: [], lambda *_: True))
    try:
        events = await _collect()
    finally:
        active_inbox.reset(token)
    messages = [e for e in events if e["type"] == "TEXT_MESSAGE_CONTENT"]
    assert [e["delta"] for e in messages] == ["已核对两项。", "两项均可用。"]
    assert messages[0]["messageId"] != messages[1]["messageId"]
    assert all(e.get("name") != "assistant_text_retract" for e in events)
    assert visible_assistant_text(assemble_assistant_persist_content(events)) == "两项均可用。"


def test_inline_first_short_update_is_delivered_without_waiting_for_a_tool():
    presentation = delivery._Presentation(BasicLLMRequest(), TokenUsageAccumulator(), "thread", "run", inline_activity=True)
    events = list(presentation.present(RunEvent("text", {"delta": "先查磁盘。<tool_"})))
    assert [e.delta for e in events if e.type == "TEXT_MESSAGE_CONTENT"] == ["先查磁盘。"]
    assert not list(presentation.present(RunEvent("text", {"delta": "call>hidden</tool_call>"})))
