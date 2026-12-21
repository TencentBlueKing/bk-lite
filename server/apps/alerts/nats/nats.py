# -- coding: utf-8 --
# @File: nats.py
# @Time: 2025/7/22 15:30
# @Author: windyzhao
"""
告警对外的nats的接口
"""

import datetime
import os
import secrets
from types import SimpleNamespace
from typing import Any, Dict
from zoneinfo import ZoneInfo

from django.db.models import Count, Q
from django.db.models.functions import TruncDate, TruncHour, TruncMinute, TruncMonth
from django.utils import timezone

import nats_client
from apps.alerts.common.source_adapter.base import AlertSourceAdapterFactory
from apps.alerts.constants.constants import PERMISSION_ALERT, AlertsSourceTypes, AlertStatus, EventLevel, LevelType, SessionStatus
from apps.alerts.error import AuthenticationSourceError
from apps.alerts.models.alert_operator import AlarmStrategy, NotifyResult
from apps.alerts.models.alert_source import AlertSource
from apps.alerts.models.models import Alert, Event, Incident, Level
from apps.alerts.notification_templates.timefmt import DEFAULT_DISPLAY_TIMEZONE, format_template_datetime, resolve_display_timezone
from apps.alerts.utils.permission_scope import apply_operator_scope, apply_team_scope_with_group_ids
from apps.core.logger import alert_logger as logger
from apps.core.utils.internal_event_auth import TRUSTED_INTERNAL_EVENT_CALLERS, legacy_internal_event_auth_allowed, verify_internal_event
from apps.core.utils.permission_utils import get_permission_rules
from apps.core.utils.time_util import parse_rfc3339_range_utc, parse_rfc3339_utc
from apps.core.utils.trend_granularity import resolve_trend_group_by_from_range
from apps.core.utils.viewset_utils import GenericViewSetFun
from apps.system_mgmt.models import User
from apps.system_mgmt.models.role import Role
from apps.system_mgmt.utils.group_utils import GroupUtils

ALERT_LEVEL_DISPLAY_MAP = dict(EventLevel.CHOICES)
TRUSTED_INTERNAL_PUSHERS = TRUSTED_INTERNAL_EVENT_CALLERS
PER_EVENT_ACK_MODE = "per_event_v1"
PER_EVENT_ACK_MAX_EVENTS = 200
PER_EVENT_ACK_TOKEN = os.getenv("ALERTS_PER_EVENT_ACK_TOKEN", "")


def _event_ack(delivery_id, ingestion):
    if ingestion.get("accepted", 0):
        status = "accepted"
    elif ingestion.get("duplicates", 0):
        status = "duplicate"
    elif ingestion.get("rejected", 0):
        status = "rejected"
    else:
        status = "errored"
    return {
        "delivery_id": delivery_id,
        "status": status,
        # duplicate 是幂等终态；rejected 可能由缺字段、校验或滚动混部
        # 引起，生产者需要保留投递意图并在修复后重试。
        "retryable": status in {"rejected", "errored"},
    }


def _positive_int_env(name, default):
    """读取正整数环境变量；非法配置回退默认值，避免模块导入失败。"""
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    try:
        value = int(raw_value)
    except (TypeError, ValueError):
        logger.warning("Invalid positive integer environment variable %s=%r; using default %d", name, raw_value, default)
        return default
    if value <= 0:
        logger.warning("Non-positive environment variable %s=%r; using default %d", name, raw_value, default)
        return default
    return value


# 各粒度允许的最大时间跨度（秒）；可通过环境变量调整（保守默认值）
_MAX_SPAN_SECONDS = {
    "minute": _positive_int_env("ALERT_TREND_MAX_SPAN_MINUTE", 7 * 24 * 3600),  # 7 天 → 10,080 点
    "hour": _positive_int_env("ALERT_TREND_MAX_SPAN_HOUR", 90 * 24 * 3600),  # 90 天 → 2,160 点
    "day": _positive_int_env("ALERT_TREND_MAX_SPAN_DAY", 730 * 24 * 3600),  # 2 年 → 730 点
    "month": _positive_int_env("ALERT_TREND_MAX_SPAN_MONTH", 10 * 365 * 24 * 3600),  # 10 年
}
_MAX_SPAN_LABEL = {
    "minute": "7 天",
    "hour": "90 天",
    "day": "2 年",
    "month": "10 年",
}


def _get_alert_level_display_map():
    level_map = {str(lv.level_id): lv.level_display_name for lv in Level.objects.filter(level_type=LevelType.ALERT)}
    level_map.update({key: value for key, value in ALERT_LEVEL_DISPLAY_MAP.items() if key not in level_map})
    return level_map


def _has_alerts_view_permission(user_info: dict) -> bool:
    if (user_info or {}).get("is_superuser"):
        return True

    permission_data = (user_info or {}).get("permission", {})
    if isinstance(permission_data, dict):
        app_permissions = permission_data.get("alarm", [])
    elif isinstance(permission_data, (set, list, tuple)):
        app_permissions = permission_data
    else:
        app_permissions = []
    return "Alarms-View" in set(app_permissions)


def _build_permission_user(user_info: dict):
    user = (user_info or {}).get("user")
    if hasattr(user, "username") and hasattr(user, "domain"):
        return user
    domain = (user_info or {}).get("domain")
    if not isinstance(user, str) or not user.strip() or not isinstance(domain, str) or not domain.strip():
        return None
    return SimpleNamespace(username=user.strip(), domain=domain.strip())


def _get_authorized_alert_queryset(user_info: dict):
    user_info = user_info or {}
    current_team = user_info.get("team")
    if not current_team:
        return None, {"result": False, "data": [], "message": "缺少组织信息"}

    if not _has_alerts_view_permission(user_info):
        return None, {"result": False, "data": [], "message": "Insufficient permissions"}

    team_ids = [int(current_team)]
    if user_info.get("include_children"):
        group_tree = user_info.get("group_tree", [])
        child_group_ids = GenericViewSetFun.extract_child_group_ids(group_tree, int(current_team))
        if child_group_ids:
            team_ids = child_group_ids

    if user_info.get("is_superuser"):
        return apply_team_scope_with_group_ids(Alert.objects.all(), team_ids), None

    permission_user = _build_permission_user(user_info)
    if not permission_user:
        return None, {"result": False, "data": [], "message": "缺少用户信息"}

    permission_data = get_permission_rules(
        permission_user,
        int(current_team),
        "alerts",
        PERMISSION_ALERT,
        user_info.get("include_children", False),
    )
    instance_ids = [item["id"] for item in permission_data.get("instance", []) if isinstance(item, dict) and item.get("id") is not None]
    permission_team_ids = permission_data.get("team", [])

    if not instance_ids and not permission_team_ids:
        return Alert.objects.none(), None

    normalized_permission_team_ids = []
    for team_id in permission_team_ids:
        try:
            normalized_permission_team_ids.append(int(team_id))
        except (TypeError, ValueError):
            logger.warning("Invalid alert permission team id: %s", team_id)

    authorized_queryset = apply_team_scope_with_group_ids(Alert.objects.all(), normalized_permission_team_ids)
    if instance_ids:
        authorized_queryset = Alert.objects.filter(Q(id__in=authorized_queryset.values("id")) | Q(id__in=instance_ids))
    return authorized_queryset.distinct(), None


def _get_authorized_alert_notify_queryset(user_info: dict):
    queryset, error = _get_authorized_alert_queryset(user_info)
    if error:
        return None, error

    alert_ids = queryset.values_list("alert_id", flat=True)
    return NotifyResult.objects.filter(notify_type="alert", notify_object__in=alert_ids), None


def group_dy_date_format(group_by):
    if group_by == "minute":
        trunc_func = TruncMinute
        date_format = "%Y-%m-%d %H:%M"
    elif group_by == "hour":
        trunc_func = TruncHour
        date_format = "%Y-%m-%d %H:00"
    elif group_by == "day":
        trunc_func = TruncDate
        date_format = "%Y-%m-%d"
    elif group_by == "month":
        trunc_func = TruncMonth
        date_format = "%Y-%m-%d"
    else:
        trunc_func = TruncDate
        date_format = "%Y-%m-%d"

    return trunc_func, date_format


def _resolve_target_timezone(timezone_name=None):
    if isinstance(timezone_name, str) and timezone_name:
        try:
            return ZoneInfo(timezone_name)
        except Exception:
            logger.warning("Invalid timezone provided for alert trend: %s", timezone_name)
    return ZoneInfo(DEFAULT_DISPLAY_TIMEZONE)


