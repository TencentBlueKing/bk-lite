"""把已保存的同名同类型筛选按数据源拆开。

身份用 builtin:: / portable::，不用会在导入后变化的数字主键。
历史执行快照不在这里改。
"""

from __future__ import annotations

import copy
from urllib.parse import quote, unquote

from apps.operation_analysis.models.datasource_models import DataSourceAPIModel
from apps.operation_analysis.services.import_export.datasource_package_identity import package_handle_for_row

FILTER_ID_PREFIX = "@ds:"
BINDABLE_TYPES = {"string", "timeRange", "dateRange", "number"}
ROOM_FILTER_ID = "server_room_id__string"
TOPOLOGY_FILTER_IDS = {
    "application_system_id__string",
    "application_topology_depth__string",
}
_QUOTE_SAFE = "-_.!~*'()"


def encode_source_handle(handle: str) -> str:
    return quote(handle, safe=_QUOTE_SAFE)


def datasource_filter_id(handle: str, name: str, value_type: str) -> str:
    return f"{FILTER_ID_PREFIX}{encode_source_handle(handle)}:{name}__{value_type}"


def parse_datasource_filter_id(value: str) -> tuple[str, str] | None:
    if not isinstance(value, str) or not value.startswith(FILTER_ID_PREFIX):
        return None
    rest = value[len(FILTER_ID_PREFIX) :]
    separator = rest.find(":")
    if separator <= 0:
        return None
    handle = unquote(rest[:separator])
    legacy_id = rest[separator + 1 :]
    if not handle or "__" not in legacy_id:
        return None
    return handle, legacy_id


def rewrite_filter_source_handles(value, handle_map: dict[str, str]):
    """导入改了数据源稳定身份时，筛选 id 里的那一段跟着改。"""
    if not handle_map:
        return value
    if isinstance(value, str):
        rewritten = value
        for old, new in handle_map.items():
            if not old or old == new:
                continue
            needle = f"{FILTER_ID_PREFIX}{encode_source_handle(old)}:"
            replacement = f"{FILTER_ID_PREFIX}{encode_source_handle(new)}:"
            if needle in rewritten:
                rewritten = rewritten.replace(needle, replacement)
        return rewritten
    if isinstance(value, list):
        return [rewrite_filter_source_handles(item, handle_map) for item in value]
    if isinstance(value, dict):
        rewritten = {}
        for key, item in value.items():
            next_key = rewrite_filter_source_handles(key, handle_map) if isinstance(key, str) else key
            rewritten[next_key] = rewrite_filter_source_handles(item, handle_map)
        return rewritten
    return value


def _numeric_id(value) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def _scenes(node) -> set[str]:
    found: set[str] = set()

    def visit(item) -> None:
        if isinstance(item, list):
            for child in item:
                visit(child)
            return
        if not isinstance(item, dict):
            return
        markers = [item.get("chartType"), item.get("sceneWidgetType"), item.get("type")]
        config = item.get("valueConfig")
        if isinstance(config, dict):
            markers.extend([config.get("chartType"), config.get("sceneWidgetType")])
        if "room3D" in markers:
            found.add("room3D")
        if "applicationTopology" in markers:
            found.add("applicationTopology")
        for child in item.values():
            visit(child)

    visit(node)
    return found


def _looks_like_filters(value) -> bool:
    return isinstance(value, list) and any(isinstance(item, dict) and item.get("id") and item.get("key") and item.get("type") for item in value)


