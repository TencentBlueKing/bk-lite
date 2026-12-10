from __future__ import annotations

import copy
from collections import defaultdict, deque
from typing import Any

from apps.workflow.services.definitions import CONDITION_TERM, STRUCTURED_CONDITION_EXPRESSION, DefinitionValidationError, validate_condition_nodes


def _guard_named_exit_expression(expression: str) -> str:
    """编译期给新的多出口补两侧缺字段保护。旧 true/false 表达式逐字跳过。

    已保存的只保护左值的表达式要补上右值，不能因为前面有 ``null &&`` 就整段跳过。
    """
    if STRUCTURED_CONDITION_EXPRESSION.fullmatch(expression):
        return expression
    pieces: list[str] = []
    cursor = 0
    for match in CONDITION_TERM.finditer(expression):
        values = [int(value) for value in match.groups() if value is not None]
        if not values or len(set(values)) != 1:
            continue
        index = values[0]
        full_prefix = f"($.left_{index} != null && $.right_{index} != null && "
        left_prefix = f"($.left_{index} != null && "
        if expression[: match.start()].endswith(full_prefix):
            continue
        left_at = match.start() - len(left_prefix)
        if left_at >= 0 and expression[left_at : match.start()] == left_prefix and expression[match.end() : match.end() + 1] == ")":
            pieces.append(expression[cursor:left_at])
            pieces.append(f"{full_prefix}{match.group(0)})")
            cursor = match.end() + 1
            continue
        pieces.append(expression[cursor : match.start()])
        pieces.append(f"($.left_{index} != null && $.right_{index} != null && {match.group(0)})")
        cursor = match.end()
    pieces.append(expression[cursor:])
    return "".join(pieces)


def _guard_named_exit_tasks(tasks: Any) -> None:
    if not isinstance(tasks, list):
        return
    for task in tasks:
        if not isinstance(task, dict):
            continue
        expression = task.get("expression")
        if task.get("type") == "SWITCH" and task.get("name") == "condition" and isinstance(expression, str):
            task["expression"] = _guard_named_exit_expression(expression)
        for key in ("loopOver", "defaultCase"):
            _guard_named_exit_tasks(task.get(key))
        cases = task.get("decisionCases")
        if isinstance(cases, dict):
            for branch in cases.values():
                _guard_named_exit_tasks(branch)
        for branch in task.get("forkTasks") or []:
            _guard_named_exit_tasks(branch)


def _is_explicit_join(task: Any) -> bool:
    return (
        isinstance(task, dict)
        and task.get("type") == "JOIN"
        and task.get("name") == "join"
        and not str(task.get("taskReferenceName") or "").startswith("__auto_")
    )


def _explicit_join_policy(task: dict[str, Any]) -> str:
    inputs = task.get("inputParameters") if isinstance(task.get("inputParameters"), dict) else {}
    value = inputs.get("timeoutPolicy", task.get("timeoutPolicy", "TIME_OUT_WF"))
    if value in (None, ""):
        return "TIME_OUT_WF"
    if value not in {"TIME_OUT_WF", "ALERT_ONLY", "CONTINUE"}:
        reference = task.get("taskReferenceName")
        raise DefinitionValidationError(f"汇聚节点 {reference} 的超时策略只能是失败、告警或继续")
    return str(value)


def _explicit_join_task_definition(task_name: str, timeout: int, policy: str) -> dict[str, Any]:
    """Conductor 3.32.1 只从嵌入的 taskDefinition 读 JOIN 超时。

    JOIN 创建后就是 IN_PROGRESS，并写入 startTime，但 updateTime 仍是 0。
    responseTimeoutSeconds 大于 0 时，Decider 用 now - updateTime 判断心跳，会立刻超时。
    0 表示不启用心跳超时。执行超时看 timeoutSeconds 和 startTime。
    失败使用 TIME_OUT_WF。告警和继续不能用 ALERT_ONLY：它只写引擎日志，任务仍会一直等待。
    这两种都让任务进入可结束状态且不终止流程；告警保持超时状态，继续标成带告警完成。
    WorkflowTask.taskDefinition 没有 @Valid，嵌入的 0 不会触发 TaskDef 上的 @Min(1)。
    """
    return {
        "name": task_name,
        "retryCount": 0,
        "timeoutSeconds": timeout,
        "timeoutPolicy": "TIME_OUT_WF" if policy == "TIME_OUT_WF" else "RETRY",
        "responseTimeoutSeconds": 0,
    }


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


