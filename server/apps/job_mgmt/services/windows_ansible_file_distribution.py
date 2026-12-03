"""Windows Ansible 文件分发的短提交 / 短查询状态机。

整单 Ansible 回调按目标聚合，不能当成逐文件进度。这里每个目标单独持久化
远端 ``task_id``，一次 Celery 调用只做一次 RPC，然后让出 ``job`` 槽位。
"""

import copy
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.logger import job_logger as logger
from apps.core.logger import safe_exception_info
from apps.job_mgmt import config as job_config
from apps.job_mgmt.constants import CredentialSource, ExecutionStatus
from apps.job_mgmt.models import JobExecution, WindowsAnsibleDistributionBarrier, WindowsAnsibleFileDispatch, WindowsAnsibleInflightGate
from apps.job_mgmt.services.execution_base_service import (
    ExecutionTaskBaseService,
    _dispatch_original_callback_safely,
    _enqueue_async_callback_safely,
    call_target_executor,
)
from apps.job_mgmt.services.source_distribution_plan import split_target_files, write_path
from apps.rpc.ansible import AnsibleExecutor
from config.components.nats import NATS_NAMESPACE

_ACTIVE_PHASES = (
    WindowsAnsibleFileDispatch.Phase.WAITING_SLOT,
    WindowsAnsibleFileDispatch.Phase.SUBMITTING,
    WindowsAnsibleFileDispatch.Phase.POLLING,
)
_TERMINAL_QUERY = {"success", "failed", "callback_failed"}
_KNOWN_REMOTE_STATUS = _TERMINAL_QUERY | {"queued", "running", "pending"}

MSG_CANCEL_SKIP = "任务已取消，跳过分发"
MSG_CANCEL_REMAINING = "任务已取消，跳过剩余文件分发"
MSG_CANCEL_WAIT = "任务已取消，停止等待 Ansible 文件分发结果，远端结果未知"
MSG_TIMEOUT = "Ansible 文件分发任务未完成，远端结果未知"
MSG_QUERY_UNKNOWN = "Ansible 文件分发查询结果未知"
MSG_SUBMIT_UNKNOWN = "Ansible 文件分发提交结果未知"
MSG_INVALID = "Ansible 文件分发返回结果格式非法"
MSG_PROTECTED_FAILURE = "执行器文件分发失败"
MSG_GENERIC_FAILURE = "文件分发失败"


