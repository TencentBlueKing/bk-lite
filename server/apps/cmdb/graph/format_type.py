import os
import re

_NODE_ALIAS = re.compile(r"\bn\b")


def apply_node_alias(expression: str, alias: str = "n") -> str:
    """把条件里的节点别名 n 换成调用方指定的别名。默认 n 时原样返回。"""
    if not expression or alias == "n":
        return expression
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", alias):
        from apps.core.exceptions.base_app_exception import BaseAppException

        raise BaseAppException("无效的查询别名")
    return _NODE_ALIAS.sub(alias, expression)


def format_bool(param):
    field = param["field"]
    value = param["value"]
    # 列表把缺省画成 NO。查否时要带上未写入的属性，否则手工实例被滤成空。
    if value is False:
        return f"(n.{field} = {value} OR n.{field} IS NULL)"
    return f"n.{field} = {value}"


def format_time(param):
    field = param["field"]
    start = param["start"]
    end = param["end"]
    return f"n.{field} >= '{start}' AND n.{field} <= '{end}'"


CLOUD_ID_FIELDS = frozenset({"cloud", "cloud_id"})


def parse_cloud_id_value(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        text = value.strip()
        if text.lstrip("-").isdigit():
            return int(text)
    return None


def coerce_cloud_id_properties(properties):
    if not isinstance(properties, dict):
        return properties
    result = None
    for field in CLOUD_ID_FIELDS:
        if field not in properties:
            continue
        parsed = parse_cloud_id_value(properties[field])
        if parsed is None or properties[field] == parsed:
            continue
        if result is None:
            result = dict(properties)
        result[field] = parsed
    return properties if result is None else result


def attr_values_equal(attr, left, right):
    if attr in CLOUD_ID_FIELDS:
        left_parsed = parse_cloud_id_value(left)
        right_parsed = parse_cloud_id_value(right)
        if left_parsed is not None and right_parsed is not None:
            return left_parsed == right_parsed
    return left == right


def format_cloud_id_eq(param):
    field = param["field"]
    parsed = parse_cloud_id_value(param["value"])
    if parsed is None:
        value = param["value"]
        return f"n.{field} = '{value}'"
    return f"(n.{field} = {parsed} OR n.{field} = '{parsed}')"


def format_cloud_id_eq_params(param, collector):
    from apps.cmdb.graph.validators import CQLValidator

    field = CQLValidator.validate_field(param["field"])
    parsed = parse_cloud_id_value(param["value"])
    if parsed is None:
        param_name = collector.add_param("" if param.get("value") is None else str(param["value"]), prefix="str")
        return f"n.{field} = {param_name}"
    int_name = collector.add_param(parsed, prefix="int")
    str_name = collector.add_param(str(parsed), prefix="str")
    return f"(n.{field} = {int_name} OR n.{field} = {str_name})"


def format_str_eq(param):
    if param.get("field") in CLOUD_ID_FIELDS:
        return format_cloud_id_eq(param)
    field = param["field"]
    value = param["value"]
    return f"n.{field} = '{value}'"


def format_str_neq(param):
    field = param["field"]
    value = param["value"]
    return f"n.{field} <> '{value}'"


def format_str_gt(param):
    from apps.cmdb.graph.validators import CQLValidator

    field = CQLValidator.validate_field(param["field"])
    value = str(param["value"]).replace("\\", "\\\\").replace("'", "\\'")
    return f"n.{field} > '{value}'"


# neo4j
def format_str_contains(param):
    field = param["field"]
    value = param["value"]
    return f"n.{field} =~ '.*{value}.*'"


def format_str_like(param):
    """str*: {"field": "name", "type": "str*", "value": "host"} -> "n.name contains 'host'" """
    field = param["field"]
    value = param["value"]
    return f"n.{field} contains '{value}'"


def format_str_not_like(param):
    field = param["field"]
    value = param["value"]
    return f"NOT (n.{field} contains '{value}')"


def format_time_before(param):
    field = param["field"]
    return f"n.{field} < '{param['value']}'"


def format_time_after(param):
    field = param["field"]
    return f"n.{field} > '{param['value']}'"


def format_empty(param):
    field = param["field"]
    return f"(n.{field} IS NULL OR n.{field} = '' OR n.{field} = [])"


def format_not_empty(param):
    return f"NOT {format_empty(param)}"


def format_str_in(param):
    field = param["field"]
    value = param["value"]
    return f"n.{field} IN {value}"


def format_user_in(param):
    field = param["field"]
    value = param["value"]
    return f"n.{field} IN {value}"


def format_int_eq(param):
    if param.get("field") in CLOUD_ID_FIELDS:
        return format_cloud_id_eq(param)
    field = param["field"]
    value = param["value"]
    return f"n.{field} = {value}"


def format_int_gt(param):
    field = param["field"]
    value = param["value"]
    return f"n.{field} > {value}"


def format_int_gte(param):
    field = param["field"]
    value = param["value"]
    return f"n.{field} >= {value}"


def format_int_lt(param):
    field = param["field"]
    value = param["value"]
    return f"n.{field} < {value}"


def format_int_lte(param):
    field = param["field"]
    value = param["value"]
    return f"n.{field} <= {value}"


def format_int_neq(param):
    field = param["field"]
    value = param["value"]
    return f"n.{field} <> {value}"


def format_int_in(param):
    field = param["field"]
    value = param["value"]
    return f"n.{field} IN {value}"


def format_list_in(param):
    """
    list[]类型查询条件格式化

    标准 Cypher 列表子集检查：查询列表中的所有元素都必须在字段数组中。
    使用 ALL(x IN query_list WHERE x IN n.field) 语义（AND 关系）。

    示例：查询 [2,5]，字段 [2,5,4] → 2在且5在 → 匹配成功
    """
    field = param["field"]
    value = param["value"]  # value 是列表，如 [2, 5]

    if not value or not isinstance(value, list):
        return "false"

    # 展开为多个 IN 检查并用 AND 连接
    # [2,5] -> (2 IN n.field AND 5 IN n.field)
    conditions = [f"{v} IN n.{field}" for v in value]
    return f"({' AND '.join(conditions)})"


def format_list_any(param):
    field = param["field"]
    value = param["value"]

    if not value or not isinstance(value, list):
        return "false"

    conditions = [f"{v} IN n.{field}" for v in value]
    return f"({' OR '.join(conditions)})"


def format_list_none(param):
    field = param["field"]
    value = param["value"]
    if not value or not isinstance(value, list):
        return "true"
    conditions = [f"NOT ({repr(v)} IN n.{field})" for v in value]
    return f"({' AND '.join(conditions)})"


def compile_tag_exact_match_query(field: str, selected_values: list[str]) -> list[dict]:
    if not selected_values:
        return []
    return [
        {
            "field": field,
            "type": "list_any[]",
            "value": [str(item) for item in selected_values if str(item).strip()],
            "accurate": True,
        }
    ]


def id_in(param):
    value = param["value"]
    return f"id(n) IN {value}"


def id_eq(param):
    value = param["value"]
    return f"id(n) = {value}"


def format_id_eq(param):
    """id=: {"field": "id", "type": "id=", "value": 115} -> "ID(n) = 115" """
    value = param["value"]
    return f"ID(n) = {value}"


def format_id_gt(param):
    value = param["value"]
    return f"ID(n) > {value}"


def format_id_in(param):
    """id[]: {"field": "id", "type": "id[]", "value": [115,116]} -> "ID(n) IN [115,116]" """
    value = param["value"]
    return f"ID(n) IN {value}"


# 映射参数类型和对应的转换函数
FORMAT_TYPE = {
    "bool": format_bool,
    "time": format_time,
    "str=": format_str_eq,
    "str<>": format_str_neq,
    "str>": format_str_gt,
    "str*": format_str_like,  # 修改为使用contains
    "str!*": format_str_not_like,
    "time<": format_time_before,
    "time>": format_time_after,
    "empty": format_empty,
    "not_empty": format_not_empty,
    "str[]": format_str_in,
    "user[]": format_user_in,
    "int=": format_int_eq,
    "int>": format_int_gt,
    "int>=": format_int_gte,
    "int<": format_int_lt,
    "int<=": format_int_lte,
    "int<>": format_int_neq,
    "int[]": format_int_in,
    "id=": format_id_eq,  # 修改为使用ID()函数
    "id>": format_id_gt,
    "id[]": format_id_in,  # 修改为使用ID()函数
    "list[]": format_list_in,
    "list_any[]": format_list_any,
    "list_none[]": format_list_none,
}


# ===== 参数化查询支持 =====


class ParameterCollector:
    """参数收集器 - 用于收集查询参数"""

    def __init__(self):
        self.params = {}
        self._counter = 0

    def add_param(self, value, prefix="p"):
        """添加参数并返回参数名"""
        self._counter += 1
        param_name = f"{prefix}{self._counter}"
        self.params[param_name] = value
        return f"${param_name}"

    def get_params(self):
        """获取所有参数"""
        return self.params

    def reset(self):
        """重置收集器"""
        self.params = {}
        self._counter = 0


def format_bool_params(param, collector):
    """参数化版本：bool类型。false 同时匹配未写入的属性。"""
    from apps.cmdb.graph.validators import CQLValidator

    field = CQLValidator.validate_field(param["field"])
    value = param["value"]
    param_name = collector.add_param(value, prefix="bool")
    if value is False:
        return f"(n.{field} = {param_name} OR n.{field} IS NULL)"
    return f"n.{field} = {param_name}"


def format_time_params(param, collector):
    """参数化版本：time类型"""
    from apps.cmdb.graph.validators import CQLValidator

    field = CQLValidator.validate_field(param["field"])
    start = param["start"]
    end = param["end"]
    start_param = collector.add_param(start, prefix="time_start")
    end_param = collector.add_param(end, prefix="time_end")
    return f"n.{field} >= {start_param} AND n.{field} <= {end_param}"


def format_str_eq_params(param, collector):
    """参数化版本：str="""
    if param.get("field") in CLOUD_ID_FIELDS:
        return format_cloud_id_eq_params(param, collector)
    from apps.cmdb.graph.validators import CQLValidator

    field = CQLValidator.validate_field(param["field"])
    value = param["value"]
    param_name = collector.add_param(value, prefix="str")
    return f"n.{field} = {param_name}"


def format_str_gt_params(param, collector):
    from apps.cmdb.graph.validators import CQLValidator

    field = CQLValidator.validate_field(param["field"])
    param_name = collector.add_param(param["value"], prefix="str_cursor")
    return f"n.{field} > {param_name}"


def format_str_neq_params(param, collector):
    """参数化版本：str<>"""
    from apps.cmdb.graph.validators import CQLValidator

    field = CQLValidator.validate_field(param["field"])
    value = param["value"]
    param_name = collector.add_param(value, prefix="str")
    return f"n.{field} <> {param_name}"


def format_str_not_like_params(param, collector):
    return f"NOT ({format_str_like_params(param, collector)})"


def format_time_before_params(param, collector):
    from apps.cmdb.graph.validators import CQLValidator

    field = CQLValidator.validate_field(param["field"])
    param_name = collector.add_param(param["value"], prefix="time")
    return f"n.{field} < {param_name}"


def format_time_after_params(param, collector):
    from apps.cmdb.graph.validators import CQLValidator

    field = CQLValidator.validate_field(param["field"])
    param_name = collector.add_param(param["value"], prefix="time")
    return f"n.{field} > {param_name}"


def format_empty_params(param, _collector):
    from apps.cmdb.graph.validators import CQLValidator

    field = CQLValidator.validate_field(param["field"])
    return f"(n.{field} IS NULL OR n.{field} = '' OR n.{field} = [])"


def format_not_empty_params(param, collector):
    return f"NOT {format_empty_params(param, collector)}"


def format_str_like_params(param, collector):
    """
    参数化版本：str* (使用CONTAINS)

    支持 case_sensitive 参数控制是否区分大小写：
    - case_sensitive=True (默认): n.field CONTAINS $param
    - case_sensitive=False: toLower(n.field) CONTAINS toLower($param)
    """
    from apps.cmdb.graph.validators import CQLValidator

    field = CQLValidator.validate_field(param["field"])
    value = param["value"]
    case_sensitive = param.get("case_sensitive", True)

    param_name = collector.add_param(value, prefix="str")

    if case_sensitive:
        return f"n.{field} CONTAINS {param_name}"
    else:
        return f"toLower(n.{field}) CONTAINS toLower({param_name})"


def format_str_in_params(param, collector):
    """参数化版本：str[]"""
    from apps.cmdb.graph.validators import CQLValidator

    field = CQLValidator.validate_field(param["field"])
    value = param["value"]
    param_name = collector.add_param(value, prefix="str_list")
    return f"n.{field} IN {param_name}"


def format_user_in_params(param, collector):
    """参数化版本：user[]"""
    from apps.cmdb.graph.validators import CQLValidator

    field = CQLValidator.validate_field(param["field"])
    value = param["value"]
    param_name = collector.add_param(value, prefix="user_list")
    return f"n.{field} IN {param_name}"


def format_int_eq_params(param, collector):
    """参数化版本：int="""
    if param.get("field") in CLOUD_ID_FIELDS:
        return format_cloud_id_eq_params(param, collector)
    from apps.cmdb.graph.validators import CQLValidator

    field = CQLValidator.validate_field(param["field"])
    value = param["value"]
    param_name = collector.add_param(value, prefix="int")
    return f"n.{field} = {param_name}"


def format_int_gt_params(param, collector):
    """参数化版本：int>"""
    from apps.cmdb.graph.validators import CQLValidator

    field = CQLValidator.validate_field(param["field"])
    value = param["value"]
    param_name = collector.add_param(value, prefix="int")
    return f"n.{field} > {param_name}"


def format_int_gte_params(param, collector):
    """参数化版本：int>="""
    from apps.cmdb.graph.validators import CQLValidator

    field = CQLValidator.validate_field(param["field"])
    value = param["value"]
    param_name = collector.add_param(value, prefix="int")
    return f"n.{field} >= {param_name}"


def format_int_lt_params(param, collector):
    """参数化版本：int<"""
    from apps.cmdb.graph.validators import CQLValidator

    field = CQLValidator.validate_field(param["field"])
    value = param["value"]
    param_name = collector.add_param(value, prefix="int")
    return f"n.{field} < {param_name}"


def format_int_lte_params(param, collector):
    """参数化版本：int<="""
    from apps.cmdb.graph.validators import CQLValidator

    field = CQLValidator.validate_field(param["field"])
    value = param["value"]
    param_name = collector.add_param(value, prefix="int")
    return f"n.{field} <= {param_name}"


def format_int_neq_params(param, collector):
    """参数化版本：int<>"""
    from apps.cmdb.graph.validators import CQLValidator

    field = CQLValidator.validate_field(param["field"])
    value = param["value"]
    param_name = collector.add_param(value, prefix="int")
    return f"n.{field} <> {param_name}"


def format_int_in_params(param, collector):
    """参数化版本：int[]"""
    from apps.cmdb.graph.validators import CQLValidator

    field = CQLValidator.validate_field(param["field"])
    value = param["value"]
    param_name = collector.add_param(value, prefix="int_list")
    return f"n.{field} IN {param_name}"


def format_id_eq_params(param, collector):
    """参数化版本：id="""
    from apps.cmdb.graph.validators import CQLValidator

    value = CQLValidator.validate_id(param["value"])
    param_name = collector.add_param(value, prefix="id")
    return f"ID(n) = {param_name}"


def format_id_gt_params(param, collector):
    """参数化版本：图节点 ID 游标。"""
    from apps.cmdb.graph.validators import CQLValidator

    value = CQLValidator.validate_id(param["value"])
    param_name = collector.add_param(value, prefix="id_cursor")
    return f"ID(n) > {param_name}"


def format_id_in_params(param, collector):
    """参数化版本：id[]"""
    from apps.cmdb.graph.validators import CQLValidator

    value = CQLValidator.validate_ids(param["value"])
    param_name = collector.add_param(value, prefix="ids")
    return f"ID(n) IN {param_name}"


def _membership_list_expr(field: str) -> str:
    """FalkorDB 的 IN 右侧必须是 List/Null。采集脏数据可能把 tag/enum 存成 String。

    Neo4j 没有 FalkorDB 的 ``typeof()``；organization 等 list 字段按 List 使用。
    驱动选择与 ``GraphClient._get_driver_type`` 相同：有 ``FALKORDB_HOST`` 才走 FalkorDB。
    """
    if os.getenv("FALKORDB_HOST", ""):
        return f"CASE typeof(n.{field}) WHEN 'List' THEN n.{field} ELSE [n.{field}] END"
    return f"CASE WHEN n.{field} IS NULL THEN [] ELSE n.{field} END"


def format_list_in_params(param, collector):
    """
    参数化版本：list[]

    标准 Cypher 列表子集检查：查询列表中的所有元素都必须在字段数组中。
    使用 ALL(x IN $param WHERE x IN n.field) 语义（AND 关系）。

    语义：$param = [2,5]，n.field = [2,5,4]
          → 检查 2 在 [2,5,4] 中 AND 5 在 [2,5,4] 中 → 都存在 → 匹配成功

    这是 FalkorDB/Cypher 做 list 字段检索的标准姿势。
    """
    from apps.cmdb.graph.validators import CQLValidator

    field = CQLValidator.validate_field(param["field"])
    value = param["value"]
    param_name = collector.add_param(value, prefix="list")
    return f"ALL(x IN {param_name} WHERE x IN {_membership_list_expr(field)})"


def format_list_any_params(param, collector):
    from apps.cmdb.graph.validators import CQLValidator

    field = CQLValidator.validate_field(param["field"])
    value = param["value"]
    param_name = collector.add_param(value, prefix="list")
    return f"ANY(x IN {param_name} WHERE x IN {_membership_list_expr(field)})"


def format_list_none_params(param, collector):
    from apps.cmdb.graph.validators import CQLValidator

    field = CQLValidator.validate_field(param["field"])
    value = param["value"]
    param_name = collector.add_param(value, prefix="list")
    return f"NONE(x IN {param_name} WHERE x IN {_membership_list_expr(field)})"


def compile_search_param(param, collector=None, case_sensitive=True):
    """Compile one FilterItem or a nested AND/OR group into a Cypher fragment."""
    if not isinstance(param, dict):
        return ""
    param_type = param.get("type")
    if param_type == "group":
        parts = []
        for child in param.get("query_list") or []:
            text = compile_search_param(child, collector=collector, case_sensitive=case_sensitive)
            if text:
                parts.append(text)
        if not parts:
            return ""
        op = "OR" if str(param.get("op") or "AND").upper() == "OR" else "AND"
        joiner = f" {op} "
        return f"({joiner.join(parts)})"
    if collector is not None:
        method = FORMAT_TYPE_PARAMS.get(param_type)
        if not method:
            return ""
        return method({**param, "case_sensitive": case_sensitive}, collector) or ""
    method = FORMAT_TYPE.get(param_type)
    if not method:
        return ""
    return method(param) or ""


# 参数化格式映射表
FORMAT_TYPE_PARAMS = {
    "bool": format_bool_params,
    "time": format_time_params,
    "str=": format_str_eq_params,
    "str<>": format_str_neq_params,
    "str>": format_str_gt_params,
    "str*": format_str_like_params,
    "str!*": format_str_not_like_params,
    "time<": format_time_before_params,
    "time>": format_time_after_params,
    "empty": format_empty_params,
    "not_empty": format_not_empty_params,
    "str[]": format_str_in_params,
    "user[]": format_user_in_params,
    "int=": format_int_eq_params,
    "int>": format_int_gt_params,
    "int>=": format_int_gte_params,
    "int<": format_int_lt_params,
    "int<=": format_int_lte_params,
    "int<>": format_int_neq_params,
    "int[]": format_int_in_params,
    "id=": format_id_eq_params,
    "id>": format_id_gt_params,
    "id[]": format_id_in_params,
    "list[]": format_list_in_params,
    "list_any[]": format_list_any_params,
    "list_none[]": format_list_none_params,
}