def _condition_exits_on_chain(
    start: str,
    incoming: dict[str, list[tuple[str, str | None]]],
    condition_ids: set[str],
) -> list[tuple[str, str]]:
    """沿唯一入边向上收集每一层条件出口。嵌套条件不能只看最近一层。"""
    found: list[tuple[str, str]] = []
    current = start
    seen: set[str] = set()
    while current not in seen:
        seen.add(current)
        edges = incoming.get(current) or []
        if len(edges) != 1:
            break
        source, handle = edges[0]
        if source in condition_ids and handle:
            found.append((source, str(handle)))
        current = source
    return found


def _canvas_node_title(node_titles: Any, reference: str) -> str:
    if isinstance(node_titles, dict):
        title = node_titles.get(reference)
        if isinstance(title, str) and title.strip():
            return title.strip()
    return reference


def _mutex_join_message(join_id: str, source_id: str, node_titles: Any) -> str:
    join_title = _canvas_node_title(node_titles, join_id)
    source_title = _canvas_node_title(node_titles, source_id)
    return f"汇聚『{join_title}』不能同时接入『{source_title}』的多条互斥出口。" "请让各支路分别连到同一个业务节点，不要用汇聚节点等互斥出口。"


def _validate_explicit_joins(task_map: dict[str, dict[str, Any]], edges: list[dict[str, Any]], node_titles: Any = None) -> None:
    joins = [reference for reference, task in task_map.items() if _is_explicit_join(task)]
    if not joins:
        return
    incoming: dict[str, list[tuple[str, str | None]]] = defaultdict(list)
    for edge in edges:
        source, target = edge.get("source"), edge.get("target")
        if isinstance(source, str) and isinstance(target, str):
            incoming[target].append((source, edge.get("sourceHandle")))
    condition_ids = {reference for reference, task in task_map.items() if task.get("type") == "SWITCH"}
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
            found.extend(_condition_exits_on_chain(source, incoming, condition_ids))
        grouped: dict[str, set[str]] = defaultdict(set)
        for condition_id, handle in found:
            grouped[condition_id].add(handle)
        for condition_id, handles in grouped.items():
            if len(handles) > 1:
                raise DefinitionValidationError(_mutex_join_message(join_id, condition_id, node_titles))


def _condition_exit_handles(task: dict[str, Any]) -> set[str]:
    cases = task.get("decisionCases") if isinstance(task.get("decisionCases"), dict) else {}
    handles = {str(key) for key in cases}
    if "false" not in handles:
        handles.add("false")
    return handles


def _every_path_reaches(start: str, target: str, adjacency: dict[str, list[str]]) -> bool:
    """目标必须出现在从起点出发的每一条路上，不能只是某一条路能到达。"""
    if start == target:
        return True
    visiting: set[str] = set()

    def walk(node: str) -> bool:
        if node == target:
            return True
        successors = adjacency.get(node, [])
        if not successors or node in visiting:
            return False
        visiting.add(node)
        try:
            return all(walk(item) for item in successors)
        finally:
            visiting.remove(node)

    return walk(start)


def _all_successors_must_reach(successors: list[str], target: str, adjacency: dict[str, list[str]]) -> bool:
    return all(_every_path_reaches(start, target, adjacency) for start in successors)


def _all_condition_exits_reach(
    task: dict[str, Any],
    reference: str,
    convergence: str,
    successors: list[str],
    adjacency: dict[str, list[str]],
    edge_handles: dict[tuple[str, str], str | None],
) -> bool:
    target_by_handle = {str(edge_handles.get((reference, successor)) or ""): successor for successor in successors}
    for handle in _condition_exit_handles(task):
        start = target_by_handle.get(handle)
        if start is None or not _every_path_reaches(start, convergence, adjacency):
            return False
    return True