def _caller_display_timezone(user_info):
    info = user_info or {}
    explicit = info.get("timezone")
    if isinstance(explicit, str) and explicit.strip():
        try:
            ZoneInfo(explicit.strip())
            return explicit.strip()
        except Exception:
            logger.warning("Invalid caller timezone %s", explicit)
    username = info.get("username") or info.get("user")
    return resolve_display_timezone([username] if username else [])


def _parse_client_datetime(value, target_tz):
    return parse_rfc3339_utc(value).astimezone(target_tz)


def _parse_optional_client_time_range(value, target_tz):
    if value is None or value == [] or value == ():
        return None, None, None

    try:
        start, end = parse_rfc3339_range_utc(value)
    except ValueError as exc:
        return None, None, str(exc)
    return start.astimezone(target_tz), end.astimezone(target_tz), None


def _parse_required_client_time_range(value, target_tz):
    if value is None or value == [] or value == ():
        return None, None, "time range is required."
    return _parse_optional_client_time_range(value, target_tz)


def _format_period_value(value, target_tz):
    if isinstance(value, datetime.date) and not isinstance(value, datetime.datetime):
        value = datetime.datetime.combine(value, datetime.time.min, tzinfo=target_tz)
    elif timezone.is_naive(value):
        value = timezone.make_aware(value, target_tz)
    else:
        value = value.astimezone(target_tz)

    return value.isoformat()


def _generate_time_periods(group_by, start_dt, end_dt):
    """生成完整的时间序列周期列表"""
    all_periods = []
    if group_by == "minute":
        current = start_dt.replace(second=0, microsecond=0)
        while current < end_dt:
            all_periods.append(current)
            current += datetime.timedelta(minutes=1)
    elif group_by == "hour":
        current = start_dt.replace(minute=0, second=0, microsecond=0)
        while current < end_dt:
            all_periods.append(current)
            current += datetime.timedelta(hours=1)
    elif group_by == "day":
        current = start_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        while current < end_dt:
            all_periods.append(current.date())
            current += datetime.timedelta(days=1)
    elif group_by == "month":
        current = start_dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        while current < end_dt:
            all_periods.append(current.date())
            if current.month == 12:
                current = current.replace(year=current.year + 1, month=1)
            else:
                current = current.replace(month=current.month + 1)
    return all_periods


def _get_trend_span_error(group_by, aware_start, aware_end, handler_name):
    """校验趋势查询跨度，避免在数据库查询前生成超大时间序列。"""
    span_seconds = (aware_end - aware_start).total_seconds()
    max_span = _MAX_SPAN_SECONDS.get(group_by, _MAX_SPAN_SECONDS["day"])
    if span_seconds <= max_span:
        return None

    label = _MAX_SPAN_LABEL.get(group_by, "2 年")
    logger.warning(
        "[AlertNatsRPC] %s 时间跨度 %.0f 秒超过 %s 粒度上限 %d 秒，已拒绝",
        handler_name,
        span_seconds,
        group_by,
        max_span,
    )
    return f"时间跨度超过 {group_by} 粒度的最大限制（{label}），请缩短查询范围。"


def _resolve_alert_trend_group_by(time_values, target_tz, handler_name):
    """按时间窗推导告警趋势聚合粒度。"""
    if not isinstance(time_values, (list, tuple)) or len(time_values) != 2:
        return None, None, None, "start_time and end_time are required."
    try:
        aware_start = _parse_client_datetime(time_values[0], target_tz)
        aware_end = _parse_client_datetime(time_values[1], target_tz)
    except (TypeError, ValueError, OverflowError):
        return None, None, None, "start_time and end_time must be valid datetime values."
    if aware_end <= aware_start:
        return None, None, None, "end_time must be later than start_time."
    group_by = resolve_trend_group_by_from_range(aware_start, aware_end)
    span_error = _get_trend_span_error(group_by, aware_start, aware_end, handler_name)
    return aware_start, aware_end, group_by, span_error


def _build_period_series(queryset, time_field, trunc_func, target_tz, aware_start, aware_end, all_periods, extra_filter=None):
    """对给定queryset按时间分组统计，返回 [[period_str, count], ...] 的时间序列"""
    time_conditions = Q(**{f"{time_field}__gte": aware_start, f"{time_field}__lt": aware_end})
    if extra_filter:
        time_conditions &= extra_filter

    qs = (
        queryset.filter(time_conditions)
        .annotate(period=trunc_func(time_field, tzinfo=target_tz))
        .values("period")
        .annotate(count=Count("id"))
        .order_by("period")
    )

    period_counts = {}
    for item in qs:
        if item["period"]:
            period_key = _format_period_value(item["period"], target_tz)
            period_counts[period_key] = item["count"]

    result = []
    for period in all_periods:
        period_str = _format_period_value(period, target_tz)
        result.append([period_str, period_counts.get(period_str, 0)])
    return result


def _query_alert_trend_frame(handler_name, user_info, timezone_name, time_values, extra_filters):
    """解析授权告警、时间窗和自动粒度，供告警趋势类接口复用。"""
    target_tz = _resolve_target_timezone((user_info or {}).get("timezone") or timezone_name)
    queryset, error = _get_authorized_alert_queryset(user_info)
    if error:
        return None, error

    aware_start, aware_end, group_by, validation_error = _resolve_alert_trend_group_by(time_values, target_tz, handler_name)
    if validation_error:
        return None, {"result": False, "data": [], "message": validation_error}

    start_dt = aware_start.astimezone(target_tz)
    end_dt = aware_end.astimezone(target_tz)
    trunc_func, _ = group_dy_date_format(group_by)
    alert_filter = Q()
    alert_model_fields = set(Alert.model_fields())
    for key, value in extra_filters.items():
        if key not in alert_model_fields:
            logger.warning("[AlertNatsRPC] 过滤条件包含非法字段 '%s'，已忽略", key)
            continue
        alert_filter &= Q(**{key: value})

    all_periods = _generate_time_periods(group_by, start_dt, end_dt)
    return {
        "queryset": queryset,
        "alert_qs": queryset.filter(alert_filter) if alert_filter else queryset,
        "trunc_func": trunc_func,
        "target_tz": target_tz,
        "aware_start": aware_start,
        "aware_end": aware_end,
        "all_periods": all_periods,
    }, None


def _trend_series(frame, queryset, time_field, extra_filter=None):
    return _build_period_series(
        queryset,
        time_field,
        frame["trunc_func"],
        frame["target_tz"],
        frame["aware_start"],
        frame["aware_end"],
        frame["all_periods"],
        extra_filter=extra_filter,
    )


def _pop_alert_trend_controls(kwargs):
    user_info = kwargs.pop("user_info", {})
    timezone_name = kwargs.pop("timezone", None)
    time_values = kwargs.pop("time", [])
    kwargs.pop("group_by", None)
    kwargs.pop("organization", None)
    return user_info, timezone_name, time_values


@nats_client.register
def get_alert_trend_data(*args, **kwargs) -> Dict[str, Any]:
    """获取告警、关联事件和已恢复告警的时间序列。

    聚合粒度按时间窗自动推导：≤6h minute / ≤7d hour / ≤2y day / 更长 month。
    """
    del args
    user_info, timezone_name, time_values = _pop_alert_trend_controls(kwargs)
    logger.info("event=get_alert_trend_data")
    frame, error = _query_alert_trend_frame("get_alert_trend_data", user_info, timezone_name, time_values, kwargs)
    if error:
        return error

    return {
        "result": True,
        "data": {
            "告警数": _trend_series(frame, frame["alert_qs"], "created_at"),
            "告警关联事件数": _trend_series(
                frame,
                Event.objects.filter(alert__in=frame["queryset"]).distinct(),
                "received_at",
            ),
            "已恢复告警数": _trend_series(
                frame,
                frame["alert_qs"],
                "updated_at",
                extra_filter=Q(status=AlertStatus.AUTO_RECOVERY),
            ),
        },
        "message": "",
    }


