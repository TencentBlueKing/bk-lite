"""按团队幂等写入条件组 / 汇聚 Demo 实例内置流程。

画布上保存的是编排草稿（顶层节点 + edges + condition_nodes），
发布版本保存编译后的 Conductor 定义。模版市场复制走草稿，侧栏才能点开。
"""

from __future__ import annotations

import copy
from typing import Any

from django.db import transaction

from apps.core.logger import workflow_logger as logger
from apps.workflow.models import Workflow, WorkflowVersion
from apps.workflow.services.atom_registry import ensure_platform_atom
from apps.workflow.services.atoms import TASK_DEFINITIONS, atom_catalog_payload
from apps.workflow.services.builtin_workflows import builtin_engine_name
from apps.workflow.services.conductor import ConductorUnavailable, _comparable_workflow_definition, workflow_definition_digest
from apps.workflow.services.data_contracts import validate_and_compile_workflow_data_contract
from apps.workflow.services.definitions import _walk_tasks, prepare_definition_for_publish
from apps.workflow.services.graph_compiler import compile_canvas_graph
from apps.workflow.services.orchestration_contract import validate_orchestration_metadata
from apps.workflow.services.triggers import sync_published_triggers

LEARNING_CONDITION_EXITS_KEY = "condition_group_or_exits"
LEARNING_GROUPS_RELATION_KEY = "condition_groups_relation_or"
LEARNING_JOIN_KEY = "explicit_join_three"
LEARNING_BRANCH_JOIN_KEY = "branch_then_join"
LEARNING_ATOM_KEY = "bklite_data_transform"
LEARNING_JOIN_TIMEOUT_SECONDS = 1800

_TERM = {
    "EQ": lambda index: f"$.left_{index} == $.right_{index}",
    "NEQ": lambda index: f"$.left_{index} != $.right_{index}",
    "CONTAINS": lambda index: f"$.left_{index}.indexOf($.right_{index}) >= 0",
}


def _schema(properties: dict[str, Any] | None = None, required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties or {},
        "required": required or [],
        "additionalProperties": False,
    }


def _rule(left: str, operator: str, right: Any) -> dict[str, Any]:
    return {"left": left, "operator": operator, "rightKind": "literal", "right": right}


def _group(group_id: str, logic: str, rules: list[dict[str, Any]]) -> dict[str, Any]:
    return {"id": group_id, "logic": logic, "rules": rules}


def _exit(exit_id: str, name: str, order: int, groups_relation: str, groups: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "id": exit_id,
        "name": name,
        "order": order,
        "groupsRelation": groups_relation,
        "groups": groups,
    }


def _compile_exit_expression(exit_config: dict[str, Any], start: int) -> tuple[str, int]:
    index = start
    groups: list[str] = []
    for group in exit_config["groups"]:
        separator = " && " if group["logic"] == "AND" else " || "
        parts = [_TERM[rule["operator"]](index + offset) for offset, rule in enumerate(group["rules"])]
        groups.append(f"({separator.join(parts)})")
        index += len(group["rules"])
    if len(groups) == 1:
        return groups[0], index
    separator = " && " if exit_config["groupsRelation"] == "AND" else " || "
    return f"({separator.join(groups)})", index


def _condition_task(reference: str, exits: list[dict[str, Any]]) -> dict[str, Any]:
    """按组括号生成表达式。输入序号跨组连续，避免后一组盖掉前一组的 left_0。"""
    index = 0
    inputs: dict[str, Any] = {}
    texts: list[str] = []
    for exit_config in exits:
        cursor = index
        for group in exit_config["groups"]:
            for rule in group["rules"]:
                inputs[f"left_{cursor}"] = rule["left"]
                inputs[f"right_{cursor}"] = rule["right"]
                cursor += 1
        text, index = _compile_exit_expression(exit_config, index)
        texts.append(text)
    expression = "'false'"
    for exit_index in range(len(exits) - 1, -1, -1):
        expression = f"{texts[exit_index]} ? '{exits[exit_index]['id']}' : {expression}"
    return {
        "name": "condition",
        "taskReferenceName": reference,
        "type": "SWITCH",
        "inputParameters": inputs,
        "evaluatorType": "javascript",
        "expression": expression,
        "decisionCases": {exit_config["id"]: [] for exit_config in exits},
        "defaultCase": [],
    }


