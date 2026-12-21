from __future__ import annotations

import copy
import json
import re
from typing import Any

from jsonschema import Draft202012Validator, SchemaError

from apps.workflow.services.health_summary_sql import health_transform_input
from apps.workflow.services.job_execution_inputs import (
    JOB_EXECUTE_ATOM,
    JOB_TEMPORARY_SCRIPT_REQUIRED,
    MAX_PARAM_LENGTH,
    PARAM_BINDINGS_FIELD,
    PLAYBOOK_NODE_TARGET_ERROR,
    decode_job_literal,
    encode_job_literal,
    job_bound_params,
    job_execution_source,
    job_script_content,
)

MAX_DEFINITION_BYTES = 256 * 1024
SUPPORTED_SYSTEM_TASKS = {"FORK_JOIN", "JOIN", "SWITCH", "HUMAN"}
SUPPORTED_ATOMS = {
    "bklite_notification",
    "bklite_job_execute",
    "bklite_data_transform",
    "bklite_document_render",
    "bklite_http_request",
}
CONDUCTOR_REFERENCE = re.compile(r"^\$\{[^{}]+\}$")
ANY_CONDUCTOR_REFERENCE = re.compile(r"\$\{([^{}]+)}")
JOB_INPUT_FIELDS_WITHOUT_INLINE_REFERENCES = frozenset(("script_content", "execution_params", PARAM_BINDINGS_FIELD))
CONDITION_PART = (
    r"(?:\$\.left_\d+ (?:==|!=|>=|<=|>|<) \$\.right_\d+"
    r"|\$\.left_\d+\.indexOf\(\$\.right_\d+\) (?:>=|<|==) 0"
    r"|\$\.left_\d+\.slice\(\$\.left_\d+\.length - \$\.right_\d+\.length\) == \$\.right_\d+)"
)
STRUCTURED_CONDITION_EXPRESSION = re.compile(rf"^\((?P<parts>{CONDITION_PART}(?: (?:&&|\|\|) {CONDITION_PART})*)\) \? 'true' : 'false'$")
CONDITION_TERM = re.compile(
    r"(?:\$\.left_(\d+) (?:==|!=|>=|<=|>|<) \$\.right_(\d+)"
    r"|\$\.left_(\d+)\.indexOf\(\$\.right_(\d+)\) (?:>=|<|==) 0"
    r"|\$\.left_(\d+)\.slice\(\$\.left_(\d+)\.length - \$\.right_(\d+)\.length\) == \$\.right_(\d+))"
)
# 新多出口才发出的缺字段保护。整段仍算一条结构化规则，旧 ALL/ANY 表达式不含这段。
# 右侧保护是后加的；已经保存的左侧保护仍要能打开。
GUARDED_MISSING_FIELD_TERM = re.compile(
    r"\(\$\.left_(\d+) != null && (?:\$\.right_(\d+) != null && )?(?:"
    r"\$\.left_(\d+) (?:==|!=|>=|<=|>|<) \$\.right_(\d+)"
    r"|\$\.left_(\d+)\.indexOf\(\$\.right_(\d+)\) (?:>=|<|==) 0"
    r"|\$\.left_(\d+)\.slice\(\$\.left_(\d+)\.length - \$\.right_(\d+)\.length\) == \$\.right_(\d+)"
    r")\)"
)
NOTIFICATION_TYPE_TO_CHANNEL_TYPE = {
    "EMAIL": "email",
    "WECOM_BOT": "enterprise_wechat_bot",
    "FEISHU_BOT": "feishu_bot",
    "DINGTALK_BOT": "dingtalk_bot",
    "TEAMS_BOT": "teams_bot",
    "CUSTOM_WEBHOOK": "custom_webhook",
}