@nats_client.register
def get_alert_open_close_trend(*args, **kwargs) -> Dict[str, Any]:
    """获取新增告警和关闭告警两条时间序列。

    折线直接使用字典键作图例，与告警趋势一样用中文键：
    告警数按 created_at，关闭告警数按 updated_at 且 status 属于全部 CLOSED_STATUS。
    粒度按时间窗自动推导，不接受 bucket 或 series。
    """
    del args
    user_info, timezone_name, time_values = _pop_alert_trend_controls(kwargs)
    frame, error = _query_alert_trend_frame("get_alert_open_close_trend", user_info, timezone_name, time_values, kwargs)
    if error:
        return error

    return {
        "result": True,
        "data": {
            "告警数": _trend_series(frame, frame["alert_qs"], "created_at"),
            "关闭告警数": _trend_series(
                frame,
                frame["alert_qs"],
                "updated_at",
                extra_filter=Q(status__in=AlertStatus.CLOSED_STATUS),
            ),
        },
        "message": "",
    }


@nats_client.register
def get_alert_source_event_top(*args, **kwargs) -> Dict[str, Any]:
    """
    获取告警源事件数 TOP N
    按告警源分组统计事件数量，返回前 N 名

    :param limit: 返回条数，默认 5
    :param time: 必填时间范围 [start, end]，按 Event.received_at 过滤

    return:
        {
            "result": True,
            "data": [
                {"source_name": "Zabbix", "count": 42156},
                {"source_name": "Prometheus", "count": 31245},
                ...
            ]
        }
    """
    logger.info("[AlertNatsRPC] === get_alert_source_event_top ===, args=%s, kwargs=%s", args, kwargs)
    user_info = kwargs.pop("user_info", {})
    queryset, error = _get_authorized_alert_queryset(user_info)
    if error:
        return error
    target_tz = _resolve_target_timezone((user_info or {}).get("timezone") or kwargs.pop("timezone", None))

    limit = int(kwargs.pop("limit", 5))
    aware_start, aware_end, time_error = _parse_required_client_time_range(kwargs.pop("time", []), target_tz)
    if time_error:
        return {"result": False, "data": [], "message": time_error}

    # 通过告警权限过滤事件
    event_qs = Event.objects.filter(
        alert__in=queryset,
        received_at__gte=aware_start,
        received_at__lt=aware_end,
    ).distinct()

    # 按告警源名称分组统计
    top_sources = event_qs.values("source__name").annotate(count=Count("id")).order_by("-count")[:limit]

    data = [{"source_name": item["source__name"] or "--", "count": item["count"]} for item in top_sources]
    return {"result": True, "data": data, "message": ""}


@nats_client.register
def get_alert_source_distribution(*args, **kwargs) -> Dict[str, Any]:
    """Return the full authorized Alert distribution grouped by source_name."""
    logger.info("[AlertNatsRPC] === get_alert_source_distribution ===, args=%s, kwargs=%s", args, kwargs)
    user_info = kwargs.pop("user_info", {})
    queryset, error = _get_authorized_alert_queryset(user_info)
    if error:
        return error

    counts = {}
    unknown_count = 0
    source_counts = queryset.order_by().values("source_name").annotate(count=Count("id", distinct=True))
    for item in source_counts:
        source_name = item["source_name"]
        count = item["count"]
        name = source_name.strip() if isinstance(source_name, str) and source_name.strip() else None
        if name is None:
            unknown_count += count
            continue
        counts[name] = counts.get(name, 0) + count

    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    data = [{"name": name, "value": value} for name, value in ordered]
    if unknown_count:
        data.append({"name": "未知来源", "value": unknown_count})

    return {"result": True, "data": data, "message": ""}


@nats_client.register
def get_alert_source_statistics(*args, **kwargs) -> Dict[str, Any]:
    """
    获取告警源统计数据

    :param time: 时间范围 [start, end]，用于判断活跃告警源

    return:
        {
            "result": True,
            "data": {
                "total_count": 56,
                "active_count": 43,
                "enabled_count": 50,
                "enabled_rate": 89.3
            }
        }
    """
    logger.info("[AlertNatsRPC] === get_alert_source_statistics ===, args=%s, kwargs=%s", args, kwargs)
    user_info = kwargs.pop("user_info", {})
    queryset, error = _get_authorized_alert_queryset(user_info)
    if error:
        return error
    target_tz = _resolve_target_timezone((user_info or {}).get("timezone") or kwargs.pop("timezone", None))

    time = kwargs.pop("time", [])

    event_qs = Event.objects.filter(alert__in=queryset).distinct()
    visible_sources = AlertSource.objects.all()

    total_count = visible_sources.count()
    enabled_count = visible_sources.filter(is_active=True).count()
    enabled_rate = round((enabled_count / total_count * 100), 1) if total_count > 0 else 0

    # 活跃告警源：当前授权告警范围内，时间窗口中实际收到过事件的来源。
    aware_start, aware_end, time_error = _parse_optional_client_time_range(time, target_tz)
    if time_error:
        return {"result": False, "data": {}, "message": time_error}
    if aware_start is not None:
        active_source_ids = event_qs.filter(received_at__gte=aware_start, received_at__lt=aware_end).values_list("source_id", flat=True).distinct()
    else:
        active_source_ids = event_qs.values_list("source_id", flat=True).distinct()
    active_count = visible_sources.filter(id__in=active_source_ids).count()

    return {
        "result": True,
        "data": {
            "total_count": total_count,
            "active_count": active_count,
            "enabled_count": enabled_count,
            "enabled_rate": enabled_rate,
        },
        "message": "",
    }


@nats_client.register
def get_notification_statistics(*args, **kwargs) -> Dict[str, Any]:
    """
    获取通知效果统计

    :param time: 时间范围 [start, end]

    return:
        {
            "result": True,
            "data": {
                "total_count": 98765,
                "success_count": 91234,
                "failed_count": 7531,
                "success_rate": 92.6,
                "failed_rate": 7.4
            }
        }
    """
    logger.info("[AlertNatsRPC] === get_notification_statistics ===, args=%s, kwargs=%s", args, kwargs)
    user_info = kwargs.pop("user_info", {})
    qs, error = _get_authorized_alert_notify_queryset(user_info)
    if error:
        return error
    target_tz = _resolve_target_timezone((user_info or {}).get("timezone") or kwargs.pop("timezone", None))

    time = kwargs.pop("time", [])

    aware_start, aware_end, time_error = _parse_optional_client_time_range(time, target_tz)
    if time_error:
        return {"result": False, "data": {}, "message": time_error}
    if aware_start is not None:
        qs = qs.filter(notify_time__gte=aware_start, notify_time__lt=aware_end)

    from apps.alerts.constants.constants import NotifyResultStatus

    total_count = qs.count()
    success_count = qs.filter(notify_result=NotifyResultStatus.SUCCESS).count()
    failed_count = qs.filter(notify_result=NotifyResultStatus.FAILED).count()
    success_rate = round((success_count / total_count * 100), 1) if total_count > 0 else None
    failed_rate = round((failed_count / total_count * 100), 1) if total_count > 0 else None

    return {
        "result": True,
        "data": {
            "total_count": total_count,
            "success_count": success_count,
            "failed_count": failed_count,
            "success_rate": success_rate,
            "failed_rate": failed_rate,
        },
        "message": "",
    }


@nats_client.register
def get_notification_channel_stats(*args, **kwargs) -> Dict[str, Any]:
    """
    获取按渠道分组的通知成功率（柱状图用）

    :param time: 时间范围 [start, end]

    return:
        {
            "result": True,
            "data": [
                {"name": "邮件", "value": 96.3},
                {"name": "企业微信", "value": 92.1},
                ...
            ]
        }
    """
    logger.info("[AlertNatsRPC] === get_notification_channel_stats ===, args=%s, kwargs=%s", args, kwargs)
    user_info = kwargs.pop("user_info", {})
    qs, error = _get_authorized_alert_notify_queryset(user_info)
    if error:
        return error
    target_tz = _resolve_target_timezone((user_info or {}).get("timezone") or kwargs.pop("timezone", None))

    time = kwargs.pop("time", [])

    aware_start, aware_end, time_error = _parse_optional_client_time_range(time, target_tz)
    if time_error:
        return {"result": False, "data": [], "message": time_error}
    if aware_start is not None:
        qs = qs.filter(notify_time__gte=aware_start, notify_time__lt=aware_end)

    from apps.alerts.constants.constants import NotifyResultStatus

    channel_stats = (
        qs.values("notify_channel", "notify_channel_name")
        .annotate(
            total=Count("id"),
            success=Count("id", filter=Q(notify_result=NotifyResultStatus.SUCCESS)),
        )
        .order_by("-total")
    )

    data = []
    for item in channel_stats:
        channel_total = item["total"]
        channel_success = item["success"]
        rate = round((channel_success / channel_total * 100), 1) if channel_total > 0 else 0
        name = item["notify_channel_name"] or item["notify_channel"] or "--"
        data.append({"name": name, "value": rate})

    return {"result": True, "data": data, "message": ""}


