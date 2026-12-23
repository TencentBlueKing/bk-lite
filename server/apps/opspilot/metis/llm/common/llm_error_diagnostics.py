"""Classify LLM provider failures so logs can tell connection vs auth vs other errors."""

from __future__ import annotations

import ast
import re
from types import SimpleNamespace
from typing import Any, Mapping

from apps.opspilot.utils.returned_messages import localize_returned_text
from apps.opspilot.utils.run_locale import get_run_locale

# Stable codes for logs / RUN_ERROR. Keep ASCII so ops can grep without encoding issues.
LLM_ERROR_UNREACHABLE = "LLM_UNREACHABLE"
LLM_ERROR_TIMEOUT = "LLM_TIMEOUT"
LLM_ERROR_AUTH = "LLM_AUTH"
LLM_ERROR_RATE_LIMIT = "LLM_RATE_LIMIT"
LLM_ERROR_BAD_REQUEST = "LLM_BAD_REQUEST"
LLM_ERROR_BLOCKED = "LLM_BLOCKED"
LLM_ERROR_EMPTY = "LLM_EMPTY_RESPONSE"
LLM_ERROR_UNKNOWN = "LLM_ERROR"

_USER_MESSAGES = {
    LLM_ERROR_UNREACHABLE: "无法连接大模型服务，请检查 API 地址、网络连通性或白名单",
    LLM_ERROR_TIMEOUT: "大模型响应超时，请稍后重试或检查模型服务负载",
    LLM_ERROR_AUTH: "大模型鉴权失败，请检查 API Key / Token",
    LLM_ERROR_RATE_LIMIT: "大模型触发限流，请稍后重试",
    LLM_ERROR_BAD_REQUEST: "大模型请求被拒绝，请检查模型名与请求参数",
    LLM_ERROR_BLOCKED: "请求被网关或 WAF 拦截，不是 API Key 无效。请确认网关允许服务端发起的流式 POST",
    LLM_ERROR_EMPTY: "大模型已连通但返回空内容",
    LLM_ERROR_UNKNOWN: "大模型调用失败",
}

_UNREACHABLE_NEEDLES = (
    "connection refused",
    "connection reset",
    "connect error",
    "connecttimeout",
    "connection timed out",
    "failed to establish a new connection",
    "name or service not known",
    "nodename nor servname provided",
    "no such host",
    "getaddrinfo failed",
    "network is unreachable",
    "temporary failure in name resolution",
    "all connection attempts failed",
    "remote end closed connection",
    "server disconnected",
    "errno 111",
    "errno 61",
    "errno 110",
    "apiconnectionerror",
    "connecterror",
    "httperror",
)

_TIMEOUT_NEEDLES = (
    "timed out",
    "timeout",
    "readtimeout",
    "writetimeout",
    "deadline exceeded",
)

_AUTH_NEEDLES = (
    "unauthorized",
    "authentication",
    "invalid api key",
    "incorrect api key",
    "invalid_api_key",
    "permission denied",
    "access denied",
    "401",
    "403",
)

# WAF/CDN often returns HTTP 403 with this body; that is not an invalid API key.
_GATEWAY_BLOCKED_NEEDLES = (
    "your request was blocked",
    "you have been blocked",
    "sorry, you have been blocked",
    "blocked by cloudflare",
    "attention required",
)

_RATE_LIMIT_NEEDLES = (
    "rate limit",
    "too many requests",
    "429",
    "quota exceeded",
    "insufficient_quota",
)

_BAD_REQUEST_NEEDLES = (
    "bad request",
    "invalid request",
    "model_not_found",
    "does not exist",
    "not found",
    "400",
    "404",
    "unsupported",
)


def _exc_text(exc: BaseException | None) -> str:
    if exc is None:
        return ""
    parts = [type(exc).__name__, str(exc or "")]
    cause = getattr(exc, "__cause__", None)
    if isinstance(cause, BaseException):
        parts.append(type(cause).__name__)
        parts.append(str(cause or ""))
    context = getattr(exc, "__context__", None)
    if isinstance(context, BaseException) and context is not cause:
        parts.append(type(context).__name__)
        parts.append(str(context or ""))
    return " ".join(parts).casefold()


