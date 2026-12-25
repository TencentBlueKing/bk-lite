"""告警中心通用查询。告警和事件分开统计，过滤与分组在数据库内完成。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from django.db.models import Count, OuterRef, Subquery
from django.db.models.functions import Coalesce

from apps.alerts.constants.constants import AlertStatus, EventLevel, EventStatus
from apps.alerts.models.models import Event
from apps.alerts.services.generic_query_limits import ALERT_CENTER_LIST_MAX, DETAIL_PAGE_SIZE_MAX, RANGE_MAX_SECONDS, STAT_GROUP_MAX
from apps.core.utils.generic_query_params import QueryError, QueryParams, slice_distribution
from apps.core.utils.nats_reply_budget import NATS_REPLY_BODY_MAX_BYTES, REPLY_TOO_LARGE_MESSAGE, ReplyBodyBudget, json_size

LEVEL_LABELS = dict(EventLevel.CHOICES)
ALERT_LEVELS = set(LEVEL_LABELS)
ALERT_STATUS_LABELS = dict(AlertStatus.CHOICES)
EVENT_STATUS_LABELS = dict(EventStatus.CHOICES)

QUERY_OBJECTS = {"alert", "event"}
MODES = ("detail", "count", "distribution")
ALERT_TIME_FIELDS = {"created_at", "updated_at", "first_event_time", "last_event_time", "closed_at"}
EVENT_TIME_FIELDS = {"received_at", "start_time", "end_time"}
ALERT_GROUP_FIELDS = {"level", "status", "source_name"}
EVENT_GROUP_FIELDS = {"level", "status", "source_name"}
ALERT_STATUSES = {value for value, _label in AlertStatus.CHOICES}
EVENT_STATUSES = {value for value, _label in EventStatus.CHOICES}
ALERT_SORT_FIELDS = ALERT_TIME_FIELDS | {"level", "status", "alert_id"}
EVENT_SORT_FIELDS = EVENT_TIME_FIELDS | {"level", "status", "event_id"}
KEYWORD_MAX_LENGTH = 200


class GenericQueryError(QueryError):
    pass


_query = QueryParams(GenericQueryError)


def ensure_payload_limit(data: Any) -> None:
    if json_size(data) > NATS_REPLY_BODY_MAX_BYTES:
        raise GenericQueryError(REPLY_TOO_LARGE_MESSAGE)


def _collect_presented_batches(total: int, fetch_rows) -> list:
    """按页取已计数的明细。当前页放不进回包预算时，不再取后面的页。"""
    budget = ReplyBodyBudget()
    offset = 0
    while offset < total:
        rows = list(fetch_rows(offset, DETAIL_PAGE_SIZE_MAX) or [])
        if not rows:
            break
        for item in rows:
            if not budget.add(item):
                raise GenericQueryError(REPLY_TOO_LARGE_MESSAGE)
        offset += len(rows)
        if len(rows) < DETAIL_PAGE_SIZE_MAX:
            break
    return budget.rows


def query_alert_center(
    queryset,
    *,
    query_object: str,
    analysis_mode: str,
    source: str | None = None,
    level: str | None = None,
    status: str | None = None,
    time_field: str | None = None,
    time_range=None,
    group_by: str | None = None,
    order_by: str | None = None,
    order_dir: str | None = None,
    page=None,
    page_size=None,
    title=None,
    resource_name=None,
    content=None,
) -> dict:
    target = str(query_object or "").strip()
    if target not in QUERY_OBJECTS:
        raise GenericQueryError("查询对象必须是告警或事件")
    mode = _query.mode(analysis_mode, MODES)
    _query.reject_unused(
        mode,
        [
            (group_by, "分组", ("distribution",)),
            (order_by if str(order_by or "").strip() else order_dir, "排序", ("detail", "distribution")),
        ],
    )
    distribution_limit = _query.distribution_limit(page, page_size, DETAIL_PAGE_SIZE_MAX) if mode == "distribution" else None
    if mode == "count":
        _query.reject_paging(page, page_size)
    if time_range in (None, "", [], {}):
        raise GenericQueryError("时间范围不能为空")
    time_fields = ALERT_TIME_FIELDS if target == "alert" else EVENT_TIME_FIELDS
    if time_field not in time_fields:
        raise GenericQueryError("时间字段不受支持")
    start, end = _query.time_range(time_range)
    if (end - start).total_seconds() > RANGE_MAX_SECONDS:
        raise GenericQueryError("告警中心时间范围最长 90 天")
    queryset = queryset.filter(**{f"{time_field}__gte": start, f"{time_field}__lt": end})
    if level not in (None, ""):
        if str(level) not in ALERT_LEVELS:
            raise GenericQueryError("级别不受支持")
        queryset = queryset.filter(level=level)
    if status not in (None, ""):
        allowed_status = ALERT_STATUSES if target == "alert" else EVENT_STATUSES
        if status not in allowed_status:
            raise GenericQueryError("状态不受支持")
        queryset = queryset.filter(status=status)
    if source not in (None, ""):
        if target == "event":
            queryset = queryset.filter(source__source_id=str(source))
        else:
            # 子查询收窄告警，避免事件连接把分组 Count 放大。
            matched = queryset.filter(events__source__source_id=str(source)).values("pk")
            queryset = queryset.filter(pk__in=Subquery(matched))
    queryset = _apply_text_keywords(queryset, target, title=title, resource_name=resource_name, content=content)
    if mode == "count":
        return _value(queryset.count())
    if mode == "distribution":
        group_fields = ALERT_GROUP_FIELDS if target == "alert" else EVENT_GROUP_FIELDS
        field = group_by or "level"
        if field not in group_fields:
            raise GenericQueryError("分组字段不受支持")
        grouped, value_key = _grouped_counts(queryset, target, field)
        if distribution_limit is None and grouped.count() > STAT_GROUP_MAX:
            raise GenericQueryError(f"统计分组超过 {STAT_GROUP_MAX} 组")
        items = [{field: _choice_label(row[value_key], target, field), "record_count": row["record_count"]} for row in grouped]
        sort_key, descending = _query.checked_sort(order_by, order_dir, {field, "record_count"}) or ("record_count", True)
        items.sort(key=lambda item: (item.get(sort_key) is None, item.get(sort_key)), reverse=descending)
        shown = slice_distribution(items, distribution_limit)
        return {
            "items": shown,
        }
    sort_fields = ALERT_SORT_FIELDS if target == "alert" else EVENT_SORT_FIELDS
    order_text = _detail_order(order_by, order_dir, sort_fields)
    total = queryset.count()
    paging = _query.optional_page(page, page_size, DETAIL_PAGE_SIZE_MAX)
    if paging is None:
        if total > ALERT_CENTER_LIST_MAX:
            label = "告警" if target == "alert" else "事件"
            raise GenericQueryError(f"{label}超过 {ALERT_CENTER_LIST_MAX} 条，请缩小范围或填写分页")
        if total == 0:
            return []
        ordered = queryset.order_by(order_text)

        def _batch(offset, limit):
            page_rows = list(ordered[offset : offset + limit])
            source_names = _alert_display_source_names(page_rows) if target == "alert" else {}
            return [_row(item, target, source_names) for item in page_rows]

        return _collect_presented_batches(total, _batch)
    page_no, size = paging
    page_rows = list(queryset.order_by(order_text)[(page_no - 1) * size : page_no * size])
    source_names = _alert_display_source_names(page_rows) if target == "alert" else {}
    rows = [_row(item, target, source_names) for item in page_rows]
    return {
        "items": rows,
        "count": total,
        "page": page_no,
        "page_size": size,
    }


def _keyword_text(value, label: str) -> str:
    """空值表示不按这个字段过滤。只接受字符串，避免把列表或对象拼进查询。"""
    if value in (None, ""):
        return ""
    if not isinstance(value, str):
        raise GenericQueryError(f"{label}必须是字符串")
    text = value.strip()
    if len(text) > KEYWORD_MAX_LENGTH:
        raise GenericQueryError(f"{label}最长 {KEYWORD_MAX_LENGTH} 个字符")
    return text


def _apply_text_keywords(queryset, target: str, *, title, resource_name, content):
    """告警名称、告警对象、告警内容各自包含匹配，同时填写时取交集。事件没有内容字段，内容关键词匹配事件描述。"""
    content_field = "content" if target == "alert" else "description"
    for column, label, raw in (
        ("title", "告警名称", title),
        ("resource_name", "告警对象", resource_name),
        (content_field, "告警内容", content),
    ):
        text = _keyword_text(raw, label)
        if text:
            queryset = queryset.filter(**{f"{column}__icontains": text})
    return queryset


def _choice_label(value, target: str, field: str) -> str:
    text = "" if value is None else str(value)
    if field == "level":
        return LEVEL_LABELS.get(text, text)
    if field == "status":
        labels = ALERT_STATUS_LABELS if target == "alert" else EVENT_STATUS_LABELS
        return labels.get(text, text)
    return text


def _grouped_counts(queryset, target: str, field: str):
    """按来源分组时用告警源名称。告警取关联事件里名称最靠前的一个，一条告警只进一组。"""
    if field == "source_name" and target == "alert":
        first_name = Event.objects.filter(alert=OuterRef("pk")).order_by("source__name").values("source__name")[:1]
        grouped = (
            queryset.annotate(_source_label=Coalesce(Subquery(first_name), "source_name")).values("_source_label").annotate(record_count=Count("id"))
        )
        return grouped, "_source_label"
    if field == "source_name" and target == "event":
        grouped = (
            queryset.annotate(_source_label=Coalesce("source__name", "source__source_id")).values("_source_label").annotate(record_count=Count("id"))
        )
        return grouped, "_source_label"
    return queryset.values(field).annotate(record_count=Count("id")), field


def _alert_display_source_names(alerts) -> dict:
    pks = [item.pk for item in alerts]
    names = {}
    if not pks:
        return names
    rows = Event.objects.filter(alert__pk__in=pks).order_by("source__name").values_list("alert__pk", "source__name")
    for alert_pk, source_name in rows:
        label = str(source_name or "").strip()
        if label:
            names.setdefault(alert_pk, label)
    return names


def _row(item, target: str, source_names: dict | None = None) -> dict:
    if target == "event":
        source = getattr(item, "source", None)
        return {
            "event_id": item.event_id,
            "title": item.title,
            "level": _choice_label(item.level, target, "level"),
            "status": _choice_label(item.status, target, "status"),
            "source_id": getattr(source, "source_id", "") or "",
            "source_name": getattr(source, "name", "") or "",
            "resource_id": item.resource_id or "",
            "resource_name": item.resource_name or "",
            "monitor_id": item.monitor_id or "",
            "cmdb_id": item.cmdb_id or "",
            "received_at": _iso(item.received_at),
            "start_time": _iso(item.start_time),
            "end_time": _iso(item.end_time),
        }
    names = source_names or {}
    return {
        "alert_id": item.alert_id,
        "title": item.title,
        "level": _choice_label(item.level, target, "level"),
        "status": _choice_label(item.status, target, "status"),
        "source_name": names.get(item.pk) or item.source_name or "",
        "resource_id": item.resource_id or "",
        "resource_name": item.resource_name or "",
        "resource_type": item.resource_type or "",
        "created_at": _iso(item.created_at),
        "updated_at": _iso(item.updated_at),
        "first_event_time": _iso(item.first_event_time),
        "last_event_time": _iso(item.last_event_time),
        "closed_at": _iso(item.closed_at),
    }


def _value(value) -> dict:
    return {
        "record_count": value,
    }


def _detail_order(order_by, order_dir, allowed: set[str]) -> str:
    field, descending = _query.checked_sort(order_by, order_dir, allowed) or ("id", False)
    return f"-{field}" if descending else field


def _iso(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)