def _notice(reference: str, body: str) -> dict[str, Any]:
    """占位步骤只在本地回写步骤名，不依赖邮件渠道，下游可以直接读取。"""
    return {
        "name": LEARNING_ATOM_KEY,
        "taskReferenceName": reference,
        "type": "SIMPLE",
        "inputParameters": {
            "data": {"step": body},
            "queries": [{"name": "ready", "sql": "SELECT json_extract(payload, '$.step') AS step FROM input"}],
        },
    }


def _join(reference: str, upstream: list[str]) -> dict[str, Any]:
    return {
        "name": "join",
        "taskReferenceName": reference,
        "type": "JOIN",
        "joinOn": list(upstream),
        "timeoutSeconds": LEARNING_JOIN_TIMEOUT_SECONDS,
        "timeoutPolicy": "TIME_OUT_WF",
        "inputParameters": {"timeoutSeconds": LEARNING_JOIN_TIMEOUT_SECONDS},
    }


def _definition(description: str, tasks: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "name": "workflow_builtin_learning_draft",
        "description": description,
        "version": 1,
        "schemaVersion": 2,
        "ownerEmail": "bklite@weops.com",
        "inputParameters": [],
        "outputParameters": {},
        "tasks": tasks,
        "restartable": True,
        "workflowStatusListenerEnabled": False,
    }


def _edge(source: str, target: str, handle: str | None = None) -> dict[str, Any]:
    edge: dict[str, Any] = {"id": f"{source}-{handle or 'out'}-{target}", "source": source, "target": target}
    if handle:
        edge["sourceHandle"] = handle
    return edge


def _metadata(
    *,
    trigger_name: str,
    properties: dict[str, Any],
    edges: list[dict[str, Any]],
    titles: dict[str, str],
    positions: dict[str, dict[str, int]],
    condition_nodes: dict[str, Any],
    description: str,
) -> dict[str, Any]:
    input_schema = _schema(properties)
    return {
        "control_flow_mode": "EDGES",
        "trigger_nodes": [
            {
                "id": "trigger_form",
                "name": trigger_name,
                "trigger_type": "FORM",
                "input_schema": input_schema,
                "config": {},
            }
        ],
        "return_nodes": [],
        "positions": {"trigger_form": {"x": 40, "y": 220}, **positions},
        "node_titles": titles,
        "edges": edges,
        "condition_nodes": condition_nodes,
        "input_schema": copy.deepcopy(input_schema),
        "data_contract": {
            "version": 1,
            "systemContextVersion": 1,
            "inputs": [],
            "constants": [],
            "outputs": [],
        },
        "risk_summary": {"level": "low", "description": description},
    }


def _at(x: int, y: int) -> dict[str, int]:
    return {"x": x, "y": y}


def _condition_exits_workflow() -> dict[str, Any]:
    exits = [
        _exit(
            "success",
            "成功",
            0,
            "AND",
            [_group("group_1", "AND", [_rule("${workflow.input.result_code}", "EQ", 0)])],
        ),
        _exit(
            "fail",
            "失败",
            1,
            "AND",
            [
                _group(
                    "group_1",
                    "OR",
                    [
                        _rule("${workflow.input.result_code}", "NEQ", 0),
                        _rule("${workflow.input.error_message}", "CONTAINS", "failed"),
                    ],
                )
            ],
        ),
    ]
    tasks = [
        _notice("scan_script", "执行巡检脚本（学习占位）"),
        _condition_task("condition_a", exits),
        _notice("archive_result", "归档结果（学习占位）"),
        _notice("send_alert", "发告警（学习占位）"),
        _notice("manual_review", "人工复核（学习占位）"),
    ]
    description = "Demo 实例，条件组示例。成功出口判断结果码等于 0；失败出口组内 OR（结果码不等于 0，或错误信息包含 failed）；其余走不匹配。复制后打开条件侧栏可看到规则组。"
    return {
        "key": LEARNING_CONDITION_EXITS_KEY,
        "name": "Demo 实例：条件组多出口分流",
        "description": description,
        "definition": _definition(description, tasks),
        "metadata": _metadata(
            trigger_name="巡检结果",
            properties={
                "result_code": {"type": "integer", "title": "结果码"},
                "error_message": {"type": "string", "title": "错误信息"},
            },
            edges=[
                _edge("trigger_form", "scan_script"),
                _edge("scan_script", "condition_a"),
                _edge("condition_a", "archive_result", "success"),
                _edge("condition_a", "send_alert", "fail"),
                _edge("condition_a", "manual_review", "false"),
            ],
            titles={
                "scan_script": "执行巡检脚本",
                "condition_a": "条件分支",
                "archive_result": "归档结果",
                "send_alert": "发告警",
                "manual_review": "人工复核",
            },
            positions={
                "scan_script": _at(280, 220),
                "condition_a": _at(520, 220),
                "archive_result": _at(800, 40),
                "send_alert": _at(800, 220),
                "manual_review": _at(800, 400),
            },
            condition_nodes={"condition_a": {"presentation": "grouped", "exits": exits}},
            description=description,
        ),
    }