def _split_definitions(filters, owners: set[tuple[str, str, str]], scenes: set[str]):
    if not isinstance(filters, list):
        return filters, {}
    result = []
    seen: set[str] = set()
    legacy_map: dict[str, list[str]] = {}
    for item in filters:
        if not isinstance(item, dict) or not item.get("id"):
            result.append(item)
            continue
        filter_id = str(item.get("id"))
        if parse_datasource_filter_id(filter_id):
            if filter_id not in seen:
                seen.add(filter_id)
                result.append(item)
            continue
        key = item.get("key")
        value_type = item.get("type")
        legacy_id = f"{key}__{value_type}"
        if filter_id != legacy_id or not isinstance(key, str) or not isinstance(value_type, str):
            if filter_id not in seen:
                seen.add(filter_id)
                result.append(item)
            continue
        targets: list[str] = []
        if "room3D" in scenes and legacy_id == ROOM_FILTER_ID:
            targets.append(legacy_id)
        if "applicationTopology" in scenes and legacy_id in TOPOLOGY_FILTER_IDS:
            targets.append(legacy_id)
        for handle, name, owner_type in sorted(owners):
            if name == key and owner_type == value_type:
                targets.append(datasource_filter_id(handle, name, value_type))
        if not targets:
            if filter_id not in seen:
                seen.add(filter_id)
                result.append(item)
            continue
        legacy_map[legacy_id] = targets
        for target in targets:
            if target in seen:
                continue
            seen.add(target)
            cloned = copy.deepcopy(item)
            cloned["id"] = target
            result.append(cloned)
    return _retarget_filter_refs(result, legacy_map), legacy_map


def _retarget_filter_refs(filters, legacy_map: dict[str, list[str]]):
    if not isinstance(filters, list):
        return filters
    next_filters = []
    for item in filters:
        if not isinstance(item, dict):
            next_filters.append(item)
            continue
        parsed = parse_datasource_filter_id(str(item.get("id") or ""))
        handle = parsed[0] if parsed else None
        config = item.get("inputConfig")
        if not handle or not isinstance(config, dict):
            next_filters.append(item)
            continue
        rewritten = _retarget_query_value(config, handle, legacy_map)
        if rewritten == config:
            next_filters.append(item)
            continue
        cloned = dict(item)
        cloned["inputConfig"] = rewritten
        next_filters.append(cloned)
    return next_filters


def _owned_targets(filter_id: str, handle: str | None, legacy_map: dict[str, list[str]]) -> list[str]:
    if not handle:
        return []
    parsed = parse_datasource_filter_id(filter_id)
    if parsed and parsed[0] == handle:
        return [filter_id]
    return [
        target for target in legacy_map.get(filter_id, []) if (parsed_target := parse_datasource_filter_id(target)) and parsed_target[0] == handle
    ]


def _retarget_bindings(bindings, handle: str | None, legacy_map: dict[str, list[str]], live_ids: set[str]):
    if not isinstance(bindings, dict):
        return bindings
    if not handle:
        return bindings
    next_bindings = {}
    for filter_id, enabled in bindings.items():
        if not isinstance(filter_id, str):
            continue
        owned = _owned_targets(filter_id, handle, legacy_map)
        if owned:
            for target in owned:
                next_bindings.setdefault(target, enabled)
            continue
        if filter_id in live_ids or filter_id not in legacy_map:
            next_bindings[filter_id] = enabled
    return next_bindings


def _retarget_ref(ref: str, handle: str | None, legacy_map: dict[str, list[str]]) -> str:
    if not isinstance(ref, str) or not handle:
        return ref
    if parse_datasource_filter_id(ref) and parse_datasource_filter_id(ref)[0] == handle:
        return ref
    owned = [target for target in legacy_map.get(ref, []) if (parsed := parse_datasource_filter_id(target)) and parsed[0] == handle]
    if len(owned) == 1:
        return owned[0]
    return ref


def _retarget_query_value(value, handle: str | None, legacy_map: dict[str, list[str]]):
    if isinstance(value, list):
        return [_retarget_query_value(item, handle, legacy_map) for item in value]
    if not isinstance(value, dict):
        return value
    if set(value.keys()) == {"ref"} and isinstance(value.get("ref"), str):
        return {"ref": _retarget_ref(value["ref"], handle, legacy_map)}
    return {key: _retarget_query_value(item, handle, legacy_map) for key, item in value.items()}


