from __future__ import annotations

import json
from typing import Any, Callable

from django.utils import timezone

from apps.workflow.atom_packages.runtime import actor_snapshot, team_id
from apps.workflow.services.job_execution_inputs import (
    PARAM_BINDINGS_FIELD,
    PLAYBOOK_NODE_TARGET_ERROR,
    job_bound_params,
    job_execution_source,
    job_script_content,
    job_template_params,
)
from apps.workflow.services.job_platform import JobPlatformExecutor

CUSTOM_RESULT_MARKER = "result="
MAX_CAPTURED_OUTPUT = 16 * 1024
MAX_RESULT_DEPTH = 10
SCRIPT_OPERATING_SYSTEM = {"shell": "linux", "python": "linux", "bat": "windows", "powershell": "windows"}


def _json_depth(value: Any, level: int = 1) -> int:
    if isinstance(value, dict):
        return max((_json_depth(item, level + 1) for item in value.values()), default=level)
    if isinstance(value, list):
        return max((_json_depth(item, level + 1) for item in value), default=level)
    return level


def _target_groups(targets: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """按目标来源分组；与作业平台一致，不在提交前按 OS 过滤。"""
    if not 1 <= len(targets) <= 100:
        raise ValueError("作业执行必须选择 1 到 100 台目标主机")
    grouped: dict[str, list[dict[str, Any]]] = {}
    for target in targets:
        source = str(target.get("source") or "")
        if source not in {"node_mgmt", "job_mgmt"}:
            raise ValueError("作业目标缺少受控来源")
        target_source = "manual" if source == "job_mgmt" else source
        grouped.setdefault(target_source, []).append(target)
    return grouped


def _target_identity(target: dict[str, Any], source_id: str) -> dict[str, Any]:
    return {
        "id": str(target.get("id") or source_id),
        "source": target.get("source", ""),
        "source_id": target.get("source_id", source_id),
        "name": target.get("name", ""),
        "ip": target.get("ip", ""),
        "operating_system": target.get("operating_system") or target.get("os_type") or "",
    }


def _accept_result_payload(decoded: Any) -> Any:
    if not isinstance(decoded, dict):
        raise ValueError("result= 必须是 JSON 对象")
    if _json_depth(decoded) > MAX_RESULT_DEPTH:
        raise ValueError("result= 嵌套超过 10 层")
    return decoded


def _is_line_start(value: str, index: int) -> bool:
    return index == 0 or value[index - 1] == "\n"


def _collect_result_markers(value: str, *, absolute: bool, absolute_markers: list[int], nested_payloads: list[str]) -> None:
    start = 0
    while True:
        found = value.find(CUSTOM_RESULT_MARKER, start)
        if found < 0:
            return
        start = found + len(CUSTOM_RESULT_MARKER)
        if not _is_line_start(value, found):
            continue
        if absolute:
            absolute_markers.append(found)
        else:
            nested_payloads.append(value[found + len(CUSTOM_RESULT_MARKER) :])


def _walk_nested_result_markers(value: Any, *, absolute_markers: list[int], nested_payloads: list[str]) -> None:
    if isinstance(value, str):
        _collect_result_markers(value, absolute=False, absolute_markers=absolute_markers, nested_payloads=nested_payloads)
        return
    if isinstance(value, dict):
        for child in value.values():
            _walk_nested_result_markers(child, absolute_markers=absolute_markers, nested_payloads=nested_payloads)
        return
    if isinstance(value, list):
        for child in value:
            _walk_nested_result_markers(child, absolute_markers=absolute_markers, nested_payloads=nested_payloads)


def _scan_stdout_containers_for_nested_markers(
    stdout: str,
    bounded: str,
    *,
    absolute_markers: list[int],
    nested_payloads: list[str],
) -> None:
    """外层 JSON 起点须在窗口内，但允许向完整 stdout 延伸解码。"""
    decoder = json.JSONDecoder()
    cursor = 0
    while cursor < len(bounded):
        object_start = bounded.find("{", cursor)
        array_start = bounded.find("[", cursor)
        starts = [index for index in (object_start, array_start) if index >= 0]
        if not starts:
            break
        start = min(starts)
        try:
            decoded, end = decoder.raw_decode(stdout, start)
        except json.JSONDecodeError:
            cursor = start + 1
            continue
        _walk_nested_result_markers(decoded, absolute_markers=absolute_markers, nested_payloads=nested_payloads)
        cursor = end if end < len(bounded) else len(bounded)


def _decode_absolute_result_markers(stdout: str, absolute_markers: list[int]) -> Any | None:
    decoder = json.JSONDecoder()
    for marker_at in reversed(absolute_markers):
        try:
            decoded, _ = decoder.raw_decode(stdout, marker_at + len(CUSTOM_RESULT_MARKER))
            return _accept_result_payload(decoded)
        except (json.JSONDecodeError, ValueError):
            continue
    return None


def _decode_nested_result_payloads(nested_payloads: list[str]) -> Any | None:
    decoder = json.JSONDecoder()
    for payload in reversed(nested_payloads):
        try:
            decoded, _ = decoder.raw_decode(payload.lstrip())
            return _accept_result_payload(decoded)
        except (json.JSONDecodeError, ValueError):
            try:
                return _accept_result_payload(json.loads(payload))
            except (json.JSONDecodeError, ValueError):
                continue
    return None


def _parse_optional_data(stdout: str) -> Any:
    """从 stdout 提取行首的 result=。

    标记必须出现在前 MAX_CAPTURED_OUTPUT 字符内（防滥用）；找到后对完整 stdout
    做 raw_decode，允许报表 JSON 越过该窗口（Ansible 包装长输出常见）。
    """
    bounded = stdout[:MAX_CAPTURED_OUTPUT]
    absolute_markers: list[int] = []
    nested_payloads: list[str] = []

    _collect_result_markers(bounded, absolute=True, absolute_markers=absolute_markers, nested_payloads=nested_payloads)
    _scan_stdout_containers_for_nested_markers(
        stdout,
        bounded,
        absolute_markers=absolute_markers,
        nested_payloads=nested_payloads,
    )

    decoded = _decode_absolute_result_markers(stdout, absolute_markers)
    if decoded is not None:
        return decoded
    decoded = _decode_nested_result_payloads(nested_payloads)
    if decoded is not None:
        return decoded
    if absolute_markers or nested_payloads:
        raise ValueError("result= 后必须是有效 JSON")
    return None


def _execution_results(detail: dict[str, Any], targets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    target_map = {str(target.get("source_id")): target for target in targets}
    returned: set[str] = set()
    results: list[dict[str, Any]] = []
    for raw in detail.get("execution_results", []) or []:
        source_id = str(raw.get("target_key") or raw.get("node_id") or raw.get("target_id") or "")
        target = target_map.get(source_id, {})
        returned.add(source_id)
        raw_stdout = str(raw.get("stdout") or "")
        stderr = str(raw.get("stderr") or raw.get("error_message") or "")[:MAX_CAPTURED_OUTPUT]
        success = str(raw.get("status") or "").lower() == "success"
        exit_code = raw.get("exit_code")
        if isinstance(exit_code, bool) or not isinstance(exit_code, int):
            exit_code = 0 if success else 1
        error = None if success else (stderr or "脚本执行失败")[:500]
        data = None
        if success:
            # 先对完整 stdout 解析标记，再截断入库，避免报表 JSON 被截断窗口切断。
            data = _parse_optional_data(raw_stdout)
            if data is None:
                data = {}
        results.append(
            {
                "target": _target_identity(target, source_id),
                "status": "SUCCESS" if success else "FAILED",
                "exit_code": exit_code,
                "stdout": raw_stdout[:MAX_CAPTURED_OUTPUT],
                "stderr": stderr,
                "result": data,
                "error": error,
            }
        )
    for source_id, target in target_map.items():
        if source_id in returned:
            continue
        results.append(
            {
                "target": _target_identity(target, source_id),
                "status": "FAILED",
                "exit_code": 1,
                "stdout": "",
                "stderr": "",
                "result": None,
                "error": "作业平台未返回该目标结果",
            }
        )
    return results


def _execution_params(raw: Any) -> list[dict[str, str]]:
    if raw in (None, ""):
        return []
    if isinstance(raw, list):
        if len(raw) > 50 or not all(isinstance(item, (str, int, float)) and not isinstance(item, bool) for item in raw):
            raise ValueError("执行参数非法")
        return [{"value": str(item)} for item in raw]
    text = str(raw).strip()
    if len(text) > 4000:
        raise ValueError("执行参数超过长度限制")
    return [{"value": item} for item in text.split()] if text else []


def _job_idempotency_key(inputs: dict[str, Any], target_source: str) -> str | None:
    context = inputs.get("__bklite_context") if isinstance(inputs.get("__bklite_context"), dict) else {}
    execution_id = context.get("execution_id") or inputs.get("__execution_id") or ""
    atom_execution_id = inputs.get("__atom_execution_id")
    if execution_id in (None, "") or atom_execution_id in (None, ""):
        return None
    return f"workflow:{execution_id}:atom:{atom_execution_id}:group:{target_source}"[:255]


def _checkpoint_job_submissions(inputs: dict[str, Any], ledger: dict[str, int]) -> None:
    checkpoint: Callable[[list[int]], None] | None = inputs.get("__job_submit_checkpoint")
    task_ids = list(ledger.values())
    if callable(checkpoint):
        checkpoint(task_ids)
        return
    atom_execution_id = inputs.get("__atom_execution_id")
    if atom_execution_id in (None, ""):
        return
    from apps.workflow.models import AtomExecution

    AtomExecution.objects.filter(pk=atom_execution_id).update(
        job_task_id=task_ids[0] if task_ids else None,
        output={"job_task_ids": task_ids, "job_submit_ledger": ledger, "submit_checkpoint": True},
        updated_at=timezone.now(),
    )


def _assert_execution_allows_job_submit(inputs: dict[str, Any]) -> None:
    context = inputs.get("__bklite_context")
    execution_id = None
    if isinstance(context, dict):
        execution_id = context.get("execution_id")
    if execution_id in (None, ""):
        execution_id = inputs.get("__execution_id")
    if execution_id in (None, ""):
        return
    from django.core.exceptions import ValidationError

    from apps.workflow.models import WorkflowExecution

    try:
        status = WorkflowExecution.objects.filter(pk=execution_id).values_list("status", flat=True).first()
    except (ValidationError, ValueError, TypeError):
        return
    if status in {
        WorkflowExecution.Status.TERMINATING,
        WorkflowExecution.Status.TERMINATED,
    }:
        raise ValueError("执行已终止，禁止提交新作业")


def execute_custom_script(inputs: dict[str, Any], *, executor=None) -> dict[str, Any]:
    targets = inputs.get("targets")
    if not isinstance(targets, list):
        raise ValueError("作业执行目标非法")
    mode, script_id, playbook_id = job_execution_source(inputs, require_temporary_script=True)
    script_content = ""
    script_type = ""
    if mode == "temporary":
        script_type = str(inputs.get("script_type") or "")
        if script_type not in SCRIPT_OPERATING_SYSTEM:
            raise ValueError("脚本类型非法")
        script_content = job_script_content(inputs.get("script_content"))
    elif mode == "playbook" and "node_mgmt" in {str(item.get("source") or "") for item in targets if isinstance(item, dict)}:
        raise ValueError(PLAYBOOK_NODE_TARGET_ERROR)
    _assert_execution_allows_job_submit(inputs)
    groups = _target_groups(targets)
    if mode == "playbook" and "node_mgmt" in groups:
        raise ValueError(PLAYBOOK_NODE_TARGET_ERROR)
    if mode == "temporary":
        if PARAM_BINDINGS_FIELD in inputs:
            params = job_bound_params(inputs[PARAM_BINDINGS_FIELD])
        else:
            params = _execution_params(inputs.get("execution_params"))
    else:
        params = job_template_params(inputs.get(PARAM_BINDINGS_FIELD) or [])
    team = team_id(inputs.get("team"))
    actor = actor_snapshot(inputs)
    timeout = int(inputs.get("timeout_seconds") or 600)
    runner = executor or JobPlatformExecutor()
    prior_ledger = inputs.get("__job_submit_ledger")
    ledger: dict[str, int] = {}
    if isinstance(prior_ledger, dict):
        for source, task_id in prior_ledger.items():
            try:
                ledger[str(source)] = int(task_id)
            except (TypeError, ValueError):
                continue
    prior_ids = inputs.get("__job_task_ids")
    # Legacy full-list checkpoint: only reuse when every group has a paired id.
    if not ledger and isinstance(prior_ids, list) and prior_ids and len(prior_ids) == len(groups):
        for task_id, source in zip(prior_ids, groups.keys(), strict=True):
            ledger[str(source)] = int(task_id)

    context = inputs.get("__bklite_context") if isinstance(inputs.get("__bklite_context"), dict) else {}
    workflow_execution_id = context.get("execution_id") or inputs.get("__execution_id")
    workflow_execution_id = str(workflow_execution_id) if workflow_execution_id not in (None, "") else None
    submissions: list[tuple[int, list[dict[str, Any]]]] = []
    for source, source_targets in groups.items():
        if source in ledger:
            submissions.append((ledger[source], source_targets))
            continue
        if mode == "temporary":
            task_id = runner.submit(
                name="编排中心-脚本执行",
                nodes=source_targets,
                team=team,
                target_source=source,
                script_type=script_type,
                script_content=script_content,
                timeout=timeout,
                actor=actor,
                params=params,
                idempotency_key=_job_idempotency_key(inputs, source),
                workflow_execution_id=workflow_execution_id,
            )
        else:
            # 模板重试只靠 job_submit_ledger。作业提交键不能用于脚本库或 Playbook。
            task_id = runner.submit_template(
                name="编排中心-作业模板",
                nodes=source_targets,
                team=team,
                target_source=source,
                script_id=script_id,
                playbook_id=playbook_id,
                timeout=timeout,
                actor=actor,
                params=params,
                workflow_execution_id=workflow_execution_id,
            )
        ledger[source] = int(task_id)
        submissions.append((int(task_id), source_targets))
        _checkpoint_job_submissions(inputs, ledger)

    results: list[dict[str, Any]] = []
    for task_id, source_targets in submissions:
        detail = runner.wait(task_id, team=team, timeout=timeout + 60, actor=actor)
        results.extend(_execution_results(detail, source_targets))
    succeeded = sum(item["status"] == "SUCCESS" for item in results)
    failed = len(results) - succeeded
    return {
        "data": results,
        "summary": {"total": len(results), "succeeded": succeeded, "failed": failed},
        "job_task_ids": [task_id for task_id, _targets in submissions],
        "job_submit_ledger": ledger,
    }


def _normalize_distribute_files(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= 20:
        raise ValueError("文件分发必须选择 1 到 20 个文件")
    files: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("分发文件配置非法")
        file_key = str(item.get("file_key") or "").strip()
        name = str(item.get("name") or "").strip()
        if not file_key or not name or len(file_key) > 512 or len(name) > 255:
            raise ValueError("分发文件配置非法")
        if file_key in seen:
            continue
        seen.add(file_key)
        files.append({"file_key": file_key, "name": name})
    if not files:
        raise ValueError("文件分发必须选择 1 到 20 个文件")
    return files


def _file_distribute_results(detail: dict[str, Any], targets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    target_map = {str(target.get("source_id")): target for target in targets}
    returned: set[str] = set()
    results: list[dict[str, Any]] = []
    for raw in detail.get("execution_results", []) or []:
        source_id = str(raw.get("target_key") or raw.get("node_id") or raw.get("target_id") or "")
        target = target_map.get(source_id, {})
        returned.add(source_id)
        success = str(raw.get("status") or "").lower() == "success"
        file_results = []
        for item in raw.get("file_results") or []:
            if not isinstance(item, dict):
                continue
            file_results.append(
                {
                    "file_name": str(item.get("file_name") or "")[:255],
                    "success": bool(item.get("success")),
                    "error": str(item.get("error") or "")[:500],
                }
            )
        error = None if success else str(raw.get("error_message") or raw.get("stderr") or "文件分发失败")[:500]
        results.append(
            {
                "target": _target_identity(target, source_id),
                "status": "SUCCESS" if success else "FAILED",
                "file_results": file_results,
                "error": error,
            }
        )
    for source_id, target in target_map.items():
        if source_id in returned:
            continue
        results.append(
            {
                "target": _target_identity(target, source_id),
                "status": "FAILED",
                "file_results": [],
                "error": "作业平台未返回该目标结果",
            }
        )
    return results


def execute_file_distribute(inputs: dict[str, Any], *, executor=None) -> dict[str, Any]:
    targets = inputs.get("targets")
    if not isinstance(targets, list):
        raise ValueError("文件分发目标非法")
    files = _normalize_distribute_files(inputs.get("files"))
    target_path = str(inputs.get("target_path") or "").strip()
    if not target_path or len(target_path) > 512:
        raise ValueError("目标路径非法")
    overwrite_strategy = str(inputs.get("overwrite_strategy") or "overwrite")
    if overwrite_strategy not in {"overwrite", "skip"}:
        raise ValueError("覆盖策略非法")
    _assert_execution_allows_job_submit(inputs)
    groups = _target_groups(targets)
    team = team_id(inputs.get("team"))
    actor = actor_snapshot(inputs)
    timeout = int(inputs.get("timeout_seconds") or 600)
    runner = executor or JobPlatformExecutor()
    prior_ledger = inputs.get("__job_submit_ledger")
    ledger: dict[str, int] = {}
    if isinstance(prior_ledger, dict):
        for source, task_id in prior_ledger.items():
            try:
                ledger[str(source)] = int(task_id)
            except (TypeError, ValueError):
                continue
    prior_ids = inputs.get("__job_task_ids")
    if not ledger and isinstance(prior_ids, list) and prior_ids and len(prior_ids) == len(groups):
        for task_id, source in zip(prior_ids, groups.keys(), strict=True):
            ledger[str(source)] = int(task_id)

    context = inputs.get("__bklite_context") if isinstance(inputs.get("__bklite_context"), dict) else {}
    workflow_execution_id = context.get("execution_id") or inputs.get("__execution_id")
    workflow_execution_id = str(workflow_execution_id) if workflow_execution_id not in (None, "") else None
    file_keys = [item["file_key"] for item in files]
    submissions: list[tuple[int, list[dict[str, Any]]]] = []
    for source, source_targets in groups.items():
        if source in ledger:
            submissions.append((ledger[source], source_targets))
            continue
        task_id = runner.submit_file_distribute(
            name="编排中心-文件分发",
            nodes=source_targets,
            team=team,
            target_source=source,
            file_keys=file_keys,
            target_path=target_path,
            timeout=timeout,
            actor=actor,
            overwrite_strategy=overwrite_strategy,
            idempotency_key=_job_idempotency_key(inputs, source),
            workflow_execution_id=workflow_execution_id,
        )
        ledger[source] = int(task_id)
        submissions.append((int(task_id), source_targets))
        _checkpoint_job_submissions(inputs, ledger)

    results: list[dict[str, Any]] = []
    for task_id, source_targets in submissions:
        detail = runner.wait(task_id, team=team, timeout=timeout + 60, actor=actor)
        results.extend(_file_distribute_results(detail, source_targets))
    succeeded = sum(item["status"] == "SUCCESS" for item in results)
    failed = len(results) - succeeded
    return {
        "data": results,
        "summary": {"total": len(results), "succeeded": succeeded, "failed": failed},
        "job_task_ids": [task_id for task_id, _targets in submissions],
        "job_submit_ledger": ledger,
    }
