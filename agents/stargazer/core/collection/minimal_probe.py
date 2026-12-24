"""最小探测的共用归类。不记录异常正文、口令或响应内容。"""

from __future__ import annotations

import asyncio
import inspect
from typing import Any, Callable

from core.collection.contracts import AccessProbeResult, AccessProbeStatus

_AUTH_WORDS = (
    "auth",
    "password",
    "login",
    "unauthorized",
    "unauthenticated",
    "access denied",
    "invalid credentials",
    "invalid user",
    "invalidaccesskey",
    "signaturedoesnotmatch",
    "invalidaccesskeysecret",
    "401",
)
_PERMISSION_WORDS = ("permission", "forbidden", "not authorized", "403", "capability")
_TIMEOUT_WORDS = ("timeout", "timed out")
_DNS_WORDS = (
    "name or service not known",
    "nodename nor servname",
    "getaddrinfo",
    "temporary failure in name resolution",
    "nodename",
)
_REFUSED_WORDS = ("connection refused", "actively refused")
_ROUTE_WORDS = ("no route", "network is unreachable", "host is unreachable")
_TLS_WORDS = ("certificate", "ssl", "tls", "handshake")
_RATE_WORDS = ("rate limit", "too many requests", "throttl", "429")


def ready(**evidence: Any) -> AccessProbeResult:
    return AccessProbeResult(status=AccessProbeStatus.READY, evidence=evidence or None)


def classify_http_status(status_code: int) -> AccessProbeResult | None:
    if 200 <= int(status_code) < 400:
        return None
    if int(status_code) == 401:
        return AccessProbeResult(status=AccessProbeStatus.AUTH_FAILED, error_code="authentication_failed")
    if int(status_code) == 403:
        return AccessProbeResult(status=AccessProbeStatus.CAPABILITY_DENIED, error_code="capability_denied")
    if int(status_code) == 429:
        return AccessProbeResult(status=AccessProbeStatus.RATE_LIMITED, error_code="rate_limited")
    if int(status_code) >= 500:
        return AccessProbeResult(status=AccessProbeStatus.SERVICE_UNAVAILABLE, error_code="service_unavailable")
    return AccessProbeResult(status=AccessProbeStatus.SERVICE_UNAVAILABLE, error_code="service_unavailable")


def classify_probe_failure(error: BaseException | str) -> AccessProbeResult:
    text = str(error or "").lower()
    name = type(error).__name__.lower() if isinstance(error, BaseException) else ""
    blob = f"{name} {text}"
    if any(word in blob for word in _AUTH_WORDS):
        return AccessProbeResult(status=AccessProbeStatus.AUTH_FAILED, error_code="authentication_failed")
    if any(word in blob for word in _PERMISSION_WORDS):
        return AccessProbeResult(status=AccessProbeStatus.CAPABILITY_DENIED, error_code="capability_denied")
    if any(word in blob for word in _TIMEOUT_WORDS):
        return AccessProbeResult(status=AccessProbeStatus.TARGET_UNREACHABLE, error_code="tcp_connect_timeout")
    if any(word in blob for word in _DNS_WORDS):
        return AccessProbeResult(status=AccessProbeStatus.TARGET_UNREACHABLE, error_code="dns_resolution_failed")
    if any(word in blob for word in _REFUSED_WORDS):
        return AccessProbeResult(status=AccessProbeStatus.TARGET_UNREACHABLE, error_code="tcp_connection_refused")
    if any(word in blob for word in _ROUTE_WORDS):
        return AccessProbeResult(status=AccessProbeStatus.TARGET_UNREACHABLE, error_code="tcp_no_route")
    if any(word in blob for word in _TLS_WORDS):
        return AccessProbeResult(status=AccessProbeStatus.PROTOCOL_MISMATCH, error_code="tls_handshake_failed")
    if any(word in blob for word in _RATE_WORDS):
        return AccessProbeResult(status=AccessProbeStatus.RATE_LIMITED, error_code="rate_limited")
    return AccessProbeResult(status=AccessProbeStatus.SERVICE_UNAVAILABLE, error_code="service_unavailable")


def classify_cloud_failure(payload: Any) -> AccessProbeResult:
    if isinstance(payload, dict):
        message = payload.get("message") or payload.get("msg") or payload.get("error") or payload.get("code") or ""
        return classify_probe_failure(str(message))
    return classify_probe_failure(str(payload or ""))


async def probe_callable(action: Callable[[], Any]) -> AccessProbeResult:
    try:
        result = action()
        if inspect.isawaitable(result):
            result = await result
        if result is False:
            return AccessProbeResult(status=AccessProbeStatus.SERVICE_UNAVAILABLE, error_code="service_unavailable")
        return ready()
    except Exception as error:  # noqa: BLE001 - 探测失败只归类稳定码
        return classify_probe_failure(error)


async def probe_in_thread(action: Callable[[], Any]) -> AccessProbeResult:
    return await probe_callable(lambda: asyncio.to_thread(action))