@nats_client.register
def get_alert_data_quality(*args, **kwargs) -> Dict[str, Any]:
    """
    获取数据完整性概览

    :param time: 时间范围 [start, end]

    return:
        {
            "result": True,
            "data": {
                "alert_quality": {
                    "total_count": 500,
                    "missing_resource_id_count": 10,
                    "missing_resource_id_rate": 2.0,
                    "missing_rule_id_count": 5,
                    "missing_rule_id_rate": 1.0
                },
                "event_quality": {
                    "total_count": 1000,
                    "missing_service_count": 20,
                    "missing_service_rate": 2.0,
                    "missing_item_count": 10,
                    "missing_item_rate": 1.0,
                    "missing_external_id_count": 5,
                    "missing_external_id_rate": 0.5
                }
            }
        }
    """
    logger.info("[AlertNatsRPC] === get_alert_data_quality ===, args=%s, kwargs=%s", args, kwargs)
    user_info = kwargs.pop("user_info", {})
    target_tz = _resolve_target_timezone((user_info or {}).get("timezone") or kwargs.pop("timezone", None))
    queryset, error = _get_authorized_alert_queryset(user_info)
    if error:
        return error
    authorized_queryset = queryset

    time = kwargs.pop("time", [])
    aware_start, aware_end, time_error = _parse_optional_client_time_range(time, target_tz)
    if time_error:
        return {"result": False, "data": {}, "message": time_error}
    if aware_start is not None:
        queryset = queryset.filter(created_at__gte=aware_start, created_at__lt=aware_end)

    alert_total = queryset.count()
    missing_resource_id = queryset.filter(Q(resource_id__isnull=True) | Q(resource_id="")).count()
    missing_rule_id = queryset.filter(Q(rule_id__isnull=True) | Q(rule_id="")).count()

    # 事件完整性按 Event.received_at 独立筛选，不能沿用期间新增告警集合。
    event_qs = Event.objects.filter(alert__in=authorized_queryset).distinct()
    if aware_start is not None:
        event_qs = event_qs.filter(received_at__gte=aware_start, received_at__lt=aware_end)
    event_total = event_qs.count()
    missing_service = event_qs.filter(Q(service__isnull=True) | Q(service="")).count()
    missing_item = event_qs.filter(Q(item__isnull=True) | Q(item="")).count()
    missing_external_id = event_qs.filter(Q(external_id__isnull=True) | Q(external_id="")).count()

    def rate(count, total):
        return round((count / total * 100), 2) if total > 0 else None

    return {
        "result": True,
        "data": {
            "alert_quality": {
                "total_count": alert_total,
                "missing_resource_id_count": missing_resource_id,
                "missing_resource_id_rate": rate(missing_resource_id, alert_total),
                "missing_rule_id_count": missing_rule_id,
                "missing_rule_id_rate": rate(missing_rule_id, alert_total),
            },
            "event_quality": {
                "total_count": event_total,
                "missing_service_count": missing_service,
                "missing_service_rate": rate(missing_service, event_total),
                "missing_item_count": missing_item,
                "missing_item_rate": rate(missing_item, event_total),
                "missing_external_id_count": missing_external_id,
                "missing_external_id_rate": rate(missing_external_id, event_total),
            },
        },
        "message": "",
    }


