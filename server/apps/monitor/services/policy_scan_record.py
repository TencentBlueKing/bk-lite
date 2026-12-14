"""策略最近一次扫描结果。只保留这一次，不存异常原文、查询或响应正文。"""

from __future__ import annotations

import re

from django.db import transaction
from django.utils import timezone

from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.logger import monitor_logger as logger
from apps.core.logger import safe_exception_info
from apps.monitor.models.monitor_policy import MonitorPolicy

SCAN_OK = "ok"
SCAN_BELOW_THRESHOLD = "below_threshold"
SCAN_ZERO_HIT = "zero_hit"
SCAN_NO_INSTANCE = "no_instance"
SCAN_FAILED = "failed"
SCAN_LOCKED = "locked"
SCAN_PROBLEM_RESULTS = (SCAN_FAILED, SCAN_LOCKED, SCAN_ZERO_HIT, SCAN_NO_INSTANCE)

_QUERY_STEPS = {
    "Process threshold alerts",
    "Process no-data alerts",
    "Sync baselines",
}
_PERSIST_STEPS = {"Create events and alerts", "Create metric snapshots"}
_REASON_CODE_RE = re.compile(r"([a-z0-9])([A-Z])")


def classify_scan_result(*, covered, hit, alert_events):
    """扫成后的结果。有告警事件优先于命中，命中优先于零命中。"""
    if alert_events:
        return SCAN_OK
    if hit:
        return SCAN_BELOW_THRESHOLD
    if covered:
        return SCAN_ZERO_HIT
    return SCAN_NO_INSTANCE


def stage_for_step(step_name, exc):
    if step_name == "Set monitor instance key":
        return "pre_check"
    if step_name in _PERSIST_STEPS:
        return "persist"
    if step_name in _QUERY_STEPS and _is_timeout(exc):
        return "query"
    if step_name in _QUERY_STEPS:
        return "detect"
    return "detect"


def reason_code_for(exc, stage):
    if _is_timeout(exc):
        return "query_timeout" if stage in {"query", "detect"} else "timeout"
    if isinstance(exc, BaseAppException):
        return "business_error"
    snake = _REASON_CODE_RE.sub(r"\1_\2", type(exc).__name__).lower()
    return snake[:64] or "error"


def success_scan_fields(scan_time, outcome):
    detail = {
        "stage": outcome.get("stage") or "detect",
        "covered": int(outcome.get("covered") or 0),
        "hit": int(outcome.get("hit") or 0),
        "new_alerts": int(outcome.get("new_alerts") or 0),
        "window_end": _iso(scan_time),
    }
    reason_code = outcome.get("reason_code")
    if reason_code:
        detail["reason_code"] = reason_code
    return {
        "last_run_time": scan_time,
        "last_scan_result": outcome["result"],
        "last_scan_at": scan_time,
        "last_scan_detail": detail,
    }


def record_scan_failure(policy_id, *, stage, error_type, reason_code, covered, window_end):
    detail = {
        "stage": stage,
        "error_type": error_type,
        "reason_code": reason_code,
        "covered": int(covered or 0),
        "hit": 0,
        "new_alerts": 0,
    }
    if window_end is not None:
        detail["window_end"] = _iso(window_end)
    MonitorPolicy.objects.filter(id=policy_id).update(
        last_scan_result=SCAN_FAILED,
        last_scan_at=timezone.now(),
        last_scan_detail=detail,
    )


def record_scan_locked(policy_id, now=None):
    """条件更新：按当前行递增连续被锁轮次，第一次被锁时记下起点。"""
    now = now or timezone.now()
    with transaction.atomic():
        policy = MonitorPolicy.objects.select_for_update().filter(id=policy_id).only("id", "last_scan_result", "last_scan_detail").first()
        if policy is None:
            return
        previous = dict(policy.last_scan_detail or {})
        if policy.last_scan_result == SCAN_LOCKED and previous.get("locked_since"):
            locked_since = previous["locked_since"]
            rounds = int(previous.get("locked_rounds") or 0) + 1
        else:
            locked_since = _iso(now)
            rounds = 1
        covered = previous.get("covered") if policy.last_scan_result == SCAN_LOCKED else 0
        try:
            covered = int(covered or 0)
        except (TypeError, ValueError):
            covered = 0
        MonitorPolicy.objects.filter(id=policy_id).update(
            last_scan_result=SCAN_LOCKED,
            last_scan_at=now,
            last_scan_detail={
                "stage": "pre_check",
                "reason_code": "locked",
                "covered": covered,
                "hit": 0,
                "new_alerts": 0,
                "locked_since": locked_since,
                "locked_rounds": rounds,
            },
        )


def log_policy_scan_failure(policy_id, exc, *, failed_stage, duration):
    """扫描失败的唯一 traceback 所有者。异常正文用类型名代替。"""
    logger.error(
        "event=policy_scan_failed policy_id=%s failed_stage=%s error_type=%s duration=%.2fs",
        policy_id,
        failed_stage,
        type(exc).__name__,
        duration,
        exc_info=safe_exception_info(exc),
    )


def stamp_scan_exception(exc, scanner, scan_time):
    stage = getattr(scanner, "failed_stage", None) if scanner is not None else None
    if not isinstance(stage, str) or not stage:
        stage = "detect"
    covered = 0
    instances_map = getattr(scanner, "instances_map", None) if scanner is not None else None
    if isinstance(instances_map, dict):
        covered = len(instances_map)
    exc.scan_failed_stage = stage
    exc.scan_covered = covered
    exc.scan_window_end = scan_time


def _is_timeout(exc):
    return "Timeout" in type(exc).__name__


def _iso(value):
    if value is None:
        return None
    if timezone.is_naive(value):
        value = timezone.make_aware(value, timezone.utc)
    return value.astimezone(timezone.utc).isoformat()
