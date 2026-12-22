from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.console_mgmt.services import create_targeted_notification
from apps.core.logger import workflow_logger as logger
from apps.workflow.models import WorkflowExecution, WorkflowInteraction
from apps.workflow.services.conductor import ConductorClient
from apps.workflow.services.data_contracts import mask_secret_envelopes

TERMINAL_STATUSES = {
    WorkflowExecution.Status.SUCCEEDED,
    WorkflowExecution.Status.FAILED,
    WorkflowExecution.Status.TIMED_OUT,
    WorkflowExecution.Status.TERMINATED,
}

_FENCED_LOCAL_STATUSES = TERMINAL_STATUSES | {WorkflowExecution.Status.TERMINATING}

# Local control facts that remote engine output must not erase.
_CONTROL_OUTPUT_KEYS = frozenset({"termination_job_cancels"})


def _merge_execution_output(execution: WorkflowExecution, remote_output: Any) -> dict[str, Any]:
    """Remote business output wins for ordinary keys; local control keys are preserved."""

    merged = dict(remote_output) if isinstance(remote_output, dict) else {}
    local_output = execution.output if isinstance(execution.output, dict) else {}
    for key in _CONTROL_OUTPUT_KEYS:
        if key in local_output:
            merged[key] = local_output[key]
    return merged


def _epoch_ms_datetime(value: Any) -> datetime | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
        return None
    return datetime.fromtimestamp(value / 1000, tz=UTC)


def _epoch_ms_iso(value: Any) -> str | None:
    timestamp = _epoch_ms_datetime(value)
    return timestamp.isoformat().replace("+00:00", "Z") if timestamp else None


def _duration_ms(started_at: Any, finished_at: Any) -> int | None:
    if not isinstance(started_at, (int, float)) or not isinstance(finished_at, (int, float)):
        return None
    if isinstance(started_at, bool) or isinstance(finished_at, bool) or finished_at < started_at:
        return None
    return int(finished_at - started_at)


def task_projection(task: dict[str, Any]) -> dict[str, Any]:
    started_at = task.get("startTime")
    finished_at = task.get("endTime")
    retry_count = task.get("retryCount", 0)
    return {
        "task_id": task.get("taskId", "") or "",
        "reference": task.get("referenceTaskName"),
        "type": task.get("taskDefName"),
        "system_type": task.get("taskType", "") or "",
        "status": task.get("status"),
        "worker_id": task.get("workerId", "") or "",
        "started_at": _epoch_ms_iso(started_at),
        "finished_at": _epoch_ms_iso(finished_at),
        "duration_ms": _duration_ms(started_at, finished_at),
        "retry_count": retry_count if isinstance(retry_count, int) and not isinstance(retry_count, bool) and retry_count >= 0 else 0,
        "iteration": task.get("iteration", 0) if isinstance(task.get("iteration", 0), int) else 0,
        "retried_task_id": task.get("retriedTaskId", "") or "",
        "pause_kind": (task.get("inputData", {}) or {}).get("pauseKind", ""),
        "input": mask_secret_envelopes(task.get("inputData", {}) or {}),
        "output": task.get("outputData", {}) or {},
        "reason": task.get("reasonForIncompletion", "") or "",
    }


def _approval_target_url(execution: WorkflowExecution, interaction: WorkflowInteraction) -> str:
    query = urlencode(
        (
            ("scope", "mine"),
            ("node", interaction.task_reference),
            ("instance_id", str(interaction.id)),
        )
    )
    return f"/workflow/executions/{execution.id}?{query}"


def _notify_pending_approvals(execution: WorkflowExecution, interactions: list[WorkflowInteraction]) -> None:
    for interaction in interactions:
        try:
            create_targeted_notification(
                app_module="workflow",
                content=f"待审批：{execution.workflow.name} · {interaction.title}",
                recipient_usernames=interaction.candidate_users,
                target_url=_approval_target_url(execution, interaction),
                source="workflow_approval",
                event_key=f"workflow_approval:{interaction.id}",
            )
        except Exception as error:
            logger.warning(
                "event=workflow_approval_notification_failed execution_id=%s interaction_id=%s error_type=%s",
                execution.id,
                interaction.id,
                type(error).__name__,
            )


