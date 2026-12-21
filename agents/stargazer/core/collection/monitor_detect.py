"""进程内单次监控探测。

社区版 ``api/monitor.py`` 与企业版 ``enterprise/api/monitor.py`` 共用这里的
判断和执行入口。探测不调用 ``CollectionApplication.submit``，因此不依赖
指标 NATS 是否就绪，也不会把结果写入指标流。采集器自己的 I/O 仍由采集器
实现决定；失败通过结果返回，避免 HTTP 200 假阳性。
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from core.collection.plugins import (
    _extract_collection_error,
    _failure_outcome,
    _load_enterprise_collector_factories,
    _resolve_monitor_collector,
)

COLLECT_DETECT_HEADER = "x-collect-detect"
COLLECT_DETECT_TRUTHY = frozenset({"true", "1", "yes", "on"})
_DEFAULT_DETECT_TIMEOUT_SECONDS = 60.0
_REASON_LIMIT = 180
_TIMEOUT_MARKERS = ("timeout", "timed out", "deadline exceeded")
_HTTP_STATUS_BY_ERROR_CODE = {
    "authentication_failed": 401,
    "target_unreachable": 503,
    "tls_validation_failed": 503,
    "snmp_no_response": 504,
}


@dataclass(frozen=True)
class MonitorDetectResult:
    """一次同步探测的结果。HTTP 层据此组 Prometheus 正文。"""

    success: bool
    metrics: str = ""
    error: str = ""
    http_status: int = 200
    error_type: str = ""


def header_requests_collect_detect(headers) -> bool:
    """识别 ``X-Collect-Detect``。头名大小写不敏感，值去空白后匹配真值。"""

    raw = _header_value(headers, COLLECT_DETECT_HEADER)
    if raw is None:
        return False
    return str(raw).strip().lower() in COLLECT_DETECT_TRUTHY


def resolve_collect_detect_timeout(
    headers,
    params: Mapping[str, Any] | None = None,
    *,
    default: float = _DEFAULT_DETECT_TIMEOUT_SECONDS,
) -> float:
    """优先用采集参数里的 timeout，其次用请求头；非正数回落到有限默认值。"""

    candidates = []
    if isinstance(params, Mapping):
        candidates.append(params.get("timeout"))
    candidates.append(_header_value(headers, "timeout"))
    for raw in candidates:
        timeout = _positive_timeout(raw)
        if timeout is not None:
            return timeout
    fallback = _positive_timeout(default)
    return fallback if fallback is not None else _DEFAULT_DETECT_TIMEOUT_SECONDS


async def run_inprocess_monitor_collect(
    params: Mapping[str, Any],
    *,
    timeout_seconds: float,
    collector_factories: Mapping[str, Callable] | None = None,
) -> MonitorDetectResult:
    """在当前进程执行一次采集并等待结束，不提交异步运行时。"""

    task_params = dict(params or {})
    timeout = _positive_timeout(timeout_seconds) or _DEFAULT_DETECT_TIMEOUT_SECONDS
    monitor_type = str(task_params.get("monitor_type") or "").strip()
    factories = collector_factories
    if factories is None:
        factories = _load_enterprise_collector_factories()
    try:
        factory = _resolve_monitor_collector(monitor_type, factories)
        collector = factory(task_params)
        metrics = await asyncio.wait_for(collector.collect(), timeout=timeout)
    except asyncio.CancelledError:
        raise
    except (asyncio.TimeoutError, TimeoutError):
        return MonitorDetectResult(
            success=False,
            error="collect-detect-timeout",
            http_status=504,
            error_type="TimeoutError",
        )
    except ValueError as exc:
        return MonitorDetectResult(
            success=False,
            error=_bounded_reason(str(exc) or "invalid-monitor-request"),
            http_status=400,
            error_type="ValueError",
        )
    except Exception as exc:  # noqa: BLE001 - 探测失败要变成明确的 HTTP 错误
        return _failure_result(str(exc) or type(exc).__name__)
    return _result_from_metrics(metrics)


def _result_from_metrics(metrics: Any) -> MonitorDetectResult:
    if isinstance(metrics, bytes):
        text = metrics.decode("utf-8", errors="replace")
    elif isinstance(metrics, str):
        text = metrics
    else:
        extracted = _extract_collection_error(metrics)
        if extracted:
            return _failure_result(extracted)
        return MonitorDetectResult(
            success=False,
            error="collector-result-not-prometheus",
            http_status=502,
            error_type="collector_result_not_prometheus",
        )
    if not text.strip():
        return MonitorDetectResult(
            success=False,
            error="empty-collection-result",
            http_status=502,
            error_type="empty_collection_result",
        )
    extracted = _extract_collection_error(text)
    if extracted:
        return _failure_result(extracted)
    if not text.endswith("\n"):
        text += "\n"
    return MonitorDetectResult(success=True, metrics=text, http_status=200)


def _failure_result(message: str) -> MonitorDetectResult:
    text = str(message or "").strip() or "collection-failed"
    outcome = _failure_outcome(text)
    status = _HTTP_STATUS_BY_ERROR_CODE.get(outcome.error_code, 500)
    normalized = text.lower()
    if status == 500:
        if re.search(r"\b401\b", normalized) or any(
            token in normalized for token in ("unauthorized", "authentication failed", "auth failed", "invalid credentials")
        ):
            status = 401
        elif re.search(r"\b403\b", normalized) or "forbidden" in normalized:
            status = 403
        elif "empty" in normalized:
            status = 502
        elif any(token in normalized for token in _TIMEOUT_MARKERS):
            status = 504
    return MonitorDetectResult(
        success=False,
        error=_bounded_reason(text),
        http_status=status,
        error_type=outcome.error_code or "collection_failed",
    )


def _bounded_reason(message: str) -> str:
    text = " ".join(str(message or "").split())
    if not text:
        return "collect-detect-failed"
    if len(text) > _REASON_LIMIT:
        return text[:_REASON_LIMIT]
    return text


def _positive_timeout(raw: Any) -> float | None:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    try:
        timeout = float(raw)
    except (TypeError, ValueError):
        return None
    if timeout <= 0:
        return None
    return timeout


def _header_value(headers, name: str):
    if headers is None:
        return None
    target = str(name or "").strip().lower()
    if not target:
        return None
    getter = getattr(headers, "get", None)
    if callable(getter):
        for candidate in (name, target, target.upper(), "-".join(part.capitalize() for part in target.split("-"))):
            try:
                found = getter(candidate, None)
            except TypeError:
                try:
                    found = getter(candidate)
                except Exception:
                    found = None
            except Exception:
                found = None
            if found is not None:
                return found
    try:
        pairs = list(headers.items())
    except Exception:
        return None
    for key, value in pairs:
        if str(key).strip().lower() == target:
            return value
    return None
