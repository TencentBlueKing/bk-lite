"""把完整时序收成趋势汇总行，避免把原始点交给大模型。"""

from __future__ import annotations

import json
import math
from typing import Any

MAX_TREND_ROWS = 50
# 附件明细仍受序列预算约束。额外限制标签很长时经网关传输的明细大小。
MAX_REPORT_DETAIL_BYTES = 1024 * 1024
# 每天变化低于这个幅度视为不增长，不报「即将超阈值」。
MIN_SLOPE_PER_DAY = 1e-4
_KEEP_LABELS = ("instance_id", "path", "device", "fstype")


def linear_slope_per_day(points: list[tuple[float, float]]) -> float | None:
    """最小二乘斜率，单位是每个自然日的变化量。点不足两个时返回 None。"""
    if len(points) < 2:
        return None
    origin = points[0][0]
    xs = [(ts - origin) / 86400 for ts, _value in points]
    ys = [value for _ts, value in points]
    count = len(xs)
    mean_x = sum(xs) / count
    mean_y = sum(ys) / count
    variance = sum((item - mean_x) ** 2 for item in xs)
    if variance <= 0:
        return 0.0
    return sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / variance


def _series_points(series: dict) -> list[tuple[float, float]]:
    points: list[tuple[float, float]] = []
    for pair in series.get("values") or []:
        if not isinstance(pair, (list, tuple)) or len(pair) < 2:
            continue
        try:
            timestamp, value = float(pair[0]), float(pair[1])
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(timestamp) and math.isfinite(value):
            points.append((timestamp, value))
    points.sort(key=lambda item: item[0])
    return points


def _labels_of(series: dict) -> dict[str, str]:
    raw = series.get("metric") if isinstance(series.get("metric"), dict) else {}
    labels = {}
    for key in _KEEP_LABELS:
        value = raw.get(key)
        if value not in (None, ""):
            labels[key] = str(value)
    return labels


def summarize_trend_rows(
    series_list: list[dict],
    *,
    threshold: float,
    horizon_days: float,
    report_ids: list[str] | None = None,
    include_non_hits: bool = False,
) -> dict[str, Any]:
    """每条有效序列都返回当前值、斜率和到达阈值的天数。within_horizon 标记预测跨度内会到达阈值的序列。"""
    rows: list[dict[str, Any]] = []
    incomplete = set()
    targets = set(report_ids or ())
    for series in series_list or []:
        if not isinstance(series, dict):
            continue
        labels = _labels_of(series)
        instance_id = labels.get("instance_id", "")
        if report_ids is not None and instance_id not in targets:
            continue
        points = _series_points(series)
        slope = linear_slope_per_day(points) if len(points) >= 2 and points[0][0] != points[-1][0] else None
        if slope is None or not math.isfinite(slope):
            incomplete.add(instance_id)
            continue
        current = points[-1][1]
        if current >= threshold:
            days: float | None = 0.0
            within = True
        elif slope <= MIN_SLOPE_PER_DAY:
            days = None
            within = False
        else:
            days = (threshold - current) / slope
            within = 0 <= days <= horizon_days
        rows.append(
            {
                "instance_id": instance_id,
                "labels": labels,
                "current": round(current, 2),
                "slope_per_day": round(slope, 4),
                "days_to_threshold": None if days is None else round(days, 2),
                "within_horizon": within,
            }
        )
    rows.sort(
        key=lambda row: (
            0 if row["within_horizon"] else 1,
            row["days_to_threshold"] if row["days_to_threshold"] is not None else float("inf"),
            -row["current"],
            row["instance_id"],
            str(row["labels"]),
        )
    )
    if report_ids is not None:
        return _report_summary(rows, targets, incomplete, threshold, horizon_days, include_non_hits)
    hit_count = sum(1 for row in rows if row["within_horizon"])
    returned_rows = rows[:MAX_TREND_ROWS]
    hits_in_returned = sum(1 for row in returned_rows if row["within_horizon"])
    omitted_hits = max(0, hit_count - hits_in_returned)
    return {
        "scanned_series": len(rows),
        "hit_count": hit_count,
        "truncated": omitted_hits > 0,
        "omitted_count": omitted_hits,
        "threshold": threshold,
        "horizon_days": horizon_days,
        "rows": returned_rows,
    }


def _report_summary(rows, targets, incomplete, threshold, horizon_days, include_non_hits):
    # 同一主机的分区可能由多个插件重复上报。沿用风险排序，优先保留最早达阈值的一条。
    partitions = {}
    for row in rows:
        labels = row["labels"]
        key = (row["instance_id"], labels.get("path"), labels.get("device"), labels.get("fstype"))
        partitions.setdefault(key, row)
    analyzed = {row["instance_id"] for row in partitions.values()}
    missing = sorted(targets - analyzed)
    hits = [row for row in partitions.values() if row["within_horizon"]]
    details = []
    remaining = MAX_REPORT_DETAIL_BYTES
    if include_non_hits:
        # 普通问答需先统计全部变化方向，再由调用方裁剪给模型的样例。
        details = list(partitions.values())
        omitted = 0
    else:
        for hit in hits:
            remaining -= len(json.dumps(hit, ensure_ascii=False).encode("utf-8")) + 2
            if remaining < 0:
                break
            details.append(hit)
        omitted = len(hits) - len(details)
    return {
        "instance_count": len(targets),
        "authorized_ids": sorted(targets),
        "analyzed_count": len(analyzed),
        "missing_count": len(missing),
        "missing_ids": missing,
        "incomplete_ids": sorted(incomplete & analyzed),
        "partial": bool(not targets or missing or incomplete or omitted),
        "scanned_series": len(partitions),
        "hit_count": len(hits),
        "risk_host_count": len({row["instance_id"] for row in hits}),
        "truncated": omitted > 0,
        "omitted_count": omitted,
        "threshold": threshold,
        "horizon_days": horizon_days,
        "rows": details,
    }