def _sync_interactions(execution: WorkflowExecution, tasks: list[dict[str, Any]]) -> tuple[bool, list[WorkflowInteraction]]:
    waiting_for_human = False
    pending_notifications: list[WorkflowInteraction] = []
    for task in tasks:
        if task.get("taskType") != "HUMAN" or task.get("status") not in {"SCHEDULED", "IN_PROGRESS"}:
            continue
        task_id = str(task.get("taskId") or "")[:100]
        task_reference = str(task.get("referenceTaskName") or "")[:100]
        if not task_id or not task_reference:
            continue
        inputs = task.get("inputData") if isinstance(task.get("inputData"), dict) else {}
        interaction_type = WorkflowInteraction.Type.APPROVAL
        candidates = inputs.get("candidates")
        if not isinstance(candidates, list):
            candidates = []
        candidates = [str(item)[:32] for item in candidates if isinstance(item, str) and item.strip()][:20]
        if not candidates:
            continue
        public_context = inputs.get("publicContext") if isinstance(inputs.get("publicContext"), dict) else {}
        due_at = None
        raw_due_at = inputs.get("dueAt")
        if isinstance(raw_due_at, str):
            due_at = parse_datetime(raw_due_at)
        timeout_seconds = inputs.get("timeoutSeconds")
        if due_at is None and isinstance(timeout_seconds, int) and not isinstance(timeout_seconds, bool) and 1 <= timeout_seconds <= 2592000:
            due_at = (_epoch_ms_datetime(task.get("scheduledTime")) or timezone.now()) + timedelta(seconds=timeout_seconds)
        interaction, created = WorkflowInteraction.objects.get_or_create(
            execution=execution,
            conductor_task_id=task_id,
            defaults={
                "interaction_type": interaction_type,
                "task_reference": task_reference,
                "title": str(inputs.get("title") or "人工审批")[:120],
                "description": str(inputs.get("description") or "")[:500],
                "candidate_users": candidates,
                "public_context": public_context,
                "team": execution.team,
                "due_at": due_at,
            },
        )
        if interaction.status == WorkflowInteraction.Status.PENDING:
            waiting_for_human = True
            if created:
                pending_notifications.append(interaction)
    return waiting_for_human, pending_notifications


def _remote_maps_to_terminal(remote_status: Any) -> bool:
    if remote_status == "COMPLETED":
        return True
    return remote_status in TERMINAL_STATUSES


_FAILED_REMOTE_TASK_STATUSES = {"FAILED", "FAILED_WITH_TERMINAL_ERROR", "TIMED_OUT", "TIME_OUT"}
_IGNORED_REMOTE_TASK_TYPES = {"FORK", "JOIN", "FORK_JOIN", "DECISION", "SWITCH", "TERMINATE", "EXCLUSIVE_JOIN"}