def _groups_relation_workflow() -> dict[str, Any]:
    exits = [
        _exit(
            "publish",
            "可发布",
            0,
            "OR",
            [
                _group(
                    "group_1",
                    "AND",
                    [
                        _rule("${workflow.input.env}", "EQ", "prod"),
                        _rule("${workflow.input.region}", "EQ", "cn"),
                    ],
                ),
                _group("group_2", "AND", [_rule("${workflow.input.force_release}", "EQ", True)]),
            ],
        )
    ]
    tasks = [
        _notice("read_change", "读变更单（学习占位）"),
        _condition_task("condition_e", exits),
        _notice("run_release", "执行发布（学习占位）"),
        _notice("manual_review", "人工复核（学习占位）"),
    ]
    description = "Demo 实例，条件组示例。同一出口两组、组间 OR：（环境等于 prod 且区域等于 cn）或强制放行。复制后打开条件侧栏可看到组间关系与预览。"
    return {
        "key": LEARNING_GROUPS_RELATION_KEY,
        "name": "Demo 实例：条件组间 OR",
        "description": description,
        "definition": _definition(description, tasks),
        "metadata": _metadata(
            trigger_name="变更单",
            properties={
                "env": {"type": "string", "title": "环境"},
                "region": {"type": "string", "title": "区域"},
                "force_release": {"type": "boolean", "title": "强制放行"},
            },
            edges=[
                _edge("trigger_form", "read_change"),
                _edge("read_change", "condition_e"),
                _edge("condition_e", "run_release", "publish"),
                _edge("condition_e", "manual_review", "false"),
            ],
            titles={
                "read_change": "读变更单",
                "condition_e": "条件分支",
                "run_release": "执行发布",
                "manual_review": "人工复核",
            },
            positions={
                "read_change": _at(280, 220),
                "condition_e": _at(520, 220),
                "run_release": _at(800, 80),
                "manual_review": _at(800, 360),
            },
            condition_nodes={"condition_e": {"presentation": "grouped", "exits": exits}},
            description=description,
        ),
    }


def _explicit_join_workflow() -> dict[str, Any]:
    tasks = [
        _notice("prepare_change", "变更准备（学习占位）"),
        _notice("pull_hosts", "拉主机清单（学习占位）"),
        _notice("pull_ticket", "拉变更单（学习占位）"),
        _notice("confirm_backup", "备份确认（学习占位）"),
        _join("join_z", ["pull_hosts", "pull_ticket", "confirm_backup"]),
        _notice("apply_change", "执行变更（学习占位）"),
    ]
    description = "Demo 实例，汇聚示例。主机清单、变更单、备份确认三路汇入显式汇聚，全到齐后执行变更；超时 30 分钟按失败处理。复制后打开汇聚侧栏可看到超时。"
    return {
        "key": LEARNING_JOIN_KEY,
        "name": "Demo 实例：汇聚三入一出",
        "description": description,
        "definition": _definition(description, tasks),
        "metadata": _metadata(
            trigger_name="变更准备",
            properties={},
            edges=[
                _edge("trigger_form", "prepare_change"),
                _edge("prepare_change", "pull_hosts"),
                _edge("prepare_change", "pull_ticket"),
                _edge("prepare_change", "confirm_backup"),
                _edge("pull_hosts", "join_z"),
                _edge("pull_ticket", "join_z"),
                _edge("confirm_backup", "join_z"),
                _edge("join_z", "apply_change"),
            ],
            titles={
                "prepare_change": "变更准备",
                "pull_hosts": "拉主机清单",
                "pull_ticket": "拉变更单",
                "confirm_backup": "备份确认",
                "join_z": "汇聚",
                "apply_change": "执行变更",
            },
            positions={
                "prepare_change": _at(280, 220),
                "pull_hosts": _at(520, 40),
                "pull_ticket": _at(520, 220),
                "confirm_backup": _at(520, 400),
                "join_z": _at(800, 220),
                "apply_change": _at(1060, 220),
            },
            condition_nodes={},
            description=description,
        ),
    }


