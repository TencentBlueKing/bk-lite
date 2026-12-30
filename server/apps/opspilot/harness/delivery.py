"""Turn one OpsPilot run into AG-UI frames or a synchronous chat result."""

import asyncio
import json
import os
import time
import uuid
from contextlib import aclosing, suppress
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

from ag_ui.core import (
    CustomEvent,
    EventType,
    RunErrorEvent,
    RunFinishedEvent,
    RunStartedEvent,
    TextMessageContentEvent,
    TextMessageEndEvent,
    TextMessageStartEvent,
    ThinkingTextMessageContentEvent,
    ThinkingTextMessageEndEvent,
    ThinkingTextMessageStartEvent,
    ToolCallArgsEvent,
    ToolCallEndEvent,
    ToolCallResultEvent,
    ToolCallStartEvent,
)
from ag_ui.encoder import EventEncoder

from apps.opspilot.metis.llm.chain.entity import STREAM_KEEPALIVE_EVENT_NAME
from apps.opspilot.metis.llm.chain.report_renderers import find_unclosed_phantom_tool_call_start, strip_phantom_tool_calls
from apps.opspilot.metis.llm.common.llm_error_diagnostics import classify_llm_error, localized_llm_user_message
from apps.opspilot.metis.llm.common.token_usage import TokenUsageAccumulator
from apps.opspilot.services.skill_channel_tool_organization import OrganizationChoiceRequired
from apps.opspilot.utils.execution_interrupt import InterruptWatch

from .runner import run
from .steering import active_inbox
from .tools import SEARCH
from .types import RunEvent, RunRequest, RunResult, State

SSE_KEEPALIVE_INTERVAL_SECONDS = 15.0
RUN_FAILURE_CODES = {State.FAILED: "TOOL_FAILED", State.REJECTED: "APPROVAL_REJECTED"}


def encode_stream_keepalive(encoder: EventEncoder, phase: str) -> str:
    """SSE 保活：刷新代理读超时，并让前端知道流仍在跑。不进聊天气泡。"""
    return encoder.encode(
        CustomEvent(
            type=EventType.CUSTOM,
            name=STREAM_KEEPALIVE_EVENT_NAME,
            value={"phase": phase},
            timestamp=int(time.time() * 1000),
        )
    )


def iter_stream_keepalive_frames(encoder: EventEncoder, phase: str):
    """注释帧刷新中间代理；CUSTOM 帧给前端/DevTools。"""
    yield ": keepalive\n\n"
    yield encode_stream_keepalive(encoder, phase)


# Sensitive field patterns for masking in SSE events (logging/frontend display only)
_SENSITIVE_FIELD_PATTERNS = frozenset(
    {
        "password",
        "pwd",
        "secret",
        "token",
        "api_key",
        "apikey",
        "credential",
        "auth",
        "密码",
        "口令",
        "秘钥",
    }
)


def _mask_sensitive_data(data: Any) -> Any:
    """
    Mask sensitive data in tool arguments for SSE event output.

    This function creates a deep copy and masks values of sensitive fields
    (password, token, secret, etc.) to prevent credential leakage in logs/frontend.

    NOTE: This is ONLY for display purposes. The original data passed to
    tool execution remains unchanged.

    Args:
        data: The data to mask (dict, list, or primitive)

    Returns:
        A copy with sensitive values replaced by "***"
    """
    if isinstance(data, dict):
        result = {}
        for key, value in data.items():
            key_lower = key.lower()
            # Check if any sensitive pattern is contained in the key
            is_sensitive = any(pattern in key_lower for pattern in _SENSITIVE_FIELD_PATTERNS)
            if is_sensitive and value:
                result[key] = "***"
            else:
                result[key] = _mask_sensitive_data(value)
        return result
    elif isinstance(data, list):
        return [_mask_sensitive_data(item) for item in data]
    else:
        return data


def agui_run_deadline_seconds() -> float | None:
    """整轮 SSE 墙钟上限；默认关闭。

    - 未设置 / 0 / off / none / false → 无死线（长任务靠单工具超时与用户中断）
    - 显式正数 → max(value, 30) 秒，运维可临时打开
    """
    explicit = os.getenv("AGUI_RUN_DEADLINE_SECONDS")
    if explicit is None or not str(explicit).strip():
        return None
    raw = str(explicit).strip().lower()
    if raw in {"0", "off", "none", "false", "disabled"}:
        return None
    try:
        return max(float(raw), 30.0)
    except (TypeError, ValueError):
        return None


