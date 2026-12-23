from apps.itsm.flowable.design_schema import PHASE1_TYPES, DesignDocument
from apps.itsm.services.auto_action_policy import supports_action
from apps.itsm.services.ticket.actions import configured_action_display, validate_opinion_settings

_CONDITION_OPERATORS = {"=", "!=", ">", ">=", "<", "<=", "in", "not_in", "contains", "is_empty", "not_empty"}


def _invalid_condition(condition: dict, field_keys: set[str]) -> str:
    if "logic" in condition:
        if condition.get("logic") not in {"and", "or"}:
            return "条件关系无效"
        items = condition.get("items")
        if not isinstance(items, list) or not items:
            return "请完整配置条件"
        for item in items:
            if not isinstance(item, dict):
                return "请完整配置条件"
            error = _invalid_condition(item, field_keys)
            if error:
                return error
        return ""
    field = condition.get("field")
    if not isinstance(field, str) or not field.strip():
        return "请完整配置条件"
    if field_keys and field not in field_keys and not field.startswith("out_"):
        return f"条件字段 {field} 不存在"
    operator = condition.get("op")
    if not isinstance(operator, str) or operator not in _CONDITION_OPERATORS:
        return "条件运算符无效"
    if operator in {"is_empty", "not_empty"}:
        return ""
    value = condition.get("value")
    if value is None or value == "" or (operator in {"in", "not_in"} and (not isinstance(value, list) or not value)):
        return "请完整配置条件"
    return ""


def _validate_gateway(node, edges, field_keys: set[str]) -> list[str]:
    outgoing = [edge for edge in edges if edge.from_ == node.id]
    if node.type == "parallel":
        return [f"并行网关 {node.id} 不支持流转条件"] if any(edge.condition for edge in outgoing) else []
    if node.type not in {"exclusive", "branch", "branch_condition", "parallel_condition"}:
        return []
    errors = []
    if not any(edge.default for edge in outgoing):
        errors.append(f"条件节点 {node.id} 没有默认分支")
    if node.type != "branch":
        return errors
    if len(outgoing) < 2:
        errors.append(f"分支网关 {node.id} 至少两条出口")
    if sum(edge.default for edge in outgoing) != 1:
        errors.append(f"分支网关 {node.id} 只能有一条默认分支")
    for edge in outgoing:
        if edge.default:
            if edge.condition:
                errors.append(f"分支网关 {node.id} 的默认分支不能配置条件")
            continue
        if not isinstance(edge.condition, dict):
            errors.append(f"分支网关 {node.id} 的出口 {edge.to} 需要配置条件")
        elif error := _invalid_condition(edge.condition, field_keys):
            errors.append(f"分支网关 {node.id} 的出口 {edge.to}：{error}")
    return errors


def validate_design(payload: dict) -> list[str]:
    """发布前校验。返回中文错误，空列表表示可以通过。"""
    document = DesignDocument.model_validate(payload)
    errors: list[str] = []
    nodes = document.node_map()
    field_keys = set(document.settings.get("fields") or [])
    for branch in document.settings.get("pending_branches") or []:
        name = branch.get("name") or branch.get("id") or "未命名分支" if isinstance(branch, dict) else "未命名分支"
        errors.append(f"分支 {name} 尚未连接节点")
    linked = set()
    for edge in document.edges:
        if edge.from_ not in nodes or edge.to not in nodes:
            errors.append("连线指向不存在的节点")
            continue
        linked.add(edge.from_)
        linked.add(edge.to)
    if not any(node.type == "end" for node in document.nodes):
        errors.append("缺少结束节点")
    for raw_node, node in zip(payload["nodes"], document.nodes):
        for validate in (validate_opinion_settings, configured_action_display):
            try:
                validate(raw_node)
            except ValueError as exc:
                errors.append(f"节点 {node.name or node.id}：{exc}")
        if node.type in {"manual_trigger", "rule_trigger"}:
            config = node.auto or {}
            kind = config.get("kind")
            if (
                not supports_action(node.type, kind)
                or (kind == "table" and not config.get("table_key"))
                or (kind == "http" and not config.get("url"))
            ):
                errors.append(f"节点 {node.name or node.id} 需要配置执行动作")
        if node.type == "auto" and not supports_action("auto", (node.auto or {}).get("kind")):
            errors.append(f"节点 {node.name or node.id} 的执行动作已停用，请选择现有动作")
        if node.type in {"auto", "manual_trigger", "rule_trigger"} and (node.auto or {}).get("kind") == "integration":
            if not (node.auto or {}).get("integration_id") or not isinstance((node.auto or {}).get("inputs", {}), dict):
                errors.append(f"节点 {node.id} 需要选择集成并配置有效 JSON 参数")
        if node.type == "placeholder":
            errors.append(f"空分支 {node.id} 尚未选择节点类型，请先选择节点或删除空分支")
        elif node.type not in PHASE1_TYPES:
            errors.append(f"节点 {node.id} 的类型 {node.type} 第一期不支持")
        if node.id not in linked and len(document.nodes) > 1:
            errors.append(f"节点 {node.id} 是孤立节点")
        if node.type in {"approval", "handle", "manual", "manual_trigger", "subprocess_handle"} and not node.assignee and not node.fallback:
            errors.append(f"节点 {node.id} 处理人为空且没有兜底")
        for key, mode in node.field_perm.items():
            if mode not in {"edit", "editable", "read", "readonly", "hidden", "required"}:
                errors.append(f"节点 {node.id} 字段 {key} 的权限无效")
            if key != "*" and field_keys and key not in field_keys:
                errors.append(f"节点 {node.id} 引用了不存在的字段 {key}")
    for node in document.nodes:
        errors.extend(_validate_gateway(node, document.edges, field_keys))
    return errors