def _branch_then_join_workflow() -> dict[str, Any]:
    exits = [
        _exit(
            "prod",
            "prod",
            0,
            "AND",
            [_group("group_1", "AND", [_rule("${workflow.input.env}", "EQ", "prod")])],
        )
    ]
    tasks = [
        _condition_task("condition_b", exits),
        _notice("prod_ready", "进入生产发布（学习占位）"),
        _notice("approve", "审批（学习占位）"),
        _notice("backup", "备份（学习占位）"),
        _join("join_y", ["approve", "backup"]),
        _notice("publish_release", "发布（学习占位）"),
        _notice("notify_skip", "发通知（学习占位）"),
    ]
    description = "Demo 实例，条件组与汇聚示例。prod 出口后审批和备份并行汇聚再发布；不匹配出口单独通知，互斥出口不直连同一汇聚。"
    return {
        "key": LEARNING_BRANCH_JOIN_KEY,
        "name": "Demo 实例：条件组分支后再汇聚",
        "description": description,
        "definition": _definition(description, tasks),
        "metadata": _metadata(
            trigger_name="环境分流",
            properties={"env": {"type": "string", "title": "环境"}},
            edges=[
                _edge("trigger_form", "condition_b"),
                _edge("condition_b", "prod_ready", "prod"),
                _edge("prod_ready", "approve"),
                _edge("prod_ready", "backup"),
                _edge("approve", "join_y"),
                _edge("backup", "join_y"),
                _edge("join_y", "publish_release"),
                _edge("condition_b", "notify_skip", "false"),
            ],
            titles={
                "condition_b": "条件分支",
                "prod_ready": "进入生产发布",
                "approve": "审批",
                "backup": "备份",
                "join_y": "汇聚",
                "publish_release": "发布",
                "notify_skip": "发通知",
            },
            positions={
                "condition_b": _at(280, 220),
                "prod_ready": _at(520, 80),
                "approve": _at(760, 0),
                "backup": _at(760, 160),
                "join_y": _at(1000, 80),
                "publish_release": _at(1240, 80),
                "notify_skip": _at(520, 400),
            },
            condition_nodes={"condition_b": {"presentation": "grouped", "exits": exits}},
            description=description,
        ),
    }


def build_builtin_learning_workflows() -> list[dict[str, Any]]:
    return [
        _condition_exits_workflow(),
        _groups_relation_workflow(),
        _explicit_join_workflow(),
        _branch_then_join_workflow(),
    ]


def _task_references(definition: dict[str, Any]) -> set[str]:
    return {task["taskReferenceName"] for task in _walk_tasks(definition.get("tasks") or []) if isinstance(task.get("taskReferenceName"), str)}


def _same_published_body(left: dict[str, Any], right: dict[str, Any]) -> bool:
    return workflow_definition_digest(_comparable_workflow_definition(left)) == workflow_definition_digest(_comparable_workflow_definition(right))


