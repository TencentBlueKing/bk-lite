from __future__ import annotations

import copy
from collections import defaultdict, deque
from typing import Any

from apps.workflow.services.definitions import DefinitionValidationError, validate_condition_nodes


def _is_explicit_join(task: Any) -> bool:
    return (
        isinstance(task, dict)
        and task.get("type") == "JOIN"
        and task.get("name") == "join"
        and not str(task.get("taskReferenceName") or "").startswith("__auto_")
    )


def _explicit_join_timeout(task: dict[str, Any]) -> int:
    candidates = [task.get("timeoutSeconds")]
    inputs = task.get("inputParameters")
    if isinstance(inputs, dict):
        candidates.append(inputs.get("timeoutSeconds"))
    for value in candidates:
        if isinstance(value, bool) or not isinstance(value, int):
            continue
        if 1 <= value <= 604800:
            return value
    reference = task.get("taskReferenceName")
    raise DefinitionValidationError(f"汇聚节点 {reference} 必须配置 1 到 604800 秒的超时，超时后失败")


def _exclusive_condition_exit(start: str, incoming: dict[str, list[tuple[str, str | None]]], condition_ids: set[str]) -> tuple[str, str] | None:
    current = start
    seen: set[str] = set()
    while current not in seen:
        seen.add(current)
        edges = incoming.get(current) or []
        if len(edges) != 1:
            return None
        source, handle = edges[0]
        if source in condition_ids and handle:
            return source, str(handle)
        current = source
    return None


def _validate_explicit_joins(task_map: dict[str, dict[str, Any]], edges: list[dict[str, Any]]) -> None:
    joins = [reference for reference, task in task_map.items() if _is_explicit_join(task)]
    if not joins:
        return
    incoming: dict[str, list[tuple[str, str | None]]] = defaultdict(list)
    for edge in edges:
        source, target = edge.get("source"), edge.get("target")
        if isinstance(source, str) and isinstance(target, str):
            incoming[target].append((source, edge.get("sourceHandle")))
    condition_ids = {reference for reference, task in task_map.items() if task.get("type") == "SWITCH" and task.get("name") == "condition"}
    for join_id in joins:
        task_incoming = [(source, handle) for source, handle in incoming.get(join_id, []) if source in task_map]
        if len(task_incoming) < 2:
            raise DefinitionValidationError(f"汇聚节点 {join_id} 至少需要两条入边")
        if sum(1 for edge in edges if edge.get("source") == join_id) > 1:
            raise DefinitionValidationError(f"汇聚节点 {join_id} 只能有一条出边")
        _explicit_join_timeout(task_map[join_id])
        found: list[tuple[str, str]] = []
        for source, handle in incoming.get(join_id, []):
            if source in condition_ids and handle:
                found.append((source, str(handle)))
                continue
            exclusive = _exclusive_condition_exit(source, incoming, condition_ids)
            if exclusive:
                found.append(exclusive)
        grouped: dict[str, set[str]] = defaultdict(set)
        for condition_id, handle in found:
            grouped[condition_id].add(handle)
        for condition_id, handles in grouped.items():
            if len(handles) > 1:
                raise DefinitionValidationError(f"汇聚节点 {join_id} 不能接入条件节点 {condition_id} 的多条互斥出口")


def _descendants(start: str, adjacency: dict[str, list[str]]) -> dict[str, int]:
    distances = {start: 0}
    pending = deque([start])
    while pending:
        current = pending.popleft()
        for target in adjacency.get(current, []):
            if target not in distances:
                distances[target] = distances[current] + 1
                pending.append(target)
    return distances


def _convergence(successors: list[str], adjacency: dict[str, list[str]]) -> str | None:
    distances = [_descendants(item, adjacency) for item in successors]
    common = set(distances[0])
    for item in distances[1:]:
        common.intersection_update(item)
    if not common:
        return None
    return min(common, key=lambda node: (max(item[node] for item in distances), sum(item[node] for item in distances), node))