def _retarget_params(params, handle: str | None, legacy_map: dict[str, list[str]]):
    if not isinstance(params, list):
        return params
    changed = False
    next_params = []
    for param in params:
        if not isinstance(param, dict):
            next_params.append(param)
            continue
        config = param.get("inputConfig")
        if not isinstance(config, dict):
            next_params.append(param)
            continue
        rewritten = _retarget_query_value(config, handle, legacy_map)
        if rewritten != config:
            changed = True
            cloned = dict(param)
            cloned["inputConfig"] = rewritten
            next_params.append(cloned)
        else:
            next_params.append(param)
    return next_params if changed else params


def _rewrite_document(node, legacy_map: dict[str, list[str]], handles_by_id: dict[int, str], scenes: set[str], owners):
    if isinstance(node, list):
        return [_rewrite_document(item, legacy_map, handles_by_id, scenes, owners) for item in node]
    if not isinstance(node, dict):
        return node
    cloned = {key: _rewrite_document(value, legacy_map, handles_by_id, scenes, owners) for key, value in node.items()}
    if _looks_like_filters(node.get("filters")):
        split, mapping = _split_definitions(node.get("filters"), owners, scenes)
        for key, targets in mapping.items():
            bucket = legacy_map.setdefault(key, [])
            for target in targets:
                if target not in bucket:
                    bucket.append(target)
        cloned["filters"] = split
    source_id = _numeric_id(cloned.get("dataSource", cloned.get("dataSourceId")))
    handle = handles_by_id.get(source_id) if source_id is not None else None
    if isinstance(cloned.get("filterBindings"), dict) and handle:
        cloned["filterBindings"] = _retarget_bindings(cloned.get("filterBindings"), handle, legacy_map, set())
    if handle and isinstance(cloned.get("dataSourceParams"), list):
        cloned["dataSourceParams"] = _retarget_params(cloned.get("dataSourceParams"), handle, legacy_map)
    if handle and isinstance(cloned.get("params"), dict):
        # 数据变量的 params 是值表，不是参数定义。引用写在 paramInputs。
        pass
    if handle and isinstance(cloned.get("paramInputs"), dict):
        cloned["paramInputs"] = _retarget_query_value(cloned.get("paramInputs"), handle, legacy_map)
    return cloned


def _collect_source_ids(node) -> set[int]:
    found: set[int] = set()

    def visit(item) -> None:
        if isinstance(item, list):
            for child in item:
                visit(child)
            return
        if not isinstance(item, dict):
            return
        for key in ("dataSource", "dataSourceId"):
            numeric = _numeric_id(item.get(key))
            if numeric is not None:
                found.add(numeric)
        for child in item.values():
            visit(child)

    visit(node)
    return found


def split_saved_canvas(filters, view_sets, other=None):
    """返回拆开后的 filters、view_sets、other。没有可拆的行时原样返回。"""
    document = {"filters": filters, "view_sets": view_sets, "other": other}
    scenes = _scenes(document)
    source_ids = _collect_source_ids(document)
    rows = list(DataSourceAPIModel.objects.filter(id__in=source_ids)) if source_ids else []
    handles_by_id = {}
    for row in rows:
        handle = package_handle_for_row(row)
        if handle:
            handles_by_id[row.id] = handle
    owners: set[tuple[str, str, str]] = set()
    for row in rows:
        handle = handles_by_id.get(row.id)
        if not handle or not isinstance(row.params, list):
            continue
        for param in row.params:
            if not isinstance(param, dict) or param.get("filterType") != "filter":
                continue
            if param.get("type") not in BINDABLE_TYPES or not isinstance(param.get("name"), str):
                continue
            owners.add((handle, param["name"], param["type"]))
    legacy_map: dict[str, list[str]] = {}
    next_filters = filters
    if _looks_like_filters(filters):
        next_filters, mapping = _split_definitions(filters, owners, scenes)
        legacy_map.update(mapping)
    next_view = _rewrite_document(view_sets, legacy_map, handles_by_id, scenes, owners)
    next_other = _rewrite_document(other, legacy_map, handles_by_id, scenes, owners)
    return next_filters, next_view, next_other