def _latest_failed_tasks(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    for index, task in enumerate(tasks):
        task_type = str(task.get("taskType") or "").upper()
        if task_type in _IGNORED_REMOTE_TASK_TYPES:
            continue
        key = str(task.get("referenceTaskName") or task.get("taskId") or index)
        latest[key] = task
    return [task for task in latest.values() if str(task.get("status") or "").upper() in _FAILED_REMOTE_TASK_STATUSES]


def _task_failure_text(execution: WorkflowExecution, task: dict[str, Any]) -> str:
    reason = str(task.get("reasonForIncompletion") or "")
    if reason and not reason.endswith("atom execution failed"):
        return reason
    task_id = str(task.get("taskId") or "")
    reference = str(task.get("referenceTaskName") or "")
    atom = None
    if task_id:
        atom = execution.atom_executions.filter(conductor_task_id=task_id).exclude(error_message="").order_by("-id").first()
    if atom is None and reference:
        atom = (
            execution.atom_executions.filter(task_reference=reference, status="FAILED").exclude(error_message="").order_by("-attempt", "-id").first()
        )
    if atom is not None and atom.error_message:
        return atom.error_message
    return reason or "节点执行失败"


def _save_remote_state(execution: WorkflowExecution, remote: dict[str, Any]) -> list[WorkflowInteraction]:
    remote_status = remote.get("status")
    valid_statuses = {choice for choice, _ in WorkflowExecution.Status.choices}
    local_status = execution.status
    fenced = local_status in _FENCED_LOCAL_STATUSES
    allow_status_overwrite = (not fenced) or _remote_maps_to_terminal(remote_status)

    if allow_status_overwrite and remote_status in valid_statuses:
        execution.status = remote_status
    execution.output = _merge_execution_output(execution, remote.get("output", {}) or {})
    remote_tasks = [task for task in remote.get("tasks", []) if isinstance(task, dict)]
    execution.tasks = [task_projection(task) for task in remote_tasks]
    waiting_for_human, pending_notifications = _sync_interactions(execution, remote_tasks)
    if allow_status_overwrite and remote_status == "RUNNING" and waiting_for_human:
        execution.status = WorkflowExecution.Status.WAITING_APPROVAL
    execution.error_message = str(remote.get("reasonForIncompletion", "") or "")[:500]
    if allow_status_overwrite and remote_status == "COMPLETED":
        failed_tasks = _latest_failed_tasks(remote_tasks)
        if failed_tasks:
            execution.status = WorkflowExecution.Status.FAILED
            execution.error_message = _task_failure_text(execution, failed_tasks[-1])[:500]
            execution.warning_count = 0
            execution.has_warnings = False
        else:
            execution.status = WorkflowExecution.Status.SUCCEEDED
            failed_targets = []
            for task in remote_tasks:
                output = task.get("outputData") if isinstance(task.get("outputData"), dict) else {}
                summary = output.get("summary") if isinstance(output.get("summary"), dict) else {}
                failed = summary.get("failed")
                if isinstance(failed, int) and not isinstance(failed, bool) and failed > 0:
                    failed_targets.append(failed)
            execution.warning_count = sum(failed_targets)
            execution.has_warnings = execution.warning_count > 0
    if execution.status in TERMINAL_STATUSES:
        execution.finished_at = _epoch_ms_datetime(remote.get("endTime")) or execution.finished_at or timezone.now()
    execution.save(
        update_fields=(
            "status",
            "output",
            "tasks",
            "error_message",
            "has_warnings",
            "warning_count",
            "finished_at",
            "updated_at",
        )
    )
    return pending_notifications


def _after_remote_sync(execution: WorkflowExecution, pending_notifications: list[WorkflowInteraction]) -> WorkflowExecution:
    if execution.status in {
        WorkflowExecution.Status.TERMINATING,
        WorkflowExecution.Status.TERMINATED,
    }:
        from apps.workflow.services.execution_job_cancellation import merge_termination_cancel_results, refresh_termination_job_cancels

        cancels = refresh_termination_job_cancels(execution)
        if cancels:
            # 取消请求返回时，另一轮可能已写入终态输出和成功的取消记录。
            with transaction.atomic():
                latest = WorkflowExecution.objects.select_for_update().only("output").get(pk=execution.pk)
                execution.output = dict(latest.output or {})
                prior = execution.output.get("termination_job_cancels")
                merged = merge_termination_cancel_results(prior if isinstance(prior, list) else [], cancels)
                if merged != prior:
                    execution.output["termination_job_cancels"] = merged
                    execution.save(update_fields=("output", "updated_at"))
    if execution.status in TERMINAL_STATUSES:
        from apps.workflow.services.completion_outbox import enqueue_async_callback_safely

        enqueue_async_callback_safely(execution)
    if pending_notifications:

        def _notify() -> None:
            _notify_pending_approvals(execution, pending_notifications)

        if connection.in_atomic_block:
            transaction.on_commit(_notify)
        else:
            _notify()
    return execution


def apply_remote_execution(execution: WorkflowExecution, remote: dict[str, Any]) -> WorkflowExecution:
    pending_notifications = _save_remote_state(execution, remote)
    return _after_remote_sync(execution, pending_notifications)


def _sync_execution(execution: WorkflowExecution, conductor: ConductorClient) -> bool:
    remote = conductor.get_execution(execution.conductor_workflow_id)
    # 只在写回时锁定同一版本，远程查询和作业取消都在锁外。
    with transaction.atomic():
        current = (
            WorkflowExecution.objects.select_for_update()
            .filter(pk=execution.pk, updated_at=execution.updated_at, status=execution.status, conductor_workflow_id=execution.conductor_workflow_id)
            .first()
        )
        if current is None:
            return False
        pending_notifications = _save_remote_state(current, remote)
    _after_remote_sync(current, pending_notifications)
    return True


def sync_active_executions(*, client: ConductorClient | None = None, limit: int = 100) -> dict[str, int]:
    from apps.workflow.services.runtime import reconcile_unknown_execution

    conductor = client or ConductorClient()
    active_statuses = {
        WorkflowExecution.Status.QUEUED,
        WorkflowExecution.Status.RUNNING,
        WorkflowExecution.Status.WAITING_APPROVAL,
        WorkflowExecution.Status.TERMINATING,
        WorkflowExecution.Status.UNKNOWN,
    }
    budget = max(1, min(int(limit), 100))
    # Split budget so long-lived unattached QUEUED/UNKNOWN cannot starve normal / terminating sync.
    unattached_budget = max(1, budget // 2)
    other_budget = max(1, budget - unattached_budget)
    now = timezone.now()
    unattached_ids = list(
        WorkflowExecution.objects.filter(
            status__in=(WorkflowExecution.Status.UNKNOWN, WorkflowExecution.Status.QUEUED),
        )
        .filter(Q(conductor_workflow_id__isnull=True) | Q(conductor_workflow_id=""))
        .filter(Q(reconcile_next_at__isnull=True) | Q(reconcile_next_at__lte=now))
        .order_by("reconcile_attempts", "updated_at", "id")
        .values_list("id", flat=True)[:unattached_budget]
    )
    execution_ids = list(
        WorkflowExecution.objects.filter(
            status__in=active_statuses,
            conductor_workflow_id__isnull=False,
        )
        .exclude(conductor_workflow_id="")
        .order_by("updated_at", "id")
        .values_list("id", flat=True)[:other_budget]
    )
    summary = {"synchronized": 0, "failed": 0, "reconciled": 0}
    for execution_id in unattached_ids:
        try:
            execution = WorkflowExecution.objects.get(pk=execution_id)
            before = execution.conductor_workflow_id
            execution = reconcile_unknown_execution(execution, client=conductor)
            if execution.conductor_workflow_id and execution.conductor_workflow_id != before and execution.status in active_statuses:
                summary["reconciled"] += 1
                if _sync_execution(execution, conductor):
                    summary["synchronized"] += 1
        except Exception as error:
            summary["failed"] += 1
            safe_error = RuntimeError("workflow execution synchronization failed")
            logger.error(
                "event=workflow_execution_sync_failed execution_id=%s failed_stage=unknown_reconcile error_type=%s",
                execution_id,
                type(error).__name__,
                exc_info=(type(safe_error), safe_error, error.__traceback__),
            )
    for execution_id in execution_ids:
        try:
            execution = WorkflowExecution.objects.get(pk=execution_id)
            if execution.status in active_statuses and _sync_execution(execution, conductor):
                summary["synchronized"] += 1
        except Exception as error:
            summary["failed"] += 1
            safe_error = RuntimeError("workflow execution synchronization failed")
            logger.error(
                "event=workflow_execution_sync_failed execution_id=%s failed_stage=conductor_query error_type=%s",
                execution_id,
                type(error).__name__,
                exc_info=(type(safe_error), safe_error, error.__traceback__),
            )
    return summary