class WindowsAnsibleFileDistributionService:
    """把 Windows Ansible 文件分发从长轮询改成可恢复的单步推进。"""

    @classmethod
    def ensure_scheduled(
        cls, execution: JobExecution, async_pairs: list, files: list, target_path: str, overwrite: bool, *, sync_expected: bool
    ) -> None:
        """为每个 Windows Ansible 目标建立调度行，并在提交后排入一步推进。"""
        now = timezone.now()
        file_snapshot = copy.deepcopy(list(files or []))
        normalized_path = str(target_path or "").replace("\\", "/")
        callback_id = None
        with transaction.atomic():
            locked = JobExecution.objects.select_for_update().get(pk=execution.id)
            if locked.status != ExecutionStatus.RUNNING:
                return
            WindowsAnsibleDistributionBarrier.objects.get_or_create(
                execution_id=locked.id,
                defaults={"sync_ready": not sync_expected},
            )
            failed_results = []
            for info, target in async_pairs:
                failure = cls._create_dispatch(locked, info, target, file_snapshot, normalized_path, overwrite, now)
                if failure is not None:
                    failed_results.append(failure)
            for result in failed_results:
                cls._upsert_locked(locked, result)
            if cls._can_finalize(locked):
                cls._finalize_locked(locked)
                callback_id = locked.id
        cls._dispatch_callback(callback_id)

    @classmethod
    def record_sync_results(cls, execution_id: int, results: list) -> None:
        """写回非 Windows 目标结果，并在异步半区也齐了之后收敛整单。"""
        callback_id = None
        with transaction.atomic():
            execution = JobExecution.objects.select_for_update().filter(pk=execution_id).first()
            if execution is None or execution.status in ExecutionStatus.TERMINAL_STATES:
                return
            for result in results or []:
                cls._upsert_locked(execution, result)
            barrier = WindowsAnsibleDistributionBarrier.objects.select_for_update().filter(execution_id=execution.id).first()
            if barrier is not None and not barrier.sync_ready:
                barrier.sync_ready = True
                barrier.save(update_fields=["sync_ready"])
            if cls._can_finalize(execution):
                cls._finalize_locked(execution)
                callback_id = execution.id
        cls._dispatch_callback(callback_id)

    @classmethod
    def arm_fixed_deadline(cls, execution_id: int, file_count: int) -> None:
        """按串行文件数冻结整单截止时间，后续短轮询不再续期。"""
        from apps.job_mgmt.services.execution_timeout_service import ExecutionTimeoutService

        now = timezone.now()
        timeout_seconds = JobExecution.objects.filter(pk=execution_id, status=ExecutionStatus.RUNNING).values_list("timeout", flat=True).first()
        if timeout_seconds is None:
            return
        deadline = ExecutionTimeoutService.running_deadline(timeout_seconds, now=now, work_units=max(1, int(file_count)))
        JobExecution.objects.filter(pk=execution_id, status=ExecutionStatus.RUNNING).update(
            converge_deadline_at=deadline,
            updated_at=now,
        )

    @classmethod
    def advance(cls, dispatch_id: int, *, now=None) -> None:
        """执行一步：要么提交当前文件，要么查询一次。不做原地等待。"""
        now = now or timezone.now()
        claim = cls._claim(dispatch_id, now)
        if claim is None:
            return
        if claim["kind"] == "submit":
            cls._perform_submit(claim, now)
            return
        cls._perform_query(claim, now)

    @classmethod
    def compensate_due(cls, *, now=None, limit: int | None = None) -> int:
        """把到期却没有 worker 接走的调度重新放回队列。"""
        now = now or timezone.now()
        batch = limit or job_config.WINDOWS_ANSIBLE_DIST_COMPENSATION_BATCH
        cls._release_closed_inflight(batch)
        due_ids = list(
            WindowsAnsibleFileDispatch.objects.filter(phase__in=_ACTIVE_PHASES)
            .filter(Q(next_action_at__isnull=True) | Q(next_action_at__lte=now))
            .order_by("next_action_at", "id")
            .values_list("id", flat=True)[:batch]
        )
        scheduled = 0
        for dispatch_id in due_ids:
            if cls._send_advance(dispatch_id, 0):
                scheduled += 1
        if scheduled:
            logger.info("windows ansible file distribution compensation scheduled: count=%s", scheduled)
        return scheduled

    @classmethod
    def _create_dispatch(cls, execution, info, target, files, target_path, overwrite, now):
        files, skipped = split_target_files(files, info)
        if not files and skipped:
            return {
                "target_key": _target_key(info),
                "ip": target.ip,
                "name": target.name,
                "status": ExecutionStatus.SUCCESS,
                "file_results": skipped,
                "skip_only": True,
            }
        try:
            if not target.cloud_region_id:
                raise ValueError(f"目标缺少云区域配置: target_id={target.id}")
            node_id = ExecutionTaskBaseService._get_ansible_node(target.cloud_region_id)
        except Exception as exc:
            logger.error(
                "windows ansible file distribution prepare failed: execution_id=%s, target_id=%s, failed_stage=%s, error_type=%s",
                execution.id,
                getattr(target, "id", ""),
                "resolve_ansible_node",
                type(exc).__name__,
                exc_info=safe_exception_info(exc),
            )
            message = str(exc) if isinstance(exc, ValueError) else MSG_GENERIC_FAILURE
            return _failed_target(info, message)

        target_key = str(info.get("node_id") or info.get("target_id") or target.id)
        dispatch, created = WindowsAnsibleFileDispatch.objects.get_or_create(
            execution_id=execution.id,
            target_id=target.id,
            defaults={
                "target_key": target_key,
                "target_name": info.get("name") or getattr(target, "name", "") or "",
                "target_ip": info.get("ip") or getattr(target, "ip", "") or "",
                "ansible_node_id": node_id,
                "files": files,
                "file_results": skipped,
                "target_path": target_path,
                "overwrite": bool(overwrite),
                "timeout_seconds": max(1, int(execution.timeout or 1)),
                "protected": target.credential_source == CredentialSource.CREDENTIAL,
                "phase": WindowsAnsibleFileDispatch.Phase.WAITING_SLOT,
                "pending_rpc": WindowsAnsibleFileDispatch.PendingRpc.SUBMIT,
                "next_action_at": now,
                "started_at": now,
            },
        )
        if not created and dispatch.phase not in _ACTIVE_PHASES:
            return None
        if dispatch.next_action_at is None or dispatch.next_action_at <= now:
            dispatch.next_action_at = now
            dispatch.save(update_fields=["next_action_at"])
            cls._enqueue(dispatch.id, 0)
        return None

    @classmethod
    def _claim(cls, dispatch_id: int, now):
        callback_id = None
        claim = None
        with transaction.atomic():
            cls._lock_gate()
            dispatch = WindowsAnsibleFileDispatch.objects.select_for_update().filter(pk=dispatch_id).first()
            if dispatch is None or dispatch.phase not in _ACTIVE_PHASES:
                return None
            execution = JobExecution.objects.select_for_update().get(pk=dispatch.execution_id)
            if execution.status != ExecutionStatus.RUNNING:
                cls._halt_locked(dispatch, execution)
                return None
            if dispatch.next_action_at is not None and dispatch.next_action_at > now:
                return None
            if dispatch.file_index >= len(dispatch.files or []):
                callback_id = cls._complete_target_locked(dispatch, execution, now)
            elif not cls._admit_locked(dispatch, now):
                dispatch.next_action_at = now + timedelta(seconds=job_config.WINDOWS_ANSIBLE_DIST_SLOT_RETRY_SECONDS)
                dispatch.version += 1
                dispatch.save()
                cls._enqueue(dispatch.id, job_config.WINDOWS_ANSIBLE_DIST_SLOT_RETRY_SECONDS)
            else:
                kind = "query"
                if dispatch.pending_rpc == WindowsAnsibleFileDispatch.PendingRpc.SUBMIT:
                    dispatch.pending_rpc = WindowsAnsibleFileDispatch.PendingRpc.SUBMIT_INFLIGHT
                    dispatch.submit_attempts += 1
                    dispatch.phase = WindowsAnsibleFileDispatch.Phase.SUBMITTING
                    kind = "submit"
                elif dispatch.pending_rpc == WindowsAnsibleFileDispatch.PendingRpc.SUBMIT_INFLIGHT:
                    dispatch.pending_rpc = WindowsAnsibleFileDispatch.PendingRpc.QUERY
                    dispatch.phase = WindowsAnsibleFileDispatch.Phase.POLLING
                dispatch.next_action_at = now + timedelta(seconds=job_config.WINDOWS_ANSIBLE_DIST_RPC_LEASE_SECONDS)
                dispatch.version += 1
                dispatch.save()
                claim = _claim_payload(dispatch, kind)
        cls._dispatch_callback(callback_id)
        return claim

    @classmethod
    def _admit_locked(cls, dispatch: WindowsAnsibleFileDispatch, now) -> bool:
        if dispatch.counts_inflight and dispatch.remote_task_id:
            return True
        inflight = WindowsAnsibleFileDispatch.objects.filter(counts_inflight=True).exclude(pk=dispatch.pk).count()
        if inflight >= job_config.WINDOWS_ANSIBLE_DIST_MAX_INFLIGHT:
            dispatch.phase = WindowsAnsibleFileDispatch.Phase.WAITING_SLOT
            dispatch.counts_inflight = False
            return False
        if not dispatch.remote_task_id:
            dispatch.remote_task_id = _task_id_for(dispatch)
            if dispatch.file_deadline_at is None:
                dispatch.file_deadline_at = now + timedelta(seconds=max(1, int(dispatch.timeout_seconds)))
        if not dispatch.pending_rpc:
            dispatch.pending_rpc = WindowsAnsibleFileDispatch.PendingRpc.SUBMIT
        dispatch.counts_inflight = True
        dispatch.phase = WindowsAnsibleFileDispatch.Phase.SUBMITTING
        return True

    @classmethod
    def _perform_submit(cls, claim: dict, now) -> None:
        if not cls._still_running(claim["execution_id"]):
            cls._halt(claim["dispatch_id"], claim["version"])
            return
        try:
            credentials = cls._credentials(claim)
        except Exception as exc:
            logger.error(
                "windows ansible file distribution prepare failed: execution_id=%s, dispatch_id=%s, failed_stage=%s, error_type=%s",
                claim["execution_id"],
                claim["dispatch_id"],
                "build_credentials",
                type(exc).__name__,
                exc_info=safe_exception_info(exc),
            )
            cls._finish_file(claim, success=False, error=_safe_local_error(claim, exc), definite=False, now=now)
            return
        try:
            executor = AnsibleExecutor(claim["ansible_node_id"])
            call_target_executor(
                executor.playbook,
                protect_errors=claim["protected"],
                host_credentials=credentials,
                files=[claim["file_item"]],
                file_distribution={
                    "bucket_name": NATS_NAMESPACE,
                    "target_path": claim["target_path"],
                    "overwrite": claim["overwrite"],
                },
                task_id=claim["task_id"],
                timeout=claim["timeout_seconds"],
            )
        except Exception as exc:
            cls._log_rpc(claim, "submit_playbook", exc)
            cls._mark_submit_uncertain(claim, now)
            return
        logger.info(
            "windows ansible file distribution submitted: execution_id=%s, dispatch_id=%s, file_index=%s, task_id=%s",
            claim["execution_id"],
            claim["dispatch_id"],
            claim["file_index"],
            claim["task_id"],
        )
        cls._mark_submit_accepted(claim, now)

    @classmethod
    def _perform_query(cls, claim: dict, now) -> None:
        if not cls._still_running(claim["execution_id"]):
            cls._halt(claim["dispatch_id"], claim["version"])
            return
        try:
            executor = AnsibleExecutor(claim["ansible_node_id"])
            query_result = call_target_executor(
                executor.task_query,
                claim["task_id"],
                timeout=_query_timeout(claim["timeout_seconds"]),
                protect_errors=claim["protected"],
            )
        except Exception as exc:
            if _exception_is_not_found(exc):
                cls._apply_not_found(claim, now)
                return
            cls._log_rpc(claim, "query_task", exc)
            cls._apply_query_failure(claim, now)
            return
        kind, payload = interpret_query(query_result, protected=claim["protected"])
        if kind == "not_found":
            cls._apply_not_found(claim, now)
        elif kind == "invalid":
            cls._finish_file(claim, success=False, error=payload, definite=True, now=now)
        elif kind == "pending":
            cls._apply_pending(claim, payload, now)
        else:
            cls._finish_file_exec(claim, payload, now)

    @classmethod
    def _mark_submit_accepted(cls, claim: dict, now) -> None:
        def mutate(dispatch, execution):
            dispatch.submit_accepted = True
            dispatch.pending_rpc = WindowsAnsibleFileDispatch.PendingRpc.QUERY
            dispatch.phase = WindowsAnsibleFileDispatch.Phase.POLLING
            dispatch.query_failures = 0
            dispatch.next_action_at = now + timedelta(seconds=job_config.WINDOWS_ANSIBLE_DIST_POLL_SECONDS)
            return {"enqueue": job_config.WINDOWS_ANSIBLE_DIST_POLL_SECONDS}

        cls._mutate(claim, mutate)

    @classmethod
    def _mark_submit_uncertain(cls, claim: dict, now) -> None:
        """提交 RPC 失败不代表远端没登记。下一步只查询同一个 task_id。"""

        def mutate(dispatch, execution):
            dispatch.pending_rpc = WindowsAnsibleFileDispatch.PendingRpc.QUERY
            dispatch.phase = WindowsAnsibleFileDispatch.Phase.POLLING
            dispatch.next_action_at = now + timedelta(seconds=job_config.WINDOWS_ANSIBLE_DIST_POLL_SECONDS)
            return {"enqueue": job_config.WINDOWS_ANSIBLE_DIST_POLL_SECONDS}

        cls._mutate(claim, mutate)

    @classmethod
    def _apply_not_found(cls, claim: dict, now) -> None:
        def mutate(dispatch, execution):
            if dispatch.submit_accepted or dispatch.submit_attempts >= job_config.WINDOWS_ANSIBLE_DIST_MAX_SUBMIT_ATTEMPTS:
                return cls._stop_current_file(dispatch, execution, MSG_SUBMIT_UNKNOWN if not dispatch.submit_accepted else MSG_QUERY_UNKNOWN, now)
            dispatch.pending_rpc = WindowsAnsibleFileDispatch.PendingRpc.SUBMIT
            dispatch.phase = WindowsAnsibleFileDispatch.Phase.SUBMITTING
            dispatch.remote_task_id = dispatch.remote_task_id or _task_id_for(dispatch)
            dispatch.next_action_at = now
            return {"enqueue": 0}

        cls._mutate(claim, mutate)

    @classmethod
    def _apply_query_failure(cls, claim: dict, now) -> None:
        def mutate(dispatch, execution):
            dispatch.query_failures += 1
            past_deadline = bool(dispatch.file_deadline_at and now >= dispatch.file_deadline_at)
            if past_deadline or dispatch.query_failures >= job_config.WINDOWS_ANSIBLE_DIST_MAX_QUERY_FAILURES:
                message = MSG_TIMEOUT if past_deadline else MSG_QUERY_UNKNOWN
                return cls._stop_current_file(dispatch, execution, message, now)
            dispatch.pending_rpc = WindowsAnsibleFileDispatch.PendingRpc.QUERY
            dispatch.phase = WindowsAnsibleFileDispatch.Phase.POLLING
            dispatch.next_action_at = now + timedelta(seconds=job_config.WINDOWS_ANSIBLE_DIST_POLL_SECONDS)
            return {"enqueue": job_config.WINDOWS_ANSIBLE_DIST_POLL_SECONDS}

        cls._mutate(claim, mutate)

    @classmethod
    def _apply_pending(cls, claim: dict, remote_status, now) -> None:
        logged_status = remote_status if remote_status in _KNOWN_REMOTE_STATUS else "other"
        logger.debug(
            "windows ansible file distribution polled: execution_id=%s, dispatch_id=%s, file_index=%s, remote_status=%s",
            claim["execution_id"],
            claim["dispatch_id"],
            claim["file_index"],
            logged_status,
        )

        def mutate(dispatch, execution):
            dispatch.submit_accepted = True
            dispatch.query_failures = 0
            if dispatch.file_deadline_at and now >= dispatch.file_deadline_at:
                return cls._stop_current_file(dispatch, execution, MSG_TIMEOUT, now)
            dispatch.pending_rpc = WindowsAnsibleFileDispatch.PendingRpc.QUERY
            dispatch.phase = WindowsAnsibleFileDispatch.Phase.POLLING
            dispatch.next_action_at = now + timedelta(seconds=job_config.WINDOWS_ANSIBLE_DIST_POLL_SECONDS)
            return {"enqueue": job_config.WINDOWS_ANSIBLE_DIST_POLL_SECONDS}

        cls._mutate(claim, mutate)

    @classmethod
    def _finish_file_exec(cls, claim: dict, exec_result: dict, now) -> None:
        from apps.job_mgmt.services.file_distribution_runner import FileDistributionRunner

        success, error = FileDistributionRunner.parse_distribution_exec_result(exec_result)
        cls._finish_file(claim, success=success, error=error, definite=True, now=now)

    @classmethod
    def _finish_file(cls, claim: dict, *, success: bool, error: str, definite: bool, now) -> None:
        def mutate(dispatch, execution):
            if not definite:
                return cls._stop_current_file(dispatch, execution, error or MSG_QUERY_UNKNOWN, now)
            cls._append_file(dispatch, success=success, error=error, outcome="success" if success else "failed")
            return cls._advance_after_definite_file(dispatch, execution, now)

        cls._mutate(claim, mutate)

    @classmethod
    def _advance_after_definite_file(cls, dispatch, execution, now):
        """明确的单文件成败后继续下一个文件；目标全部结束才写执行结果。"""
        dispatch.remote_task_id = ""
        dispatch.submit_accepted = False
        dispatch.submit_attempts = 0
        dispatch.query_failures = 0
        dispatch.pending_rpc = WindowsAnsibleFileDispatch.PendingRpc.SUBMIT
        dispatch.file_deadline_at = None
        dispatch.counts_inflight = False
        dispatch.file_index += 1
        if dispatch.file_index >= len(dispatch.files or []):
            return cls._complete_target_fields(dispatch, execution, now)
        dispatch.phase = WindowsAnsibleFileDispatch.Phase.WAITING_SLOT
        dispatch.next_action_at = now
        return {"enqueue": 0}

    @classmethod
    def _stop_current_file(cls, dispatch, execution, message: str, now):
        cls._append_file(dispatch, success=False, error=message, outcome="unknown")
        dispatch.remote_task_id = ""
        dispatch.submit_accepted = False
        dispatch.pending_rpc = WindowsAnsibleFileDispatch.PendingRpc.NONE
        dispatch.counts_inflight = False
        dispatch.phase = WindowsAnsibleFileDispatch.Phase.STOPPED
        dispatch.next_action_at = None
        result = _summarize_target(dispatch, success=False, now=now)
        logger.info(
            "windows ansible file distribution settled: execution_id=%s, dispatch_id=%s, phase=%s, file_index=%s",
            execution.id,
            dispatch.id,
            dispatch.phase,
            dispatch.file_index,
        )
        return {"publish": result}

    @classmethod
    def _complete_target_fields(cls, dispatch, execution, now):
        dispatch.phase = WindowsAnsibleFileDispatch.Phase.DONE
        dispatch.counts_inflight = False
        dispatch.pending_rpc = WindowsAnsibleFileDispatch.PendingRpc.NONE
        dispatch.next_action_at = None
        file_results = dispatch.file_results or []
        success = bool(file_results) and all(item.get("success") for item in file_results)
        result = _summarize_target(dispatch, success=success, now=now)
        logger.info(
            "windows ansible file distribution settled: execution_id=%s, dispatch_id=%s, phase=%s, file_index=%s",
            execution.id,
            dispatch.id,
            dispatch.phase,
            dispatch.file_index,
        )
        return {"publish": result}

    @classmethod
    def _complete_target_locked(cls, dispatch, execution, now):
        outcome = cls._complete_target_fields(dispatch, execution, now)
        dispatch.version += 1
        dispatch.save()
        return cls._publish_locked(execution, outcome.get("publish"))

    @classmethod
    def _mutate(cls, claim: dict, mutator) -> None:
        callback_id = None
        with transaction.atomic():
            cls._lock_gate()
            dispatch = WindowsAnsibleFileDispatch.objects.select_for_update().filter(pk=claim["dispatch_id"]).first()
            if dispatch is None or dispatch.version != claim["version"] or dispatch.phase not in _ACTIVE_PHASES:
                return
            if dispatch.file_index != claim["file_index"]:
                return
            execution = JobExecution.objects.select_for_update().get(pk=dispatch.execution_id)
            if execution.status != ExecutionStatus.RUNNING:
                cls._halt_locked(dispatch, execution)
                return
            outcome = mutator(dispatch, execution) or {}
            dispatch.version = claim["version"] + 1
            dispatch.save()
            if outcome.get("enqueue") is not None:
                cls._enqueue(dispatch.id, outcome["enqueue"])
            if outcome.get("publish"):
                callback_id = cls._publish_locked(execution, outcome["publish"])
        cls._dispatch_callback(callback_id)

    @classmethod
    def _halt(cls, dispatch_id: int, expected_version: int) -> None:
        with transaction.atomic():
            cls._lock_gate()
            dispatch = WindowsAnsibleFileDispatch.objects.select_for_update().filter(pk=dispatch_id).first()
            if dispatch is None or dispatch.version != expected_version or dispatch.phase not in _ACTIVE_PHASES:
                return
            execution = JobExecution.objects.select_for_update().get(pk=dispatch.execution_id)
            cls._halt_locked(dispatch, execution)

    @classmethod
    def _halt_locked(cls, dispatch: WindowsAnsibleFileDispatch, execution: JobExecution) -> None:
        if execution.status == ExecutionStatus.CANCELLING:
            cls._append_cancel_file(dispatch)
            result = _cancel_target_result(dispatch)
            cls._upsert_locked(execution, result)
        dispatch.phase = WindowsAnsibleFileDispatch.Phase.STOPPED
        dispatch.counts_inflight = False
        dispatch.pending_rpc = WindowsAnsibleFileDispatch.PendingRpc.NONE
        dispatch.next_action_at = None
        dispatch.version += 1
        dispatch.save()
        logger.info(
            "windows ansible file distribution halted: execution_id=%s, dispatch_id=%s, execution_status=%s",
            execution.id,
            dispatch.id,
            execution.status,
        )

    @classmethod
    def _publish_locked(cls, execution: JobExecution, result: dict) -> int | None:
        if execution.status in ExecutionStatus.TERMINAL_STATES:
            return None
        if execution.status == ExecutionStatus.CANCELLING and result.get("status") != ExecutionStatus.CANCELLED:
            result = dict(result)
            result["status"] = ExecutionStatus.CANCELLED
            result["error_message"] = result.get("error_message") or MSG_CANCEL_WAIT
        cls._upsert_locked(execution, result)
        if cls._can_finalize(execution):
            cls._finalize_locked(execution)
            return execution.id
        return None

    @staticmethod
    def _upsert_locked(execution: JobExecution, result: dict) -> None:
        key = str(result.get("target_key"))
        results = [item for item in list(execution.execution_results or []) if str(item.get("target_key")) != key]
        results.append(result)
        execution.execution_results = results
        execution.save(update_fields=["execution_results", "updated_at"])

    @staticmethod
    def _can_finalize(execution: JobExecution) -> bool:
        if execution.status != ExecutionStatus.RUNNING:
            return False
        barrier = WindowsAnsibleDistributionBarrier.objects.filter(execution_id=execution.id).first()
        if barrier is not None and not barrier.sync_ready:
            return False
        present = {str(item.get("target_key")) for item in execution.execution_results or []}
        expected = [_target_key(item) for item in execution.target_list or []]
        return bool(expected) and all(key in present for key in expected)

    @staticmethod
    def _finalize_locked(execution: JobExecution) -> None:
        results = list(execution.execution_results or [])
        execution.execution_results = results
        execution.success_count = sum(1 for item in results if item.get("status") == ExecutionStatus.SUCCESS and not item.get("skip_only"))
        execution.failed_count = sum(1 for item in results if item.get("status") in (ExecutionStatus.FAILED, ExecutionStatus.TIMEOUT))
        pull_failed = any(f.get("pull_error") for f in execution.files or [])
        execution.status = ExecutionStatus.FAILED if execution.failed_count or pull_failed else ExecutionStatus.SUCCESS
        execution.finished_at = timezone.now()
        execution.converge_deadline_at = None
        execution.save(
            update_fields=[
                "status",
                "converge_deadline_at",
                "execution_results",
                "finished_at",
                "success_count",
                "failed_count",
                "updated_at",
            ]
        )
        _enqueue_async_callback_safely(execution)
        logger.info(
            "windows ansible file distribution execution settled: execution_id=%s, status=%s",
            execution.id,
            execution.status,
        )

    @staticmethod
    def _dispatch_callback(execution_id: int | None) -> None:
        if not execution_id:
            return
        execution = JobExecution.objects.filter(pk=execution_id).first()
        if execution is not None:
            _dispatch_original_callback_safely(execution)

    @staticmethod
    def _append_file(dispatch: WindowsAnsibleFileDispatch, *, success: bool, error: str, outcome: str) -> None:
        files = dispatch.files or []
        current = files[dispatch.file_index] if dispatch.file_index < len(files) else {}
        results = list(dispatch.file_results or [])
        item = {"file_name": current.get("name", ""), "success": bool(success), "error": error or ""}
        if current.get("source_dir"):
            item["source_dir"] = current["source_dir"]
        results.append(item)
        dispatch.file_results = results
        _remember_task(dispatch, outcome)

    @staticmethod
    def _append_cancel_file(dispatch: WindowsAnsibleFileDispatch) -> None:
        if not dispatch.remote_task_id:
            return
        if sum(not item.get("skipped") for item in dispatch.file_results or []) != dispatch.file_index:
            return
        WindowsAnsibleFileDistributionService._append_file(dispatch, success=False, error=MSG_CANCEL_WAIT, outcome="cancelled")
        dispatch.remote_task_id = ""

    @staticmethod
    def _credentials(claim: dict) -> list:
        execution = JobExecution.objects.get(pk=claim["execution_id"])
        targets = ExecutionTaskBaseService._load_manual_targets_for_execution(execution, [claim["target_id"]])
        return ExecutionTaskBaseService._build_host_credentials(targets, execution=execution)

    @staticmethod
    def _still_running(execution_id: int) -> bool:
        status = JobExecution.objects.filter(pk=execution_id).values_list("status", flat=True).first()
        return status == ExecutionStatus.RUNNING

    @staticmethod
    def _lock_gate() -> None:
        WindowsAnsibleInflightGate.objects.get_or_create(pk=1)
        WindowsAnsibleInflightGate.objects.select_for_update().get(pk=1)

    @staticmethod
    def _release_closed_inflight(limit: int) -> None:
        closed_ids = list(
            WindowsAnsibleFileDispatch.objects.filter(counts_inflight=True, execution__status__in=ExecutionStatus.TERMINAL_STATES)
            .order_by("id")
            .values_list("id", flat=True)[:limit]
        )
        if not closed_ids:
            return
        WindowsAnsibleFileDispatch.objects.filter(id__in=closed_ids, counts_inflight=True).update(
            counts_inflight=False,
            phase=WindowsAnsibleFileDispatch.Phase.STOPPED,
            pending_rpc=WindowsAnsibleFileDispatch.PendingRpc.NONE,
            next_action_at=None,
        )

    @staticmethod
    def _enqueue(dispatch_id: int, countdown: int) -> None:
        transaction.on_commit(
            lambda dispatch_id=dispatch_id, countdown=countdown: WindowsAnsibleFileDistributionService._send_advance(dispatch_id, countdown)
        )

    @staticmethod
    def _send_advance(dispatch_id: int, countdown: int) -> bool:
        from apps.job_mgmt.tasks import advance_windows_ansible_file_distribution

        try:
            advance_windows_ansible_file_distribution.apply_async(
                args=[dispatch_id],
                countdown=max(0, int(countdown)),
                queue=job_config.JOB_CELERY_QUEUE,
            )
        except Exception as exc:
            logger.error(
                "windows ansible file distribution schedule failed: dispatch_id=%s, failed_stage=%s, error_type=%s",
                dispatch_id,
                "schedule_advance",
                type(exc).__name__,
                exc_info=safe_exception_info(exc),
            )
            return False
        return True

    @staticmethod
    def _log_rpc(claim: dict, stage: str, exc: Exception) -> None:
        logger.error(
            "windows ansible file distribution rpc failed: execution_id=%s, dispatch_id=%s, failed_stage=%s, error_type=%s",
            claim["execution_id"],
            claim["dispatch_id"],
            stage,
            type(exc).__name__,
            exc_info=safe_exception_info(exc),
        )


