"""实例列表按模型属性排序。只接受时间、数字、布尔、字符串。"""

from dataclasses import dataclass

from apps.cmdb.display_field.cache import ExcludeFieldsCache
from apps.cmdb.graph.validators import CQLValidator
from apps.core.exceptions.base_app_exception import BaseAppException, ValidationAppException

SORTABLE_ATTR_TYPES = frozenset({"int", "float", "time", "bool", "str"})


@dataclass(frozen=True)
class SortableOrder:
    field: str
    attr_type: str
    direction: str
    clause: str


def build_attr_order_clause(field: str, attr_type: str, direction: str) -> str:
    """生成排序子句。数字、时间和字符串的空值固定在最后，布尔空值按 false 排。同值再按内部 ID 稳定分页。"""
    validated_field = CQLValidator.validate_field(field)
    validated_direction = CQLValidator.validate_order_type(direction)
    if attr_type in {"int", "float"}:
        value = f"toFloat(n.{validated_field})"
        blank = f"{value} IS NULL"
    elif attr_type == "time":
        blank = f"(n.{validated_field} IS NULL OR n.{validated_field} = '')"
        value = f"CASE WHEN {blank} THEN NULL ELSE n.{validated_field} END"
    elif attr_type == "bool":
        # 列表把空值显示成 NO，排序也按 false 处理，否则升降序看起来一样。
        value = f"CASE WHEN n.{validated_field} IS NULL THEN false ELSE n.{validated_field} END"
        return f" ORDER BY {value} {validated_direction}, ID(n) ASC"
    elif attr_type == "str":
        # 声明为字符串的字段里会混入数字。先转成文本，空串和空值一起沉底。
        text = f"toString(n.{validated_field})"
        blank = f"(n.{validated_field} IS NULL OR {text} = '')"
        value = f"CASE WHEN {blank} THEN NULL ELSE {text} END"
    else:
        raise ValidationAppException("仅支持按时间、数字、布尔、字符串字段排序")
    return f" ORDER BY {blank} ASC, {value} {validated_direction}, ID(n) ASC"


def list_order_args(model_id: str, order: str) -> tuple[str, str | None]:
    """空排序保持原样。有排序时只接受时间、数字、布尔、字符串，并返回图查询子句。"""
    if not order:
        return "", None
    return "", require_sortable_order(model_id, order).clause


def require_sortable_order(model_id: str, order: str) -> SortableOrder:
    """按模型属性定义解析排序字段。类型不符或字段不存在时拒绝。"""
    if not order:
        raise ValidationAppException("排序字段不能为空")
    descending = order.startswith("-")
    raw_field = order[1:] if descending else order
    try:
        field = CQLValidator.validate_field(raw_field)
    except BaseAppException as exc:
        raise ValidationAppException("排序字段不合法") from exc
    attrs = ExcludeFieldsCache.get_model_attrs(model_id) or []
    attr = next((item for item in attrs if item.get("attr_id") == field), None)
    attr_type = str((attr or {}).get("attr_type") or "")
    if attr_type not in SORTABLE_ATTR_TYPES:
        raise ValidationAppException("仅支持按时间、数字、布尔、字符串字段排序")
    direction = "DESC" if descending else "ASC"
    return SortableOrder(
        field=field,
        attr_type=attr_type,
        direction=direction,
        clause=build_attr_order_clause(field, attr_type, direction),
    )
