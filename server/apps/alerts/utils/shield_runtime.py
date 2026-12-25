# -- coding: utf-8 --
"""屏蔽策略在列表上的当前结果。

启用开关和生效时段是两件事。这里按窗口列表判断此刻是否命中，
按创建人时区区分：未启用、屏蔽中、未开始、已结束、时段外。
"""

import datetime

from django.utils import timezone

from apps.alerts.notification_templates.timefmt import coerce_display_timezone, resolve_display_timezone
from apps.alerts.utils.suppression_windows import parse_suppression_windows, suppression_in_range

RUNTIME_DISABLED = "disabled"
RUNTIME_SHIELDING = "shielding"
RUNTIME_NOT_STARTED = "not_started"
RUNTIME_EXPIRED = "expired"
RUNTIME_OUTSIDE = "outside"

_ONE_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def classify_shield_runtime(is_active, suppression_time, created_by, now=None):
    """返回当前结果码。now 缺省为当前时刻。"""
    if not is_active:
        return RUNTIME_DISABLED

    tz_name = resolve_display_timezone([created_by])
    check_time = now or timezone.now()
    if suppression_in_range(suppression_time, check_time, tz_name):
        return RUNTIME_SHIELDING

    windows = parse_suppression_windows(suppression_time)
    if not windows or any(window.get("type") != "one" for window in windows):
        return RUNTIME_OUTSIDE

    bounds = [_one_time_bounds(window, tz_name) for window in windows]
    if any(item is None for item in bounds):
        return RUNTIME_OUTSIDE
    start = min(item[0] for item in bounds)
    end = max(item[1] for item in bounds)
    try:
        if check_time < start:
            return RUNTIME_NOT_STARTED
        if check_time > end:
            return RUNTIME_EXPIRED
    except TypeError:
        return RUNTIME_OUTSIDE
    return RUNTIME_OUTSIDE


def _one_time_bounds(config, tz_name):
    start_raw = config.get("start_time")
    end_raw = config.get("end_time")
    if not start_raw or not end_raw:
        return None
    try:
        start = datetime.datetime.strptime(start_raw, _ONE_TIME_FORMAT)
        end = datetime.datetime.strptime(end_raw, _ONE_TIME_FORMAT)
    except (TypeError, ValueError):
        return None
    zone = coerce_display_timezone(tz_name)
    return timezone.make_aware(start, zone), timezone.make_aware(end, zone)