def compile_learning_workflow(item: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """返回画布草稿元数据和可注册的编译定义（尚未写入版本号）。"""
    metadata = validate_orchestration_metadata(item["metadata"], task_references=_task_references(item["definition"]))
    compiled = compile_canvas_graph(item["definition"], metadata)
    catalog = {entry["key"]: entry for entry in atom_catalog_payload()}
    compiled, metadata = validate_and_compile_workflow_data_contract(
        compiled,
        metadata,
        atom_catalog=catalog,
        strict=True,
    )
    return metadata, compiled


def _published_definition(compiled: dict[str, Any], *, engine_name: str) -> dict[str, Any]:
    existing = Workflow.all_objects.filter(engine_name=engine_name).only("id", "current_version").first()
    version = existing.current_version if existing is not None and existing.current_version else 1
    definition = prepare_definition_for_publish(compiled, engine_name=engine_name, version=version)
    if existing is None or not existing.current_version:
        return definition
    snapshot = WorkflowVersion.objects.filter(workflow_id=existing.pk, version=existing.current_version).only("definition").first()
    current = snapshot.definition if snapshot is not None and isinstance(snapshot.definition, dict) else {}
    if current and _same_published_body(definition, current):
        return definition
    return prepare_definition_for_publish(compiled, engine_name=engine_name, version=version + 1)


def ensure_builtin_learning_workflows(
    *,
    team_id: int,
    username: str,
    domain: str = "domain.com",
    register_conductor: bool = True,
) -> list[Workflow]:
    """为单个团队幂等确保条件组 / 汇聚学习流程已发布。"""
    if team_id <= 0:
        raise ValueError("team_id 非法")
    platform_catalog = {entry["key"]: entry for entry in atom_catalog_payload()}
    if LEARNING_ATOM_KEY not in platform_catalog:
        raise RuntimeError(f"缺少平台原子: {LEARNING_ATOM_KEY}")

    prepared: list[dict[str, Any]] = []
    for item in build_builtin_learning_workflows():
        engine_name = builtin_engine_name(team_id, item["key"])
        metadata, compiled = compile_learning_workflow(item)
        published = _published_definition(compiled, engine_name=engine_name)
        authored = copy.deepcopy(item["definition"])
        authored["name"] = engine_name
        prepared.append(
            {
                **item,
                "engine_name": engine_name,
                "metadata": metadata,
                "authored": authored,
                "published": published,
            }
        )

    if register_conductor:
        try:
            from apps.workflow.services.builtin_workflows import ConductorClient

            conductor = ConductorClient()
            conductor.register_task_definitions(TASK_DEFINITIONS)
            for item in prepared:
                conductor.register_workflow(item["published"])
        except ConductorUnavailable as error:
            logger.warning("内置学习流程 Conductor 注册跳过: %s", error)

    created: list[Workflow] = []
    with transaction.atomic():
        ensure_platform_atom(platform_catalog[LEARNING_ATOM_KEY], username=username, domain=domain)
        for item in prepared:
            version = item["published"]["version"]
            workflow, _ = Workflow.all_objects.update_or_create(
                engine_name=item["engine_name"],
                defaults={
                    "name": item["name"],
                    "description": item["description"],
                    "team": [team_id],
                    "status": Workflow.Status.PUBLISHED,
                    "definition": item["authored"],
                    "canvas_metadata": item["metadata"],
                    "trigger_types": [trigger["trigger_type"] for trigger in item["metadata"]["trigger_nodes"]],
                    "current_version": version,
                    "enabled": True,
                    "is_builtin": True,
                    "has_draft": False,
                    "draft_revision": 1,
                    "draft_base_version": version,
                    "deleted_at": None,
                    "deleted_by": "",
                    "deleted_by_domain": "",
                    "created_by": username,
                    "updated_by": username,
                    "domain": domain,
                    "updated_by_domain": domain,
                },
            )
            WorkflowVersion.objects.update_or_create(
                workflow=workflow,
                version=version,
                defaults={
                    "definition": item["published"],
                    "canvas_metadata": item["metadata"],
                    "resource_snapshot": {"builtin": True, "atoms": [{"key": LEARNING_ATOM_KEY}]},
                    "change_summary": {"summary": "条件组 / 汇聚 Demo 实例"},
                    "created_by": username,
                    "domain": domain,
                },
            )
            sync_published_triggers(workflow, item["metadata"], username=username, domain=domain)
            created.append(workflow)
    return created
