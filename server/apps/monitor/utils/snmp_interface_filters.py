"""SNMP 采集配置中的接口维度过滤规范化。"""

from __future__ import annotations

import re
from copy import deepcopy
from typing import Any

from apps.core.exceptions.base_app_exception import ValidationAppException
from apps.monitor.constants.snmp_interface import (
    FIELD_IFDESCR_EXCLUDE,
    FIELD_IFDESCR_INCLUDE,
    FIELD_IFTYPE_EXCLUDE,
    FIELD_IFTYPE_INCLUDE,
)

PUBLIC_IFMIB_TABLE_OIDS = frozenset(
    {
        "1.3.6.1.2.1.2.2",
        "1.3.6.1.2.1.31.1.1",
        "IF-MIB::ifTable",
        "IF-MIB::ifXTable",
    }
)
PUBLIC_IFDESCR_OIDS = frozenset({"1.3.6.1.2.1.2.2.1.2", "1.3.6.1.2.1.31.1.1.1.1", "IF-MIB::ifDescr"})

_IFTYPE_LABELED_RE = re.compile(r"^(\d+)\s+-\s+.+$")
_INTERFACE_FILTER_KEYS = ("tagpass", "tagdrop", "tagexclude")
_SNMP_INPUT_PAYLOAD_KEYS = frozenset({"field", "table", *_INTERFACE_FILTER_KEYS})
# 同步连接参数和采集间隔。编辑表单只绑 snmp[0]，拆分后的 IF-MIB input 必须跟上间隔。
# name_override 仍按 input 保留，避免把厂商块的覆盖名写到接口块。
_SHARED_SNMP_CONNECTION_KEYS = frozenset(
    {
        "agents",
        "interval",
        "version",
        "community",
        "timeout",
        "retries",
        "sec_name",
        "sec_level",
        "auth_protocol",
        "auth_password",
        "priv_protocol",
        "priv_password",
        "tags",
        "agent_host_tag",
    }
)

_MSG_IFTYPE_MUTEX = {
    "zh": "排除与仅采集的接口类型不能同时配置，请先清空其中一侧",
    "en": "Excluded and included interface types cannot be set together. Clear one side first",
}
_MSG_IFDESCR_MUTEX = {
    "zh": "排除与仅采集的接口名称不能同时配置，请先清空其中一侧",
    "en": "Excluded and included interface names cannot be set together. Clear one side first",
}
_MSG_IFTYPE_INVALID = {
    "zh": "ifType 只能填写数字或“数字 - 名称”格式，非法值：{values}",
    "en": "ifType accepts only numbers or 'number - name'; invalid values: {values}",
}


def _is_english_locale() -> bool:
    try:
        from django.utils.translation import get_language

        lang = (get_language() or "").lower().replace("_", "-")
    except Exception:
        return False
    return lang.startswith("en")


def _mutex_message(messages: dict[str, str]) -> str:
    return messages["en"] if _is_english_locale() else messages["zh"]


def normalize_filter_list(value) -> list[str]:
    """规范化黑白名单字段为去空白字符串列表；空输入返回 []。"""
    if value is None or value is False:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [part.strip() for part in str(value).split(",") if part.strip()]


def normalize_iftype_list(value) -> list[str]:
    """ifType 仅保留数字；兼容「24 - Loopback」展示格式，丢弃非法项。"""
    values: list[str] = []
    seen: set[str] = set()
    for item in normalize_filter_list(value):
        if item.isdigit():
            parsed = item
        else:
            match = _IFTYPE_LABELED_RE.match(item)
            if not match:
                continue
            parsed = match.group(1)
        if parsed not in seen:
            seen.add(parsed)
            values.append(parsed)
    return values


def _assert_valid_iftype_input(value) -> None:
    invalid = [
        item
        for item in normalize_filter_list(value)
        if not item.isdigit() and _IFTYPE_LABELED_RE.match(item) is None
    ]
    if invalid:
        message = _mutex_message(_MSG_IFTYPE_INVALID).format(values=", ".join(invalid))
        raise ValidationAppException(message)


def _prune_table_key(config: dict, table_name: str, key: str, values: list[str]) -> None:
    table = config.get(table_name)
    if values:
        if not isinstance(table, dict):
            table = {}
            config[table_name] = table
        table[key] = values
        return
    if not isinstance(table, dict):
        return
    table.pop(key, None)
    if not table:
        config.pop(table_name, None)