def _truncated(data, request, usage):
    reason = str(data.get("finish_reason") or "").casefold()
    return reason in {"length", "max_tokens", "max_output_tokens", "token_limit"} or (
        request.max_output_tokens > 0 and bool(usage.calls) and usage.calls[-1].completion_tokens >= request.max_output_tokens
    )


def _record_usage(usage, data):
    usage.add(data.get("call_id"), SimpleNamespace(usage_metadata=data), visible_tools=data.get("visible_tools"))


async def execute(request: RunRequest) -> RunResult:
    usage = TokenUsageAccumulator()
    browser_steps = []
    artifacts = []
    outcomes = []
    pending = None
    evaluation = ""
    async with aclosing(run(request)) as events:
        async for event in events:
            data = event.data
            if event.type == "usage":
                _record_usage(usage, data)
            elif event.type == "custom" and data["name"] == "browser_step_progress":
                step = data["value"]
                if step.get("next_goal"):
                    browser_steps.append(f"step{step.get('step_number', 0)} {step['next_goal']}")
                evaluation = step.get("evaluation") or evaluation
            elif event.type == "custom":
                if data["name"] == "user_choice_request":
                    pending = data["value"]
                elif data["name"] == "job_task_outcome":
                    outcomes.append(data["value"])
                elif data["name"] == "report_file_download":
                    artifacts.append(data["value"])
            elif event.type == "tool_end" and data.get("artifact"):
                artifacts.append(data["artifact"])
            elif event.type in {"error", "cancelled"}:
                raise RuntimeError(data.get("message") or "执行已中断")
            elif event.type == "done":
                if evaluation:
                    browser_steps.append(f"最终结果: {evaluation}")
                return RunResult(
                    message=strip_phantom_tool_calls(data["text"]),
                    **usage.as_openai_usage(),
                    llm_call_count=usage.call_count,
                    token_usage_calls=usage.as_call_details(),
                    finish_reason=data.get("finish_reason"),
                    output_truncated=_truncated(data, request, usage),
                    browser_steps=browser_steps,
                    state=data.get("state", State.COMPLETED),
                    artifacts=artifacts,
                    job_outcomes=outcomes,
                    pending=pending,
                )
    raise RuntimeError("智能体执行意外结束")


def _step_receipt(data, step):
    operation = {SEARCH: "search", "request_user_choice": "choice"}.get(data["name"], "tool")
    receipt = {
        "step_index": step,
        "tool_call_id": data["id"],
        "objective": data["name"],
        "operation": "host" if data.get("host_replay") else operation,
    }
    if not data.get("host_replay") and data.get("model_call_index"):
        receipt["model_call_index"] = data["model_call_index"]
    if data["name"] == "openapi_http" and data.get("openapi"):
        receipt["openapi"] = data["openapi"]
    return receipt


