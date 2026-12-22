"""按编排定义的执行树顺序枚举任务，保留原对象供模板冻结和导入导出回写。"""

from collections.abc import Iterable, Iterator
from typing import Any


def iter_task_nodes(tasks: Iterable[Any]) -> Iterator[dict[str, Any]]:
    for task in tasks:
        if not isinstance(task, dict):
            continue
        yield task
        for key in ("loopOver", "defaultCase"):
            nested = task.get(key)
            if isinstance(nested, list):
                yield from iter_task_nodes(nested)
        for branch in (task.get("decisionCases") or {}).values():
            if isinstance(branch, list):
                yield from iter_task_nodes(branch)
        for branch in task.get("forkTasks", []) or []:
            if isinstance(branch, list):
                yield from iter_task_nodes(branch)


def iter_document_tasks(definition: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """导入导出和报告模板只接受 JSON 数组作为根任务列表。"""
    tasks = definition.get("tasks")
    if isinstance(tasks, list):
        yield from iter_task_nodes(tasks)
