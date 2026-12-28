"""数据源新增能力清单。

类型、必填项和确认规则与 dashboard_datasource_acquisition 使用同一份判断。
查阅只返回字段名和流程限制，不返回凭据、连接配置或已保存源的敏感值。
"""

from __future__ import annotations

from apps.operation_analysis.services.dashboard_datasource_acquisition import (
    origin_create_fields,
    origin_identity_fields,
    origin_optional_auth_fields,
    origin_source_types,
)

_CATEGORIES = ("types", "mysql", "postgresql", "rest_api", "elasticsearch", "prometheus", "nats", "excel", "confirm")

CAPABILITY_INDEX = (
    "数据源类型用 mysql、postgresql、rest_api、elasticsearch、prometheus、nats 或 excel。"
    "缺地址、端口、查询或凭据时只问缺的内容，端口不要默认。"
    "先预览再确认保存。凭据不回显。不新建命名空间，不修改内置数据源。"
    "要写某一类时调用 describe_datasource_capability，category 用 types、mysql、postgresql、rest_api、elasticsearch、prometheus、nats、excel 或 confirm。"
)


def capability_index() -> str:
    return CAPABILITY_INDEX


def _type_detail(source_type: str) -> dict:
    identity = origin_identity_fields(source_type)
    create = origin_create_fields(source_type)
    optional_auth = origin_optional_auth_fields(source_type)
    notes = {
        "mysql": "地址写成 host:port/database。同一地址只一条连接。查询写在 queries[].sql。",
        "postgresql": "地址写成 host:port/database。同一地址只一条连接。查询写在 queries[].sql。",
        "rest_api": "address 是接口根地址。查询写在 queries[].path。用户名和密码只在使用基础认证时需要。",
        "elasticsearch": "address 是服务地址。需要 index，查询写在 queries[].body。",
        "prometheus": "address 是服务地址。查询、时间范围和步长写在组件参数上，同一地址复用已有 Prometheus 数据源。",
        "nats": "不新建命名空间，只能挂已有命名空间。查询写在 queries[].rest_api。",
        "excel": "对话里的文件到不了 Excel 数据源，请在数据源设置中上传。没有文件不要新增。",
    }
    fields = list(dict.fromkeys([*identity, *create, *optional_auth]))
    sensitive = [name for name in fields if name in {"password", "api_key"}]
    return {
        "sourceType": source_type,
        "fields": fields,
        "required": {"identity": identity, "create": create},
        "optional": optional_auth,
        "sensitiveFields": sensitive,
        "note": notes[source_type] + " 查阅结果只列字段名，不返回任何凭据值。",
    }


def _types_detail() -> dict:
    return {
        "fields": ["source_type", "address", "queries"],
        "values": {"source_type": list(origin_source_types())},
        "note": "queries 里写 widget_key 和 sql、body、path、query、time_range、step、rest_api、fields。独立新增数据源不要靠 widget_key 去改画布。",
    }


def _confirm_detail() -> dict:
    return {
        "fields": ["action", "preview"],
        "values": {"action": ["ask", "offer", "choose", "disclose", "confirm", "saved", "cancelled", "save_failed"]},
        "note": ("是否新建以用户原话为准。用户同意、必填项也齐了，再展示将保存的内容，确认后才保存。" "确认不能代替是否新增。同一句不能既计划又保存。" "凭据不回显明文。不要修改内置数据源。重试复用已保存编号。"),
    }


def capability_detail(category: str) -> dict:
    """按调用方给出的类别返回字段和合法值。不读取用户原话，也不返回凭据。"""
    name = category.strip() if isinstance(category, str) else ""
    if name == "types":
        body = _types_detail()
    elif name == "confirm":
        body = _confirm_detail()
    elif name in origin_source_types():
        body = _type_detail(name)
    else:
        return {"ok": False, "reason": "unknown-category", "categories": list(_CATEGORIES)}
    return {"ok": True, "category": name, **body}