@dataclass
class _Presentation:
    request: RunRequest
    usage: TokenUsageAccumulator
    thread_id: str
    run_id: str
    message_id: str = ""
    pending: str = ""
    displayed: str = ""
    thinking: bool = False
    step: int = 0
    waiting: bool = False
    inline_activity: bool = False

    def _end_text(self, retract=False):
        if self.message_id:
            if retract:
                yield CustomEvent(type=EventType.CUSTOM, name="assistant_text_retract", value={"message_id": self.message_id})
            yield TextMessageEndEvent(type=EventType.TEXT_MESSAGE_END, message_id=self.message_id)
        self.message_id = self.pending = self.displayed = ""

    def _text(self, text):
        if not text:
            return
        if not self.message_id:
            self.message_id = uuid.uuid4().hex
            yield TextMessageStartEvent(type=EventType.TEXT_MESSAGE_START, message_id=self.message_id)
        for index in range(0, len(text), 64):
            yield TextMessageContentEvent(type=EventType.TEXT_MESSAGE_CONTENT, message_id=self.message_id, delta=text[index : index + 64])
        self.displayed += text

    def _delta(self, delta):
        # A single short sentence often introduces a tool. Hold it until the next chunk.
        first = not self.pending and not self.message_id
        self.pending += delta
        if first and not self.inline_activity and len(self.pending) < 96:
            return
        opening = find_unclosed_phantom_tool_call_start(self.pending)
        split = len(self.pending) if opening is None else opening
        last = self.pending.rfind("<", 0, split)
        if last >= 0 and any(
            tag != self.pending[last:] and tag.startswith(self.pending[last:]) for tag in ("<tool_call>", "<|tool_call|>", "<|tool_call>")
        ):
            split = last
        yield from self._text(strip_phantom_tool_calls(self.pending[:split]))
        self.pending = self.pending[split:]

    def _tool_status(self, data):
        if self.waiting:
            return "awaiting_user_choice"
        if data["is_error"]:
            return "failed"
        if data["name"] == "generate_attachment_file":
            content = data["content"]
            try:
                result = json.loads(content) if isinstance(content, str) else content
            except ValueError:
                return "done"
            if isinstance(result, dict) and result.get("skipped") is True:
                return "skipped"
        return "done"

    def present(self, event: RunEvent):
        data = event.data
        if self.thinking and event.type not in {"thinking", "usage"}:
            self.thinking = False
            yield ThinkingTextMessageEndEvent(type=EventType.THINKING_TEXT_MESSAGE_END)
        if event.type == "text":
            yield from self._delta(data["delta"])
        elif event.type == "text_end":
            yield from self._end_text()
        elif event.type == "thinking" and (self.request.extra_config or {}).get("show_think"):
            if not self.thinking:
                yield ThinkingTextMessageStartEvent(type=EventType.THINKING_TEXT_MESSAGE_START)
                self.thinking = True
            yield ThinkingTextMessageContentEvent(type=EventType.THINKING_TEXT_MESSAGE_CONTENT, delta=data["delta"])
        elif event.type == "usage":
            _record_usage(self.usage, data)
        elif event.type == "custom":
            name, value = data["name"], data["value"]
            if name in {"host_tool_start", "host_tool_end"}:
                # A previously confirmed job resumes in the host, before Pi starts.
                yield from self.present(RunEvent("tool_start" if name == "host_tool_start" else "tool_end", {**value, "host_replay": True}))
                return
            if name == "assistant_text_retract":
                yield from self._end_text(retract=True)
                return
            if name == "approval_request":
                value = _mask_sensitive_data(value)
            if name == "user_choice_request":
                self.waiting = True
            if name == "planned_execution_activity":
                value = {**value, "step_index": self.step}
            yield CustomEvent(type=EventType.CUSTOM, name=name, value=value)
        elif event.type == "tool_start":
            yield from self._end_text(retract=not self.inline_activity)
            self.step += 1
            self.waiting = False
            name = data["name"]
            yield CustomEvent(
                type=EventType.CUSTOM,
                name="planned_execution_step",
                value={"phase": "start", **_step_receipt(data, self.step), "tools": [name]},
            )
            raw = {"step_index": self.step}
            if self.inline_activity and data.get("read_only") and not data.get("host_replay"):
                raw["read_only"] = True
            yield ToolCallStartEvent(type=EventType.TOOL_CALL_START, tool_call_id=data["id"], tool_call_name=name, raw_event=raw)
            args = data["args"]
            if name == "generate_attachment_file":
                args = {key: value for key, value in args.items() if key in ("filename", "file_type", "genre", "content_format")}
            yield ToolCallArgsEvent(
                type=EventType.TOOL_CALL_ARGS, tool_call_id=data["id"], delta=json.dumps(_mask_sensitive_data(args), ensure_ascii=False)
            )
        elif event.type == "tool_update":
            yield CustomEvent(type=EventType.CUSTOM, name="tool_progress", value=_mask_sensitive_data(data))
        elif event.type == "tool_end":
            content = data["content"]
            yield ToolCallEndEvent(type=EventType.TOOL_CALL_END, tool_call_id=data["id"])
            yield ToolCallResultEvent(
                type=EventType.TOOL_CALL_RESULT,
                tool_call_id=data["id"],
                message_id=uuid.uuid4().hex,
                content=content if isinstance(content, str) else json.dumps(content, ensure_ascii=False),
                role="tool",
            )
            status = self._tool_status(data)
            yield CustomEvent(
                type=EventType.CUSTOM,
                name="planned_execution_step",
                value={"phase": "end", **_step_receipt(data, self.step), "status": status},
            )
        elif event.type == "done":
            final = strip_phantom_tool_calls(data["text"])
            if code := RUN_FAILURE_CODES.get(data.get("state")):
                yield from self._end_text()
                yield RunErrorEvent(type=EventType.RUN_ERROR, code=code, message=final)
                return
            if not final.startswith(self.displayed):
                yield from self._end_text(retract=True)
            yield from self._text(final[len(self.displayed) :])
            if _truncated(data, self.request, self.usage) and (self.request.extra_config or {}).get("wiki_budget") is not None:
                yield from self._text("\n\n> 回答已达到输出 token 上限，内容可能被截断")
            yield from self._end_text()
            yield RunFinishedEvent(type=EventType.RUN_FINISHED, run_id=self.run_id, thread_id=self.thread_id)
        elif event.type in {"error", "cancelled"}:
            yield from self._end_text()
            code = "INTERRUPTED" if event.type == "cancelled" else data.get("code", "AGENT_ERROR")
            yield RunErrorEvent(type=EventType.RUN_ERROR, code=code, message=data.get("message") or "执行已中断")