def assert_snmp_interface_filter_mutex(
    *,
    iftype_include: list[str] | None = None,
    iftype_exclude: list[str] | None = None,
    ifdescr_include: list[str] | None = None,
    ifdescr_exclude: list[str] | None = None,
) -> None:
    """黑白名单互斥：同一维度两侧不能同时有值。"""
    iftype_include_values = normalize_iftype_list(iftype_include)
    iftype_exclude_values = normalize_iftype_list(iftype_exclude)
    if iftype_include_values and iftype_exclude_values:
        raise ValidationAppException(_mutex_message(_MSG_IFTYPE_MUTEX))

    ifdescr_include_values = normalize_filter_list(ifdescr_include)
    ifdescr_exclude_values = normalize_filter_list(ifdescr_exclude)
    if ifdescr_include_values and ifdescr_exclude_values:
        raise ValidationAppException(_mutex_message(_MSG_IFDESCR_MUTEX))


def assert_snmp_interface_filter_mutex_from_values(values: dict | None) -> None:
    """从创建/编辑表单字段校验黑白名单互斥；顺带规范化 ifType 为数字。"""
    values = values or {}
    for field in (FIELD_IFTYPE_INCLUDE, FIELD_IFTYPE_EXCLUDE):
        if field in values:
            _assert_valid_iftype_input(values.get(field))
            values[field] = normalize_iftype_list(values.get(field))
    assert_snmp_interface_filter_mutex(**{field: values.get(field) for field in FILTER_BINDINGS})


# 保持原来的写入顺序，TOML 序列化依赖该顺序。
FILTER_BINDINGS = {
    FIELD_IFTYPE_INCLUDE: ("tagpass", "ifType", normalize_iftype_list),
    FIELD_IFDESCR_INCLUDE: ("tagpass", "ifDescr", normalize_filter_list),
    FIELD_IFTYPE_EXCLUDE: ("tagdrop", "ifType", normalize_iftype_list),
    FIELD_IFDESCR_EXCLUDE: ("tagdrop", "ifDescr", normalize_filter_list),
}


def interface_filter_template_vars(content: dict | None) -> dict[str, list[str]]:
    """从已落盘 TOML 的过滤 owner 反解模板变量。拆分后白名单在 snmp[1]。"""
    owner = select_interface_filter_owner(snmp_input_configs(content))
    if not isinstance(owner, dict):
        return {}
    restored: dict[str, list[str]] = {}
    for field, (table, key, normalize) in FILTER_BINDINGS.items():
        current = owner.get(table)
        raw = current.get(key) if isinstance(current, dict) else None
        values = normalize(raw)
        if values:
            restored[field] = values
    return restored


def interface_filter_updates(values: dict, config: dict | None = None) -> list[tuple[str, str, list[str]]]:
    """渲染只合并显式提交的键。编辑时用原配置补齐缺项，显式空值仍表示清除。"""
    normalized = {}
    updates = []
    for field, (table, key, normalize) in FILTER_BINDINGS.items():
        if field in values:
            raw = values.get(field)
        elif config is not None:
            current = config.get(table)
            raw = current.get(key) if isinstance(current, dict) else None
        else:
            continue
        normalized[field] = normalize(raw)
        updates.append((table, key, normalized[field]))
    assert_snmp_interface_filter_mutex(**normalized)
    return updates


def normalize_snmp_interface_filter_config(content: dict | None, form_values: dict | None = None) -> dict | None:
    """规范化 child content 中的 tagpass/tagdrop，空规则删除键。

    form_values 可选：来自编辑表单的原始字段，优先于 content 内已有值。
    """
    if not isinstance(content, dict):
        return content
    config = content.get("config")
    if not isinstance(config, dict):
        return content

    for table, key, values in interface_filter_updates(form_values or {}, config):
        _prune_table_key(config, table, key, values)

    if "tagexclude" not in config:
        config["tagexclude"] = ["ifType"]
    return sync_snmp_interface_split_inputs(content)


def snmp_input_configs(content: dict | None) -> list[dict]:
    document = content.get("_toml_document") if isinstance(content, dict) else None
    if isinstance(document, dict):
        inputs = document.get("inputs")
        snmp_inputs = inputs.get("snmp") if isinstance(inputs, dict) else None
        if isinstance(snmp_inputs, list):
            return [item for item in snmp_inputs if isinstance(item, dict)]
        if isinstance(snmp_inputs, dict):
            return [snmp_inputs]
    config = content.get("config") if isinstance(content, dict) else None
    return [config] if isinstance(config, dict) else []