def compile_canvas_graph(definition: Any, canvas_metadata: Any) -> dict[str, Any]:  # noqa: C901
    """Compile the user-authored edge DAG into Conductor's structured task DSL.

    The authored definition contains business/control nodes only. Hidden FORK_JOIN and
    JOIN stay compiler details. An explicit join (name join) replaces the hidden JOIN
    when that node is the convergence of a fan-out.
    """
    if not isinstance(definition, dict) or not isinstance(canvas_metadata, dict):
        raise DefinitionValidationError("流程定义和画布元数据必须是 JSON 对象")
    validate_condition_nodes(canvas_metadata)
    if canvas_metadata.get("control_flow_mode") != "EDGES":
        return copy.deepcopy(definition)

    authored = definition.get("tasks")
    if not isinstance(authored, list):
        raise DefinitionValidationError("Conductor DSL 至少需要一个 tasks 节点")
    if any(
        task.get("type") == "FORK_JOIN" or task.get("forkTasks") or (task.get("type") == "JOIN" and not _is_explicit_join(task))
        for task in authored
        if isinstance(task, dict)
    ):
        raise DefinitionValidationError("连线模式不允许手工配置 FORK_JOIN/JOIN")

    task_map = {
        task.get("taskReferenceName"): copy.deepcopy(task)
        for task in authored
        if isinstance(task, dict) and isinstance(task.get("taskReferenceName"), str)
    }
    if len(task_map) != len(authored):
        raise DefinitionValidationError("连线模式要求所有业务节点位于画布顶层且引用唯一")
    if not task_map:
        return copy.deepcopy(definition)

    trigger_ids = {item.get("id") for item in canvas_metadata.get("trigger_nodes", []) if isinstance(item, dict)}
    return_ids = {item.get("id") for item in canvas_metadata.get("return_nodes", []) if isinstance(item, dict)}
    adjacency: dict[str, list[str]] = defaultdict(list)
    terminal_adjacency: dict[str, list[str]] = defaultdict(list)
    edge_handles: dict[tuple[str, str], str | None] = {}
    entries: list[str] = []
    for edge in canvas_metadata.get("edges", []):
        if not isinstance(edge, dict):
            continue
        source, target = edge.get("source"), edge.get("target")
        if source in trigger_ids and target in task_map and target not in entries:
            entries.append(target)
        if source in task_map and target in task_map and target not in adjacency[source]:
            adjacency[source].append(target)
            edge_handles[(source, target)] = edge.get("sourceHandle")
        if source in task_map and target in return_ids and target not in terminal_adjacency[source]:
            terminal_adjacency[source].append(target)
            edge_handles[(source, target)] = edge.get("sourceHandle")
    if len(entries) != 1:
        raise DefinitionValidationError("连线模式要求所有触发器进入同一个首节点")
    _validate_explicit_joins(task_map, [edge for edge in canvas_metadata.get("edges", []) if isinstance(edge, dict)])

    emitted: set[str] = set()

    def compile_sequence(start: str, stop: str | None = None) -> tuple[list[dict[str, Any]], str]:
        result: list[dict[str, Any]] = []
        current = start
        last = start
        while current != stop:
            if current in emitted:
                raise DefinitionValidationError(f"画布分支不是可结构化的 DAG，节点 {current} 被多条路径重复进入")
            emitted.add(current)
            task = copy.deepcopy(task_map[current])
            successors = adjacency.get(current, [])
            terminal_successors = terminal_adjacency.get(current, [])
            last = current
            # 条件节点即使只连接一个出口，后继也必须留在对应 case 内。
            if task.get("type") != "SWITCH" and len(successors) + len(terminal_successors) <= 1:
                result.append(task)
                if not successors or successors[0] == stop:
                    break
                current = successors[0]
                continue

            if task.get("type") != "SWITCH" and terminal_successors:
                raise DefinitionValidationError(f"节点 {current} 只有条件分支可以同时连接响应节点和后续任务")

            convergence = _convergence(successors, adjacency) if len(successors) > 1 and not terminal_successors else None
            if stop is not None and convergence is None:
                convergence = stop
            branches: list[tuple[str, list[dict[str, Any]], str]] = []
            for successor in successors:
                branch, terminal = compile_sequence(successor, convergence)
                if not branch and task.get("type") != "SWITCH":
                    raise DefinitionValidationError(f"节点 {current} 存在空分支")
                label = str(edge_handles.get((current, successor)) or len(branches))
                branches.append((label, branch, terminal))
            for terminal in terminal_successors:
                label = str(edge_handles.get((current, terminal)) or len(branches))
                branches.append((label, [], current))

            if task.get("type") == "SWITCH":
                authored_cases = task.get("decisionCases") if isinstance(task.get("decisionCases"), dict) else {}
                cases = {label: [] for label in authored_cases}
                # 旧 true/false 仍留在 decisionCases。命名出口的「不匹配」不再占 case 键，边 handle false 进 defaultCase。
                keep_false_in_cases = "false" in authored_cases
                routed_default = list(task.get("defaultCase") or []) if not keep_false_in_cases and isinstance(task.get("defaultCase"), list) else []
                for label, branch, _terminal in branches:
                    if label in cases:
                        cases[label] = branch
                    elif label == "false" and not keep_false_in_cases:
                        routed_default = branch
                    else:
                        cases[label] = branch
                task["decisionCases"] = cases
                task["defaultCase"] = [] if keep_false_in_cases else routed_default
                result.append(task)
            else:
                result.append(task)
                convergence_task = task_map.get(convergence) if convergence and convergence != stop else None
                if _is_explicit_join(convergence_task):
                    join_reference = str(convergence)
                    if join_reference in emitted:
                        raise DefinitionValidationError(f"画布分支不是可结构化的 DAG，节点 {join_reference} 被多条路径重复进入")
                    join_task = copy.deepcopy(convergence_task)
                    join_on = [terminal for _, _, terminal in branches]
                    timeout = _explicit_join_timeout(join_task)
                    join_task["joinOn"] = join_on
                    join_task["timeoutSeconds"] = timeout
                    join_task["timeoutPolicy"] = "TIME_OUT_WF"
                    join_inputs = dict(join_task.get("inputParameters") or {})
                    join_inputs["timeoutSeconds"] = timeout
                    join_task["inputParameters"] = join_inputs
                    result.extend(
                        [
                            {
                                "name": "__auto_parallel",
                                "taskReferenceName": f"__auto_fork_{current}",
                                "type": "FORK_JOIN",
                                "forkTasks": [branch for _, branch, _ in branches],
                            },
                            join_task,
                        ]
                    )
                    emitted.add(join_reference)
                    last = join_reference
                    nxt = adjacency.get(join_reference, [])
                    if len(nxt) > 1:
                        raise DefinitionValidationError(f"汇聚节点 {join_reference} 只能有一条出边")
                    if not nxt or nxt[0] == stop:
                        break
                    current = nxt[0]
                    continue
                fork_reference = f"__auto_fork_{current}"
                join_reference = f"__auto_join_{current}"
                result.extend(
                    [
                        {
                            "name": "__auto_parallel",
                            "taskReferenceName": fork_reference,
                            "type": "FORK_JOIN",
                            "forkTasks": [branch for _, branch, _ in branches],
                        },
                        {
                            "name": "__auto_join",
                            "taskReferenceName": join_reference,
                            "type": "JOIN",
                            "joinOn": [terminal for _, _, terminal in branches],
                        },
                    ]
                )
                last = join_reference
            if convergence is None or convergence == stop:
                break
            current = convergence
        return result, last

    compiled_tasks, _ = compile_sequence(entries[0])
    missing = set(task_map).difference(emitted)
    if missing:
        raise DefinitionValidationError(f"画布存在无法编译的节点: {', '.join(sorted(missing))}")
    compiled = copy.deepcopy(definition)
    compiled["tasks"] = compiled_tasks
    return compiled
