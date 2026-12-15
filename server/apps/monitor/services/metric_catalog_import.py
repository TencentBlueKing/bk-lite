"""当前插件作用域的指标目录导入/导出。"""

from django.db import transaction
from django.db.models import Max

from apps.core.exceptions.base_app_exception import ValidationAppException
from apps.monitor.models import MonitorPlugin
from apps.monitor.models.monitor_metrics import Metric, MetricGroup
from apps.monitor.models.monitor_object import MonitorObject
from apps.monitor.serializers.monitor_metrics import METRIC_DATA_TYPES, MetricSerializer
from apps.monitor.services.custom_script_plugin import (
    RESERVED_SCRIPT_METRIC_NAME_ERROR,
    is_reserved_script_metric_name,
    is_script_collect_type,
    is_script_self_monitor_metric_name,
)
from apps.monitor.services.plugin import MonitorPluginService
from apps.monitor.utils.metric_query_labels import ensure_metric_labels_placeholder

METRIC_CATALOG_SHAPE_ERROR = "指标目录必须是数组，或包含 metrics 数组的对象"
METRIC_CATALOG_IMPORT_REQUIRED_FIELDS = (
    "name",
    "display_name",
    "metric_group",
    "query",
    "data_type",
    "unit",
)
SKIP_INVALID = "invalid"
SKIP_DUPLICATE = "duplicate_in_file"
SKIP_BUILTIN = "builtin_readonly"
SKIP_SELF_MONITOR = "self_monitor_readonly"
SKIP_EXISTS = "exists"
SKIP_NO_EDIT = "no_edit_permission"
SKIP_VALIDATION = "validation"


def parse_metric_catalog_items(raw):
    """接受指标数组，或带 metrics 键的插件导出 JSON。格式不对时返回 None。"""
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict) and isinstance(raw.get("metrics"), list):
        return raw["metrics"]
    return None


def extract_metric_catalog_items(raw):
    items = parse_metric_catalog_items(raw)
    if items is None:
        raise ValidationAppException(METRIC_CATALOG_SHAPE_ERROR)
    return items


def _row_error(name, code, message):
    return {"name": name or "", "action": "skip", "code": code, "message": message}


def _required_field_error(item):
    if not isinstance(item, dict):
        return _row_error("", SKIP_INVALID, "指标必须是对象")
    missing = [field for field in METRIC_CATALOG_IMPORT_REQUIRED_FIELDS if not str(item.get(field) if item.get(field) is not None else "").strip()]
    name = str(item.get("name") or "").strip()
    if missing:
        return _row_error(name, SKIP_INVALID, f"缺少必填字段：{', '.join(missing)}")
    data_type = str(item.get("data_type") or "").strip()
    if data_type not in METRIC_DATA_TYPES:
        return _row_error(name, SKIP_INVALID, "data_type 只能是 Number 或 Enum")
    return None


def _resolve_plugin_and_object(plugin_id, object_id):
    plugin = MonitorPlugin.objects.filter(id=plugin_id).first()
    if plugin is None:
        raise ValidationAppException("插件不存在")
    monitor_object = MonitorObject.objects.filter(id=object_id).first()
    if monitor_object is None:
        raise ValidationAppException("监控对象不存在")
    if not plugin.monitor_object.filter(id=object_id).exists():
        raise ValidationAppException("监控对象不属于该插件")
    return plugin, monitor_object


def _next_sort_order(model, plugin_id, object_id):
    current = model.objects.filter(monitor_plugin_id=plugin_id, monitor_object_id=object_id).aggregate(Max("sort_order"))["sort_order__max"]
    return int(current or 0) + 1


def _ensure_groups(plugin, monitor_object, needed_names, dry_run):
    existing = {
        group.name: group for group in MetricGroup.objects.filter(monitor_plugin=plugin, monitor_object=monitor_object, name__in=needed_names)
    }
    to_create_names = [name for name in needed_names if name not in existing]
    if dry_run:
        return existing, to_create_names
    sort_order = _next_sort_order(MetricGroup, plugin.id, monitor_object.id)
    created = []
    for name in to_create_names:
        created.append(
            MetricGroup(
                monitor_object=monitor_object,
                monitor_plugin=plugin,
                name=name,
                is_pre=False,
                sort_order=sort_order,
            )
        )
        sort_order += 1
    if created:
        MetricGroup.objects.bulk_create(created)
        existing = {
            group.name: group for group in MetricGroup.objects.filter(monitor_plugin=plugin, monitor_object=monitor_object, name__in=needed_names)
        }
    return existing, to_create_names


def _metric_write_payload(item, plugin, monitor_object, group):
    dimensions = MonitorPluginService.normalize_metric_dimensions(item.get("dimensions", []))
    return {
        "monitor_object": monitor_object.id,
        "monitor_plugin": plugin.id,
        "metric_group": group.id,
        "name": str(item["name"]).strip(),
        "display_name": str(item["display_name"]).strip(),
        "query": ensure_metric_labels_placeholder(str(item["query"])),
        "unit": item.get("unit") if item.get("unit") is not None else "",
        "data_type": str(item["data_type"]).strip(),
        "description": item.get("description") or "",
        "dimensions": dimensions,
    }