@nats_client.register
def receive_alert_events(*args, **kwargs) -> Dict[str, Any]:
    """
    通过 NATS 接收告警事件数据

    内部事件组织沿用签名认证；缺少事件组织时按有效组织密钥归属。

    Args:
        kwargs: 包含以下字段
            - source_id: 告警源ID（可选 默认nats）
            - events: 事件列表（必填）
            - pusher: 推送者标识，如系统名称或服务名（必填）如 lite-monitor、lite-log
            - secret: 告警源组织密钥（可选），用于事件组织缺失时的归属回退

    Returns:
        {
            "result": bool,
            "data": dict,
            "message": str
        }

    Example NATS 调用:
        subject: "default.receive_alert_events"
        payload: {
              "args": [],
              "kwargs": {
                "source_id": "nats",
                "pusher": "lite-monitor",
                "events": [
                  {
                    "title": "服务响应超时",
                    "description": "API网关响应时间超过5秒",
                    "level": "1",
                    "item": "response_time",
                    "value": 5200,
                    "start_time": "1751964596",
                    "action": "created",
                    "external_id": "alert-timeout-gateway-20250708",
                    "service": "api-gateway",
                    "location": "北京机房",
                    "labels": {
                      "resource_id": "gateway-01",
                      "resource_type": "service",
                      "resource_name": "API网关"
                    }
                  },
                  {
                    "title": "服务响应超时",
                    "description": "API网关响应恢复正常",
                    "level": "3",
                    "action": "recovery",
                    "external_id": "alert-timeout-gateway-20250708",
                    "start_time": "1751965000"
                  }
                ]
              }
            }
    """
    if kwargs.pop("health_probe", False) is True:
        return {"result": True, "data": {"status": "ok"}, "message": ""}

    internal_auth = kwargs.pop("internal_auth", None)
    auth_payload = dict(kwargs)

    logger.info(
        "[AlertEvent] receive_alert_events source_id=%s pusher=%s event_count=%s",
        kwargs.get("source_id", ""),
        kwargs.get("pusher"),
        len(kwargs.get("events") or []),
    )

    try:
        # 提取参数
        source_id = kwargs.pop("source_id", "")
        events = kwargs.pop("events", [])
        pusher = kwargs.pop("pusher", None)
        ack_mode = kwargs.pop("ack_mode", "")
        ack_token = kwargs.pop("ack_token", "")
        secret = kwargs.pop("secret", "")

        if not isinstance(secret, str):
            return {"result": False, "data": {}, "message": "Invalid organization secret."}

        # 参数校验
        if not source_id:
            logger.warning("[AlertEvent] NATS 告警事件缺少 source_id")
            return {"result": False, "data": {}, "message": "Missing source_id."}

        if not events:
            logger.warning("[AlertEvent] source_id=%s pusher=%s 未携带 events", source_id, pusher)
            return {"result": False, "data": {}, "message": "Missing events."}

        if not pusher:
            logger.warning("[AlertEvent] source_id=%s 缺少 pusher 标识", source_id)
            return {
                "result": False,
                "data": {},
                "message": "Missing pusher identifier.",
            }

        per_event_ack_authorized = False
        if ack_mode == PER_EVENT_ACK_MODE:
            if pusher not in TRUSTED_INTERNAL_PUSHERS or not PER_EVENT_ACK_TOKEN or not secrets.compare_digest(str(ack_token), PER_EVENT_ACK_TOKEN):
                logger.warning("[AlertEvent] 非可信 pusher 不允许逐事件 ACK: pusher=%s", pusher)
                return {"result": False, "data": {}, "message": "Per-event acknowledgement is restricted."}
            if len(events) > PER_EVENT_ACK_MAX_EVENTS:
                logger.warning("[AlertEvent] 逐事件 ACK 批次超限: pusher=%s event_count=%s", pusher, len(events))
                return {
                    "result": False,
                    "data": {"max_events": PER_EVENT_ACK_MAX_EVENTS},
                    "message": "Too many events for per-event acknowledgement.",
                }
            per_event_ack_authorized = True

        event_source = AlertSource.objects.filter(
            source_id=source_id,
            source_type=AlertsSourceTypes.NATS,
            is_active=True,
            is_effective=True,
        ).first()
        if not event_source:
            logger.error("[AlertEvent] 无效的 NATS source_id=%s pusher=%s（未找到生效的告警源）", source_id, pusher)
            return {
                "result": False,
                "data": {},
                "message": "Invalid source_id or source type.",
            }

        normalized_events = []
        for event in events:
            normalized_event = dict(event or {})
            normalized_event.setdefault("push_source_id", pusher)
            if not per_event_ack_authorized:
                # lifecycle_* 会改变接收幂等身份，只允许带共享凭据的逐事件
                # ACK 协议使用。旧批量协议继续兼容组织与普通事件字段，但
                # 不能仅凭消息体中的 pusher 提升新的可信身份字段。
                normalized_event.pop("lifecycle_action", None)
                normalized_event.pop("lifecycle_generation", None)
            normalized_events.append(normalized_event)

        has_internal_organizations = any("organizations" in event for event in normalized_events)
        authenticated_internal = verify_internal_event(
            "alerts.receive_alert_events",
            auth_payload,
            internal_auth,
            caller=pusher,
        )
        if pusher in TRUSTED_INTERNAL_PUSHERS and (has_internal_organizations or internal_auth is not None) and not authenticated_internal:
            if internal_auth is None and legacy_internal_event_auth_allowed():
                logger.warning(
                    "[AlertEvent] legacy 无签名内部组织归属暂时放行: source_id=%s pusher=%s",
                    source_id,
                    pusher,
                )
            else:
                logger.warning(
                    "[AlertEvent] 拒绝无认证内部组织归属: source_id=%s pusher=%s",
                    source_id,
                    pusher,
                )
                return {
                    "result": False,
                    "code": "internal_auth_required",
                    "retryable": False,
                    "data": {},
                    "message": "Internal alert event authentication failed.",
                }

        # 内部约定：NATS 生效源（event_source 已校验）+ 明确允许的内部推送方，双重判断为可信内部推送。
        # 非空事件组织优先；缺少事件组织时由 NATS 适配器回退到已校验的组织密钥。
        trusted_internal = pusher in TRUSTED_INTERNAL_PUSHERS
        adapter_class = AlertSourceAdapterFactory.get_adapter(event_source)
        adapter = adapter_class(alert_source=event_source, secret=secret, events=normalized_events, trusted_internal=trusted_internal)
        if authenticated_internal and pusher in {"lite-monitor", "lite-log"}:
            adapter.verified_source_close_pusher = pusher
        if secret:
            try:
                adapter.authenticate()
            except AuthenticationSourceError:
                return {"result": False, "data": {}, "message": "Invalid organization secret."}

        # 记录推送来源信息
        logger.info("[AlertEvent] 开始处理 %s 条事件 source_id=%s pusher=%s", len(events), source_id, pusher)

        # 处理告警事件
        event_results = None
        if ack_mode == PER_EVENT_ACK_MODE:
            # receiver-first 兼容扩展：只有新生产者显式 opt-in 才逐条处理并返回身份化 ACK；
            # 旧生产者仍走原批量路径和原 result/data 契约。
            ingestions = []
            event_results = []
            for index, normalized_event in enumerate(normalized_events):
                delivery_id = normalized_event.get("delivery_id", str(index))
                normalized_event = dict(normalized_event)
                normalized_event.pop("delivery_id", None)
                single_adapter = adapter_class(
                    alert_source=event_source,
                    secret=secret,
                    events=[normalized_event],
                    trusted_internal=trusted_internal,
                )
                if authenticated_internal and pusher in {"lite-monitor", "lite-log"}:
                    single_adapter.verified_source_close_pusher = pusher
                single_ingestion = single_adapter.main() or {
                    "received": 1,
                    "accepted": 0,
                    "skipped": 0,
                    "errored": 1,
                    "duplicates": 0,
                    "rejected": 0,
                }
                ingestions.append(single_ingestion)
                event_results.append(_event_ack(delivery_id, single_ingestion))
            ingestion = {
                key: sum(item.get(key, 0) for item in ingestions) for key in ("received", "accepted", "skipped", "errored", "duplicates", "rejected")
            }
        else:
            ingestion = adapter.main() or {
                "received": len(events),
                "accepted": len(events),
                "skipped": 0,
                "errored": 0,
            }

        fully_accepted = ingestion.get("skipped", 0) == 0 and ingestion.get("errored", 0) == 0
        if event_results is not None:
            # duplicate 是幂等终态；rejected/errored 仍失败。旧模式 result 语义完全不变。
            fully_accepted = all(item["status"] in {"accepted", "duplicate"} for item in event_results)
        if fully_accepted:
            logger.info("[AlertEvent] 成功处理 %s 条事件 pusher=%s source_id=%s", len(events), pusher, source_id)
        else:
            logger.warning(
                "[AlertEvent] 事件部分接收: source_id=%s pusher=%s received=%s accepted=%s rejected=%s errored=%s",
                source_id,
                pusher,
                ingestion.get("received", len(events)),
                ingestion.get("accepted", 0),
                ingestion.get("rejected", 0),
                ingestion.get("errored", 0),
            )
        data = {
            "processed_events": ingestion.get("accepted", 0),
            "ingestion": ingestion,
            "source_id": source_id,
            "pusher": pusher,
            "timestamp": format_template_datetime(timezone.now()),
        }
        if event_results is not None:
            data["event_results"] = event_results
        return {
            "result": fully_accepted,
            "data": data,
            "message": ("Events received and processed successfully." if fully_accepted else "Alert events were only partially accepted."),
        }

    except Exception as e:
        logger.error(
            "[AlertEvent] 处理 NATS 告警事件失败 pusher=%s source_id=%s：%s",
            kwargs.get("pusher", "unknown"),
            kwargs.get("source_id", "unknown"),
            e,
            exc_info=True,
        )
        return {"result": False, "data": {}, "message": f"Error: {str(e)}"}


@nats_client.register
def alert_test(*args, **kwargs):
    """
    测试nats的告警接口
    """
    logger.info("[AlertNatsRPC] === alert_test ===, args=%s, kwargs=%s", args, kwargs)
    return {"result": True, "data": "alert_test success", "message": ""}


@nats_client.register
def get_alert_statistics(**kwargs):
    """
    获取兼容用的全量告警统计数据。

    该接口混合当前状态与全量累计口径，不接收时间范围。仅为未知外部调用保留，
    新的内置画布应使用 get_alert_period_statistics 或 get_alert_snapshot_statistics。

    Returns:
        {
            "result": True,
            "data": {
                "total_count": 500,
                "active_count": 45,
                "pending_count": 20,
                "processing_count": 25,
                "event_count": 1200,
                "incident_count": 8
            },
            "message": ""
        }
    """
    user_info = kwargs.get("user_info", {})
    queryset, error = _get_authorized_alert_queryset(user_info)
    if error:
        return error

    total_count = queryset.count()
    active_count = queryset.filter(status__in=AlertStatus.ACTIVATE_STATUS).count()
    pending_count = queryset.filter(status=AlertStatus.PENDING).count()
    processing_count = queryset.filter(status=AlertStatus.PROCESSING).count()
    auto_recovery_count = queryset.filter(status=AlertStatus.AUTO_RECOVERY).count()
    session_alert_count = queryset.filter(is_session_alert=True).count()
    event_count = Event.objects.filter(alert__in=queryset).distinct().count()
    incident_count = Incident.objects.filter(alert__in=queryset).distinct().count()

    # 计算比率字段
    aggregation_ratio = round(event_count / total_count, 2) if total_count > 0 else 0
    session_alert_rate = round(session_alert_count / total_count * 100, 1) if total_count > 0 else 0
    auto_recovery_rate = round(auto_recovery_count / total_count * 100, 1) if total_count > 0 else 0

    return {
        "result": True,
        "data": {
            "total_count": total_count,
            "active_count": active_count,
            "pending_count": pending_count,
            "processing_count": processing_count,
            "auto_recovery_count": auto_recovery_count,
            "session_alert_count": session_alert_count,
            "event_count": event_count,
            "incident_count": incident_count,
            "aggregation_ratio": aggregation_ratio,
            "session_alert_rate": session_alert_rate,
            "auto_recovery_rate": auto_recovery_rate,
        },
        "message": "",
    }


