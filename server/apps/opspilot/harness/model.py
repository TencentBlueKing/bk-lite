"""Pi owns model serialization. The host binds every request to its authorized endpoint."""

import asyncio
import base64
import json
from contextlib import suppress

from apps.core.utils.safe_requests import safe_post_llm_endpoint
from apps.opspilot.metis.llm.common.anthropic_capabilities import build_anthropic_runtime_capabilities
from apps.opspilot.metis.llm.common.provider_options import (
    _isolated_thinking_extra_body,
    build_anthropic_headers,
    normalize_anthropic_compatible_api_base,
    normalize_messages_url,
    openai_compat_user_agent_headers,
    resolve_gateway_temperature,
    resolve_model_timeout,
)

from .types import RunError


def _sse(data, event=""):
    prefix = f"event: {event}\n" if event else ""
    return (prefix + "data: " + json.dumps(data, ensure_ascii=False) + "\n\n").encode()


def _json_chunks(body, anthropic):
    if not anthropic:
        choice = body["choices"][0]
        delta = choice["message"]
        for index, tool in enumerate(delta.get("tool_calls") or []):
            tool["index"] = index
        yield _sse({**body, "choices": [{"index": 0, "delta": delta, "finish_reason": choice["finish_reason"]}]})
        yield b"data: [DONE]\n\n"
        return
    yield _sse({"type": "message_start", "message": {**body, "content": [], "stop_reason": None}}, "message_start")
    for index, block in enumerate(body["content"]):
        kind = block["type"]
        if kind == "tool_use":
            start = {**block, "input": {}}
            delta = {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}
        elif kind in {"text", "thinking"}:
            start = {**block, kind: ""}
            delta = {"type": kind + "_delta", kind: block[kind]}
        else:
            continue
        yield _sse({"type": "content_block_start", "index": index, "content_block": start}, "content_block_start")
        yield _sse({"type": "content_block_delta", "index": index, "delta": delta}, "content_block_delta")
        yield _sse({"type": "content_block_stop", "index": index}, "content_block_stop")
    yield _sse({"type": "message_delta", "delta": {"stop_reason": body["stop_reason"]}, "usage": body.get("usage", {})}, "message_delta")
    yield _sse({"type": "message_stop"}, "message_stop")


def _open(request, payload, timeout):
    base = request.openai_api_base.rstrip("/")
    payload["model"] = request.model
    temp = resolve_gateway_temperature(request.model, request.temperature, request.vendor_type)
    if temp is None:
        payload.pop("temperature", None)
    else:
        payload["temperature"] = temp
    extra = request.extra_config or {}
    if request.protocol_type == "anthropic":
        url = normalize_messages_url(normalize_anthropic_compatible_api_base(base, request.vendor_type))
        headers = build_anthropic_headers(request.openai_api_key)
        if build_anthropic_runtime_capabilities(request.vendor_type, request.protocol_type).use_anthropic_compatible_adapter:
            payload["stream"] = False
        if "deepseek" in (request.vendor_type + request.model).lower():
            payload["thinking"] = {"type": "enabled" if extra.get("show_think") else "disabled"}
    else:
        url = (base or "https://api.openai.com/v1") + "/chat/completions"
        headers = {"Authorization": f"Bearer {request.openai_api_key}", **openai_compat_user_agent_headers()}
        payload.update(_isolated_thinking_extra_body(request))
    return safe_post_llm_endpoint(url, headers=headers, json=payload, stream=True, verify=not request.skip_ssl_verify, timeout=timeout)


def _chunks(response, anthropic):
    if response.status_code >= 400:
        raise RunError(f"模型请求失败（HTTP {response.status_code}）")
    if "application/json" in response.headers.get("Content-Type", "").lower():
        raw = bytearray()
        for part in response.iter_content(chunk_size=65536):
            if len(raw) + len(part) > 16 * 1024 * 1024:
                raise RunError("模型响应超过大小限制")
            raw.extend(part)
        yield from _json_chunks(json.loads(raw), anthropic)
    else:
        yield from response.iter_content(chunk_size=4096)


def _close_late_response(task):
    if not task.cancelled() and task.exception() is None:
        task.result().close()


async def stream_model(context, payload):
    request = context.request
    timeout = resolve_model_timeout(request)
    payload["max_tokens"] = context.budget.output_reserve_tokens
    async with asyncio.timeout(timeout):
        opening = asyncio.create_task(asyncio.to_thread(_open, request, payload, timeout))
        try:
            response = await asyncio.shield(opening)
        except asyncio.CancelledError:
            # A blocking transport can return headers after the consumer has gone.
            opening.add_done_callback(_close_late_response)
            raise
        try:
            chunks = _chunks(response, context.anthropic)
            while (part := await asyncio.to_thread(next, chunks, None)) is not None:
                yield base64.b64encode(part).decode("ascii")
        except asyncio.CancelledError:
            # Unblock a pending urllib3 read before closing its buffered file.
            with suppress(AttributeError, OSError, RuntimeError, ValueError):
                response.raw.shutdown()
            raise
        finally:
            await asyncio.to_thread(response.close)