def _branch_refs(branches: list[tuple[str, list[dict[str, Any]], str]]) -> set[str]:
    found: set[str] = set()

    def visit(tasks: list[dict[str, Any]]) -> None:
        for task in tasks:
            reference = task.get("taskReferenceName")
            if isinstance(reference, str):
                found.add(reference)
            for branch in task.get("forkTasks") or []:
                if isinstance(branch, list):
                    visit(branch)
            for branch in (task.get("decisionCases") or {}).values():
                if isinstance(branch, list):
                    visit(branch)
            default_case = task.get("defaultCase")
            if isinstance(default_case, list):
                visit(default_case)

    for _, branch, _terminal in branches:
        visit(branch)
    return found


def _compiled_join_on(
    convergence: str | None,
    branches: list[tuple[str, list[dict[str, Any]], str]],
    incoming_order: dict[str, list[str]],
    *,
    explicit: bool,
) -> list[str]:
    """显式汇聚等待画布上直接连进来、并且这次一定会执行的任务。

    普通并行仍等待每个分支的终点。条件分支的终点是条件节点本身：
    它完成后，实际选中的那一支已经完成。不能改成同时等待互斥支路里的任务。
    """
    present = _branch_refs(branches)
    if explicit and isinstance(convergence, str):
        sources = [source for source in incoming_order.get(convergence, []) if source in present]
        if len(sources) >= 2:
            return sources
        raise DefinitionValidationError(f"汇聚节点 {convergence} 的入边不在可同时等待的分支内")
    terminals = [terminal for _, _, terminal in branches if terminal]
    if len(set(terminals)) < 2:
        target = convergence or "并行分支"
        raise DefinitionValidationError(f"节点 {target} 的汇合入边不完整")
    return terminals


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
        copied = copy.deepcopy(definition)
        _guard_named_exit_tasks(copied.get("tasks"))
        return copied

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
    _guard_named_exit_tasks(list(task_map.values()))
    if len(task_map) != len(authored):
        raise DefinitionValidationError("连线模式要求所有业务节点位于画布顶层且引用唯一")
    if not task_map:
        return copy.deepcopy(definition)

    trigger_ids = {item.get("id") for item in canvas_metadata.get("trigger_nodes", []) if isinstance(item, dict)}
    return_ids = {item.get("id") for item in canvas_metadata.get("return_nodes", []) if isinstance(item, dict)}
    adjacency: dict[str, list[str]] = defaultdict(list)
    incoming_order: dict[str, list[str]] = defaultdict(list)
    terminal_adjacency: dict[str, list[str]] = defaultdict(list)
    edge_handles: dict[tuple[str, str], str | None] = {}
    entries: list[str] = []
    for edge in canvas_metadata.get("edges", []):
        if not isinstance(edge, dict):
            continue
        source, target = edge.get("source"), edge.get("target")
        if source in trigger_ids and target in task_map and target not in entries:
            entries.append(target)
        if source in task_map and target in task_map:
            handle = edge.get("sourceHandle")
            if target in adjacency[source]:
                if edge_handles.get((source, target)) != handle:
                    raise DefinitionValidationError(f"节点 {source} 的不同出口不能连接同一个节点 {target}")
            else:
                adjacency[source].append(target)
                incoming_order[target].append(source)
                edge_handles[(source, target)] = handle
        if source in task_map and target in return_ids and target not in terminal_adjacency[source]:
            terminal_adjacency[source].append(target)
            edge_handles[(source, target)] = edge.get("sourceHandle")
    if len(entries) != 1:
        raise DefinitionValidationError("连线模式要求所有触发器进入同一个首节点")
    _validate_explicit_joins(
        task_map,
        [edge for edge in canvas_metadata.get("edges", []) if isinstance(edge, dict)],
        canvas_metadata.get("node_titles"),
    )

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

            natural_convergence = _convergence(successors, adjacency) if len(successors) > 1 and not terminal_successors else None
            if (
                task.get("type") == "SWITCH"
                and task.get("name") == "condition"
                and natural_convergence
                and not _all_condition_exits_reach(task, current, natural_convergence, successors, adjacency, edge_handles)
            ):
                raise DefinitionValidationError(f"条件节点 {current} 有出口可以不经过公共后续 {natural_convergence}，不能让这条出口也执行它")
            convergence_task = task_map.get(natural_convergence) if natural_convergence else None
            if natural_convergence and _is_explicit_join(convergence_task):
                if task.get("type") == "SWITCH":
                    raise DefinitionValidationError(_mutex_join_message(str(natural_convergence), current, canvas_metadata.get("node_titles")))
                if not _all_successors_must_reach(successors, natural_convergence, adjacency):
                    raise DefinitionValidationError(f"汇聚节点 {natural_convergence} 不是每条分支的必经节点，不能把未选中的出口当成这一路已经就绪")
            convergence = natural_convergence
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
                    join_on = _compiled_join_on(join_reference, branches, incoming_order, explicit=True)
                    timeout = _explicit_join_timeout(join_task)
                    policy = _explicit_join_policy(join_task)
                    join_task["joinOn"] = join_on
                    join_task["timeoutSeconds"] = timeout
                    join_task["timeoutPolicy"] = "TIME_OUT_WF" if policy == "TIME_OUT_WF" else "RETRY"
                    join_task["optional"] = policy == "CONTINUE"
                    join_task["permissive"] = policy == "ALERT_ONLY"
                    join_task["taskDefinition"] = _explicit_join_task_definition(str(join_task.get("name") or "join"), timeout, policy)
                    join_inputs = dict(join_task.get("inputParameters") or {})
                    join_inputs["timeoutSeconds"] = timeout
                    join_inputs["timeoutPolicy"] = policy
                    join_task["inputParameters"] = join_inputs
                    result.extend(
                        [
                            {
                                "name": "__auto_parallel",
                                "taskReferenceName": f"__auto_fork_{current}",
                                "type": "FORK_JOIN",
                                "inputParameters": {},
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
                            "inputParameters": {},
                            "forkTasks": [branch for _, branch, _ in branches],
                        },
                        {
                            "name": "__auto_join",
                            "taskReferenceName": join_reference,
                            "type": "JOIN",
                            "joinOn": _compiled_join_on(convergence, branches, incoming_order, explicit=False),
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


def _flatten_authored_tasks(tasks: list[Any], seen: set[str]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for task in tasks:
        if not isinstance(task, dict):
            continue
        nested: list[list[Any]] = []
        for branch in task.get("forkTasks") or []:
            if isinstance(branch, list):
                nested.append(branch)
        for branch in (task.get("decisionCases") or {}).values():
            if isinstance(branch, list):
                nested.append(branch)
        default_case = task.get("defaultCase")
        if isinstance(default_case, list):
            nested.append(default_case)
        reference = str(task.get("taskReferenceName") or "")
        if task.get("type") == "FORK_JOIN" or reference.startswith("__auto_"):
            for branch in nested:
                result.extend(_flatten_authored_tasks(branch, seen))
            continue
        if reference and reference not in seen:
            seen.add(reference)
            node = copy.deepcopy(task)
            if isinstance(node.get("decisionCases"), dict):
                node["decisionCases"] = {key: [] for key in node["decisionCases"]}
            if isinstance(node.get("defaultCase"), list):
                node["defaultCase"] = []
            node.pop("forkTasks", None)
            result.append(node)
        for branch in nested:
            result.extend(_flatten_authored_tasks(branch, seen))
    return result


def restore_authored_definition(definition: dict[str, Any], canvas_metadata: Any) -> dict[str, Any]:
    """连线模式的版本快照保存的是编译结果。恢复草稿时拆回画布上的业务节点。"""
    if not isinstance(definition, dict) or not isinstance(canvas_metadata, dict) or canvas_metadata.get("control_flow_mode") != "EDGES":
        return definition
    tasks = definition.get("tasks")
    if not isinstance(tasks, list):
        return definition
    restored = copy.deepcopy(definition)
    restored["tasks"] = _flatten_authored_tasks(tasks, set())
    return restored