def interpret_query(query_result, *, protected: bool):
    """把一次 task_query 收成 pending / not_found / invalid / done。"""
    if not isinstance(query_result, dict):
        return "invalid", MSG_INVALID
    status = query_result.get("status")
    error = str(query_result.get("error") or "")
    if "not found" in error.lower():
        return "not_found", error
    if status not in _TERMINAL_QUERY:
        if query_result.get("success") is False and not status:
            return "invalid", error or MSG_INVALID
        return "pending", status
    task_result = query_result.get("result", {})
    if not isinstance(task_result, dict):
        return "invalid", MSG_INVALID
    host_results = task_result.get("result")
    failed_hosts = (
        [item for item in host_results if isinstance(item, dict) and item.get("status") != "success"] if isinstance(host_results, list) else []
    )
    succeeded = not failed_hosts and task_result.get("success") is True
    if protected:
        return "done", {"success": succeeded, "error": "" if succeeded else MSG_PROTECTED_FAILURE}
    task_error = str(task_result.get("error") or "")
    if isinstance(host_results, list):
        messages = [str(item.get("error_message") or item.get("stderr") or "") for item in failed_hosts]
        return "done", {
            "success": succeeded,
            "result": host_results,
            "error": "\n".join(message for message in messages if message) or task_error,
        }
    return "done", {
        "success": task_result.get("success") is True,
        "result": task_result.get("result", ""),
        "error": task_error,
    }


