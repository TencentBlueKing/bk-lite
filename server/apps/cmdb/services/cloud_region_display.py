"""查询期补齐云区域显示名。不写回图库。"""

from apps.cmdb.graph.format_type import parse_cloud_id_value
from apps.core.logger import cmdb_logger as logger

DISPLAY_FIELD_BY_CLOUD_FIELD = {
    "cloud": "cloud_display",
    "cloud_id": "cloud_id_display",
}


def _id_text(value):
    parsed = parse_cloud_id_value(value)
    if parsed is not None:
        return str(parsed)
    text = str(value).strip()
    return text


def _needs_display(instance):
    if not isinstance(instance, dict):
        return False
    for field in DISPLAY_FIELD_BY_CLOUD_FIELD:
        if instance.get(field) not in (None, ""):
            return True
    return False


def load_cloud_region_name_map():
    from apps.rpc.node_mgmt import NodeMgmt

    try:
        rows = NodeMgmt().cloud_region_list() or []
    except Exception as exc:
        logger.warning(
            "event=cloud_region_list_failed failed_stage=load_cloud_region_name_map error_type=%s",
            type(exc).__name__,
        )
        return {}
    result = {}
    for item in rows:
        if not isinstance(item, dict):
            continue
        region_id = item.get("id")
        region_name = item.get("name")
        if region_id in (None, "") or region_name in (None, ""):
            continue
        key = _id_text(region_id)
        if key:
            result[key] = str(region_name)
    return result


def attach_cloud_region_display(instances):
    rows = [item for item in instances or [] if isinstance(item, dict)]
    if not any(_needs_display(item) for item in rows):
        return instances
    name_map = load_cloud_region_name_map()
    for item in rows:
        for field, display_field in DISPLAY_FIELD_BY_CLOUD_FIELD.items():
            raw = item.get(field)
            if raw in (None, ""):
                continue
            key = _id_text(raw)
            if not key:
                continue
            item[display_field] = name_map.get(key, key)
    return instances


def attach_cloud_region_display_to_instance(instance):
    if instance:
        attach_cloud_region_display([instance])
    return instance


def attach_cloud_region_display_to_mapping(mapping):
    if mapping:
        attach_cloud_region_display(list(mapping.values()))
    return mapping