class DefinitionValidationError(ValueError):
    """校验失败。str(self) 保留技术句子供日志和既有测试；对用户展示走错误码。"""

    def __init__(self, message: str, *, code: str = "", **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.params = params


def _reference_scan_mapping(inputs: dict[str, Any], job_input_ids: set[int]) -> dict[str, Any]:
    if id(inputs) not in job_input_ids:
        return inputs
    raw_bindings = inputs.get(PARAM_BINDINGS_FIELD)
    references = (
        [binding.get("expression") for binding in raw_bindings if isinstance(binding, dict) and binding.get("kind") == "reference"]
        if isinstance(raw_bindings, list)
        else []
    )
    return {
        **{key: value for key, value in inputs.items() if key not in JOB_INPUT_FIELDS_WITHOUT_INLINE_REFERENCES},
        PARAM_BINDINGS_FIELD: references,
    }


def compile_disabled_nodes(definition: Any, canvas_metadata: Any) -> dict[str, Any]:
    """Build the executable definition while retaining disabled nodes in the authored draft."""
    if not isinstance(definition, dict):
        raise DefinitionValidationError("Conductor DSL 必须是 JSON 对象")
    if not isinstance(canvas_metadata, dict):
        raise DefinitionValidationError("canvas_metadata 必须是 JSON 对象")
    raw_disabled = canvas_metadata.get("disabled_nodes", [])
    if not isinstance(raw_disabled, list):
        raise DefinitionValidationError("disabled_nodes 必须是节点引用数组")
    if len(raw_disabled) > 100:
        raise DefinitionValidationError("单个流程最多停用 100 个节点")
    if not all(isinstance(reference, str) and reference.strip() for reference in raw_disabled):
        raise DefinitionValidationError("disabled_nodes 只能包含非空节点引用")
    disabled = set(raw_disabled)
    if len(disabled) != len(raw_disabled):
        raise DefinitionValidationError("disabled_nodes 不能包含重复节点引用")
    if not disabled:
        return copy.deepcopy(definition)

    task_map = {
        task.get("taskReferenceName"): task
        for task in _walk_tasks(definition.get("tasks") or [])
        if isinstance(task, dict) and isinstance(task.get("taskReferenceName"), str)
    }
    missing = sorted(disabled.difference(task_map))
    if missing:
        raise DefinitionValidationError(f"停用节点不存在: {', '.join(missing)}")
    invalid = sorted(reference for reference in disabled if task_map[reference].get("type") != "SIMPLE")
    if invalid:
        raise DefinitionValidationError(f"只有 SIMPLE 原子节点可以停用: {', '.join(invalid)}")

    def prune(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for original in tasks:
            if original.get("taskReferenceName") in disabled:
                continue
            task = copy.deepcopy(original)
            for key in ("loopOver", "defaultCase"):
                if isinstance(task.get(key), list):
                    task[key] = prune(task[key])
            if isinstance(task.get("decisionCases"), dict):
                task["decisionCases"] = {key: prune(branch) for key, branch in task["decisionCases"].items()}
            if isinstance(task.get("forkTasks"), list):
                task["forkTasks"] = [prune(branch) for branch in task["forkTasks"]]
            result.append(task)
        return result

    compiled = copy.deepcopy(definition)
    compiled["tasks"] = prune(compiled.get("tasks") or [])
    job_input_ids = {
        id(task.get("inputParameters"))
        for task in _walk_tasks(compiled["tasks"])
        if task.get("name") == JOB_EXECUTE_ATOM and task.get("type") == "SIMPLE"
    }

    def referenced_disabled(value: Any, *, field_name: str = "") -> str | None:
        if isinstance(value, str):
            for match in ANY_CONDUCTOR_REFERENCE.finditer(value):
                reference = match.group(1).split(".", 1)[0]
                if reference in disabled:
                    return reference
            if field_name == "joinOn" and value in disabled:
                return value
        if isinstance(value, list):
            return next((found for item in value if (found := referenced_disabled(item, field_name=field_name))), None)
        if isinstance(value, dict):
            inputs = _reference_scan_mapping(value, job_input_ids)
            return next(
                (found for key, item in inputs.items() if (found := referenced_disabled(item, field_name=key))),
                None,
            )
        return None

    referenced = referenced_disabled(compiled)
    if referenced:
        raise DefinitionValidationError(f"停用节点 {referenced} 的输出仍被引用，请先调整下游配置")
    return compiled


def validate_workflow_inputs(inputs: Any, schema: Any) -> dict[str, Any]:
    if not isinstance(inputs, dict):
        raise DefinitionValidationError("inputs 必须是 JSON 对象")
    if len(json.dumps(inputs, ensure_ascii=False).encode("utf-8")) > 1024 * 1024:
        raise DefinitionValidationError("流程输入超过 1 MiB 限额")
    if not schema:
        return copy.deepcopy(inputs)
    if not isinstance(schema, dict):
        raise DefinitionValidationError("工作流输入 Schema 非法")
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as error:
        raise DefinitionValidationError("工作流输入 Schema 非法") from error
    normalized_inputs = copy.deepcopy(inputs)
    properties = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    for key, field_schema in properties.items():
        if key not in normalized_inputs and isinstance(field_schema, dict) and "default" in field_schema:
            normalized_inputs[key] = copy.deepcopy(field_schema["default"])
    errors = sorted(Draft202012Validator(schema).iter_errors(normalized_inputs), key=lambda item: list(item.path))
    if errors:
        location = ".".join(str(item) for item in errors[0].path) or "inputs"
        raise DefinitionValidationError(f"流程输入不符合 Schema: {location}: {errors[0].message}")
    return normalized_inputs


def _walk_tasks(tasks: list[dict[str, Any]]):
    for task in tasks:
        yield task
        for key in ("loopOver", "defaultCase"):
            nested = task.get(key)
            if isinstance(nested, list):
                yield from _walk_tasks(nested)
        for branch in (task.get("decisionCases") or {}).values():
            if isinstance(branch, list):
                yield from _walk_tasks(branch)
        for branch in task.get("forkTasks", []) or []:
            if isinstance(branch, list):
                yield from _walk_tasks(branch)


def agent_reply_is_wecom_body(definition: dict[str, Any], reference: str) -> bool:
    """仅当该节点的回答专用于企微通知正文时，为模型指定群聊读者。"""
    output = f"{reference}.output"
    body_binding = "${" + output + ".message}"

    def uses_reply(value: Any) -> bool:
        if isinstance(value, dict):
            return any(uses_reply(item) for item in value.values())
        if isinstance(value, list):
            return any(uses_reply(item) for item in value)
        if isinstance(value, str):
            return any(
                (match.start() == 0 or value[match.start() - 1] != "$") and match[1] in (output, output + ".message")
                for match in ANY_CONDUCTOR_REFERENCE.finditer(value)
            )
        return False

    if uses_reply(definition.get("outputParameters")):
        return False
    found_body = False
    for task in _walk_tasks(definition.get("tasks") or []):
        if reference in (task.get("joinOn") or []):
            return False
        inputs = task.get("inputParameters") or {}
        wecom = task.get("name") == "bklite_notification" and inputs.get("notification_type") == "WECOM_BOT"
        for key, value in inputs.items():
            if wecom and key == "body" and value == body_binding:
                found_body = True
            elif uses_reply(value):
                return False
    return found_body


def _task_requires_user_node_title(task: dict[str, Any]) -> bool:
    """画布上由用户命名的节点：SIMPLE / 条件 SWITCH / 人工审批。隐藏的审批决策 SWITCH 除外。"""
    reference = task.get("taskReferenceName")
    if not isinstance(reference, str) or not reference or reference.startswith("__auto_"):
        return False
    task_type = task.get("type")
    name = task.get("name")
    if task_type == "SIMPLE":
        return True
    if task_type == "HUMAN":
        return True
    if task_type == "SWITCH" and name == "condition":
        return True
    if task_type == "JOIN" and name == "join":
        return True
    return False


def validate_user_facing_node_titles(definition: Any, canvas_metadata: Any) -> None:
    """发布/校验时：用户已清空的节点名称不能为空（未写入的旧数据仍允许，展示层回落原子名）。"""
    if not isinstance(definition, dict) or not isinstance(canvas_metadata, dict):
        return
    titles = canvas_metadata.get("node_titles")
    if not isinstance(titles, dict):
        return
    tasks = definition.get("tasks")
    if not isinstance(tasks, list):
        return
    for task in _walk_tasks(tasks):
        if not isinstance(task, dict) or not _task_requires_user_node_title(task):
            continue
        reference = task.get("taskReferenceName")
        if not isinstance(reference, str) or reference not in titles:
            continue
        title = titles[reference]
        if not isinstance(title, str) or not title.strip():
            raise DefinitionValidationError(f"节点 {reference} 必须填写节点名称")


def _maximum_task_depth(tasks: list[dict[str, Any]], depth: int = 1) -> int:
    maximum = depth if tasks else depth - 1
    for task in tasks:
        branches = [
            *(branch for branch in task.get("forkTasks", []) or [] if isinstance(branch, list)),
            *(branch for branch in (task.get("decisionCases") or {}).values() if isinstance(branch, list)),
        ]
        default_case = task.get("defaultCase")
        if isinstance(default_case, list):
            branches.append(default_case)
        for branch in branches:
            maximum = max(maximum, _maximum_task_depth(branch, depth + 1))
    return maximum


def _validate_approval_branches(tasks: list[dict[str, Any]]) -> None:
    for index, task in enumerate(tasks):
        inputs = task.get("inputParameters") if isinstance(task.get("inputParameters"), dict) else {}
        if task.get("type") == "HUMAN":
            reference = task.get("taskReferenceName")
            next_task = tasks[index + 1] if index + 1 < len(tasks) else None
            cases = next_task.get("decisionCases") if isinstance(next_task, dict) else None
            switch_inputs = next_task.get("inputParameters") if isinstance(next_task, dict) else None
            if (
                not isinstance(next_task, dict)
                or next_task.get("type") != "SWITCH"
                or not isinstance(cases, dict)
                or not {"true", "false"}.issubset(cases)
                or reference not in json.dumps(switch_inputs or {}, ensure_ascii=False)
            ):
                raise DefinitionValidationError(f"审批节点 {reference} 必须紧接包含 true/false 的决策分支")
            if inputs.get("timeoutSeconds") is not None and "timeout" not in cases:
                raise DefinitionValidationError(f"审批节点 {reference} 启用超时后必须连接 timeout 分支")
        for nested in task.get("forkTasks", []) or []:
            if isinstance(nested, list):
                _validate_approval_branches(nested)
        for nested in (task.get("decisionCases") or {}).values():
            if isinstance(nested, list):
                _validate_approval_branches(nested)
        for key in ("defaultCase", "loopOver"):
            nested = task.get(key)
            if isinstance(nested, list):
                _validate_approval_branches(nested)


def _validate_job_execution_source(task: dict[str, Any], *, strict: bool) -> None:
    inputs = task.get("inputParameters") if isinstance(task.get("inputParameters"), dict) else {}
    try:
        job_execution_source(inputs, require_temporary_script=strict)
    except ValueError as error:
        message = str(error)
        if message == JOB_TEMPORARY_SCRIPT_REQUIRED:
            missing = [field for field in ("script_type", "script_content") if field not in inputs]
            raise DefinitionValidationError(
                f"节点 {task['taskReferenceName']} 缺少必填输入: {', '.join(missing)}",
                code="node_missing_required_input",
                node_reference=task["taskReferenceName"],
                atom_key=JOB_EXECUTE_ATOM,
                field_keys=missing,
            ) from None
        field = "targets" if message == PLAYBOOK_NODE_TARGET_ERROR else "script_id"
        raise _invalid_job_input(task, field, message) from None


def _invalid_job_input(task: dict[str, Any], field: str, detail: str) -> DefinitionValidationError:
    return DefinitionValidationError(
        f"节点 {task['taskReferenceName']} 输入 {field} 不符合原子 Schema: {detail}",
        code="node_input_invalid",
        node_reference=task["taskReferenceName"],
        atom_key=task["name"],
        field_key=field,
        detail=detail,
    )


def validate_job_input_field(task: dict[str, Any], field: str, value: Any, schema: dict[str, Any] | bool) -> None:
    if not Draft202012Validator(schema).is_valid(value):
        raise _invalid_job_input(task, field, "格式非法")


def _validate_atom_inputs(task: dict[str, Any], atom_catalog: dict[str, dict[str, Any]]) -> None:
    from apps.workflow.services.capability_profiles import CapabilityProfileError, resolve_capability_input_schema

    reference = task["taskReferenceName"]
    inputs = task.get("inputParameters") if isinstance(task.get("inputParameters"), dict) else {}
    try:
        schema = resolve_capability_input_schema(atom_catalog.get(task["name"]) or {}, inputs)
    except CapabilityProfileError as error:
        raise DefinitionValidationError(
            f"节点 {reference} {error}",
            code="node_detail",
            node_reference=reference,
            atom_key=str(task.get("name") or ""),
            detail=str(error),
        ) from error
    missing = [field for field in schema.get("required", []) if field not in inputs]
    if missing:
        raise DefinitionValidationError(
            f"节点 {reference} 缺少必填输入: {', '.join(missing)}",
            code="node_missing_required_input",
            node_reference=reference,
            atom_key=str(task.get("name") or ""),
            field_keys=missing,
        )
    for field, value in inputs.items():
        field_schema = (schema.get("properties") or {}).get(field)
        if not isinstance(field_schema, dict):
            continue
        if task["name"] == JOB_EXECUTE_ATOM and field in JOB_INPUT_FIELDS_WITHOUT_INLINE_REFERENCES:
            validate_job_input_field(task, field, value, field_schema)
            continue
        if isinstance(value, str) and CONDUCTOR_REFERENCE.fullmatch(value.strip()):
            continue
        if isinstance(value, list) and isinstance(field_schema.get("items"), dict):
            item_schema = field_schema["items"]
            for item in value:
                if isinstance(item, str) and CONDUCTOR_REFERENCE.fullmatch(item.strip()):
                    continue
                item_errors = sorted(Draft202012Validator(item_schema).iter_errors(item), key=lambda entry: list(entry.path))
                if item_errors:
                    raise DefinitionValidationError(
                        f"节点 {reference} 输入 {field} 不符合原子 Schema: {item_errors[0].message}",
                        code="node_input_invalid",
                        node_reference=reference,
                        atom_key=str(task.get("name") or ""),
                        field_key=field,
                    )
            continue
        errors = sorted(Draft202012Validator(field_schema).iter_errors(value), key=lambda item: list(item.path))
        if errors:
            raise DefinitionValidationError(
                f"节点 {reference} 输入 {field} 不符合原子 Schema: {errors[0].message}",
                code="node_input_invalid",
                node_reference=reference,
                atom_key=str(task.get("name") or ""),
                field_key=field,
            )
    _validate_notification_channel_capability(task)


def _validate_notification_channel_capability(task: dict[str, Any]) -> None:
    """发布时锁定 notification_type 与 channel.channel_type，避免 EMAIL 绑到 NATS 等脏种子。"""
    if task.get("name") != "bklite_notification":
        return
    reference = str(task.get("taskReferenceName") or "")
    inputs = task.get("inputParameters") if isinstance(task.get("inputParameters"), dict) else {}
    notification_type = inputs.get("notification_type")
    channel_id = inputs.get("channel_id")
    expected = NOTIFICATION_TYPE_TO_CHANNEL_TYPE.get(str(notification_type or ""))
    if not expected or isinstance(channel_id, bool) or not isinstance(channel_id, int):
        return
    from apps.system_mgmt.models import Channel

    try:
        channel = Channel.objects.filter(id=channel_id).only("channel_type").first()
    except RuntimeError:
        # 无 Django DB 标记的单测会拦截 ORM；此时跳过类型对账。
        return
    if channel is None:
        return
    if channel.channel_type != expected:
        raise DefinitionValidationError(
            f"节点 {reference} 输入 channel_id 不符合原子 Schema: channel type mismatch",
            code="node_input_invalid",
            node_reference=reference,
            atom_key="bklite_notification",
            field_key="channel_id",
        )


class _ConditionSyntax(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def _tokenize_condition(expression: str) -> list[tuple[str, object]]:
    tokens: list[tuple[str, object]] = []
    index = 0
    while index < len(expression):
        if expression.startswith(" && ", index) or expression.startswith(" || ", index):
            tokens.append(("op", expression[index + 1 : index + 3]))
            index += 4
            continue
        case = re.match(r" \? '([A-Za-z_][A-Za-z0-9_]*)' : ", expression[index:])
        if case and expression.startswith(" ? '", index):
            tokens.append(("case", case.group(1)))
            index += case.end()
            continue
        if expression.startswith("'false'", index):
            tokens.append(("else", "false"))
            index += len("'false'")
            continue
        guarded = GUARDED_MISSING_FIELD_TERM.match(expression, index)
        if guarded:
            values = [int(value) for value in guarded.groups() if value is not None]
            if not values or len(set(values)) != 1:
                raise _ConditionSyntax("结构化规则序号非法")
            tokens.append(("term", values[0]))
            index = guarded.end()
            continue
        term = CONDITION_TERM.match(expression, index)
        if term:
            values = [int(value) for value in term.groups() if value is not None]
            if not values or len(set(values)) != 1:
                raise _ConditionSyntax("结构化规则序号非法")
            tokens.append(("term", values[0]))
            index = term.end()
            continue
        if expression[index] in {"(", ")"}:
            tokens.append(("lparen" if expression[index] == "(" else "rparen", expression[index]))
            index += 1
            continue
        raise _ConditionSyntax("必须使用结构化条件，不支持自由表达式")
    return tokens


class _ConditionParser:
    def __init__(self, tokens: list[tuple[str, object]]) -> None:
        self.tokens = tokens
        self.index = 0

    def peek(self) -> tuple[str, object] | None:
        if self.index >= len(self.tokens):
            return None
        return self.tokens[self.index]

    def eat(self, kind: str) -> tuple[str, object] | None:
        token = self.peek()
        if token is None or token[0] != kind:
            return None
        self.index += 1
        return token

    def parse_group(self) -> dict[str, Any]:
        if self.eat("lparen") is None:
            raise _ConditionSyntax("必须使用结构化条件，不支持自由表达式")
        items: list[dict[str, Any]] = []
        operator: str | None = None
        while True:
            token = self.peek()
            if token is not None and token[0] == "lparen":
                items.append(self.parse_group())
            elif token is not None and token[0] == "term":
                eaten = self.eat("term")
                items.append({"kind": "term", "index": eaten[1] if eaten else None})
            else:
                raise _ConditionSyntax("必须使用结构化条件，不支持自由表达式")
            nxt = self.peek()
            if nxt is not None and nxt[0] == "op":
                if operator and operator != nxt[1]:
                    raise _ConditionSyntax("同一层不能混用 AND/OR，组间和组内都要括号")
                operator = str(nxt[1])
                self.eat("op")
                continue
            break
        if self.eat("rparen") is None or not items:
            raise _ConditionSyntax("必须使用结构化条件，不支持自由表达式")
        return {"kind": "group", "items": items}

    def parse_exits(self) -> list[dict[str, Any]]:
        exits: list[dict[str, Any]] = []
        while True:
            group = self.parse_group()
            case = self.eat("case")
            if case is None:
                raise _ConditionSyntax("必须使用结构化条件，不支持自由表达式")
            case_id = str(case[1])
            if case_id == "false":
                raise _ConditionSyntax("不匹配兜底不能作为命名出口")
            exits.append({"case": case_id, "group": group})
            peeked = self.peek()
            if peeked is not None and peeked[0] == "else":
                self.eat("else")
                if self.peek() is not None:
                    raise _ConditionSyntax("必须使用结构化条件，不支持自由表达式")
                return exits
            if peeked is None:
                raise _ConditionSyntax("必须使用结构化条件，不支持自由表达式")


def _group_term_counts(group: dict[str, Any]) -> list[int]:
    items = group["items"]
    kinds = {item["kind"] for item in items}
    if len(kinds) != 1:
        raise _ConditionSyntax("规则组不能和裸规则混写")
    if items[0]["kind"] == "term":
        return [len(items)]
    counts: list[int] = []
    for item in items:
        nested = item["items"]
        if any(child["kind"] != "term" for child in nested):
            raise _ConditionSyntax("不支持规则组嵌套")
        counts.append(len(nested))
    return counts


def _collect_group_indexes(group: dict[str, Any]) -> list[int]:
    indexes: list[int] = []
    for item in group["items"]:
        if item["kind"] == "term":
            indexes.append(int(item["index"]))
            continue
        indexes.extend(int(child["index"]) for child in item["items"])
    return indexes


def _reject_bad_condition_inputs(reference: str, inputs: dict[str, Any], indexes: list[int], limit: int) -> None:
    if indexes != list(range(len(indexes))) or not 1 <= len(indexes) <= limit:
        raise DefinitionValidationError(f"条件节点 {reference} 的结构化规则序号非法")
    expected_keys = {f"{side}_{index}" for index in indexes for side in ("left", "right")}
    if set(inputs) != expected_keys or any(
        not isinstance(inputs[f"left_{index}"], str)
        or not CONDUCTOR_REFERENCE.fullmatch(inputs[f"left_{index}"].strip())
        or (
            isinstance(inputs[f"right_{index}"], str)
            and "${" in inputs[f"right_{index}"]
            and not CONDUCTOR_REFERENCE.fullmatch(inputs[f"right_{index}"].strip())
        )
        for index in indexes
    ):
        raise DefinitionValidationError(f"条件节点 {reference} 的结构化参数非法")


def _validate_grouped_condition(reference: str, task: dict[str, Any], expression: str, inputs: dict[str, Any]) -> None:
    try:
        exits = _ConditionParser(_tokenize_condition(expression)).parse_exits()
    except _ConditionSyntax as error:
        raise DefinitionValidationError(f"条件节点 {reference} {error.message}") from error
    case_ids = [str(item["case"]) for item in exits]
    if not case_ids or len(case_ids) > 10 or len(set(case_ids)) != len(case_ids):
        raise DefinitionValidationError(f"条件节点 {reference} 的分支标识非法")
    cases = task.get("decisionCases")
    if not isinstance(cases, dict) or set(cases) != set(case_ids):
        raise DefinitionValidationError(f"条件节点 {reference} 的分支与表达式不一致")
    if not isinstance(task.get("defaultCase"), list):
        raise DefinitionValidationError(f"条件节点 {reference} 必须保留不匹配兜底")
    indexes: list[int] = []
    try:
        for item in exits:
            counts = _group_term_counts(item["group"])
            if not 1 <= len(counts) <= 5 or any(not 1 <= count <= 10 for count in counts):
                raise DefinitionValidationError(f"条件节点 {reference} 的规则组数量非法")
            indexes.extend(_collect_group_indexes(item["group"]))
    except _ConditionSyntax as error:
        raise DefinitionValidationError(f"条件节点 {reference} {error.message}") from error
    _reject_bad_condition_inputs(reference, inputs, indexes, 50)


def _validate_structured_condition(task: dict[str, Any]) -> None:
    reference = task["taskReferenceName"]
    inputs = task.get("inputParameters")
    expression = task.get("expression")
    if task.get("evaluatorType") != "javascript" or not isinstance(inputs, dict) or not isinstance(expression, str):
        raise DefinitionValidationError(f"条件节点 {reference} 必须使用结构化条件")
    match = STRUCTURED_CONDITION_EXPRESSION.fullmatch(expression)
    if match:
        separators = re.findall(r" (&&|\|\|) ", match.group("parts"))
        if separators and len(set(separators)) != 1:
            raise DefinitionValidationError(f"条件节点 {reference} 不能混用 ALL/ANY 规则")
        indexes = []
        for term in CONDITION_TERM.finditer(match.group("parts")):
            values = [int(value) for value in term.groups() if value is not None]
            if not values or len(set(values)) != 1:
                raise DefinitionValidationError(f"条件节点 {reference} 的结构化规则序号非法")
            indexes.append(values[0])
        _reject_bad_condition_inputs(reference, inputs, indexes, 10)
        return
    _validate_grouped_condition(reference, task, expression, inputs)


def validate_condition_nodes(canvas_metadata: Any) -> None:
    """命名出口的空组、空规则、重名和无兜底在发布前拒绝。旧 ALL/ANY 单层不在这里收紧。"""
    if not isinstance(canvas_metadata, dict):
        return
    raw = canvas_metadata.get("condition_nodes")
    if raw is None:
        return
    if not isinstance(raw, dict):
        raise DefinitionValidationError("condition_nodes 必须是对象")
    for reference, config in raw.items():
        if not isinstance(reference, str) or not isinstance(config, dict):
            raise DefinitionValidationError("condition_nodes 必须是对象")
        if "exits" not in config:
            continue
        if config.get("fallback") is False:
            raise DefinitionValidationError(f"条件节点 {reference} 必须保留「不匹配」兜底")
        exits = config.get("exits")
        if not isinstance(exits, list) or not 1 <= len(exits) <= 10:
            raise DefinitionValidationError(f"条件节点 {reference} 必须包含 1 到 10 个命名出口")
        names: list[str] = []
        ids: list[str] = []
        for exit_config in exits:
            if not isinstance(exit_config, dict):
                raise DefinitionValidationError(f"条件节点 {reference} 的出口配置非法")
            name = exit_config.get("name")
            exit_id = exit_config.get("id")
            if not isinstance(name, str) or not name.strip():
                raise DefinitionValidationError(f"条件节点 {reference} 的出口名称不能为空")
            if not isinstance(exit_id, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", exit_id) or exit_id == "false":
                raise DefinitionValidationError(f"条件节点 {reference} 的出口标识非法")
            if exit_config.get("groupsRelation", "AND") not in {"AND", "OR"}:
                raise DefinitionValidationError(f"条件节点 {reference} 的组间关系非法")
            names.append(name.strip())
            ids.append(exit_id)
            groups = exit_config.get("groups")
            if not isinstance(groups, list) or not 1 <= len(groups) <= 5:
                raise DefinitionValidationError(f"条件节点 {reference} 的出口「{name.strip()}」至少需要一个规则组")
            for group in groups:
                if not isinstance(group, dict) or group.get("logic") not in {"AND", "OR"}:
                    raise DefinitionValidationError(f"条件节点 {reference} 的规则组配置非法")
                rules = group.get("rules")
                if not isinstance(rules, list) or not 1 <= len(rules) <= 10:
                    raise DefinitionValidationError(f"条件节点 {reference} 存在空规则组")
                for rule in rules:
                    if not isinstance(rule, dict):
                        raise DefinitionValidationError(f"条件节点 {reference} 存在空规则")
                    left = rule.get("left")
                    right = rule.get("right")
                    if not isinstance(left, str) or not CONDUCTOR_REFERENCE.fullmatch(left.strip()) or right is None or right == "":
                        raise DefinitionValidationError(f"条件节点 {reference} 存在空规则")
                    if isinstance(right, str) and "${" in right and not CONDUCTOR_REFERENCE.fullmatch(right.strip()):
                        raise DefinitionValidationError(f"条件节点 {reference} 的结构化参数非法")
        if len(set(names)) != len(names):
            raise DefinitionValidationError(f"条件节点 {reference} 的出口名称不能重复")
        if len(set(ids)) != len(ids):
            raise DefinitionValidationError(f"条件节点 {reference} 的出口标识不能重复")


def validate_conductor_definition(  # noqa: C901
    definition: Any,
    *,
    atom_catalog: dict[str, dict[str, Any]] | None = None,
    strict_inputs: bool = True,
    allow_empty_tasks: bool = False,
) -> dict[str, Any]:
    if not isinstance(definition, dict):
        raise DefinitionValidationError("Conductor DSL 必须是 JSON 对象")
    try:
        size = len(json.dumps(definition, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    except (TypeError, ValueError) as error:
        raise DefinitionValidationError("Conductor DSL 必须可序列化为 JSON") from error
    if size > MAX_DEFINITION_BYTES:
        raise DefinitionValidationError("Conductor DSL 超过 256 KiB 限额")
    tasks = definition.get("tasks")
    if not isinstance(tasks, list):
        raise DefinitionValidationError("Conductor DSL 至少需要一个 tasks 节点")
    if not tasks:
        if allow_empty_tasks:
            return copy.deepcopy(definition)
        raise DefinitionValidationError("Conductor DSL 至少需要一个 tasks 节点")
    if len(list(_walk_tasks(tasks))) > 100:
        raise DefinitionValidationError("单个流程最多支持 100 个节点")
    if _maximum_task_depth(tasks) > 5:
        raise DefinitionValidationError("控制结构嵌套深度最多为 5")
    if atom_catalog is None:
        from apps.workflow.services.atoms import ATOM_CATALOG

        atom_catalog = ATOM_CATALOG
    supported_atoms = set(atom_catalog)
    references: set[str] = set()
    for task in _walk_tasks(tasks):
        if not isinstance(task, dict):
            raise DefinitionValidationError("tasks 中的节点必须是对象")
        name = task.get("name")
        reference = task.get("taskReferenceName")
        task_type = task.get("type")
        if not isinstance(name, str) or not name or not isinstance(reference, str) or not reference:
            raise DefinitionValidationError("每个节点必须包含 name 和 taskReferenceName")
        if reference in references:
            raise DefinitionValidationError(f"节点引用重复: {reference}")
        references.add(reference)
        if task_type == "SIMPLE" and name not in supported_atoms:
            raise DefinitionValidationError(f"不支持的原子: {name}")
        if task_type == "SIMPLE" and name == JOB_EXECUTE_ATOM:
            _validate_job_execution_source(task, strict=strict_inputs)
        if task_type == "SIMPLE" and strict_inputs:
            _validate_atom_inputs(task, atom_catalog)
        if task_type != "SIMPLE" and task_type not in SUPPORTED_SYSTEM_TASKS:
            raise DefinitionValidationError(f"不支持的 Conductor 节点类型: {task_type}")
        if task_type == "HUMAN":
            inputs = task.get("inputParameters") if isinstance(task.get("inputParameters"), dict) else {}
            candidates = inputs.get("candidates")
            if (
                not isinstance(candidates, list)
                or not 1 <= len(candidates) <= 20
                or len(set(candidates)) != len(candidates)
                or not all(isinstance(candidate, str) and candidate.strip() for candidate in candidates)
            ):
                raise DefinitionValidationError(f"审批节点 {reference} 必须配置 1 到 20 个不重复候选审批人")
            if not str(inputs.get("title") or "").strip():
                raise DefinitionValidationError(f"审批节点 {reference} 必须配置标题")
        if task_type == "FORK_JOIN":
            branches = task.get("forkTasks")
            if not isinstance(branches, list) or not 2 <= len(branches) <= 10 or not all(isinstance(branch, list) and branch for branch in branches):
                raise DefinitionValidationError(f"并行节点 {reference} 必须包含 2 到 10 个非空分支")
        if task_type == "JOIN":
            join_on = task.get("joinOn")
            if not isinstance(join_on, list) or not join_on or not all(isinstance(item, str) and item for item in join_on):
                raise DefinitionValidationError(f"汇聚节点 {reference} 必须配置 joinOn")
        if task_type == "SWITCH":
            cases = task.get("decisionCases")
            if not isinstance(cases, dict) or not 1 <= len(cases) <= 10:
                raise DefinitionValidationError(f"条件节点 {reference} 必须包含 1 到 10 个分支")
            if name == "condition":
                _validate_structured_condition(task)
    _validate_approval_branches(tasks)
    return copy.deepcopy(definition)


def prepare_definition_for_publish(
    definition: dict[str, Any],
    *,
    engine_name: str,
    version: int,
    atom_catalog: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    published = validate_conductor_definition(definition, atom_catalog=atom_catalog)
    published["name"] = engine_name
    published["version"] = version
    published["schemaVersion"] = 2
    published["ownerEmail"] = "bklite@weops.com"
    _escape_literal_conductor_expressions(published)
    _compile_job_execution_inputs(published)
    return published


# Conductor 把未转义的 ${...} 当成工作流引用；仅脚本等字面量字段需写成 $${...}。
# 不要包含通知 body/title：它们应保留 ${task.output.x} 供运行时解析。
_LITERAL_INPUT_KEYS = frozenset(
    {
        "script_content",
        "execution_params",
        "url",
        "method",
        "headers",
        "payload",
    }
)


def escape_conductor_literal_text(value: str) -> str:
    """Escape bare ${...} so Conductor treats them as literals ($${...})."""
    if "${" not in value:
        return value
    return re.sub(r"(?<!\$)\$\{", "$${", value)


def _escape_literal_conductor_expressions(definition: dict[str, Any]) -> None:
    for task in _walk_tasks(definition.get("tasks") or []):
        if not isinstance(task, dict):
            continue
        inputs = task.get("inputParameters")
        if not isinstance(inputs, dict):
            continue
        for key in _LITERAL_INPUT_KEYS:
            if task.get("name") == JOB_EXECUTE_ATOM and key == "script_content":
                continue
            raw = inputs.get(key)
            if isinstance(raw, str) and "${" in raw:
                inputs[key] = escape_conductor_literal_text(raw)


def _compile_job_execution_inputs(definition: dict[str, Any]) -> None:
    for task in _walk_tasks(definition.get("tasks") or []):
        if task.get("name") != JOB_EXECUTE_ATOM or task.get("type") != "SIMPLE":
            continue
        inputs = task["inputParameters"]
        script_content = inputs.get("script_content")
        if isinstance(script_content, str) and "${" in script_content:
            try:
                inputs["script_content"] = {"encoded": encode_job_literal(script_content)}
            except ValueError:
                raise _invalid_job_input(task, "script_content", "脚本无法编码") from None
        if PARAM_BINDINGS_FIELD in inputs:
            inputs[PARAM_BINDINGS_FIELD] = _compile_job_param_bindings(task, inputs[PARAM_BINDINGS_FIELD])


def _template_binding_name(binding: dict[str, Any]) -> str:
    name = binding.get("name")
    if isinstance(name, str) and name.strip():
        return name.strip()
    return ""


def _compile_job_param_bindings(task: dict[str, Any], bindings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    compiled = []
    for position, binding in enumerate(bindings, 1):
        name = _template_binding_name(binding)
        # 带名字但未标记改过的值不进入流程；加密默认值和脱敏占位符都留在作业平台。
        if name and binding.get("is_modified") is not True:
            compiled.append({"kind": "literal", "name": name, "is_modified": False})
            continue
        extra = {"name": name} if name else {}
        if binding.get("is_modified") is True:
            extra["is_modified"] = True
        if binding["kind"] == "literal":
            try:
                encoded = encode_job_literal(binding["value"])
            except (TypeError, ValueError, RecursionError):
                raise _invalid_job_input(task, PARAM_BINDINGS_FIELD, f"执行参数 {position} 的字面量无法编码") from None
            compiled.append({"kind": "literal", "encoded": encoded, **extra})
        else:
            expression = re.sub(r"\$\{system\.([a-z_]+)}", r"${workflow.input.__system.\1}", binding["expression"])
            compiled.append({"kind": "reference", "value": expression, **extra})
    probe = []
    for binding in compiled:
        if binding.get("is_modified") is False:
            probe.append({"kind": "reference", "value": ""})
        elif binding["kind"] == "literal":
            probe.append({"kind": "literal", "encoded": binding["encoded"]})
        else:
            probe.append({"kind": "reference", "value": ""})
    try:
        job_bound_params(probe)
    except ValueError as error:
        raise _invalid_job_input(task, PARAM_BINDINGS_FIELD, str(error)) from None
    return compiled


def restore_job_execution_inputs(definition: dict[str, Any]) -> dict[str, Any]:
    restored = copy.deepcopy(definition)
    for task in _walk_tasks(restored.get("tasks") or []):
        inputs = task.get("inputParameters")
        if task.get("name") != JOB_EXECUTE_ATOM or task.get("type") != "SIMPLE" or not isinstance(inputs, dict):
            continue
        try:
            script = inputs.get("script_content")
            if isinstance(script, dict):
                inputs["script_content"] = job_script_content(script)
            elif isinstance(script, str):
                inputs["script_content"] = script.replace("$${", "${")
            if PARAM_BINDINGS_FIELD in inputs:
                inputs[PARAM_BINDINGS_FIELD] = [_restore_job_param_binding(binding) for binding in inputs[PARAM_BINDINGS_FIELD]]
        except (KeyError, TypeError, ValueError):
            raise DefinitionValidationError(f"节点 {task['taskReferenceName']} 的已发布作业脚本或执行参数无效") from None
    return restored


def _restore_job_param_binding(binding: dict[str, Any]) -> dict[str, Any]:
    if binding.get("is_modified") is False:
        restored = {"kind": "literal", "value": "", "is_modified": False}
    elif binding["kind"] == "literal":
        value = decode_job_literal(binding["encoded"], MAX_PARAM_LENGTH, "执行参数字面量无效")
        restored = {"kind": "literal", "value": value}
        if binding.get("is_modified") is True:
            restored["is_modified"] = True
    elif binding["kind"] == "reference":
        expression = re.sub(r"\$\{workflow\.input\.__system\.([a-z_]+)}", r"${system.\1}", binding["value"])
        restored = {"kind": "reference", "expression": expression}
        if binding.get("is_modified") is True:
            restored["is_modified"] = True
    else:
        raise ValueError("执行参数绑定无效")
    if binding.get("name"):
        restored["name"] = binding["name"]
    return restored


def build_blank_definition() -> dict[str, Any]:
    """Return an editable draft with no implicit workflow nodes."""
    return {
        "name": "workflow_draft",
        "description": "",
        "version": 1,
        "schemaVersion": 2,
        "ownerEmail": "bklite@weops.com",
        "inputParameters": [],
        "outputParameters": {},
        "tasks": [],
        "restartable": True,
        "workflowStatusListenerEnabled": False,
    }


def build_blank_canvas_metadata() -> dict[str, Any]:
    input_schema = {
        "type": "object",
        "properties": {},
        "required": [],
        "additionalProperties": False,
    }
    return {
        "control_flow_mode": "EDGES",
        "trigger_nodes": [],
        "return_nodes": [],
        "edges": [],
        "input_schema": copy.deepcopy(input_schema),
        "data_contract": {
            "version": 1,
            "systemContextVersion": 1,
            "inputs": [],
            "constants": [],
            "outputs": [],
        },
        "risk_summary": {
            "level": "low",
            "description": "空白流程，尚未添加节点。",
        },
    }


def build_health_inspection_definition() -> dict[str, Any]:
    return {
        "name": "health_inspection_draft",
        "description": "主机健康巡检：选择目标主机，按发布版本中的脚本和模板生成报告并通知",
        "version": 1,
        "schemaVersion": 2,
        "ownerEmail": "bklite@weops.com",
        "inputParameters": ["targets", "team", "actor", "execution_id"],
        "outputParameters": {},
        "tasks": [
            {
                "name": "bklite_job_execute",
                "taskReferenceName": "scan",
                "type": "SIMPLE",
                "inputParameters": {
                    "targets": "${workflow.input.targets}",
                    "script_type": "shell",
                    "script_content": "",
                    "execution_params": "",
                    "timeout_seconds": 600,
                    "team": "${workflow.input.team}",
                    "actor": "${workflow.input.actor}",
                    "execution_id": "${workflow.input.execution_id}",
                },
            },
            {
                "name": "bklite_data_transform",
                "taskReferenceName": "summarize",
                "type": "SIMPLE",
                "inputParameters": health_transform_input("${scan.output}"),
            },
            {
                "name": "bklite_document_render",
                "taskReferenceName": "report",
                "type": "SIMPLE",
                "inputParameters": {
                    "data": "${summarize.output}",
                    "execution_id": "${workflow.input.execution_id}",
                    "team": "${workflow.input.team}",
                },
            },
            {
                "name": "bklite_notification",
                "taskReferenceName": "notify",
                "type": "SIMPLE",
                "inputParameters": {
                    "notification_type": "EMAIL",
                    "recipients": ["${workflow.input.__system.actor_name}"],
                    "title": "主机健康巡检报告",
                    "body": "主机健康巡检已完成。",
                    "report_artifact": "${report.output.artifact}",
                    "team": "${workflow.input.team}",
                    "execution_id": "${workflow.input.execution_id}",
                },
            },
        ],
        "restartable": True,
        "workflowStatusListenerEnabled": False,
    }


def build_health_inspection_canvas_metadata() -> dict[str, Any]:
    target_schema = {
        "type": "array",
        "title": "目标主机",
        "items": {
            "type": "string",
            "pattern": r"^(node:[^:]+|manual:[0-9]+)$",
        },
        "minItems": 1,
        "maxItems": 100,
        "uniqueItems": True,
        "x-widget": "target-selector",
        "x-target-binding": {
            "mode": "runtime",
            "allowedSources": ["node_mgmt", "job_mgmt"],
            "allowedOperatingSystems": ["linux", "windows"],
            "minCount": 1,
            "maxCount": 100,
        },
    }
    input_properties = {
        "targets": copy.deepcopy(target_schema),
    }
    return {
        "control_flow_mode": "EDGES",
        "trigger_nodes": [
            {
                "id": "trigger_form",
                "name": "健康巡检表单",
                "trigger_type": "FORM",
                "input_schema": {
                    "type": "object",
                    "properties": copy.deepcopy(input_properties),
                    "required": ["targets"],
                    "additionalProperties": False,
                },
                "config": {},
            }
        ],
        "return_nodes": [],
        "edges": [
            {"id": "trigger-scan", "source": "trigger_form", "target": "scan"},
            {"id": "scan-summarize", "source": "scan", "target": "summarize"},
            {"id": "summarize-report", "source": "summarize", "target": "report"},
            {"id": "report-notify", "source": "report", "target": "notify"},
        ],
        "input_schema": {
            "type": "object",
            "properties": copy.deepcopy(input_properties),
            "required": ["targets"],
            "additionalProperties": False,
        },
        "input_ui_schema": {
            "targets": {"ui:widget": "target-selector"},
        },
        "data_contract": {
            "version": 1,
            "systemContextVersion": 1,
            "inputs": [
                {
                    "parameterId": "input:targets",
                    "key": "targets",
                    "name": "目标主机",
                    "schema": copy.deepcopy(target_schema),
                    "required": True,
                    "group": "basic",
                    "order": 0,
                    "sensitive": False,
                    "ui": {
                        "widget": "target-selector",
                        "targetBinding": {
                            "mode": "runtime",
                            "allowedSources": ["node_mgmt", "job_mgmt"],
                            "allowedOperatingSystems": ["linux", "windows"],
                            "minCount": 1,
                            "maxCount": 100,
                        },
                    },
                },
            ],
            "constants": [],
            "outputs": [],
        },
        "risk_summary": {
            "level": "low",
            "description": "在授权主机上执行只读健康采集并生成巡检报告。",
        },
    }