@nats_client.register
def get_alert_period_statistics(**kwargs):
    """获取指定半开时间区间内的告警运营统计。"""
    user_info = kwargs.get("user_info", {})
    target_tz = _resolve_target_timezone((user_info or {}).get("timezone") or kwargs.get("timezone"))
    queryset, error = _get_authorized_alert_queryset(user_info)
    if error:
        return error

    aware_start, aware_end, time_error = _parse_required_client_time_range(kwargs.get("time", []), target_tz)
    if time_error:
        return {"result": False, "data": {}, "message": time_error}

    new_alerts = queryset.filter(created_at__gte=aware_start, created_at__lt=aware_end)
    period_events = Event.objects.filter(
        alert__in=queryset,
        received_at__gte=aware_start,
        received_at__lt=aware_end,
    ).distinct()
    alert_counts = new_alerts.aggregate(
        new_alert_count=Count("id"),
        session_alert_count=Count("id", filter=Q(is_session_alert=True)),
    )
    event_counts = period_events.aggregate(
        linked_event_count=Count("id", distinct=True),
        affected_alert_count=Count("alert", distinct=True),
    )
    new_incident_count = (
        Incident.objects.filter(
            alert__in=queryset,
            created_at__gte=aware_start,
            created_at__lt=aware_end,
        )
        .distinct()
        .count()
    )
    closed_alert_count = queryset.filter(
        status__in=AlertStatus.CLOSED_STATUS,
        updated_at__gte=aware_start,
        updated_at__lt=aware_end,
    ).count()
    new_alert_count = alert_counts["new_alert_count"]

    return {
        "result": True,
        "data": {
            "new_alert_count": new_alert_count,
            "linked_event_count": event_counts["linked_event_count"],
            "affected_alert_count": event_counts["affected_alert_count"],
            "new_incident_count": new_incident_count,
            "session_alert_count": alert_counts["session_alert_count"],
            "session_alert_rate": (round(alert_counts["session_alert_count"] / new_alert_count * 100, 1) if new_alert_count else 0),
            "aggregation_ratio": (
                round(event_counts["linked_event_count"] / event_counts["affected_alert_count"], 2) if event_counts["affected_alert_count"] else 0
            ),
            "closed_alert_count": closed_alert_count,
            "closed_loop_rate": (round(closed_alert_count / new_alert_count * 100, 1) if new_alert_count else 0),
        },
        "message": "",
    }


@nats_client.register
def get_alert_correlation_rule_hit_top(**kwargs):
    """时间窗内按关联/聚合规则统计产生的告警条数。"""
    user_info = kwargs.get("user_info", {})
    target_tz = _resolve_target_timezone((user_info or {}).get("timezone") or kwargs.get("timezone"))
    queryset, error = _get_authorized_alert_queryset(user_info)
    if error:
        return error

    aware_start, aware_end, time_error = _parse_required_client_time_range(kwargs.get("time", []), target_tz)
    if time_error:
        return {"result": False, "data": [], "message": time_error}

    try:
        limit = int(kwargs.get("limit") or 10)
    except (TypeError, ValueError):
        limit = 10
    if limit <= 0:
        limit = 10
    if limit > 100:
        limit = 100

    rows = (
        queryset.filter(
            created_at__gte=aware_start,
            created_at__lt=aware_end,
        )
        .exclude(Q(rule_id__isnull=True) | Q(rule_id=""))
        .order_by()
        .values("rule_id")
        .annotate(count=Count("id"))
    )
    numeric_ids = []
    for item in rows:
        try:
            numeric_ids.append(int(item["rule_id"]))
        except (TypeError, ValueError):
            continue
    strategy_names = {str(strategy.id): strategy.name for strategy in AlarmStrategy.objects.filter(id__in=numeric_ids).only("id", "name")}
    filtered = [item for item in rows if str(item["rule_id"]) in strategy_names]
    filtered.sort(key=lambda item: (-item["count"], item["rule_id"]))
    data = [
        {
            "rule_id": item["rule_id"],
            "rule_name": strategy_names[str(item["rule_id"])],
            "count": item["count"],
        }
        for item in filtered[:limit]
    ]
    return {"result": True, "data": data, "message": ""}


@nats_client.register
def get_alert_snapshot_statistics(**kwargs):
    """获取不受期间筛选影响的当前告警状态快照。"""
    queryset, error = _get_authorized_alert_queryset(kwargs.get("user_info", {}))
    if error:
        return error

    status_counts = queryset.aggregate(
        total_count=Count("id"),
        unassigned_count=Count("id", filter=Q(status=AlertStatus.UNASSIGNED)),
        pending_count=Count("id", filter=Q(status=AlertStatus.PENDING)),
        processing_count=Count("id", filter=Q(status=AlertStatus.PROCESSING)),
        auto_recovery_count=Count("id", filter=Q(status=AlertStatus.AUTO_RECOVERY)),
    )
    critical_level_ids = Level.objects.filter(level_type=LevelType.ALERT, level_name__iexact="Critical").values_list("level_id", flat=True)
    severe_level_keys = [str(level_id) for level_id in critical_level_ids]
    severe_active_count = queryset.filter(status__in=AlertStatus.ACTIVATE_STATUS, level__in=severe_level_keys).count() if severe_level_keys else 0
    return {
        "result": True,
        "data": {
            "active_count": status_counts["unassigned_count"] + status_counts["pending_count"] + status_counts["processing_count"],
            "unassigned_count": status_counts["unassigned_count"],
            "pending_count": status_counts["pending_count"],
            "processing_count": status_counts["processing_count"],
            "auto_recovery_count": status_counts["auto_recovery_count"],
            "auto_recovery_rate": (
                round(status_counts["auto_recovery_count"] / status_counts["total_count"] * 100, 1) if status_counts["total_count"] else 0
            ),
            "severe_active_count": severe_active_count,
        },
        "message": "",
    }


@nats_client.register
def get_alert_today_status_summary(**kwargs):
    """
    获取今日告警状态摘要：今日产生、今日关闭、当前处理中。
    """
    user_info = kwargs.get("user_info", {})
    target_tz = _resolve_target_timezone((user_info or {}).get("timezone") or kwargs.get("timezone"))
    queryset, error = _get_authorized_alert_queryset(user_info)
    if error:
        return error

    now = timezone.now().astimezone(target_tz)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    tomorrow_start = today_start + datetime.timedelta(days=1)

    return {
        "result": True,
        "data": {
            "today_created_count": queryset.filter(
                created_at__gte=today_start,
                created_at__lt=tomorrow_start,
            ).count(),
            "today_closed_count": queryset.filter(
                status__in=AlertStatus.CLOSED_STATUS,
                updated_at__gte=today_start,
                updated_at__lt=tomorrow_start,
            ).count(),
            "processing_count": queryset.filter(status=AlertStatus.PROCESSING).count(),
        },
        "message": "",
    }


@nats_client.register
def get_alert_status_distribution(**kwargs):
    """
    获取活跃告警状态分布，供饼图展示。
    """
    user_info = kwargs.get("user_info", {})
    queryset, error = _get_authorized_alert_queryset(user_info)
    if error:
        return error

    status_labels = dict(AlertStatus.CHOICES)
    status_order = [AlertStatus.UNASSIGNED, AlertStatus.PENDING, AlertStatus.PROCESSING]
    # Alert.Meta.ordering 包含 updated_at；聚合前必须清除默认排序，否则部分
    # 数据库会把排序列加入 GROUP BY，导致同一状态被拆成多条。
    status_counts = queryset.filter(status__in=status_order).order_by().values("status").annotate(count=Count("id"))
    counts = {item["status"]: item["count"] for item in status_counts}

    return {
        "result": True,
        "data": [{"name": status_labels.get(status, status), "value": counts.get(status, 0)} for status in status_order],
        "message": "",
    }


@nats_client.register
def get_alert_level_trend(**kwargs):
    """
    获取指定时间范围内按告警等级分组的趋势数据。
    聚合粒度按时间窗自动推导。
    """
    logger.info("[AlertNatsRPC] === get_alert_level_trend ===, kwargs=%s", kwargs)
    user_info = kwargs.get("user_info", {})
    target_tz = _resolve_target_timezone((user_info or {}).get("timezone") or kwargs.get("timezone"))
    queryset, error = _get_authorized_alert_queryset(user_info)
    if error:
        return error

    time_values = kwargs.get("time", [])
    kwargs.pop("group_by", None)
    aware_start, aware_end, group_by, validation_error = _resolve_alert_trend_group_by(time_values, target_tz, "get_alert_level_trend")
    if validation_error:
        return {"result": False, "data": {}, "message": validation_error}

    start_dt = aware_start.astimezone(target_tz)
    end_dt = aware_end.astimezone(target_tz)
    trunc_func, _ = group_dy_date_format(group_by)
    all_periods = _generate_time_periods(group_by, start_dt, end_dt)
    level_map = _get_alert_level_display_map()

    levels = queryset.filter(created_at__gte=aware_start, created_at__lt=aware_end).values_list("level", flat=True).distinct()

    data = {}
    for level in levels:
        display_name = level_map.get(level, level)
        data[display_name] = _build_period_series(
            queryset.filter(level=level),
            "created_at",
            trunc_func,
            target_tz,
            aware_start,
            aware_end,
            all_periods,
        )

    return {"result": True, "data": data, "message": ""}


