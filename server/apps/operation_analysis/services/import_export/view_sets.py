from typing import Any

from apps.operation_analysis.constants.import_export import ObjectType
from apps.operation_analysis.services.import_export.datasource_package_identity import rewrite_datasource_bindings
from apps.operation_analysis.services.report_view_sets import normalize_report_view_sets
from apps.operation_analysis.services.split_filter_identity import restore_split_filter_document
from apps.operation_analysis.services.string_param_multiple_migrate import migrate_canvas_view_sets

_SCENE_WIDGET_SURFACES = {
    "networkStatusTopology": {ObjectType.DASHBOARD, ObjectType.SCREEN},
    "application3D": {ObjectType.SCREEN},
    "room3D": {ObjectType.SCREEN},
}


def _validate_scene_widget_surfaces(value: Any, object_type: ObjectType) -> None:
    if isinstance(value, list):
        for item in value:
            _validate_scene_widget_surfaces(item, object_type)
        return
    if not isinstance(value, dict):
        return
    scene_type = value.get("sceneWidgetType") or value.get("chartType")
    if scene_type in _SCENE_WIDGET_SURFACES and object_type not in _SCENE_WIDGET_SURFACES[scene_type]:
        raise ValueError(f"{scene_type} is not supported on {object_type.value}")
    for item in value.values():
        _validate_scene_widget_surfaces(item, object_type)


def _rewrite_datasource_refs(value: Any, key_map: dict[Any, Any]) -> Any:
    return rewrite_datasource_bindings(value, key_map)


def data_variable_datasource_ids(raw: Any) -> set[int]:
    if not isinstance(raw, list):
        return set()
    ids: set[int] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        source_id = item.get("dataSourceId")
        if isinstance(source_id, int) and not isinstance(source_id, bool):
            ids.add(source_id)
    return ids


def rewrite_data_variables(raw: Any, key_map: dict[Any, Any]) -> list:
    if not isinstance(raw, list):
        return []
    rewritten = []
    for item in raw:
        if not isinstance(item, dict):
            rewritten.append(item)
            continue
        cloned = dict(item)
        source_id = cloned.get("dataSourceId")
        if source_id in key_map:
            cloned["dataSourceId"] = key_map[source_id]
        rewritten.append(cloned)
    return rewritten


