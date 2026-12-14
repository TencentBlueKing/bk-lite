"""Stargazer 无状态统一异步采集运行时。"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
import uuid
from dataclasses import asdict, dataclass, field, is_dataclass
from typing import Any, Awaitable, Callable, Mapping, Protocol, Sequence

from core.collection.constants import SECRET_KEYS
from core.collection.enums import LeaseAcquireStatus, RunStatus, SubmissionStatus, WorkloadClass
from core.logger import logger, safe_exception_info, safe_log_value

# 兼容：历史调用方从 runtime 导入枚举
__all__ = [
    "CollectionRequest",
    "CollectionRuntime",
    "CollectionRuntimeSettings",
    "InMemoryRunStateStore",
    "LeaseAcquisition",
    "LeaseAcquireStatus",
    "RunLease",
    "RunStateStore",
    "RunStatus",
    "Submission",
    "SubmissionStatus",
]


@dataclass(frozen=True)
class CollectionRequest:
    task_id: str
    plugin_ref: str
    targets: tuple[str, ...]
    credentials: tuple[Mapping[str, Any], ...] = ()
    params: Mapping[str, Any] = field(default_factory=dict)
    workload_class: WorkloadClass = WorkloadClass.CONFIGURATION

    def __post_init__(self) -> None:
        if not str(self.task_id).strip():
            raise ValueError("task_id is required")
        if not str(self.plugin_ref).strip():
            raise ValueError("plugin_ref is required")
        if not self.targets:
            raise ValueError("at least one target is required")
        if not isinstance(self.workload_class, WorkloadClass):
            object.__setattr__(self, "workload_class", WorkloadClass(self.workload_class))

    @property
    def access_check(self) -> bool:
        """连通性测试停在插件 probe，不进入正式采集。"""
        return str(self.params.get("run_purpose") or "").strip().lower() == "access_check"

    @property
    def ip_precheck_enabled(self) -> bool:
        value = self.params.get("ip_precheck")
        if isinstance(value, bool):
            return value
        return str(value or "").strip().lower() in {"1", "true", "yes", "on"}

    @property
    def rotate_on_credential_failure_enabled(self) -> bool:
        """连接端点或协议选项随凭据变化时，失败后继续尝试下一组。"""
        value = self.params.get("rotate_on_credential_failure")
        if isinstance(value, bool):
            return value
        return str(value or "").strip().lower() in {"1", "true", "yes", "on"}

    @property
    def digest(self) -> str:
        credential_refs = []
        for credential in self.credentials:
            credential_refs.append(
                {
                    "credential_id": credential.get("credential_id"),
                    "credential_version": credential.get("credential_version"),
                    "target_host": (credential.get("target_host") or credential.get("host")),
                }
            )
        canonical = {
            "plugin_ref": self.plugin_ref,
            "targets": list(self.targets),
            "credentials": credential_refs,
            "params": _redact_secrets(self.params),
            "workload_class": self.workload_class.value,
        }
        payload = json.dumps(
            canonical,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
            default=str,
        )
        return hashlib.sha256(payload.encode()).hexdigest()


@dataclass(frozen=True)
class RunLease:
    task_id: str
    request_digest: str
    owner_id: str
    fence: int
    expires_at: float
    attempt_id: str = ""


@dataclass(frozen=True)
class LeaseAcquisition:
    status: LeaseAcquireStatus
    lease: RunLease | None = None
    summary: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Submission:
    task_id: str
    status: SubmissionStatus
    fence: int = 0
    reason: str = ""
    summary: Mapping[str, Any] = field(default_factory=dict)
    round_key: str = ""


@dataclass(frozen=True)
class CollectionRuntimeSettings:
    max_active_runs: int = 16
    max_active_run_targets: int = 4000
    lease_ttl_seconds: float = 600.0
    lease_heartbeat_seconds: float = 30.0
    run_deadline_seconds: float = 0.0

    def __post_init__(self) -> None:
        if self.max_active_runs <= 0:
            raise ValueError("max_active_runs must be greater than zero")
        if self.max_active_run_targets <= 0:
            raise ValueError("max_active_run_targets must be greater than zero")
        if self.lease_ttl_seconds <= 0:
            raise ValueError("lease_ttl_seconds must be greater than zero")
        if self.lease_heartbeat_seconds <= 0:
            raise ValueError("lease_heartbeat_seconds must be greater than zero")
        if self.lease_heartbeat_seconds >= self.lease_ttl_seconds:
            raise ValueError("lease_heartbeat_seconds must be less than lease_ttl_seconds")
        if self.run_deadline_seconds < 0:
            raise ValueError("run_deadline_seconds cannot be negative")


class RunStateStore(Protocol):
    async def acquire(
        self,
        *,
        task_id: str,
        request_digest: str,
        owner_id: str,
        ttl_seconds: float,
    ) -> LeaseAcquisition:
        raise NotImplementedError

    async def heartbeat(self, lease: RunLease, *, ttl_seconds: float) -> bool:
        raise NotImplementedError

    async def finish(
        self,
        lease: RunLease,
        status: RunStatus,
        summary: Mapping[str, Any] | None = None,
    ) -> bool:
        raise NotImplementedError


@dataclass
class _InMemoryRunRecord:
    request_digest: str
    lease: RunLease
    status: RunStatus
    summary: Mapping[str, Any] = field(default_factory=dict)


class InMemoryRunStateStore:
    """供接口测试和本地运行使用的 RunStateStore Adapter。"""

    def __init__(self) -> None:
        self._records: dict[str, _InMemoryRunRecord] = {}
        self._lock = asyncio.Lock()

    async def acquire(
        self,
        *,
        task_id: str,
        request_digest: str,
        owner_id: str,
        ttl_seconds: float,
    ) -> LeaseAcquisition:
        async with self._lock:
            now = time.monotonic()
            record = self._records.get(task_id)
            if record and record.status == RunStatus.RUNNING and record.lease.expires_at > now:
                return LeaseAcquisition(LeaseAcquireStatus.DUPLICATE_ACTIVE, record.lease)

            # 薄租约：固定 fence=1 仅作回调身份，不做递增接管
            lease = RunLease(
                task_id=task_id,
                request_digest=request_digest,
                owner_id=owner_id,
                fence=1,
                expires_at=now + ttl_seconds,
                attempt_id=uuid.uuid4().hex,
            )
            self._records[task_id] = _InMemoryRunRecord(
                request_digest=request_digest,
                lease=lease,
                status=RunStatus.RUNNING,
            )
            return LeaseAcquisition(LeaseAcquireStatus.ACQUIRED, lease)

    async def finish(
        self,
        lease: RunLease,
        status: RunStatus,
        summary: Mapping[str, Any] | None = None,
    ) -> bool:
        async with self._lock:
            record = self._records.get(lease.task_id)
            if not record:
                return False
            if record.lease.owner_id != lease.owner_id or record.lease.fence != lease.fence or record.lease.attempt_id != lease.attempt_id:
                return False
            # 结束后释放，允许同 task_id 下周期重新接纳
            self._records.pop(lease.task_id, None)
            return True

    async def heartbeat(self, lease: RunLease, *, ttl_seconds: float) -> bool:
        async with self._lock:
            record = self._records.get(lease.task_id)
            if not record or record.status != RunStatus.RUNNING:
                return False
            if record.lease.owner_id != lease.owner_id or record.lease.fence != lease.fence or record.lease.attempt_id != lease.attempt_id:
                return False
            record.lease = RunLease(
                task_id=lease.task_id,
                request_digest=lease.request_digest,
                owner_id=lease.owner_id,
                fence=lease.fence,
                expires_at=time.monotonic() + ttl_seconds,
                attempt_id=lease.attempt_id,
            )
            return True


ExecuteCollectionRun = Callable[[CollectionRequest, RunLease], Awaitable[Any]]
ScheduleTask = Callable[..., asyncio.Task]


class CollectionRuntime:
    """接纳、登记并运行 CollectionRun 的深模块。"""

    def __init__(
        self,
        *,
        state_store: RunStateStore,
        execute: ExecuteCollectionRun,
        schedule: ScheduleTask,
        settings: CollectionRuntimeSettings | None = None,
        owner_id: str,
    ) -> None:
        self._state_store = state_store
        self._execute = execute
        self._schedule = schedule
        self._settings = settings or CollectionRuntimeSettings()
        self._owner_id = str(owner_id).strip()
        if not self._owner_id:
            raise ValueError("owner_id is required")
        self._active_runs = 0
        self._active_run_targets = 0
        self._formal_collect_ids: set[str] = set()
        self._accepting = True
        self._admission_lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()

    @property
    def active_runs(self) -> int:
        return self._active_runs

    @property
    def active_run_targets(self) -> int:
        return self._active_run_targets

    def formal_collect_active(self, collect_task_id: str) -> bool:
        return str(collect_task_id or "") in self._formal_collect_ids

    def _remember_formal(self, request: CollectionRequest) -> None:
        collect_task_id = str(request.params.get("collect_task_id") or "")
        if collect_task_id:
            self._formal_collect_ids.add(collect_task_id)

    def _forget_formal(self, request: CollectionRequest) -> None:
        collect_task_id = str(request.params.get("collect_task_id") or "")
        if collect_task_id:
            self._formal_collect_ids.discard(collect_task_id)

    async def _publish_manual_progress(self, request: CollectionRequest, lease: RunLease, summary: Mapping[str, Any], status: RunStatus) -> None:
        try:
            from core.collection.progress_callback import publish_manual_progress

            await publish_manual_progress(request=request, round_key=lease.attempt_id, summary=summary, status=status.value)
        except Exception as error:  # noqa: BLE001 - 进度回程失败不改变采集终态
            logger.error(
                "event=collection_progress_failed %s failed_stage=progress error_type=%s",
                _run_log_identity(request),
                type(error).__name__,
            )

    async def submit(self, request: CollectionRequest) -> Submission:
        async with self._admission_lock:
            if not self._accepting:
                return Submission(
                    task_id=request.task_id,
                    status=SubmissionStatus.BUSY,
                    reason="collection runtime is shutting down",
                )
        acquisition = await self._state_store.acquire(
            task_id=request.task_id,
            request_digest=request.digest,
            owner_id=self._owner_id,
            ttl_seconds=self._settings.lease_ttl_seconds,
        )
        lease = acquisition.lease
        if acquisition.status == LeaseAcquireStatus.DUPLICATE_ACTIVE:
            fence = lease.fence if lease else 0
            logger.warning(
                "event=collection_run_duplicate_skipped %s fence=%s",
                _run_log_identity(request),
                fence,
            )
            return Submission(
                task_id=request.task_id,
                status=SubmissionStatus.DUPLICATE_ACTIVE,
                fence=fence,
                round_key=lease.attempt_id if lease else "",
            )
        if lease is None:
            raise RuntimeError("state store acquired a run without a lease")

        admitted, rejection_reason = await self._try_admit(len(request.targets))
        if not admitted:
            await self._state_store.finish(lease, RunStatus.ABANDONED)
            return Submission(
                task_id=request.task_id,
                status=SubmissionStatus.BUSY,
                fence=lease.fence,
                reason=rejection_reason,
            )

        try:
            task = self._schedule(
                self._run(request, lease),
                name=f"collection-run:{safe_log_value(request.task_id)}:{lease.fence}",
            )
        except Exception:
            await self._release_admission(len(request.targets))
            await self._state_store.finish(lease, RunStatus.ABANDONED)
            raise
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        self._remember_formal(request)
        return Submission(
            task_id=request.task_id,
            status=SubmissionStatus.ACCEPTED,
            fence=lease.fence,
            round_key=lease.attempt_id,
        )

    async def _try_admit(self, target_count: int) -> tuple[bool, str]:
        async with self._admission_lock:
            if not self._accepting:
                return False, "collection runtime is shutting down"
            if self._active_runs >= self._settings.max_active_runs:
                return False, "collection runtime capacity is full"
            if self._active_run_targets and self._active_run_targets + target_count > self._settings.max_active_run_targets:
                return False, "collection runtime target budget is full"
            self._active_runs += 1
            self._active_run_targets += target_count
            return True, ""

    async def _release_admission(self, target_count: int) -> None:
        async with self._admission_lock:
            self._active_runs = max(0, self._active_runs - 1)
            self._active_run_targets = max(0, self._active_run_targets - target_count)

    async def _run(self, request: CollectionRequest, lease: RunLease) -> None:
        run_started_at = time.monotonic()
        status = RunStatus.COMPLETED
        summary: Mapping[str, Any] = {}
        logger.info(
            "event=collection_run_started %s plugin_ref=%s | 任务开始 目标数=%s",
            _run_log_identity(request),
            request.plugin_ref,
            len(request.targets),
        )
        run_task = asyncio.current_task()
        heartbeat_task = asyncio.create_task(
            self._heartbeat_loop(lease, run_task, log_identity=_run_log_identity(request)),
            name=f"collection-heartbeat:{safe_log_value(request.task_id)}:{lease.fence}",
        )
        try:
            if self._settings.run_deadline_seconds:
                async with asyncio.timeout(self._settings.run_deadline_seconds):
                    result = await self._execute(request, lease)
            else:
                result = await self._execute(request, lease)
            summary = _normalize_summary(result)
            if _summary_has_errors(summary):
                status = RunStatus.COMPLETED_WITH_ERRORS
        except asyncio.CancelledError:
            status = RunStatus.ABANDONED
            raise
        except Exception as error:
            status = RunStatus.FAILED
            logger.exception(
                "event=collection_run_failed %s plugin_ref=%s failed_stage=run error_type=%s",
                _run_log_identity(request),
                request.plugin_ref,
                type(error).__name__,
                exc_info=safe_exception_info(error),
            )
        finally:
            try:
                heartbeat_task.cancel()
                try:
                    await heartbeat_task
                except asyncio.CancelledError:
                    pass
                await self._state_store.finish(lease, status, summary)
                if status != RunStatus.ABANDONED:
                    await self._publish_manual_progress(request, lease, summary, status)
                duration_ms = round((time.monotonic() - run_started_at) * 1000, 2)
                logger.info(
                    "event=collection_run_terminal %s plugin_ref=%s status=%s duration_ms=%s",
                    _run_log_identity(request),
                    request.plugin_ref,
                    status.value,
                    duration_ms,
                )
            finally:
                self._forget_formal(request)
                await self._release_admission(len(request.targets))

    async def shutdown(self, *, grace_seconds: float = 30.0) -> None:
        """停止接纳，宽限等待后取消仍在运行的顶层任务。"""
        async with self._admission_lock:
            self._accepting = False
        tasks = tuple(task for task in self._tasks if not task.done())
        if not tasks:
            return
        _done, pending = await asyncio.wait(tasks, timeout=max(grace_seconds, 0))
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    async def _heartbeat_loop(self, lease: RunLease, run_task: asyncio.Task | None, *, log_identity: str = "instance_id=-") -> None:
        while True:
            await asyncio.sleep(self._settings.lease_heartbeat_seconds)
            try:
                renewed = await self._state_store.heartbeat(
                    lease,
                    ttl_seconds=self._settings.lease_ttl_seconds,
                )
            except asyncio.CancelledError:
                raise
            except Exception as error:  # Redis 故障时 fail closed，停止失去保护的执行
                logger.exception(
                    "collection run heartbeat failed %s fence=%s",
                    log_identity,
                    lease.fence,
                    exc_info=safe_exception_info(error),
                )
                renewed = False
            if renewed:
                continue
            logger.warning(
                "collection run lost lease %s fence=%s",
                log_identity,
                lease.fence,
            )
            if run_task is not None:
                run_task.cancel()
            return


def _redact_secrets(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): ("<redacted>" if str(key).lower() in SECRET_KEYS else _redact_secrets(item)) for key, item in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_redact_secrets(item) for item in value]
    return value


def _instance_id(params: Mapping[str, Any]) -> str:
    tags = params.get("tags")
    tagged_instance_id = tags.get("instance_id") if isinstance(tags, Mapping) else None
    return str(params.get("instance_id") or tagged_instance_id or "-")


def _run_log_identity(request: CollectionRequest) -> str:
    instance_id = _instance_id(request.params)
    if instance_id != "-":
        return f"instance_id={safe_log_value(instance_id)}"
    return f"collect_task_id={safe_log_value(request.params.get('collect_task_id') or '-')}"


def _normalize_summary(value: Any) -> Mapping[str, Any]:
    if value is None:
        return {}
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    if isinstance(value, Mapping):
        return dict(value)
    return {"result": str(value)}


def _summary_has_errors(summary: Mapping[str, Any]) -> bool:
    return any(
        int(summary.get(field, 0) or 0) > 0
        for field in (
            "collection_failed",
            "failed",
            "unreachable",
            "publish_failed",
            "publish_unknown",
            "publish_event_failed",
            "publish_permanent_failed",
            "round_complete_marker_failed",
        )
    )