@nats_client.register
def get_alert_level_distribution(status_filter=None, **kwargs):
    """
    获取告警等级分布（饼状图用）

    Args:
        status_filter: "active" | None - 可选，仅统计活跃告警

    Returns:
        {
            "result": True,
            "data": [
                {"name": "致命", "value": 10},
                {"name": "严重", "value": 25}
            ],
            "message": ""
        }
    """
    level_map = _get_alert_level_display_map()

    user_info = kwargs.get("user_info", {})
    queryset, error = _get_authorized_alert_queryset(user_info)
    if error:
        return error

    if status_filter == "active":
        queryset = queryset.filter(status__in=AlertStatus.ACTIVATE_STATUS)

    # Alert.Meta.ordering 包含 updated_at；聚合前必须清除默认排序，否则部分
    # 数据库会把排序列加入 GROUP BY，导致同一等级被拆成多条。
    level_counts = queryset.order_by().values("level").annotate(count=Count("id"))

    result_data = []
    for item in level_counts:
        level = item["level"]
        display_name = level_map.get(level, level)
        result_data.append({"name": display_name, "value": item["count"]})

    result_data.sort(key=lambda x: x["value"], reverse=True)

    return {"result": True, "data": result_data, "message": ""}


def _filter_active_alerts_by_source(queryset, kwargs):
    """Optional source_id (AlertSource.source_id) or source_name pin. Empty keeps all sources."""
    source_id = str(kwargs.get("source_id") or "").strip()
    source_name = str(kwargs.get("source_name") or "").strip()
    if source_id:
        return queryset.filter(events__source__source_id=source_id).distinct()
    if source_name:
        return queryset.filter(source_name=source_name)
    return queryset


def _parse_active_alert_top_order(value) -> str:
    """默认按创建时间（持续最久优先）；severity=先等级后积压久。"""
    if value in (None, ""):
        return "created_at"
    normalized = str(value).strip().lower()
    if normalized in {"created_at", "duration", "latest"}:
        return "created_at"
    if normalized == "severity":
        return "severity"
    raise ValueError("order 仅支持 created_at 或 severity")


def _order_active_alert_top_queryset(queryset, order: str):
    """截断前排序。severity：level_id 越小越严重，同级 created_at 升序。"""
    if order != "severity":
        return queryset.order_by("created_at", "id")

    from django.db.models import Case, IntegerField, Value, When

    # 数字档位兜底，避免测试/空 Level 表时全部落到 default。
    rank_map = {str(level_id): level_id for level_id in range(10)}
    for level_id in Level.objects.filter(level_type=LevelType.ALERT).values_list("level_id", flat=True):
        rank_map[str(level_id)] = int(level_id)
    whens = [When(level=key, then=Value(rank)) for key, rank in sorted(rank_map.items(), key=lambda item: item[1])]
    return queryset.annotate(severity_rank=Case(*whens, default=Value(999), output_field=IntegerField())).order_by(
        "severity_rank", "created_at", "id"
    )


@nats_client.register
def get_active_alert_top(limit=10, **kwargs):
    """
    获取活跃告警 TOP N

    Args:
        limit: int - 返回数量，默认 10
        order: str - 可选，created_at（默认，持续最久优先）或 severity（先等级后积压久）
        source_id: str - 可选，按告警源 ID 收窄（如 k8s）
        source_name: str - 可选，按告警源显示名收窄；source_id 优先

    Returns:
        {
            "result": True,
            "data": [
                {
                    "alert_id": "ALERT-ABC123",
                    "title": "CPU使用率过高",
                    "level": "严重",
                    "status": "pending",
                    "duration_seconds": 86400,
                    "created_at": "2026-04-19 10:00:00",
                    "resource_name": "web-server-01"
                }
            ],
            "message": ""
        }
    """
    limit = int(limit) if limit else 10
    if limit <= 0:
        limit = 10
    if limit > 100:
        limit = 100

    try:
        order = _parse_active_alert_top_order(kwargs.get("order"))
    except ValueError as exc:
        return {"result": False, "data": [], "message": str(exc)}

    user_info = kwargs.get("user_info", {})
    target_tz = _resolve_target_timezone((user_info or {}).get("timezone") or kwargs.get("timezone"))
    queryset, error = _get_authorized_alert_queryset(user_info)
    if error:
        return error

    queryset = queryset.filter(status__in=AlertStatus.ACTIVATE_STATUS)
    queryset = _filter_active_alerts_by_source(queryset, kwargs)
    active_alerts = _order_active_alert_top_queryset(queryset, order)[:limit]

    level_map = _get_alert_level_display_map()
    status_map = dict(AlertStatus.CHOICES)

    now = timezone.now()
    alerts_with_duration = []
    for alert in active_alerts:
        duration_seconds = int((now - alert.created_at).total_seconds())
        alerts_with_duration.append(
            {
                "alert_id": alert.alert_id,
                "title": alert.title,
                "level": level_map.get(alert.level, alert.level),
                "status": status_map.get(alert.status, alert.status),
                "duration_seconds": duration_seconds,
                "created_at": alert.format_created_at(target_tz),
                "resource_name": alert.resource_name or "",
                "resource_type": alert.resource_type or "",
                "source_name": alert.source_name or "",
            }
        )

    return {"result": True, "data": alerts_with_duration, "message": ""}


def _format_alert_datetime(value, timezone_name=None):
    if value is None:
        return None
    return format_template_datetime(value, timezone_name)


def _serialize_alert_for_tool(alert, *, detail=False, timezone_name=None):
    data = {
        "alert_id": alert.alert_id,
        "title": alert.title,
        "content": alert.content,
        "status": alert.status,
        "level": alert.level,
        "source_name": alert.source_name or "",
        "operator": alert.operator or [],
        "owners": getattr(alert, "owners", None) or [],
        "item": alert.item,
        "resource_id": alert.resource_id,
        "resource_type": alert.resource_type,
        "resource_name": alert.resource_name,
        "rule_id": alert.rule_id,
        "fingerprint": alert.fingerprint,
        "dimensions": alert.dimensions or {},
        "first_event_time": _format_alert_datetime(alert.first_event_time, timezone_name),
        "last_event_time": _format_alert_datetime(alert.last_event_time, timezone_name),
        "created_at": _format_alert_datetime(alert.created_at, timezone_name),
        "updated_at": _format_alert_datetime(alert.updated_at, timezone_name),
    }
    if detail:
        data["labels"] = alert.labels or {}
        data["enrichment"] = alert.enrichment or {}
    return data


def _serialize_event_for_tool(event, timezone_name=None):
    source = getattr(event, "source", None)
    return {
        "event_id": event.event_id,
        "title": event.title,
        "description": event.description or "",
        "level": event.level,
        "action": event.action,
        "status": event.status,
        "source_name": getattr(source, "name", "") if source is not None else "",
        "resource_id": event.resource_id,
        "resource_type": event.resource_type,
        "resource_name": event.resource_name,
        "received_at": _format_alert_datetime(event.received_at, timezone_name),
    }


def _paginate_queryset(queryset, page, page_size):
    count = queryset.count()
    start = (page - 1) * page_size
    items = list(queryset[start : start + page_size])
    return count, items


def _llm_is_superuser(user_info: dict) -> bool:
    permission_user = _build_permission_user(user_info)
    if permission_user is None:
        return False
    real_user = User.objects.filter(username=permission_user.username, domain=permission_user.domain).first()
    if not real_user:
        return False
    role_ids = set(getattr(real_user, "role_list", []) or [])
    if not role_ids:
        return False
    role_names = {f"{role.app}--{role.name}" if role.app else role.name for role in Role.objects.filter(id__in=role_ids).only("name", "app")}
    return bool({"admin", "system-manager--admin"}.intersection(role_names))


def _llm_alert_team_ids(user_info: dict):
    current_team = int(user_info.get("team"))
    if user_info.get("include_children"):
        try:
            descendant_ids = GroupUtils.get_group_with_descendants(current_team)
            if descendant_ids:
                return [int(item) for item in descendant_ids]
        except Exception:
            logger.warning("llm alert include_children team expand failed")
    return [current_team]