def copy_subscription_filter_entries(entries: dict, filters) -> dict:
    """旧筛选 id 上的订阅值复制到拆开后的每一行。快照不要走这里。"""
    if not isinstance(entries, dict):
        return entries
    live_ids = set()
    by_legacy: dict[str, list[str]] = {}
    if isinstance(filters, list):
        for item in filters:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            filter_id = str(item["id"])
            live_ids.add(filter_id)
            parsed = parse_datasource_filter_id(filter_id)
            if parsed:
                by_legacy.setdefault(parsed[1], []).append(filter_id)
    next_entries = {}
    for filter_id, entry in entries.items():
        key = str(filter_id)
        if key in live_ids:
            next_entries[key] = entry
        for target in by_legacy.get(key, []):
            next_entries.setdefault(target, copy.deepcopy(entry))
    return next_entries


def _canvas_filters(resource_type: str, resource_id: int):
    from apps.operation_analysis.models.models import Dashboard, Report, Screen

    if resource_type == "dashboard":
        row = Dashboard.objects.filter(pk=resource_id).first()
        return row.filters if row else None
    if resource_type == "report":
        row = Report.objects.filter(pk=resource_id).first()
        view_sets = row.view_sets if row and isinstance(row.view_sets, dict) else {}
        return view_sets.get("filters")
    if resource_type == "screen":
        row = Screen.objects.filter(pk=resource_id).first()
        view_sets = row.view_sets if row and isinstance(row.view_sets, dict) else {}
        return view_sets.get("filters")
    return None


def split_saved_canvases_and_subscriptions() -> None:
    """拆开四类画布，并把订阅值复制到新行。不改执行快照和渲染快照。"""
    from apps.operation_analysis.models.models import Dashboard, Report, Screen, Topology
    from apps.operation_analysis.models.subscription_models import DashboardReportSubscription

    for model, filters_on_model in (
        (Dashboard, True),
        (Topology, False),
        (Screen, False),
        (Report, False),
    ):
        for row in model.objects.all().iterator():
            current_filters = row.filters if filters_on_model else None
            next_filters, next_view, next_other = split_saved_canvas(
                current_filters if filters_on_model else (row.view_sets or {}).get("filters") if isinstance(row.view_sets, dict) else None,
                row.view_sets,
                row.other,
            )
            changed = next_view != row.view_sets or next_other != row.other
            if filters_on_model and next_filters != row.filters:
                changed = True
            if not changed:
                continue
            row.view_sets = next_view
            if next_other is not None or row.other is not None:
                row.other = next_other
            update_fields = ["view_sets", "other"]
            if filters_on_model:
                row.filters = next_filters
                update_fields.append("filters")
            row.save(update_fields=update_fields)

    for subscription in DashboardReportSubscription.all_objects.all().iterator():
        resource_id = subscription.resource_id or subscription.dashboard_id
        resource_type = subscription.resource_type or "dashboard"
        if resource_id is None:
            continue
        config = subscription.config if isinstance(subscription.config, dict) else {}
        snapshot = config.get("filter_snapshot")
        entries = snapshot.get("entries") if isinstance(snapshot, dict) else None
        legacy_values = config.get("filter_values") if isinstance(config.get("filter_values"), dict) else None
        if not isinstance(entries, dict) and legacy_values is None:
            continue
        filters = _canvas_filters(resource_type, resource_id)
        next_config = dict(config)
        changed = False
        if isinstance(entries, dict):
            copied = copy_subscription_filter_entries(entries, filters)
            if copied != entries:
                next_snapshot = dict(snapshot)
                next_snapshot["entries"] = copied
                next_config["filter_snapshot"] = next_snapshot
                changed = True
        if legacy_values is not None:
            copied_values = copy_subscription_filter_entries(legacy_values, filters)
            if copied_values != legacy_values:
                next_config["filter_values"] = copied_values
                changed = True
        if changed:
            subscription.config = next_config
            subscription.save(update_fields=["config"])