def _require_positive_int(value: Any, path: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{path} must be a positive integer")
    return value


def _normalize_screen_view_sets(view_sets: Any) -> dict:
    if not isinstance(view_sets, dict):
        raise ValueError("view_sets must be an object")

    viewport = view_sets.get("viewport")
    if not isinstance(viewport, dict):
        raise ValueError("view_sets.viewport must be an object")

    items = view_sets.get("items")
    if not isinstance(items, list):
        raise ValueError("view_sets.items must be a list")

    decorations = view_sets.get("decorations")
    if not isinstance(decorations, dict):
        raise ValueError("view_sets.decorations must be an object")

    normalized_viewport = dict(viewport)
    if "adapter" in viewport and viewport.get("adapter") not in ("fill", "fitWidth", "fitHeight"):
        normalized_viewport["adapter"] = "fill"
    normalized_viewport["width"] = _require_positive_int(
        viewport.get("width"),
        "view_sets.viewport.width",
    )
    normalized_viewport["height"] = _require_positive_int(
        viewport.get("height"),
        "view_sets.viewport.height",
    )
    normalized = {
        "viewport": normalized_viewport,
        "items": list(items),
        "decorations": dict(decorations),
    }
    if "filters" in view_sets:
        filters = view_sets.get("filters")
        normalized["filters"] = filters if isinstance(filters, list) else []
    if isinstance(view_sets.get("dataVariables"), list):
        normalized["dataVariables"] = list(view_sets.get("dataVariables"))

    return normalized


def drop_architecture_rectangle_bindings(view_sets: Any) -> Any:
    """去掉区域自己的 bkBinding。图标绑定和 bkFollowAlert 保留。"""
    if not isinstance(view_sets, dict):
        return view_sets
    views = view_sets.get("views")
    if not isinstance(views, list):
        return view_sets

    next_views = []
    changed = False
    for view in views:
        if not isinstance(view, dict):
            next_views.append(view)
            continue
        rectangles = view.get("rectangles")
        if not isinstance(rectangles, list):
            next_views.append(view)
            continue
        next_rectangles = []
        view_changed = False
        for rectangle in rectangles:
            if isinstance(rectangle, dict) and "bkBinding" in rectangle:
                cleaned = dict(rectangle)
                cleaned.pop("bkBinding", None)
                next_rectangles.append(cleaned)
                view_changed = True
            else:
                next_rectangles.append(rectangle)
        if view_changed:
            changed = True
            copied = dict(view)
            copied["rectangles"] = next_rectangles
            next_views.append(copied)
        else:
            next_views.append(view)

    if not changed:
        return view_sets
    copied_sets = dict(view_sets)
    copied_sets["views"] = next_views
    return copied_sets


def normalize_canvas_view_sets_for_storage(view_sets: Any, object_type: ObjectType) -> list | dict:
    _validate_scene_widget_surfaces(view_sets, object_type)
    # 导入、导出和保存都经过这里。先合回 @ds: 身份，后续 stringList 规范化才按旧 id 改写。
    view_sets = restore_split_filter_document(view_sets)
    if object_type == ObjectType.DASHBOARD:
        base = view_sets if isinstance(view_sets, list) else []
        migrated, _ = migrate_canvas_view_sets(base)
        return migrated if isinstance(migrated, list) else []

    if object_type == ObjectType.TOPOLOGY:
        if not isinstance(view_sets, dict):
            return {"nodes": [], "edges": [], "filters": []}
        nodes = view_sets.get("nodes", [])
        edges = view_sets.get("edges", [])
        filters = view_sets.get("filters", [])
        base = {
            "nodes": nodes if isinstance(nodes, list) else [],
            "edges": edges if isinstance(edges, list) else [],
            "filters": filters if isinstance(filters, list) else [],
        }
        migrated, _ = migrate_canvas_view_sets(base)
        return migrated if isinstance(migrated, dict) else base

    if object_type == ObjectType.ARCHITECTURE:
        if not isinstance(view_sets, dict):
            return {"items": [], "views": []}
        items = view_sets.get("items", [])
        views = view_sets.get("views", [])
        return drop_architecture_rectangle_bindings(
            {
                "items": items if isinstance(items, list) else [],
                "views": views if isinstance(views, list) else [],
            }
        )

    if object_type == ObjectType.SCREEN:
        normalized = _normalize_screen_view_sets(view_sets)
        migrated, _ = migrate_canvas_view_sets(normalized)
        return migrated if isinstance(migrated, dict) else normalized

    if object_type == ObjectType.REPORT:
        normalized = normalize_report_view_sets(view_sets)
        migrated, _ = migrate_canvas_view_sets(normalized)
        return migrated if isinstance(migrated, dict) else normalized

    return view_sets if isinstance(view_sets, (list, dict)) else []


def normalize_canvas_view_sets_for_yaml(view_sets: Any, object_type: ObjectType) -> list | dict:
    normalized = normalize_canvas_view_sets_for_storage(view_sets, object_type)

    if object_type == ObjectType.DASHBOARD:
        return normalized if isinstance(normalized, list) else []

    if isinstance(normalized, dict):
        return normalized

    return {}


def rewrite_canvas_view_sets_refs_for_yaml(view_sets: list | dict, object_type: ObjectType, ds_key_map: dict[int, str]) -> list | dict:
    if object_type == ObjectType.DASHBOARD:
        return _rewrite_datasource_refs(view_sets if isinstance(view_sets, list) else [], ds_key_map)

    if object_type == ObjectType.TOPOLOGY:
        return {
            "nodes": _rewrite_datasource_refs(view_sets.get("nodes", []), ds_key_map),
            "edges": _rewrite_datasource_refs(view_sets.get("edges", []), ds_key_map),
            "filters": _rewrite_datasource_refs(view_sets.get("filters", []) if isinstance(view_sets.get("filters", []), list) else [], ds_key_map),
        }

    if object_type == ObjectType.ARCHITECTURE:
        return {
            "items": _rewrite_datasource_refs(view_sets.get("items", []), ds_key_map),
            "views": _rewrite_datasource_refs(view_sets.get("views", []), ds_key_map),
        }

    if object_type == ObjectType.SCREEN:
        result = {
            "viewport": view_sets.get("viewport", {}) if isinstance(view_sets.get("viewport", {}), dict) else {},
            "items": _rewrite_datasource_refs(view_sets.get("items", []), ds_key_map),
            "decorations": view_sets.get("decorations", {}) if isinstance(view_sets.get("decorations", {}), dict) else {},
        }
        if isinstance(view_sets.get("filters"), list):
            result["filters"] = _rewrite_datasource_refs(view_sets.get("filters", []), ds_key_map)
        if isinstance(view_sets.get("dataVariables"), list):
            result["dataVariables"] = rewrite_data_variables(view_sets.get("dataVariables"), ds_key_map)
        return result

    if object_type == ObjectType.REPORT:
        return {
            "schema_version": view_sets.get("schema_version", 1),
            "filters": _rewrite_datasource_refs(view_sets.get("filters", []) if isinstance(view_sets.get("filters", []), list) else [], ds_key_map),
            "sections": _rewrite_datasource_refs(view_sets.get("sections", []), ds_key_map),
        }

    return _rewrite_datasource_refs(view_sets, ds_key_map)


def rewrite_canvas_view_sets_refs_for_storage(view_sets: list | dict, object_type: ObjectType, datasource_key_to_id: dict[str, int]) -> list | dict:
    if object_type == ObjectType.REPORT:
        if not isinstance(view_sets, dict):
            return normalize_report_view_sets(view_sets)
        rewritten = {
            "schema_version": view_sets.get("schema_version", 1),
            "filters": _rewrite_datasource_refs(
                view_sets.get("filters", []) if isinstance(view_sets.get("filters", []), list) else [], datasource_key_to_id
            ),
            "sections": _rewrite_datasource_refs(view_sets.get("sections", []), datasource_key_to_id),
        }
        return normalize_report_view_sets(rewritten)

    normalized = normalize_canvas_view_sets_for_storage(view_sets, object_type)

    if object_type == ObjectType.DASHBOARD:
        return _rewrite_datasource_refs(normalized, datasource_key_to_id)

    if object_type == ObjectType.TOPOLOGY:
        return {
            "nodes": _rewrite_datasource_refs(normalized.get("nodes", []), datasource_key_to_id),
            "edges": _rewrite_datasource_refs(normalized.get("edges", []), datasource_key_to_id),
            "filters": _rewrite_datasource_refs(
                normalized.get("filters", []) if isinstance(normalized.get("filters", []), list) else [],
                datasource_key_to_id,
            ),
        }

    if object_type == ObjectType.ARCHITECTURE:
        return {
            "items": _rewrite_datasource_refs(normalized.get("items", []), datasource_key_to_id),
            "views": _rewrite_datasource_refs(normalized.get("views", []), datasource_key_to_id),
        }

    if object_type == ObjectType.SCREEN:
        result = {
            "viewport": normalized.get("viewport", {}) if isinstance(normalized.get("viewport", {}), dict) else {},
            "items": _rewrite_datasource_refs(normalized.get("items", []), datasource_key_to_id),
            "decorations": normalized.get("decorations", {}) if isinstance(normalized.get("decorations", {}), dict) else {},
        }
        if isinstance(normalized.get("filters"), list):
            result["filters"] = _rewrite_datasource_refs(normalized.get("filters", []), datasource_key_to_id)
        if isinstance(normalized.get("dataVariables"), list):
            result["dataVariables"] = rewrite_data_variables(
                normalized.get("dataVariables"),
                datasource_key_to_id,
            )
        return result

    return _rewrite_datasource_refs(normalized, datasource_key_to_id)