def _claim_payload(dispatch: WindowsAnsibleFileDispatch, kind: str) -> dict:
    files = dispatch.files or []
    file_item = files[dispatch.file_index] if dispatch.file_index < len(files) else {}
    return {
        "dispatch_id": dispatch.id,
        "execution_id": dispatch.execution_id,
        "target_id": dispatch.target_id,
        "version": dispatch.version,
        "kind": kind,
        "task_id": dispatch.remote_task_id,
        "file_index": dispatch.file_index,
        "file_item": file_item,
        "protected": dispatch.protected,
        "ansible_node_id": dispatch.ansible_node_id,
        "timeout_seconds": dispatch.timeout_seconds,
        "target_path": write_path(dispatch.target_path, file_item),
        "overwrite": dispatch.overwrite,
        "submit_accepted": dispatch.submit_accepted,
        "submit_attempts": dispatch.submit_attempts,
        "query_failures": dispatch.query_failures,
        "file_deadline_at": dispatch.file_deadline_at,
    }


def _task_id_for(dispatch: WindowsAnsibleFileDispatch) -> str:
    if dispatch.remote_task_id:
        return dispatch.remote_task_id
    for item in dispatch.reservations or []:
        if item.get("file_index") == dispatch.file_index and item.get("task_id"):
            return str(item["task_id"])
    return f"file-dist-{dispatch.execution_id}-{dispatch.target_id}-{dispatch.file_index}"