def _status_code(exc: BaseException | None) -> int | None:
    if exc is None:
        return None
    for attr in ("status_code", "status", "code"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.isdigit():
            return int(value)
    response = getattr(exc, "response", None)
    if response is not None:
        value = getattr(response, "status_code", None)
        if isinstance(value, int):
            return value
    return None


def classify_llm_error(exc: BaseException | None) -> dict[str, Any]:
    """Return a structured classification for an LLM call failure."""
    text = _exc_text(exc)
    status = _status_code(exc)
    type_name = type(exc).__name__ if exc is not None else "None"

    if any(n in text for n in _GATEWAY_BLOCKED_NEEDLES):
        code = LLM_ERROR_BLOCKED
    elif status in {401, 403} or any(n in text for n in _AUTH_NEEDLES):
        code = LLM_ERROR_AUTH
    elif status == 429 or any(n in text for n in _RATE_LIMIT_NEEDLES):
        code = LLM_ERROR_RATE_LIMIT
    elif status in {400, 404, 422} or any(n in text for n in _BAD_REQUEST_NEEDLES):
        # Prefer unreachable over bad_request when connection keywords dominate.
        if any(n in text for n in _UNREACHABLE_NEEDLES):
            code = LLM_ERROR_UNREACHABLE
        else:
            code = LLM_ERROR_BAD_REQUEST
    elif status in {500, 502, 503, 504} or any(
        n in text for n in ("error code: 503", "error code: 502", "error code: 504", "service unavailable", "bad gateway")
    ):
        code = LLM_ERROR_UNREACHABLE
    elif any(n in text for n in _UNREACHABLE_NEEDLES) or type_name in {
        "APIConnectionError",
        "ConnectError",
        "ConnectTimeout",
        "ConnectionError",
        "ConnectionRefusedError",
        "ConnectionResetError",
    }:
        code = LLM_ERROR_UNREACHABLE
    elif any(n in text for n in _TIMEOUT_NEEDLES) or type_name in {
        "APITimeoutError",
        "ReadTimeout",
        "WriteTimeout",
        "TimeoutError",
        "Timeout",
    }:
        code = LLM_ERROR_TIMEOUT
    else:
        code = LLM_ERROR_UNKNOWN

    return {
        "code": code,
        "category": code,
        "unreachable": code == LLM_ERROR_UNREACHABLE,
        "user_message": _USER_MESSAGES[code],
        "error_type": type_name,
        "status_code": status,
        "detail": str(exc or "")[:800],
    }


_TRACEBACK_MARKERS = (
    "Traceback (most recent call last):",
    "During handling of the above exception",
    "The above exception was the direct cause of the following exception",
)
_FILE_LINE_RE = re.compile(r'^\s*File ".+", line \d+')
_CARET_LINE_RE = re.compile(r"^\s*\^+\s*$")
_SOURCE_LINE_RE = re.compile(r"^\s*(raise |return |await |async def |def |import |from \S+ import )")
_ERROR_MESSAGE_RE = re.compile(r"""['"]message['"]\s*:\s*['"]([^'"]{1,500})['"]""", re.IGNORECASE)


def provider_error_message(text: str) -> str:
    """取出上游 error.message。没有该字段时返回空字符串。"""
    start = text.find("{")
    if start >= 0:
        try:
            payload = ast.literal_eval(text[start:])
        except (SyntaxError, ValueError):
            payload = None
        if isinstance(payload, dict):
            error = payload.get("error", payload)
            if isinstance(error, dict):
                message = error.get("message")
                if isinstance(message, str) and message.strip():
                    return " ".join(message.split())[:500]
    match = _ERROR_MESSAGE_RE.search(text)
    if not match:
        return ""
    return " ".join(match.group(1).split())[:500]


def exception_content(exc: BaseException | str, *, limit: int = 500) -> str:
    """给用户看的异常正文。去掉堆栈、源码行和 File/line。"""
    raw = exc if isinstance(exc, str) else str(exc or "")
    for marker in _TRACEBACK_MARKERS:
        cut = raw.find(marker)
        if cut >= 0:
            raw = raw[:cut]
    kept = []
    for line in raw.splitlines():
        if _FILE_LINE_RE.match(line) or _CARET_LINE_RE.match(line) or _SOURCE_LINE_RE.match(line):
            continue
        kept.append(line)
    text = " ".join(" ".join(kept).split())
    extracted = provider_error_message(text)
    if extracted:
        return extracted[:limit]
    return text[:limit]


def append_exception_content(lead: str, exc: BaseException | str, *, limit: int = 500) -> str:
    content = exception_content(exc, limit=limit)
    if not content or content in lead:
        return lead
    return f"{lead}\n{content}"


def provider_llm_failure(exc: BaseException | str) -> bool:
    """连接、鉴权、限流、参数拒绝这类模型失败。普通代码异常不算。"""
    if not isinstance(exc, BaseException):
        return False
    return classify_llm_error(exc)["code"] != LLM_ERROR_UNKNOWN


def localized_llm_user_message(classification: Mapping[str, Any], locale: str | None = None) -> str:
    """页面上的失败说明按当前对话语言返回。分类结果本身仍保留中文，供日志使用。"""
    text = str(classification.get("user_message") or "")
    active = locale or get_run_locale()
    return localize_returned_text(text, SimpleNamespace(default_lang=active))


def summarize_llm_endpoint(request: Any = None, *, model: str = "", api_base: str = "") -> dict[str, str]:
    """Safe endpoint summary for logs (no API keys)."""
    resolved_model = model or str(getattr(request, "model", "") or "")
    resolved_base = api_base or str(getattr(request, "openai_api_base", "") or "")
    protocol = str(getattr(request, "protocol_type", "") or "") if request is not None else ""
    vendor = str(getattr(request, "vendor_type", "") or "") if request is not None else ""
    return {
        "model": resolved_model,
        "api_base": resolved_base,
        "protocol_type": protocol,
        "vendor_type": vendor,
    }


def format_llm_failure_log(
    *,
    stage: str,
    classification: Mapping[str, Any],
    endpoint: Mapping[str, str] | None = None,
) -> str:
    """One-line ops-friendly log for grepping ``LLM 调用失败`` / ``LLM_UNREACHABLE``."""
    ep = endpoint or {}
    return (
        f"LLM 调用失败 stage={stage} category={classification.get('code')} "
        f"unreachable={bool(classification.get('unreachable'))} "
        f"model={ep.get('model') or '-'} api_base={ep.get('api_base') or '-'} "
        f"protocol={ep.get('protocol_type') or '-'} vendor={ep.get('vendor_type') or '-'} "
        f"error_type={classification.get('error_type')} "
        f"status={classification.get('status_code')} detail={classification.get('detail')}"
    )


def format_llm_empty_response_log(
    *,
    stage: str,
    endpoint: Mapping[str, str] | None = None,
    extra: str = "",
) -> str:
    ep = endpoint or {}
    suffix = f" {extra}" if extra else ""
    return (
        f"LLM 调用完成但返回空内容 stage={stage} category={LLM_ERROR_EMPTY} "
        f"model={ep.get('model') or '-'} api_base={ep.get('api_base') or '-'} "
        f"protocol={ep.get('protocol_type') or '-'} vendor={ep.get('vendor_type') or '-'}{suffix}"
    )


def normalize_llm_error_message(error_msg: str) -> str:
    """标准化 LLM 错误信息，并附上不含堆栈的异常正文。"""
    raw = error_msg or ""
    content = exception_content(raw)
    lowered = raw.lower()
    if "Error code: 502" in raw:
        lead = "LLM服务暂时不可用(502)，请检查模型配置或稍后重试"
    elif "Error code: 503" in raw:
        lead = "LLM服务过载(503)，请稍后重试"
    elif "Error code: 504" in raw:
        lead = "LLM服务响应超时(504)，请稍后重试"
    elif "Error code: 401" in raw:
        lead = "LLM API密钥无效(401)，请检查模型配置"
    elif "Error code: 429" in raw:
        lead = "LLM请求频率超限(429)，请稍后重试"
    elif "authentication_error" in lowered or "invalid x-api-key" in lowered:
        lead = "Anthropic API密钥无效，请检查模型配置"
    elif "rate_limit_error" in lowered:
        lead = "Anthropic请求频率超限，请稍后重试"
    elif "overloaded_error" in lowered:
        lead = "Anthropic服务过载，请稍后重试"
    elif "invalid_request_error" in lowered:
        lead = f"Anthropic请求参数错误: {content}"
    elif "Connection" in raw or "timeout" in lowered:
        lead = f"LLM服务连接失败: {content}"
    else:
        lead = f"流式处理错误: {content}"
    return append_exception_content(lead, content)
