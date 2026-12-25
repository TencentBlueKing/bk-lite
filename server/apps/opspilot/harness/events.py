import json

from apps.core.openapi.opspilot_builtin_scope import OPSPILOT_BUILTIN_ENDPOINTS
from apps.core.openapi.registry import default_registry
from apps.opspilot.metis.llm.chain.token_utils import get_encoding

from .steering import active_inbox
from .types import RunError, RunEvent, State


def _text(content):
    return "".join(part.get("text", "") for part in content if part.get("type") == "text")


def _operation(args):
    from apps.opspilot.metis.llm.tools.openapi_http import _call_path

    method = args.get("method") if isinstance(args, dict) else None
    return (method.strip().upper(), _call_path({"args": args})) if isinstance(method, str) else ("", "")


def openapi_metadata(args, endpoints):
    """Project only the matching entry from this caller's authorized catalog."""
    if not endpoints:
        return None
    method, path = _operation(args)
    for item in endpoints:
        if item.get("method") == method and item.get("path") == path and item.get("summary"):
            return {"method": method, "path": path, "summary": item["summary"]}
    return None


def openapi_receipt_metadata(args, result):
    """A confirmed host replay can succeed without a catalog lookup in this run."""
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except (ValueError, RecursionError):
            return None
    if not isinstance(result, dict) or result.get("success") is not True:
        return None
    data = result.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("status"), int) or not 200 <= data["status"] < 300:
        return None
    if not isinstance(data.get("body"), dict) or data["body"].get("result") is not True:
        return None
    method, path = _operation(args)
    if f"{method} {path}" not in OPSPILOT_BUILTIN_ENDPOINTS:
        return None
    service, _, sub_path = path.partition("/")
    endpoint = default_registry.find(service, sub_path, method)
    if endpoint and endpoint.summary:
        return {"method": method, "path": path, "summary": endpoint.summary}
    return None


class Events:
    def __init__(self, context, queue):
        self.context = context
        self.queue = queue
        self.answer = ""
        self.reason = ""
        self.defer_text = False
        self.waiting = False
        self.artifacts = {}
        self.openapi_receipts = {}
        self.streaming = False

    async def custom(self, name, value):
        if name == "user_choice_request":
            self.waiting = True
        if name == "approval_request":
            self.context.state = State.APPROVAL
        await self.queue.put(RunEvent("custom", {"name": name, "value": value}))

    async def accept(self, frame, active, *, read_only=False, openapi=None):
        kind = frame["type"]
        if kind == "response" and (not frame.get("success") or (frame.get("data") or {}).get("disposition") == "handled"):
            raise RunError("Pi 拒绝了本轮请求")
        if kind == "turn_start" and self.streaming and active_inbox.get() is not None:
            # Steering can start a second model reply without an intervening tool.
            await self.queue.put(RunEvent("text_end"))
            self.streaming = False
        elif kind == "message_update":
            event = frame["assistantMessageEvent"]
            if event["type"] == "text_delta" and not self.defer_text:
                self.streaming = True
                await self.queue.put(RunEvent("text", {"delta": event["delta"]}))
            elif event["type"] == "thinking_delta" and (self.context.request.extra_config or {}).get("show_think"):
                await self.queue.put(RunEvent("thinking", {"delta": event["delta"]}))
        elif kind == "message_end" and frame["message"]["role"] == "assistant":
            msg = frame["message"]
            self.reason = msg["stopReason"]
            if self.reason == "error":
                raise RunError("模型响应异常，无法完成本轮请求")
            self.answer = _text(msg["content"]) if self.reason != "toolUse" else ""
            usage = msg.get("usage") or {}
            inputs = sum(usage.get(k, 0) for k in ("input", "cacheRead", "cacheWrite"))
            outputs = usage.get("output", 0)
            total = usage.get("totalTokens") or inputs + outputs
            # A gateway that omits usage must not silently disable the budget.
            if total:
                self.context.used += total
            else:
                raw = json.dumps(msg["content"], ensure_ascii=False)
                self.context.used += self.context.packet_tokens + len(get_encoding(self.context.request.model).encode_ordinary(raw))
            await self.queue.put(
                RunEvent("usage", {"input_tokens": inputs, "output_tokens": outputs, "total_tokens": total, "visible_tools": sorted(active)})
            )
        elif kind == "tool_execution_start":
            if self.streaming:
                if active_inbox.get() is None:
                    await self.custom("assistant_text_retract", {})
                self.streaming = False
            self.context.state = State.TOOL
            self.context.steps += 1
            data = {
                "id": frame["toolCallId"],
                "name": frame["toolName"],
                "args": frame["args"],
                "model_call_index": getattr(self.context, "calls", None),
            }
            if read_only:
                data["read_only"] = True
            if openapi:
                data["openapi"] = openapi
            await self.queue.put(RunEvent("tool_start", data))
        elif kind in {"tool_execution_update", "tool_execution_end"}:
            data = {"id": frame["toolCallId"], "name": frame["toolName"]}
            if kind == "tool_execution_update":
                data["content"] = _text(frame["partialResult"]["content"])
                await self.queue.put(RunEvent("tool_update", data))
            else:
                self.context.state = State.RUNNING
                data["model_call_index"] = getattr(self.context, "calls", None)
                data.update(content=_text(frame["result"]["content"]), is_error=frame.get("isError", False))
                if artifact := self.artifacts.pop(data["id"], None):
                    data.update(content=json.dumps(artifact, ensure_ascii=False), artifact=artifact)
                if metadata := self.openapi_receipts.pop(data["id"], None):
                    data["openapi"] = metadata
                await self.queue.put(RunEvent("tool_end", data))
