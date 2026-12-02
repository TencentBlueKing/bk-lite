"""REST/Excel 转换配置。持久化只保留开关和查询文本。

旧 Python 仅用于识别残留：`enabled` 为真、`script` 去空白后非空、且没有可用查询。
单独留下脚本文本不算启用转换。成功保存查询或关闭开关后不再写入 `script`。
"""

from __future__ import annotations

from typing import Any

from apps.operation_analysis.models.datasource_models import DataSourceAPIModel
from apps.operation_analysis.services.user_messages import oa_message

TRANSFORM_ALLOWED_SOURCE_TYPES = {
    DataSourceAPIModel.SOURCE_TYPE_REST_API,
    DataSourceAPIModel.SOURCE_TYPE_EXCEL,
}

DISABLED_TRANSFORM_CONFIG = {"enabled": False, "query": ""}


class TransformConfigError(ValueError):
    def __init__(self, message: str, *, code: str):
        super().__init__(message)
        self.message = message
        self.code = code


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def is_legacy_enabled_python(config: Any) -> bool:
    """已启用、脚本文本非空、且没有可用查询。脚本单独存在不算启用。"""
    if not isinstance(config, dict) or not config.get("enabled"):
        return False
    return bool(_text(config.get("script")).strip()) and not bool(_text(config.get("query")).strip())


def legacy_python_message() -> str:
    return oa_message(
        "messages.transform_switch_to_query",
        "请改用查询语句。已保存的 Python 转换不再执行。",
    )


def query_required_message() -> str:
    return oa_message("messages.transform_query_required", "请输入查询语句")


def prepare_transform_config(value: Any, source_type: str | None) -> dict[str, Any]:
    """返回可持久化的转换配置。不允许的类型一律关闭；不再接受 Python。"""
    if source_type not in TRANSFORM_ALLOWED_SOURCE_TYPES:
        return dict(DISABLED_TRANSFORM_CONFIG)
    if value in (None, ""):
        return dict(DISABLED_TRANSFORM_CONFIG)
    if not isinstance(value, dict):
        raise TransformConfigError(
            oa_message("messages.transform_config_object", "transform_config 必须为对象"),
            code="transform_config_invalid",
        )

    enabled = bool(value.get("enabled"))
    query = _text(value.get("query"))
    if not enabled:
        return {"enabled": False, "query": query}
    if is_legacy_enabled_python(value):
        raise TransformConfigError(legacy_python_message(), code="transform_legacy_python")
    if not query.strip():
        raise TransformConfigError(query_required_message(), code="transform_query_required")
    return {"enabled": True, "query": query}


def transform_execution_signature(config: Any) -> tuple[bool, str, bool]:
    """比较已保存配置是否需要重算 Excel。不把脚本文本本身当作查询。"""
    if not isinstance(config, dict):
        return (False, "", False)
    query = _text(config.get("query"))
    return (bool(config.get("enabled")), query, is_legacy_enabled_python(config))
