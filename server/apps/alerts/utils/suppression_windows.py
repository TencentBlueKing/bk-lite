"""屏蔽策略生效时间的窗口列表。

存储仍是 JSON 对象。旧数据是单窗口对象或空对象。新数据在多于一段时写成
``{"windows": [...]}``。判断时先收成窗口列表，再逐段交给单窗口检查器。
空对象继续表示始终生效，只留给存量。
"""

from typing import Any

from apps.alerts.utils.time_range_checker import TimeRangeChecker

MAX_SHIELD_WINDOWS = 20
ALLOWED_WINDOW_TYPES = frozenset({"one", "day", "week", "month"})


class SuppressionTimeError(ValueError):
    """写入边界上的屏蔽时间不合法。"""


def parse_suppression_windows(raw: Any) -> list[dict] | None:
    """把存储值收成窗口列表。

    返回 ``None`` 表示始终生效。返回空列表表示当前不命中任何窗口。
    """
    if not isinstance(raw, dict):
        return None
    if "windows" in raw:
        windows = raw.get("windows")
        if not isinstance(windows, list):
            return []
        parsed = []
        for item in windows:
            if isinstance(item, dict):
                parsed.append(item)
        return parsed
    if not raw or "type" not in raw:
        return None
    return [raw]


def suppression_in_range(raw: Any, check_time=None, timezone_name: str | None = None) -> bool:
    """任一窗口命中则生效。始终生效的存量配置返回 True。"""
    windows = parse_suppression_windows(raw)
    if windows is None:
        return True
    if not windows:
        return False
    return any(_window_in_range(window, check_time, timezone_name) for window in windows)


def shield_in_range(shield, check_time=None) -> bool:
    """按策略创建人时区判断此刻是否落在任一窗口内。"""
    from apps.alerts.notification_templates.timefmt import resolve_display_timezone

    return suppression_in_range(
        shield.suppression_time,
        check_time,
        resolve_display_timezone([getattr(shield, "created_by", None)]),
    )


def normalize_suppression_time_for_storage(raw: Any) -> dict:
    """写入边界把旧单对象和 windows 对象收成可存储形状。"""
    if raw in (None, ""):
        return {}
    if not isinstance(raw, dict):
        raise SuppressionTimeError("suppression_time 必须是对象")
    if "windows" not in raw:
        if not raw:
            return {}
        return _normalize_window(raw)

    windows = raw.get("windows")
    if not isinstance(windows, list) or not windows:
        raise SuppressionTimeError("windows 至少包含一段生效时间")
    if len(windows) > MAX_SHIELD_WINDOWS:
        raise SuppressionTimeError(f"生效时间最多 {MAX_SHIELD_WINDOWS} 段")

    cleaned = [_normalize_window(item) for item in windows]
    if len(cleaned) == 1:
        return cleaned[0]
    return {"windows": cleaned}


def serialize_suppression_time(raw: Any) -> dict:
    """单窗口保持旧对象形状。多窗口回包带 windows。"""
    stored = raw or {}
    if not isinstance(stored, dict):
        return {}
    windows = stored.get("windows")
    if isinstance(windows, list) and len(windows) == 1 and isinstance(windows[0], dict):
        return windows[0]
    return stored


def _window_in_range(window: dict, check_time=None, timezone_name: str | None = None) -> bool:
    if window.get("type") not in ALLOWED_WINDOW_TYPES:
        return False
    return TimeRangeChecker(window, check_time, timezone_name).is_in_range()


def _normalize_window(item: Any) -> dict:
    if not isinstance(item, dict):
        raise SuppressionTimeError("每一段生效时间必须是对象")
    time_type = item.get("type")
    if time_type not in ALLOWED_WINDOW_TYPES:
        raise SuppressionTimeError("生效时间类型无效")
    window = {
        "type": time_type,
        "start_time": item.get("start_time"),
        "end_time": item.get("end_time"),
    }
    if "week_month" in item:
        window["week_month"] = item.get("week_month")
    return window
