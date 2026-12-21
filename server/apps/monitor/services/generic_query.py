"""监控通用查询。过滤、统计、排序和分页在监控模块内完成。"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

from django.db.models import Case, Count, IntegerField, OuterRef, Q, Subquery, Value, When
from django.db.models.fields.json import KeyTextTransform

from apps.core.utils.loader import LanguageLoader
from apps.core.utils.nats_reply_budget import NATS_REPLY_BODY_MAX_BYTES, REPLY_TOO_LARGE_MESSAGE, ReplyBodyBudget, json_size
from apps.monitor.constants.language import LanguageConstants
from apps.monitor.models.monitor_object import MonitorInstance
from apps.monitor.services.active_alert_ranking import format_active_alert_local_time
from apps.monitor.services.authorized_metric_query import _instance_lookup_candidates
from apps.monitor.services.generic_query_limits import (
    ALERT_DETAIL_MAX,
    ALERT_RANGE_MAX_SECONDS,
    DETAIL_PAGE_SIZE_MAX,
    INSTANCE_LIST_MAX,
    METRIC_INSTANCE_MAX,
    METRIC_POINTS_MAX,
    METRIC_SERIES_MAX,
    STAT_GROUP_MAX,
)
from apps.monitor.services.metrics import Metrics
from apps.monitor.services.range_step import query_range_point_count
from apps.monitor.utils.alert_name_variables import ASSET_IP_FACT, resolve_resource_ip
from apps.monitor.utils.dimension import parse_instance_id

INSTANCE_MODES = ("detail",)
_INSTANCE_STATUS_LABEL = {True: "启用", False: "停用"}
_HISTORY_ALERT_STATUSES = {"recovered", "closed"}
ALERT_LEVELS = {"warning", "error", "critical", "no_data"}
ALERT_STATUSES = {"new", "closed", "recovered"}
ALERT_TYPES = {"alert", "no_data"}
ALERT_DISTRIBUTION_FIELDS = {"level", "monitor_object_id", "alert_type"}
MONITOR_ALERT_DISTRIBUTION_FIELDS = ALERT_DISTRIBUTION_FIELDS | {"monitor_object_type"}
_ALERT_CHOICE_LABELS = {
    "level": {
        "warning": "警告",
        "error": "错误",
        "critical": "严重",
        "no_data": "无数据",
    },
    "status": {
        "new": "未恢复",
        "recovered": "已恢复",
        "closed": "已关闭",
    },
    "alert_type": {
        "alert": "阈值告警",
        "no_data": "无数据告警",
    },
}
ALERT_TIME_FIELDS = {"start_event_time", "end_event_time", "created_at"}
_SEVERITY_RANK = {"critical": 4, "error": 3, "warning": 2, "no_data": 1}
_ORPHAN_OBJECT_LABEL = "策略已删除"
ALERT_SORT_FIELDS = {
    "start_event_time",
    "end_event_time",
    "created_at",
    "level",
    "status",
    "monitor_instance_name",
}


class GenericQueryError(Exception):
    def __init__(self, message: str, *, status: str = "failed"):
        super().__init__(message)
        self.message = message
        self.status = status


def ensure_payload_limit(data: Any) -> None:
    if json_size(data) > NATS_REPLY_BODY_MAX_BYTES:
        raise GenericQueryError(REPLY_TOO_LARGE_MESSAGE)


def _collect_queryset_rows(total: int, fetch, present) -> list:
    """按页取已计数的明细。当前页放不进回包预算时，不再取后面的页。"""
    budget = ReplyBodyBudget()
    offset = 0
    while offset < total:
        batch = list(fetch(offset, DETAIL_PAGE_SIZE_MAX) or [])
        if not batch:
            break
        for item in present(batch):
            if not budget.add(item):
                raise GenericQueryError(REPLY_TOO_LARGE_MESSAGE)
        offset += len(batch)
        if len(batch) < DETAIL_PAGE_SIZE_MAX:
            break
    return budget.rows


def query_instances(
    queryset,
    *,
    analysis_mode: str,
    status: str | None = None,
    instance_ids=None,
    group_by: str | None = None,
    page=None,
    page_size=None,
    locale: str | None = None,
):
    if analysis_mode in (None, ""):
        analysis_mode = "detail"
    _mode(analysis_mode, INSTANCE_MODES)
    if _filled(group_by):
        raise GenericQueryError("当前查询不支持分组")
    queryset = _filter_instances(queryset, status, instance_ids).order_by("id")
    total = queryset.count()
    paging = _optional_page(page, page_size)
    object_label = _monitor_object_label(queryset, locale)
    if paging is None:
        if total > INSTANCE_LIST_MAX:
            raise GenericQueryError(f"实例超过 {INSTANCE_LIST_MAX} 条，请缩小范围或填写分页")
        return _collect_queryset_rows(
            total,
            lambda offset, limit: list(queryset[offset : offset + limit]),
            lambda batch: [_instance_row(item, _cloud_region_names(batch), object_label) for item in batch],
        )
    page_no, size = paging
    page_rows = list(queryset[(page_no - 1) * size : page_no * size])
    rows = [_instance_row(item, _cloud_region_names(page_rows), object_label) for item in page_rows]
    return _table(rows, total, page_no, size)


def view_step_label(duration_seconds: float, collection_interval_seconds: int = 0) -> str:
    """与实例监控视图相同：窗口大约 100 个点，且不小于采集间隔。"""
    duration = duration_seconds if duration_seconds > 0 else 0
    target = math.ceil(duration / 100) if duration else 1
    floor = collection_interval_seconds if collection_interval_seconds and collection_interval_seconds > 0 else 0
    return f"{max(int(target), int(floor), 1)}s"


def collection_interval_floor(instance_ids, organization_ids) -> int:
    """所选实例里最慢的采集间隔。只读调用方组织内的实例，解析不到时不抬高步长。"""
    organizations = []
    seen_orgs = set()
    for raw in organization_ids or []:
        try:
            org = int(raw)
        except (TypeError, ValueError):
            continue
        if org in seen_orgs:
            continue
        seen_orgs.add(org)
        organizations.append(org)
    candidates = []
    seen = set()
    for raw in instance_ids or []:
        for item in _instance_lookup_candidates(str(raw)):
            if item in seen:
                continue
            seen.add(item)
            candidates.append(item)
    if not organizations or not candidates:
        return 0
    positive = []
    intervals = MonitorInstance.objects.filter(
        id__in=candidates,
        is_deleted=False,
        monitorinstanceorganization__organization__in=organizations,
    ).values_list("interval", flat=True)
    for value in intervals:
        try:
            number = int(value)
        except (TypeError, ValueError):
            continue
        if number > 0:
            positive.append(number)
    return max(positive) if positive else 0


def validate_metric_request(*, instance_ids, time_range, step, organization_ids=None) -> dict:
    ids = _id_list(instance_ids)
    if not ids:
        raise GenericQueryError("实例范围不能为空")
    if len(ids) > METRIC_INSTANCE_MAX:
        raise GenericQueryError(f"指标查询实例超过 {METRIC_INSTANCE_MAX} 个")
    start, end = _parse_range(time_range)
    if step in (None, ""):
        step = view_step_label(
            (end - start).total_seconds(),
            collection_interval_floor(ids, organization_ids),
        )
    try:
        step_seconds = Metrics.parse_step_to_seconds(step)
    except ValueError as exc:
        raise GenericQueryError("步长格式错误") from exc
    if step_seconds < 1:
        raise GenericQueryError("步长最短 1 秒")
    points = query_range_point_count((end - start).total_seconds(), int(step_seconds))
    if points > METRIC_POINTS_MAX:
        raise GenericQueryError(f"单条序列超过 {METRIC_POINTS_MAX} 个点（点数包含起止两端），请缩短时间范围或加大步长")
    return {
        "instance_ids": ids,
        "start": start,
        "end": end,
        "step": str(step),
        "points": points,
    }


def _metric_number(raw):
    if raw in (None, "NaN", "nan", ""):
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def metric_instance_labels(storage_ids) -> dict[str, str]:
    """表格里的实例标识用名称。主键和 VictoriaMetrics 上的单维标签都指向同一个名称。"""
    ids = []
    for item in storage_ids or []:
        text = str(item).strip()
        if text and text not in ids:
            ids.append(text)
    if not ids:
        return {}
    labels = {}
    for instance_id, name in MonitorInstance.objects.filter(id__in=ids).values_list("id", "name"):
        stored = str(instance_id)
        label = str(name or "").strip() or stored
        labels[stored] = label
        values = parse_instance_id(stored)
        if len(values) == 1 and values[0] not in (None, ""):
            logical = str(values[0])
            labels.setdefault(logical, label)
    return labels


def _instance_label(instance_id: str, names: dict[str, str]) -> str:
    if not instance_id:
        return instance_id
    return names.get(instance_id) or instance_id


def _identity_candidates(value: str) -> set[str]:
    return set(_instance_lookup_candidates(value))


def _series_identity_candidates(labels: dict, identity_keys: list[str]) -> set[str]:
    """返回序列按实例标识键拼回存储身份。单维标签和元组主键算同一台。"""
    keys = [str(key).strip() for key in identity_keys or [] if str(key).strip()]
    if keys:
        values = []
        complete = True
        for key in keys:
            raw = labels.get(key)
            if raw in (None, ""):
                complete = False
                break
            values.append(str(raw))
        if complete and values:
            if len(values) == 1:
                return _identity_candidates(values[0])
            return _identity_candidates(str(tuple(values)))
    instance_id = str(labels.get("instance_id") or labels.get("bk_inst_id") or "")
    if not instance_id:
        return set()
    return _identity_candidates(instance_id)


def _open_dimension_items(labels: dict, identity_keys: list[str]) -> list[tuple[str, str]]:
    skipped = {str(key).strip() for key in identity_keys or [] if str(key).strip()}
    skipped.update({"instance_id", "bk_inst_id", "__name__"})
    items = []
    for key, value in labels.items():
        if key in skipped or value in (None, ""):
            continue
        items.append((str(key), str(value)))
    return items


def _series_instance_name(instance_id: str, candidates: set[str], instance_names: dict[str, str]) -> str:
    for candidate in candidates:
        label = instance_names.get(candidate)
        if label:
            return label
    return _instance_label(instance_id, instance_names)


def build_metric_result(
    *,
    response: dict,
    unit: str,
    requested_ids: list[str],
    instance_names: dict[str, str] | None = None,
    identity_keys: list[str] | None = None,
) -> list:
    """没有分页。直接返回采样点，不套 items、count。"""
    del requested_ids
    if not isinstance(response, dict) or response.get("status") != "success":
        message = ""
        if isinstance(response, dict):
            message = str(response.get("error") or response.get("message") or "")
        raise GenericQueryError(message or "指标查询失败")
    result = ((response.get("data") or {}).get("result")) or []
    if len(result) > METRIC_SERIES_MAX:
        raise GenericQueryError(f"返回序列超过 {METRIC_SERIES_MAX} 条")
    names = instance_names or {}
    rows = []
    for index, series in enumerate(result):
        values = series.get("values") or []
        if len(values) > METRIC_POINTS_MAX:
            raise GenericQueryError(f"单条序列超过 {METRIC_POINTS_MAX} 个点（点数包含起止两端），请缩短时间范围或加大步长")
        labels = series.get("metric") or {}
        instance_id = str(labels.get("instance_id") or labels.get("bk_inst_id") or "")
        candidates = _series_identity_candidates(labels, identity_keys or [])
        instance_name = _series_instance_name(instance_id, candidates, names)
        dimensions = _open_dimension_items(labels, identity_keys or [])
        dimension_text = ", ".join(f"{key}={value}" for key, value in dimensions)
        if instance_name and dimension_text:
            series_name = f"{instance_name} {dimension_text}"
        else:
            series_name = instance_name or instance_id or f"series-{index + 1}"
        for sample in values:
            if not isinstance(sample, (list, tuple)) or len(sample) < 2:
                continue
            row = {
                "series": series_name,
                "instance_id": instance_id,
                "instance_name": instance_name or instance_id,
                "time": _epoch_name(sample[0]),
                "value": _metric_number(sample[1]),
                "unit": unit,
            }
            for key, value in dimensions:
                row[key] = value
            rows.append(row)
    return rows


def query_alert_details(
    queryset,
    *,
    level=None,
    status=None,
    alert_type=None,
    instance_ids=None,
    time_field: str | None = None,
    time_range=None,
    order_by: str | None = None,
    order_dir: str | None = None,
    page=None,
    page_size=None,
    locale: str | None = None,
):
    queryset = _prepare_alerts(queryset, level, status, alert_type, instance_ids, time_field, time_range)
    order_field = _alert_detail_order(order_by, order_dir)
    total = queryset.count()
    paging = _optional_page(page, page_size)
    if paging is None:
        if total > ALERT_DETAIL_MAX:
            raise GenericQueryError(f"告警明细超过 {ALERT_DETAIL_MAX} 条，请缩小范围或填写分页")
        return _collect_queryset_rows(
            total,
            lambda offset, limit: _load_alert_rows(queryset, order_field, locale, offset=offset, limit=limit),
            lambda batch: batch,
        )
    page_no, size = paging
    rows = _load_alert_rows(queryset, order_field, locale, offset=(page_no - 1) * size, limit=size)
    return _table(rows, total, page_no, size)


def query_instance_counts(queryset, *, status=None) -> list[dict]:
    """所选实例范围内的数量。固定一行，不拉明细，也不套用列表的 500 条上限。"""
    queryset = _filter_instances(queryset, status, None)
    return [{"instance_count": queryset.count()}]


def query_alert_counts(
    queryset,
    *,
    level=None,
    status=None,
    alert_type=None,
    instance_ids=None,
    time_field: str | None = None,
    time_range=None,
) -> list[dict]:
    queryset = _prepare_alerts(queryset, level, status, alert_type, instance_ids, time_field, time_range)
    return [{"alert_count": queryset.count()}]


def query_alert_distribution(
    queryset,
    *,
    group_by=None,
    level=None,
    status=None,
    alert_type=None,
    instance_ids=None,
    time_field: str | None = None,
    time_range=None,
    locale: str | None = None,
    include_object_identity: bool = False,
    selected_object_ids=None,
    selected_type_ids=None,
) -> list[dict]:
    if not _filled(group_by):
        raise GenericQueryError("请选择按什么分布")
    if group_by not in MONITOR_ALERT_DISTRIBUTION_FIELDS:
        raise GenericQueryError("分布字段不受支持")
    queryset = _prepare_alerts(queryset, level, status, alert_type, instance_ids, time_field, time_range)
    if group_by == "monitor_object_id":
        grouped = _annotate_monitor_object(queryset).values("_monitor_object_id").annotate(alert_count=Count("id"))
    elif group_by == "monitor_object_type":
        grouped = (
            _annotate_monitor_object_type(queryset)
            .exclude(_monitor_object_type_id=None)
            .exclude(_monitor_object_type_id="")
            .values("_monitor_object_type_id")
            .annotate(alert_count=Count("id"))
        )
    else:
        grouped = queryset.values(group_by).annotate(alert_count=Count("id"))
    rows = list(grouped)
    if group_by == "monitor_object_id":
        rows = _include_zero_alert_objects(rows, instance_ids)
        rows = _include_selected_object_zeros(rows, selected_object_ids)
    elif group_by == "monitor_object_type":
        rows = _include_selected_type_zeros(rows, selected_type_ids)
    if len(rows) > STAT_GROUP_MAX:
        raise GenericQueryError(f"分布分组超过 {STAT_GROUP_MAX} 组")
    if group_by == "monitor_object_id":
        labels = _object_labels([row.get("_monitor_object_id") for row in rows], locale)
        items = []
        for row in rows:
            identity, label = _present_object(row.get("_monitor_object_id"), labels)
            item = {"group_value": label, "alert_count": row["alert_count"]}
            if include_object_identity:
                item["monitor_object_id"] = int(identity) if str(identity).isdigit() else identity
                item["monitor_object_name"] = label
            items.append(item)
    elif group_by == "monitor_object_type":
        labels = _monitor_object_type_labels([row.get("_monitor_object_type_id") for row in rows], locale)
        items = [
            {
                "group_value": labels.get(str(row.get("_monitor_object_type_id"))) or str(row.get("_monitor_object_type_id")),
                "alert_count": row["alert_count"],
            }
            for row in rows
        ]
    else:
        items = [{"group_value": _label_alert_choice(group_by, row.get(group_by)), "alert_count": row["alert_count"]} for row in rows]
    items.sort(key=lambda item: (-(item["alert_count"] or 0), str(item["group_value"])))
    return items


def _prepare_alerts(queryset, level, status, alert_type, instance_ids, time_field, time_range):
    statuses = _choice_list(status, ALERT_STATUSES, "状态") or ["new"]
    if set(statuses) & _HISTORY_ALERT_STATUSES and (time_range in (None, "", [], {}) or time_field in (None, "")):
        raise GenericQueryError("查询已恢复或已关闭告警时必须填写时间")
    return _filter_alerts(queryset, level, statuses, alert_type, instance_ids, time_field, time_range)


def _optional_page(page, page_size) -> tuple[int, int] | None:
    if page in (None, "") and page_size in (None, ""):
        return None
    return _parse_page(page, page_size)


def _load_alert_rows(queryset, order_field: str, locale: str | None, *, offset: int, limit: int) -> list[dict]:
    if limit <= 0:
        return []
    page_rows = list(_order_alerts(queryset, order_field)[offset : offset + limit])
    if not page_rows:
        return []
    annotated = list(_annotate_monitor_object(queryset.filter(pk__in=[item.pk for item in page_rows])))
    by_id = {item.pk: item for item in annotated}
    ordered = [by_id[item.pk] for item in page_rows if item.pk in by_id]
    labels = _object_labels([getattr(item, "_monitor_object_id", None) for item in ordered], locale)
    return [_alert_row(item, labels) for item in ordered]


def filter_instance_keyword(queryset, keyword: str):
    """按名称、IP、实例 ID、CMDB ID 收窄后再分页，避免先取出全部实例。"""
    text = str(keyword or "").strip()
    if not text:
        return queryset
    asset_ip = "keyword_asset_ip"
    return (
        queryset.annotate(**{asset_ip: KeyTextTransform(ASSET_IP_FACT, "summary_facts")})
        .filter(
            Q(name__icontains=text)
            | Q(ip__icontains=text)
            | Q(id__icontains=text)
            | Q(cmdb_id__icontains=text)
            | Q(**{f"{asset_ip}__icontains": text})
        )
        .distinct()
    )


def _filter_instances(queryset, status, instance_ids):
    ids = _id_list(instance_ids) if instance_ids not in (None, "", []) else []
    if ids:
        found = {str(item) for item in queryset.filter(id__in=ids).values_list("id", flat=True)}
        missing = [item for item in ids if item not in found]
        if missing:
            raise GenericQueryError("实例不存在、已删除或无权访问: " + ", ".join(missing))
        queryset = queryset.filter(id__in=ids)
    if status in ("active", "inactive"):
        queryset = queryset.filter(is_active=(status == "active"))
    elif status not in (None, "", "all"):
        raise GenericQueryError("实例状态不受支持")
    return queryset


def _cloud_region_names(instances) -> dict:
    ids = {item.cloud_region_id for item in instances if item.cloud_region_id not in (None, "")}
    if not ids:
        return {}
    from apps.node_mgmt.models.cloud_region import CloudRegion

    return {row.id: row.name for row in CloudRegion.objects.filter(id__in=ids)}


def _choice_list(value, allowed: set[str], label: str) -> list[str]:
    if value in (None, "", []):
        return []
    if isinstance(value, str):
        items = [part.strip() for part in value.split(",") if part.strip()]
    elif isinstance(value, (list, tuple)):
        items = [str(part).strip() for part in value if str(part).strip()]
    else:
        raise GenericQueryError(f"{label}格式错误")
    unknown = [item for item in items if item not in allowed]
    if unknown:
        raise GenericQueryError(f"{label}不受支持")
    chosen = []
    for item in items:
        if item not in chosen:
            chosen.append(item)
    return chosen


def _filter_alerts(queryset, level, status, alert_type, instance_ids, time_field, time_range):
    levels = _choice_list(level, ALERT_LEVELS, "级别")
    statuses = _choice_list(status, ALERT_STATUSES, "状态")
    types = _choice_list(alert_type, ALERT_TYPES, "告警类型")
    if levels:
        queryset = queryset.filter(level__in=levels)
    if statuses:
        queryset = queryset.filter(status__in=statuses)
    if types:
        queryset = queryset.filter(alert_type__in=types)
    ids = _id_list(instance_ids)
    if ids:
        queryset = queryset.filter(monitor_instance_id__in=ids)
    if time_range in (None, "", [], {}):
        if time_field not in (None, ""):
            raise GenericQueryError("时间范围不能为空")
        return queryset
    if time_field not in ALERT_TIME_FIELDS:
        raise GenericQueryError("时间字段不受支持")
    start, end = _parse_range(time_range)
    if (end - start).total_seconds() > ALERT_RANGE_MAX_SECONDS:
        raise GenericQueryError("监控告警时间范围最长 90 天")
    return queryset.filter(**{f"{time_field}__gte": start, f"{time_field}__lt": end})


def _include_selected_type_zeros(rows: list[dict], type_ids) -> list[dict]:
    """点名选中的分类没有告警时也保留一行 0。未点名则不补，也不发明未分类。"""
    if not type_ids:
        return rows
    present = {str(row.get("_monitor_object_type_id")) for row in rows if row.get("_monitor_object_type_id") not in (None, "")}
    missing = [type_id for type_id in type_ids if str(type_id) not in present]
    if not missing:
        return rows
    return [*rows, *({"_monitor_object_type_id": type_id, "alert_count": 0} for type_id in missing)]


def _include_selected_object_zeros(rows: list[dict], object_ids) -> list[dict]:
    """点名选中的监控对象没有告警时也保留一行 0。未点名则不补。"""
    if not object_ids:
        return rows
    present = {str(row.get("_monitor_object_id")) for row in rows if row.get("_monitor_object_id") not in (None, "")}
    missing = [object_id for object_id in object_ids if str(object_id) not in present]
    if not missing:
        return rows
    return [*rows, *({"_monitor_object_id": object_id, "alert_count": 0} for object_id in missing)]


def _include_zero_alert_objects(rows: list[dict], instance_ids) -> list[dict]:
    """按监控对象分布时，这批实例所属、但没有告警的对象也返回 0。"""
    ids = _id_list(instance_ids)
    if not ids:
        return rows
    present = {str(row.get("_monitor_object_id")) for row in rows if row.get("_monitor_object_id") not in (None, "")}
    missing = []
    seen = set()
    for object_id in MonitorInstance.objects.filter(id__in=ids).values_list("monitor_object_id", flat=True):
        if object_id in (None, ""):
            continue
        text = str(object_id)
        if text in present or text in seen:
            continue
        seen.add(text)
        missing.append(object_id)
    if not missing:
        return rows
    return [*rows, *({"_monitor_object_id": object_id, "alert_count": 0} for object_id in missing)]


def _annotate_monitor_object(queryset):
    from apps.monitor.models.monitor_policy import MonitorPolicy

    object_id = MonitorPolicy.objects.filter(pk=OuterRef("policy_id")).values("monitor_object_id")[:1]
    return queryset.annotate(_monitor_object_id=Subquery(object_id))


def _annotate_monitor_object_type(queryset):
    from apps.monitor.models.monitor_policy import MonitorPolicy

    type_id = MonitorPolicy.objects.filter(pk=OuterRef("policy_id")).values("monitor_object__type_id")[:1]
    return queryset.annotate(_monitor_object_type_id=Subquery(type_id))


def _monitor_object_type_labels(type_ids, locale: str | None) -> dict[str, str]:
    from apps.monitor.models.monitor_object import MonitorObjectType

    ids = []
    for item in type_ids:
        if item in (None, ""):
            continue
        text = str(item)
        if text not in ids:
            ids.append(text)
    if not ids:
        return {}
    loader = LanguageLoader(app=LanguageConstants.APP, default_lang=locale or "en")
    labels = {}
    for item in MonitorObjectType.objects.filter(id__in=ids).only("id", "name"):
        translated = loader.get(f"{LanguageConstants.MONITOR_OBJECT_TYPE}.{item.id}")
        if isinstance(translated, str) and translated.strip():
            labels[item.id] = translated.strip()
            continue
        stored = (item.name or "").strip()
        labels[item.id] = stored or item.id
    return labels


def _severity_rank(value) -> int:
    return _SEVERITY_RANK.get(str(value or ""), 0)


def _order_alerts(queryset, order_text: str):
    descending = order_text.startswith("-")
    field = order_text[1:] if descending else order_text
    if field == "level":
        whens = [When(level=level, then=Value(rank)) for level, rank in _SEVERITY_RANK.items()]
        rank = Case(*whens, default=Value(0), output_field=IntegerField())
        direction = "-_severity_rank" if descending else "_severity_rank"
        return queryset.annotate(_severity_rank=rank).order_by(direction, "id")
    prefix = "-" if descending else ""
    return queryset.order_by(f"{prefix}{field}", "id")


def _object_labels(object_ids, locale: str | None) -> dict[str, str]:
    from apps.monitor.models.monitor_object import MonitorObject

    ids = []
    for item in object_ids:
        if item in (None, ""):
            continue
        text = str(item)
        if text not in ids:
            ids.append(text)
    if not ids:
        return {}
    loader = LanguageLoader(app=LanguageConstants.APP, default_lang=locale or "en")
    labels = {}
    for obj in MonitorObject.objects.filter(id__in=ids).only("id", "name", "display_name"):
        translated = loader.get(f"{LanguageConstants.MONITOR_OBJECT}.{obj.name}")
        if isinstance(translated, str) and translated.strip():
            labels[str(obj.id)] = translated.strip()
            continue
        stored = (obj.display_name or "").strip()
        labels[str(obj.id)] = stored or obj.name
    return labels


def _present_object(object_id, labels: dict[str, str]) -> tuple[str, str]:
    if object_id in (None, ""):
        return "", _ORPHAN_OBJECT_LABEL
    identity = str(object_id)
    return identity, labels.get(identity) or identity


def _monitor_object_label(queryset, locale: str | None) -> str:
    """与监控对象列表相同：语言包，否则库里的展示名，否则英文名。"""
    object_id = queryset.order_by().values_list("monitor_object_id", flat=True).first()
    if not object_id:
        return ""
    from apps.monitor.models.monitor_object import MonitorObject

    obj = MonitorObject.objects.filter(id=object_id).only("name", "display_name").first()
    if obj is None:
        return ""
    translated = LanguageLoader(app=LanguageConstants.APP, default_lang=locale or "en").get(f"{LanguageConstants.MONITOR_OBJECT}.{obj.name}")
    if isinstance(translated, str) and translated.strip():
        return translated.strip()
    stored = (obj.display_name or "").strip()
    return stored or obj.name


def _instance_row(instance, region_names: dict | None = None, object_label: str = "") -> dict:
    region_id = instance.cloud_region_id
    region_name = ""
    if region_id not in (None, ""):
        region_name = (region_names or {}).get(region_id) or str(region_id)
    return {
        "instance_id": instance.id,
        "name": instance.name,
        "ip": resolve_resource_ip(instance.summary_facts, instance.ip),
        "cloud_region": region_name,
        "cmdb_id": instance.cmdb_id or "",
        "monitor_object_id": object_label,
        "status": _INSTANCE_STATUS_LABEL[bool(instance.is_active)],
    }


def _alert_row(alert, object_labels: dict[str, str]) -> dict:
    identity, name = _present_object(getattr(alert, "_monitor_object_id", None), object_labels)
    return {
        "content": alert.content or "",
        "monitor_instance_name": alert.monitor_instance_name,
        "monitor_object_name": name,
        "monitor_instance_id": alert.monitor_instance_id,
        "id": alert.id,
        "monitor_object_id": identity,
        "level": _label_alert_choice("level", alert.level),
        "status": _label_alert_choice("status", alert.status),
        "alert_type": _label_alert_choice("alert_type", alert.alert_type),
        "value": alert.value,
        "start_event_time": _display_time(alert.start_event_time),
        "end_event_time": _display_time(alert.end_event_time),
        "created_at": _display_time(alert.created_at),
    }


def _label_alert_choice(field: str, value) -> str:
    text = "" if value is None else str(value)
    return _ALERT_CHOICE_LABELS.get(field, {}).get(text, text)


def _table(rows, total, page, page_size) -> dict:
    return {
        "items": rows,
        "count": total,
        "page": page,
        "page_size": page_size,
    }


def _mode(value, allowed) -> str:
    mode = str(value or "").strip()
    if not mode:
        raise GenericQueryError("分析方式不能为空")
    if mode not in allowed:
        raise GenericQueryError("分析方式不受支持")
    return mode


def _filled(value) -> bool:
    if value is None or value == "":
        return False
    if isinstance(value, (list, dict)) and not value:
        return False
    return True


def _parse_page(page, page_size) -> tuple[int, int]:
    if page in (None, "") or page_size in (None, ""):
        raise GenericQueryError("页码和每页条数必须同时填写")
    page_no = _as_int(page, "page")
    size = _as_int(page_size, "page_size")
    if page_no < 1:
        raise GenericQueryError("page 必须大于 0")
    if size < 1 or size > DETAIL_PAGE_SIZE_MAX:
        raise GenericQueryError(f"每页最多 {DETAIL_PAGE_SIZE_MAX} 条")
    return page_no, size


def _sort_request(order_by, order_dir) -> tuple[str, bool] | None:
    """两个都空表示没指定排序。只填一个直接报错，不补另一个。"""
    field = "" if order_by in (None, "") else str(order_by).strip()
    direction = "" if order_dir in (None, "") else str(order_dir).strip()
    if not field and not direction:
        return None
    if not field or not direction:
        raise GenericQueryError("排序和排序方式必须同时填写")
    if direction not in {"asc", "desc"}:
        raise GenericQueryError("排序方式不受支持")
    return field, direction == "desc"


def _checked_sort(order_by, order_dir, allowed: set[str]) -> tuple[str, bool] | None:
    requested = _sort_request(order_by, order_dir)
    if requested is None:
        return None
    field, descending = requested
    if field not in allowed:
        raise GenericQueryError(f"不支持的排序字段: {field}")
    return field, descending


def _alert_detail_order(order_by, order_dir) -> str:
    requested = _checked_sort(order_by, order_dir, ALERT_SORT_FIELDS)
    if requested is None:
        return "id"
    field, descending = requested
    return f"-{field}" if descending else field


def _id_list(value) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    raise GenericQueryError("实例范围格式错误")


def _parse_range(value) -> tuple[datetime, datetime]:
    if isinstance(value, (list, tuple)) and len(value) == 2:
        start_raw, end_raw = value
    elif isinstance(value, dict) and value.get("start") and value.get("end"):
        start_raw, end_raw = value["start"], value["end"]
    else:
        raise GenericQueryError("时间范围格式错误")
    start = _parse_dt(start_raw)
    end = _parse_dt(end_raw)
    if start >= end:
        raise GenericQueryError("开始时间必须小于结束时间")
    return start, end


def _parse_dt(value) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        seconds = value / 1000 if value > 10_000_000_000 else value
        return datetime.fromtimestamp(seconds, tz=timezone.utc)
    text = str(value or "").strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise GenericQueryError("时间格式错误") from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _display_time(value) -> str:
    """返回当前时区的 `2026-11-17 17:08:48`。没有时间时为空，表格不再截断 ISO。"""
    if value in (None, ""):
        return ""
    formatted = format_active_alert_local_time(value)
    return formatted or ""


def _epoch_name(value) -> str:
    try:
        return datetime.fromtimestamp(float(value), tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OSError):
        return str(value)


def _as_int(value, name: str) -> int:
    try:
        if isinstance(value, bool):
            raise ValueError
        return int(value)
    except (TypeError, ValueError) as exc:
        raise GenericQueryError(f"{name} 必须是整数") from exc
