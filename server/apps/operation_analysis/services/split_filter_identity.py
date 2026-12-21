"""把拆分期间的 ``@ds:<handle>:<key>__<type>`` 筛选身份合回 ``<key>__<type>``。

0046 迁移和画布导入共用这里的纯函数，避免两套口径分叉。
只处理带 ``@ds:`` 前缀的身份；普通数据内容保持不变，重复执行结果不变。
"""

from __future__ import annotations

import copy
from urllib.parse import unquote

FILTER_ID_PREFIX = "@ds:"


def parse_datasource_filter_id(value) -> tuple[str, str] | None:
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


def _legacy_filter_id(value):
    parsed = parse_datasource_filter_id(value)
    return parsed[1] if parsed else value


def _looks_like_filters(value) -> bool:
    return isinstance(value, list) and any(isinstance(item, dict) and item.get("id") and item.get("key") and item.get("type") for item in value)


def _restore_ref_value(value):
    if isinstance(value, list):
        return [_restore_ref_value(item) for item in value]
    if not isinstance(value, dict):
        return value
    if set(value.keys()) == {"ref"} and isinstance(value.get("ref"), str):
        legacy = _legacy_filter_id(value["ref"])
        return value if legacy == value["ref"] else {"ref": legacy}
    return {key: _restore_ref_value(item) for key, item in value.items()}


def restore_split_filters(filters):
    if not isinstance(filters, list):
        return filters
    restored = []
    seen_ids = set()
    for item in filters:
        if not isinstance(item, dict) or not item.get("id"):
            restored.append(item)
            continue
        cloned = copy.deepcopy(item)
        cloned["id"] = _legacy_filter_id(str(item["id"]))
        if isinstance(cloned.get("inputConfig"), dict):
            cloned["inputConfig"] = _restore_ref_value(cloned["inputConfig"])
        if cloned["id"] in seen_ids:
            # 拆开时同一旧筛选被复制成多份；旧写法只保留一份，优先保留先出现的定义。
            continue
        seen_ids.add(cloned["id"])
        restored.append(cloned)
    return restored


def _restore_keyed_map(mapping: dict):
    restored = {}
    for key, value in mapping.items():
        if not parse_datasource_filter_id(key):
            restored[key] = value
    for key, value in mapping.items():
        if not parse_datasource_filter_id(key):
            continue
        legacy_id = _legacy_filter_id(key)
        # 已存在旧写法键时不覆盖，避免覆盖场景筛选等本来就保留的旧身份。
        restored.setdefault(legacy_id, value)
    return restored


def restore_split_filter_document(node):
    if isinstance(node, list):
        return [restore_split_filter_document(item) for item in node]
    if not isinstance(node, dict):
        return node
    restored = {key: restore_split_filter_document(value) for key, value in node.items()}
    if _looks_like_filters(node.get("filters")):
        restored["filters"] = restore_split_filters(node.get("filters"))
    if isinstance(node.get("filterBindings"), dict):
        restored["filterBindings"] = _restore_keyed_map(node["filterBindings"])
    if isinstance(node.get("paramInputs"), dict):
        restored["paramInputs"] = _restore_ref_value(node["paramInputs"])
    if isinstance(node.get("dataSourceParams"), list):
        restored["dataSourceParams"] = _restore_ref_value(node["dataSourceParams"])
    return restored


def restore_subscription_config(config):
    if not isinstance(config, dict):
        return config
    restored = dict(config)
    snapshot = config.get("filter_snapshot")
    entries = snapshot.get("entries") if isinstance(snapshot, dict) else None
    if isinstance(entries, dict):
        restored_entries = _restore_keyed_map(entries)
        if restored_entries != entries:
            next_snapshot = dict(snapshot)
            next_snapshot["entries"] = restored_entries
            restored["filter_snapshot"] = next_snapshot
    legacy_values = config.get("filter_values")
    if isinstance(legacy_values, dict):
        restored_values = _restore_keyed_map(legacy_values)
        if restored_values != legacy_values:
            restored["filter_values"] = restored_values
    return restored


def restore_canvas_import_payload(view_sets, filters, other):
    """导入写库前合回筛选身份。没有 ``@ds:`` 时返回与入参内容相同的结构。"""
    restored_filters = restore_split_filters(filters) if isinstance(filters, list) else filters
    restored_other = restore_split_filter_document(other) if isinstance(other, (dict, list)) else other
    return restore_split_filter_document(view_sets), restored_filters, restored_other