async def agui_stream(request: RunRequest, token_usage_accumulator=None, *, final_text_only=False):
    watch = InterruptWatch((request.extra_config or {}).get("execution_id") or request.thread_id)
    encoder = EventEncoder()
    events = run(request)
    reader = None
    try:
        first = await anext(events)
        presentation = _Presentation(
            request,
            token_usage_accumulator or TokenUsageAccumulator(),
            request.thread_id or uuid.uuid4().hex,
            first.data["id"],
            inline_activity=active_inbox.get() is not None,
        )
        start = RunStartedEvent(type=EventType.RUN_STARTED, thread_id=presentation.thread_id, run_id=presentation.run_id)
        if presentation.inline_activity:
            start.timestamp = int(time.time() * 1000)
            start.raw_event = {"inline_activity": True}
        yield encoder.encode(start)
        for frame in iter_stream_keepalive_frames(encoder, "started"):
            yield frame
        await watch.start()
        deadline = agui_run_deadline_seconds()
        started = idle = time.monotonic()
        while True:
            if watch.is_interrupted():
                yield encoder.encode(RunErrorEvent(type=EventType.RUN_ERROR, code="INTERRUPTED", message="执行已中断"))
                return
            now = time.monotonic()
            if deadline and now - started >= deadline:
                yield encoder.encode(RunErrorEvent(type=EventType.RUN_ERROR, code="AGUI_RUN_DEADLINE", message="本次对话超过时间上限，已停止。请重试。"))
                return
            if now - idle >= SSE_KEEPALIVE_INTERVAL_SECONDS:
                for frame in iter_stream_keepalive_frames(encoder, "waiting_model"):
                    yield frame
                idle = now
            if reader is None:
                reader = asyncio.create_task(anext(events))
            await asyncio.wait((reader,), timeout=min(0.5, SSE_KEEPALIVE_INTERVAL_SECONDS))
            if not reader.done():
                continue
            event = reader.result()
            reader = None
            if final_text_only and event.type == "text":
                continue
            for message in presentation.present(event):
                message.timestamp = int(time.time() * 1000)
                yield encoder.encode(message)
                idle = time.monotonic()
            if event.type in {"done", "error", "cancelled"}:
                return
    except OrganizationChoiceRequired:
        raise
    except Exception as exc:
        classification = classify_llm_error(exc)
        yield encoder.encode(
            RunErrorEvent(type=EventType.RUN_ERROR, code=classification["code"], message=localized_llm_user_message(classification, request.locale))
        )
    finally:
        if reader is not None and not reader.done():
            reader.cancel()
            with suppress(asyncio.CancelledError, StopAsyncIteration):
                await reader
        await events.aclose()
        await watch.aclose()