def _union_assigned_alerts(queryset, user_info: dict):
    """与告警中心默认列表一致：当前组织范围内的告警，再加上分派给当前用户的告警。"""
    permission_user = _build_permission_user(user_info)
    username = getattr(permission_user, "username", "") if permission_user else ""
    if not username:
        return queryset
    assigned_ids = apply_operator_scope(Alert.objects.all(), username).values("id")
    return Alert.objects.filter(Q(id__in=queryset.values("id")) | Q(id__in=assigned_ids))


def _llm_authorized_alert_queryset(user_info: dict):
    """LLM 只读查询授权：不依赖 caller 传入的 Alarms-View / is_superuser 字段。"""
    user_info = user_info or {}
    current_team = user_info.get("team")
    if not current_team:
        return None, {"result": False, "data": [], "message": "缺少组织信息"}

    permission_user = _build_permission_user(user_info)
    if not permission_user:
        return None, {"result": False, "data": [], "message": "缺少用户信息"}

    team_ids = _llm_alert_team_ids(user_info)
    if _llm_is_superuser(user_info):
        return _union_assigned_alerts(apply_team_scope_with_group_ids(Alert.objects.all(), team_ids), user_info), None

    permission_data = get_permission_rules(
        permission_user,
        int(current_team),
        "alerts",
        PERMISSION_ALERT,
        user_info.get("include_children", False),
    )
    if not isinstance(permission_data, dict):
        permission_data = {}
    instance_ids = [item["id"] for item in permission_data.get("instance", []) if isinstance(item, dict) and item.get("id") is not None]
    permission_team_ids = permission_data.get("team", [])

    if not instance_ids and not permission_team_ids:
        return _union_assigned_alerts(Alert.objects.none(), user_info), None

    normalized_permission_team_ids = []
    for team_id in permission_team_ids:
        try:
            normalized_permission_team_ids.append(int(team_id))
        except (TypeError, ValueError):
            logger.warning("Invalid alert permission team id: %s", team_id)

    authorized_queryset = apply_team_scope_with_group_ids(Alert.objects.all(), normalized_permission_team_ids)
    if instance_ids:
        authorized_queryset = Alert.objects.filter(Q(id__in=authorized_queryset.values("id")) | Q(id__in=instance_ids))
    return _union_assigned_alerts(authorized_queryset, user_info), None


_ACTIVE_STATUS_TOKENS = frozenset({"active", "activate", "activated", "活跃", "活动"})


def _alert_statuses_for_query(status):
    """active 对齐告警中心活动页：待响应、处理中、未分派。"""
    raw_items = status if isinstance(status, (list, tuple)) else [status]
    normalized = []
    seen = set()
    for item in raw_items:
        token = str(item or "").strip()
        if not token:
            continue
        expanded = AlertStatus.ACTIVATE_STATUS if token.casefold() in _ACTIVE_STATUS_TOKENS else (token,)
        for value in expanded:
            if value in seen:
                continue
            seen.add(value)
            normalized.append(value)
    return normalized


def _list_alerts_error(message):
    return {"result": False, "data": {"count": 0, "page": 1, "page_size": 20, "items": []}, "message": message}


def _optional_alert_created_bound(value, name):
    if value is None:
        return None, None
    if isinstance(value, str) and not value.strip():
        return None, None
    try:
        return parse_rfc3339_utc(value), None
    except (TypeError, ValueError):
        return None, f"{name} 必须是带时区的 RFC3339 时间"


@nats_client.register
def list_alerts(query_data=None, user_info=None, **kwargs):
    """只读查询告警中心告警列表。"""
    query_data = query_data or kwargs.get("query_data") or {}
    user_info = user_info or kwargs.get("user_info") or {}
    queryset, error = _llm_authorized_alert_queryset(user_info)
    if error:
        return error
    queryset = queryset.exclude(session_status__in=SessionStatus.NO_CONFIRMED)

    status = query_data.get("status")
    if status:
        statuses = _alert_statuses_for_query(status)
        if statuses:
            queryset = queryset.filter(status__in=statuses)
    level = query_data.get("level")
    if level:
        levels = level if isinstance(level, list) else [level]
        queryset = queryset.filter(level__in=levels)
    keyword = str(query_data.get("keyword") or "").strip()
    raw_keywords = query_data.get("keywords")
    if isinstance(raw_keywords, (list, tuple)):
        keywords = [str(term).strip() for term in raw_keywords if str(term).strip()]
    elif keyword:
        keywords = [keyword]
    else:
        keywords = []
    if keywords:
        matched = Q()
        for term in keywords:
            matched |= Q(title__icontains=term) | Q(content__icontains=term) | Q(resource_name__icontains=term) | Q(alert_id__icontains=term)
        queryset = queryset.filter(matched)

    start, start_error = _optional_alert_created_bound(query_data.get("start"), "start")
    if start_error:
        return _list_alerts_error(start_error)
    end, end_error = _optional_alert_created_bound(query_data.get("end"), "end")
    if end_error:
        return _list_alerts_error(end_error)
    if start is not None and end is not None and start > end:
        return _list_alerts_error("start 不能晚于 end")
    if start is not None:
        queryset = queryset.filter(created_at__gte=start)
    if end is not None:
        queryset = queryset.filter(created_at__lte=end)

    try:
        page = max(int(query_data.get("page") or 1), 1)
        page_size = min(max(int(query_data.get("page_size") or 20), 1), 100)
    except (TypeError, ValueError):
        return {"result": False, "data": {"count": 0, "page": 1, "page_size": 20, "items": []}, "message": "page/page_size 必须是正整数"}

    queryset = queryset.order_by("-created_at", "-id")
    count, items = _paginate_queryset(queryset, page, page_size)
    timezone_name = _caller_display_timezone(user_info) if items else None
    return {
        "result": True,
        "data": {
            "count": count,
            "page": page,
            "page_size": page_size,
            "items": [_serialize_alert_for_tool(alert, timezone_name=timezone_name) for alert in items],
        },
        "message": "",
    }


@nats_client.register
def get_alert_detail(alert_id=None, user_info=None, **kwargs):
    """只读查询告警详情。"""
    alert_id = alert_id or kwargs.get("alert_id")
    user_info = user_info or kwargs.get("user_info") or {}
    if not alert_id:
        return {"result": False, "data": {}, "message": "alert_id is required"}
    queryset, error = _llm_authorized_alert_queryset(user_info)
    if error:
        return error
    queryset = queryset.exclude(session_status__in=SessionStatus.NO_CONFIRMED)
    alert = queryset.filter(alert_id=alert_id).first()
    if alert is None:
        return {"result": False, "data": {}, "message": "告警不存在"}
    return {"result": True, "data": _serialize_alert_for_tool(alert, detail=True, timezone_name=_caller_display_timezone(user_info)), "message": ""}


@nats_client.register
def list_alert_events(alert_id=None, query_data=None, user_info=None, **kwargs):
    """只读查询告警关联事件。"""
    alert_id = alert_id or kwargs.get("alert_id")
    query_data = query_data or kwargs.get("query_data") or {}
    user_info = user_info or kwargs.get("user_info") or {}
    if not alert_id:
        return {"result": False, "data": {"count": 0, "page": 1, "page_size": 20, "items": []}, "message": "alert_id is required"}
    queryset, error = _llm_authorized_alert_queryset(user_info)
    if error:
        return error
    queryset = queryset.exclude(session_status__in=SessionStatus.NO_CONFIRMED)
    alert = queryset.filter(alert_id=alert_id).first()
    if alert is None:
        return {"result": False, "data": {"count": 0, "page": 1, "page_size": 20, "items": []}, "message": "告警不存在"}
    try:
        page = max(int(query_data.get("page") or 1), 1)
        page_size = min(max(int(query_data.get("page_size") or 20), 1), 100)
    except (TypeError, ValueError):
        return {"result": False, "data": {"count": 0, "page": 1, "page_size": 20, "items": []}, "message": "page/page_size 必须是正整数"}
    events_qs = Event.objects.select_related("source").filter(alert=alert).order_by("-received_at")
    count, items = _paginate_queryset(events_qs, page, page_size)
    timezone_name = _caller_display_timezone(user_info) if items else None
    return {
        "result": True,
        "data": {
            "count": count,
            "page": page,
            "page_size": page_size,
            "items": [_serialize_event_for_tool(event, timezone_name=timezone_name) for event in items],
        },
        "message": "",
    }