def import_metric_catalog(*, plugin_id, object_id, items, on_conflict="update_custom", dry_run=False, can_update=True):
    plugin, monitor_object = _resolve_plugin_and_object(plugin_id, object_id)
    created_names = []
    updated_names = []
    skipped = []
    seen_names = set()
    create_items = []
    update_pairs = []
    needed_groups = []

    existing_metrics = {
        metric.name: metric
        for metric in Metric.objects.select_related("monitor_plugin").filter(
            monitor_plugin=plugin,
            monitor_object=monitor_object,
        )
    }

    for item in items:
        field_error = _required_field_error(item)
        if field_error:
            skipped.append(field_error)
            continue
        name = str(item["name"]).strip()
        if name in seen_names:
            skipped.append(_row_error(name, SKIP_DUPLICATE, "文件中指标 ID 重复"))
            continue
        seen_names.add(name)
        group_name = str(item["metric_group"]).strip()
        existing = existing_metrics.get(name)
        collect_type = getattr(plugin, "collect_type", None)
        if is_script_collect_type(collect_type) and is_reserved_script_metric_name(name):
            skipped.append(_row_error(name, SKIP_SELF_MONITOR, RESERVED_SCRIPT_METRIC_NAME_ERROR))
            continue
        if existing is not None and getattr(existing, "is_pre", False):
            skipped.append(_row_error(name, SKIP_BUILTIN, "内置指标为只读，禁止修改或删除"))
            continue
        if existing is not None and is_script_self_monitor_metric_name(name, collect_type):
            skipped.append(_row_error(name, SKIP_SELF_MONITOR, "脚本自监控指标不可导入覆盖"))
            continue
        if existing is None and is_script_self_monitor_metric_name(name, collect_type):
            skipped.append(_row_error(name, SKIP_SELF_MONITOR, "脚本自监控指标不可导入覆盖"))
            continue
        if existing is not None:
            if on_conflict != "update_custom":
                skipped.append(_row_error(name, SKIP_EXISTS, "同名自定义指标已存在"))
                continue
            if not can_update:
                skipped.append(_row_error(name, SKIP_NO_EDIT, "没有编辑指标权限，已跳过更新"))
                continue
            update_pairs.append((existing, item, group_name))
        else:
            create_items.append((item, group_name))
        if group_name not in needed_groups:
            needed_groups.append(group_name)

    if dry_run:
        _, groups_to_create = _ensure_groups(plugin, monitor_object, needed_groups, dry_run=True)
        return {
            "dry_run": True,
            "created": [str(item["name"]).strip() for item, _group in create_items],
            "updated": [existing.name for existing, _item, _group in update_pairs],
            "skipped": skipped,
            "groups_to_create": groups_to_create,
        }

    with transaction.atomic():
        groups_by_name, groups_to_create = _ensure_groups(plugin, monitor_object, needed_groups, dry_run=False)
        for existing, item, group_name in update_pairs:
            group = groups_by_name[group_name]
            serializer = MetricSerializer(existing, data=_metric_write_payload(item, plugin, monitor_object, group), partial=True)
            if not serializer.is_valid():
                message = "; ".join(f"{field}: {error}" for field, error in _flatten_errors(serializer.errors))
                skipped.append(_row_error(existing.name, SKIP_VALIDATION, message or "指标无法更新"))
                continue
            serializer.save()
            updated_names.append(existing.name)
        sort_order = _next_sort_order(Metric, plugin.id, monitor_object.id)
        for item, group_name in create_items:
            group = groups_by_name[group_name]
            payload = _metric_write_payload(item, plugin, monitor_object, group)
            payload["sort_order"] = sort_order
            serializer = MetricSerializer(data=payload)
            if not serializer.is_valid():
                message = "; ".join(f"{field}: {error}" for field, error in _flatten_errors(serializer.errors))
                skipped.append(_row_error(str(item["name"]).strip(), SKIP_VALIDATION, message or "指标无法创建"))
                continue
            serializer.save()
            created_names.append(str(item["name"]).strip())
            sort_order += 1

    return {
        "dry_run": False,
        "created": created_names,
        "updated": updated_names,
        "skipped": skipped,
        "groups_to_create": groups_to_create,
    }


def export_metric_catalog(*, plugin_id, object_id, include_self_monitor=False):
    plugin, monitor_object = _resolve_plugin_and_object(plugin_id, object_id)
    metrics = (
        Metric.objects.select_related("metric_group", "monitor_plugin")
        .filter(monitor_plugin=plugin, monitor_object=monitor_object, is_pre=False)
        .order_by("sort_order", "id")
    )
    exported = []
    collect_type = getattr(plugin, "collect_type", None)
    for metric in metrics:
        if not include_self_monitor and is_script_self_monitor_metric_name(metric.name, collect_type):
            continue
        exported.append(
            {
                "metric_group": metric.metric_group.name if metric.metric_group_id else "",
                "name": metric.name,
                "display_name": metric.display_name,
                "query": metric.query,
                "unit": metric.unit,
                "data_type": metric.data_type,
                "description": metric.description or "",
                "dimensions": metric.dimensions or [],
            }
        )
    return {"metrics": exported}


def _flatten_errors(errors):
    flattened = []
    if isinstance(errors, dict):
        for field, value in errors.items():
            key = "" if field in ("non_field_errors", "non_field_error") else field
            if isinstance(value, (list, tuple)):
                flattened.append((key, "; ".join(str(item) for item in value)))
            else:
                flattened.append((key, str(value)))
    elif errors:
        flattened.append(("", str(errors)))
    return flattened