def is_public_ifmib_table(table: dict[str, Any]) -> bool:
    """只按标准表/字段 OID 识别公共 IF-MIB，名称本身不构成身份。"""
    table_oid = table.get("oid")
    if table_oid in PUBLIC_IFMIB_TABLE_OIDS:
        return True
    if table_oid not in (None, "") or table.get("name") != "interface":
        return False
    fields = table.get("field")
    return isinstance(fields, list) and any(
        isinstance(field, dict) and field.get("name") == "ifDescr" and field.get("oid") in PUBLIC_IFDESCR_OIDS
        for field in fields
    )


def has_public_ifmib_table(config: dict) -> bool:
    tables = config.get("table")
    return isinstance(tables, list) and any(isinstance(table, dict) and is_public_ifmib_table(table) for table in tables)


def select_interface_filter_owner(inputs: list[dict]) -> dict | None:
    """同优先级保留第一个公共接口 input，写回和模板合并需选中同一个。"""
    return max(
        (item for item in inputs if isinstance(item, dict) and has_public_ifmib_table(item)),
        key=lambda item: ("tagpass" in item or "tagdrop" in item, "tagexclude" in item),
        default=None,
    )


def _copy_filters(source: dict, target: dict) -> None:
    for key in _INTERFACE_FILTER_KEYS:
        if key in source:
            target[key] = deepcopy(source[key])
        else:
            target.pop(key, None)


def _strip_duplicate_filters(config: dict) -> None:
    # 旧配置的重复公共表会绕过白名单。厂商表及其他字段原样保留。
    for key in _INTERFACE_FILTER_KEYS:
        config.pop(key, None)
    tables = config.get("table")
    if isinstance(tables, list):
        remaining = [table for table in tables if not (isinstance(table, dict) and is_public_ifmib_table(table))]
        if remaining != tables:
            config["table"] = remaining


def expose_snmp_interface_filters_for_edit(content: dict | None) -> dict | None:
    """表单只绑定 content.config；把承载公共 IF-MIB 的 snmp input 上的过滤投影回去显。

    必须投影到 config 的副本：content.config 常与 _toml_document.inputs.snmp[0] 是同一对象，
    就地写入会污染 snmp[0]，导致后续 owner 选举翻转到无过滤的 public 副本。
    """
    if not isinstance(content, dict):
        return content
    config = content.get("config")
    if not isinstance(config, dict):
        return content
    owner = select_interface_filter_owner(snmp_input_configs(content))
    if owner is None or owner is config:
        return content
    projected = deepcopy(config)
    _copy_filters(owner, projected)
    content["config"] = projected
    return content


def sync_snmp_interface_split_inputs(content: dict | None) -> dict | None:
    """tagpass 隔离后过滤真正落在 snmp[1]；把表单对 config 的修改写回接口 input，并同步 agents 等连接参数。

    ConfigFormat.json_to_toml 始终用 content.config 覆盖 snmp[0]。前端编辑会浅拷贝
    config，使其不再是 document 里的同一对象；若公共表在 snmp[0]，必须把过滤留在
    config 上，否则写回会丢掉刚同步到 owner 的 tagpass/tagdrop。
    """
    if not isinstance(content, dict):
        return content
    config = content.get("config")
    if not isinstance(config, dict):
        return content
    snmp_inputs = snmp_input_configs(content)
    owner = select_interface_filter_owner(snmp_inputs)
    if len(snmp_inputs) <= 1 or owner is None:
        return content
    _copy_filters(config, owner)

    shared = {
        key: deepcopy(value)
        for key, value in config.items()
        if key in _SHARED_SNMP_CONNECTION_KEYS
    }
    for snmp_input in snmp_inputs:
        for key, value in shared.items():
            snmp_input[key] = deepcopy(value)
        if snmp_input is not owner:
            _strip_duplicate_filters(snmp_input)

    # config 可能为独立的表单副本，序列化时将覆盖第一个 input。
    if owner is snmp_inputs[0]:
        _copy_filters(owner, config)
    else:
        _strip_duplicate_filters(config)
    return content