def _remember_task(dispatch: WindowsAnsibleFileDispatch, outcome: str) -> None:
    if not dispatch.remote_task_id:
        return
    reservations = list(dispatch.reservations or [])
    if any(item.get("file_index") == dispatch.file_index and item.get("task_id") == dispatch.remote_task_id for item in reservations):
        return
    reservations.append({"file_index": dispatch.file_index, "task_id": dispatch.remote_task_id, "outcome": outcome})
    dispatch.reservations = reservations


def _summarize_target(dispatch: WindowsAnsibleFileDispatch, *, success: bool, now) -> dict:
    from apps.job_mgmt.services.file_distribution_runner import FileDistributionRunner

    result = {
        "target_key": dispatch.target_key,
        "name": dispatch.target_name,
        "ip": dispatch.target_ip,
        "status": ExecutionStatus.PENDING,
        "stdout": "",
        "stderr": "",
        "exit_code": None,
        "error_message": "",
        "file_results": list(dispatch.file_results or []),
        "started_at": dispatch.started_at.isoformat() if dispatch.started_at else "",
        "finished_at": "",
    }
    FileDistributionRunner.summarize_distribution_result(result, success, dispatch.files or [], dispatch.target_path)
    result["finished_at"] = now.isoformat()
    return result


def _cancel_target_result(dispatch: WindowsAnsibleFileDispatch) -> dict:
    now = timezone.now()
    if dispatch.remote_task_id or any(
        not item.get("success") and MSG_CANCEL_WAIT in str(item.get("error") or "") for item in dispatch.file_results or []
    ):
        message = MSG_CANCEL_WAIT
    elif dispatch.file_results:
        message = MSG_CANCEL_REMAINING
    else:
        message = MSG_CANCEL_SKIP
    return {
        "target_key": dispatch.target_key,
        "name": dispatch.target_name,
        "ip": dispatch.target_ip,
        "status": ExecutionStatus.CANCELLED,
        "stdout": "",
        "stderr": "",
        "exit_code": None,
        "error_message": message,
        "file_results": list(dispatch.file_results or []),
        "started_at": dispatch.started_at.isoformat() if dispatch.started_at else "",
        "finished_at": now.isoformat(),
    }


def _failed_target(info: dict, message: str) -> dict:
    return {
        "target_key": _target_key(info),
        "name": info.get("name", ""),
        "ip": info.get("ip", ""),
        "status": ExecutionStatus.FAILED,
        "error_message": message,
    }


def _target_key(info: dict) -> str:
    return str(info.get("node_id") or info.get("target_id") or "")


def _query_timeout(timeout_seconds: int) -> int:
    from apps.job_mgmt.services.file_distribution_runner import DEFAULT_RPC_TIMEOUT

    return max(1, min(int(timeout_seconds), DEFAULT_RPC_TIMEOUT))


def _exception_is_not_found(exc: Exception) -> bool:
    return "not found" in str(exc).lower()


def _safe_local_error(claim: dict, exc: Exception) -> str:
    if claim["protected"]:
        return MSG_PROTECTED_FAILURE
    if isinstance(exc, ValueError):
        return str(exc)[:500]
    return MSG_GENERIC_FAILURE
