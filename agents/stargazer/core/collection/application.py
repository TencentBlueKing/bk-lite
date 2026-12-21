"""统一采集运行时的应用装配与 Sanic 生命周期。"""

from __future__ import annotations

import asyncio
import os
import socket
import threading
import time
import uuid
from dataclasses import dataclass

from core.collection.access_check import access_row_count, emit_access_check_batches
from core.collection.capacity_observer import CapacityUsageReporter, with_capacity_utilization
from core.collection.constants import (
    DEFAULT_COLLECTION_REDIS_PREFIX,
    DEFAULT_CONFIGURATION_MAX_ACTIVE_TARGETS,
    DEFAULT_MAX_ACTIVE_TARGETS,
    DEFAULT_MONITORING_MAX_ACTIVE_TARGETS,
    DEFAULT_NETWORK_TOPOLOGY_MAX_ACTIVE_TARGETS,
    DEFAULT_SCAN_JOB_MAX_IN_FLIGHT,
    DEFAULT_SCAN_MAX_ACTIVE_TARGETS,
    DEFAULT_TARGET_TASK_WINDOW,
)
from core.collection.contracts import TargetExecutorSettings
from core.collection.credential_policy import CredentialPolicy
from core.collection.enums import SubmissionStatus, WorkloadClass
from core.collection.execution_plan import ExecutionPlanResolver, TimeoutDefaults
from core.collection.executor import TargetActivityTracker, TargetCollectionExecutor
from core.collection.metrics import CollectionMetrics
from core.collection.plugins import UnifiedPluginFactory
from core.collection.preflight import AsyncProtocolPreflight
from core.collection.redis_state import RedisCredentialStateStore, RedisRunStateStore
from core.collection.result_publisher import BufferedResultPublisher, NatsResultPublisher
from core.collection.round_metadata import RedisRoundMetadataStore
from core.collection.runtime import CollectionRequest, CollectionRuntime, CollectionRuntimeSettings, RunLease, Submission, _run_log_identity
from core.collection.scheduler import CollectionScheduler
from core.collection.yaml_target_policy import apply_executor_target_policy, apply_yaml_target_policy_async
from core.infra.event_loop_monitor import EventLoopLagMonitor
from core.infra.nats import subscriber_transport_ready
from core.infra.nats_utils import close_shared_nats, metrics_transport_ready, nats_metrics_connection_stats
from core.infra.process_resources import ProcessResourceSampler
from core.infra.redis_client import get_redis_client
from core.infra.snmp_engine_pool import snmp_engine_pool_snapshot
from core.logger import logger, safe_exception_info, safe_log_value


def concurrency_limit_from_env(name: str, default: int) -> int:
    """从环境变量读取并发上限；缺省用 default；0 表示不限制。"""
    raw = os.getenv(name)
    if raw is None or str(raw).strip() == "":
        return int(default)
    value = int(str(raw).strip())
    if value < 0:
        raise ValueError(f"{name} must be >= 0 (0 means unlimited)")
    return value


def _open_file_descriptor_count() -> int:
    for path in ("/proc/self/fd", "/dev/fd"):
        try:
            return len(os.listdir(path))
        except OSError:
            continue
    return -1


@dataclass(frozen=True)
class CollectionApplicationSettings:
    max_active_runs: int = 16
    max_active_run_targets: int = 4000
    max_active_targets: int = DEFAULT_MAX_ACTIVE_TARGETS
    configuration_max_active_targets: int = DEFAULT_CONFIGURATION_MAX_ACTIVE_TARGETS
    monitoring_max_active_targets: int = DEFAULT_MONITORING_MAX_ACTIVE_TARGETS
    network_topology_max_active_targets: int = DEFAULT_NETWORK_TOPOLOGY_MAX_ACTIVE_TARGETS
    scan_max_active_targets: int = DEFAULT_SCAN_MAX_ACTIVE_TARGETS
    scan_job_max_in_flight: int = DEFAULT_SCAN_JOB_MAX_IN_FLIGHT
    target_task_window: int = DEFAULT_TARGET_TASK_WINDOW
    sync_sdk_max_in_flight: int = 16
    remote_job_max_in_flight: int = 20
    default_async_max_in_flight: int = 160
    connect_timeout_seconds: float = 15.0
    probe_timeout_seconds: float = 15.0
    plugin_timeout_seconds: float = 60.0
    publish_timeout_seconds: float = 30.0
    publish_queue_timeout_seconds: float = 60.0
    publish_total_timeout_seconds: float = 120.0
    lease_ttl_seconds: float = 600.0
    lease_heartbeat_seconds: float = 30.0
    shutdown_grace_seconds: float = 30.0
    run_deadline_seconds: float = 0.0
    max_no_response_attempts: int = 3
    publish_max_attempts: int = 2
    publish_worker_count: int = 1
    metrics_encode_workers: int = 2
    metrics_jetstream_enabled: bool = True
    capacity_log_interval_seconds: float = 30.0

    def __post_init__(self) -> None:
        if self.max_active_runs <= 0:
            raise ValueError("max_active_runs must be greater than zero")
        if self.max_active_run_targets <= 0:
            raise ValueError("MAX_ACTIVE_RUN_TARGETS must be greater than zero")
        if self.max_active_targets <= 0:
            raise ValueError("MAX_ACTIVE_TARGETS must be greater than zero")
        workload_limits = (
            self.configuration_max_active_targets,
            self.monitoring_max_active_targets,
            self.network_topology_max_active_targets,
            self.scan_max_active_targets,
        )
        if any(isinstance(value, bool) or not isinstance(value, int) or value <= 0 for value in workload_limits):
            raise ValueError("workload target limits must be positive integers")
        # 三个值是活跃工作负载之间的软配额权重，不是三把独立信号量。
        # 它们允许小于全局窗口（例如 80/20/20 + 全局 120），剩余槽位
        # 由有积压的工作负载借用；也允许测试或临时缩容时按比例归一化。
        if self.target_task_window <= 0:
            raise ValueError("TARGET_TASK_WINDOW must be greater than zero")
        if any(
            value <= 0
            for value in (
                self.sync_sdk_max_in_flight,
                self.remote_job_max_in_flight,
                self.default_async_max_in_flight,
                self.scan_job_max_in_flight,
            )
        ):
            raise ValueError("capacity group limits must be greater than zero")
        if self.publish_timeout_seconds <= 0:
            raise ValueError("publish_timeout_seconds must be greater than zero")
        if self.publish_queue_timeout_seconds <= 0:
            raise ValueError("publish_queue_timeout_seconds must be greater than zero")
        if self.publish_total_timeout_seconds <= 0:
            raise ValueError("publish_total_timeout_seconds must be greater than zero")
        if self.capacity_log_interval_seconds <= 0:
            raise ValueError("capacity_log_interval_seconds must be greater than zero")
        if self.publish_worker_count <= 0:
            raise ValueError("publish_worker_count must be greater than zero")
        if self.metrics_encode_workers <= 0:
            raise ValueError("METRICS_ENCODE_WORKERS must be greater than zero")
        if not self.metrics_jetstream_enabled:
            raise ValueError("metrics JetStream must be enabled; production Core NATS fallback is forbidden")

    @classmethod
    def from_env(cls) -> CollectionApplicationSettings:
        max_active_targets = concurrency_limit_from_env("MAX_ACTIVE_TARGETS", DEFAULT_MAX_ACTIVE_TARGETS)
        jetstream_publish_enabled = str(os.getenv("NATS_METRICS_JETSTREAM_ENABLED", "true")).strip().lower() in {"1", "true", "yes", "on"}
        topology_raw = os.getenv("NETWORK_TOPOLOGY_MAX_ACTIVE_TARGETS")
        if topology_raw is None or not str(topology_raw).strip():
            network_topology_max_active_targets = DEFAULT_NETWORK_TOPOLOGY_MAX_ACTIVE_TARGETS
        else:
            try:
                network_topology_max_active_targets = int(str(topology_raw).strip())
            except ValueError as exc:
                raise ValueError("NETWORK_TOPOLOGY_MAX_ACTIVE_TARGETS must be an integer between 1 and 100") from exc
        return cls(
            max_active_runs=int(os.getenv("MAX_ACTIVE_RUNS", "16")),
            max_active_run_targets=int(os.getenv("MAX_ACTIVE_RUN_TARGETS", "4000")),
            max_active_targets=max_active_targets,
            configuration_max_active_targets=concurrency_limit_from_env(
                "CONFIGURATION_MAX_ACTIVE_TARGETS",
                DEFAULT_CONFIGURATION_MAX_ACTIVE_TARGETS,
            ),
            monitoring_max_active_targets=concurrency_limit_from_env(
                "MONITORING_MAX_ACTIVE_TARGETS",
                DEFAULT_MONITORING_MAX_ACTIVE_TARGETS,
            ),
            network_topology_max_active_targets=network_topology_max_active_targets,
            scan_max_active_targets=concurrency_limit_from_env(
                "SCAN_MAX_ACTIVE_TARGETS",
                DEFAULT_SCAN_MAX_ACTIVE_TARGETS,
            ),
            scan_job_max_in_flight=int(os.getenv("SCAN_JOB_MAX_IN_FLIGHT", str(DEFAULT_SCAN_JOB_MAX_IN_FLIGHT))),
            target_task_window=concurrency_limit_from_env("TARGET_TASK_WINDOW", DEFAULT_TARGET_TASK_WINDOW),
            sync_sdk_max_in_flight=int(os.getenv("SYNC_SDK_MAX_IN_FLIGHT", "16")),
            remote_job_max_in_flight=int(os.getenv("REMOTE_JOB_MAX_IN_FLIGHT", "20")),
            default_async_max_in_flight=int(os.getenv("DEFAULT_ASYNC_MAX_IN_FLIGHT", "160")),
            connect_timeout_seconds=float(os.getenv("PREFLIGHT_TIMEOUT", os.getenv("CONNECT_TIMEOUT", "15"))),
            probe_timeout_seconds=float(os.getenv("PROBE_TIMEOUT", os.getenv("CONNECT_TIMEOUT", "15"))),
            plugin_timeout_seconds=float(os.getenv("COLLECTION_TIMEOUT", os.getenv("PLUGIN_TIMEOUT", "60"))),
            publish_timeout_seconds=float(os.getenv("PUBLISH_DELIVERY_TIMEOUT", os.getenv("PUBLISH_TIMEOUT", "30"))),
            publish_queue_timeout_seconds=float(os.getenv("PUBLISH_QUEUE_TIMEOUT", "60")),
            publish_total_timeout_seconds=float(os.getenv("PUBLISH_TOTAL_TIMEOUT", "120")),
            lease_ttl_seconds=float(os.getenv("RUN_LEASE_TTL", "600")),
            lease_heartbeat_seconds=float(os.getenv("RUN_LEASE_HEARTBEAT", "30")),
            shutdown_grace_seconds=float(os.getenv("COLLECTION_SHUTDOWN_GRACE", "30")),
            run_deadline_seconds=float(os.getenv("RUN_DEADLINE", "0")),
            max_no_response_attempts=int(os.getenv("MAX_NO_RESPONSE_ATTEMPTS", "3")),
            publish_max_attempts=int(os.getenv("PUBLISH_MAX_ATTEMPTS", "2")),
            publish_worker_count=int(os.getenv("PUBLISH_WORKERS", "4") if jetstream_publish_enabled else "1"),
            metrics_encode_workers=int(os.getenv("METRICS_ENCODE_WORKERS", "2")),
            metrics_jetstream_enabled=jetstream_publish_enabled,
            capacity_log_interval_seconds=float(os.getenv("CAPACITY_LOG_INTERVAL", "30")),
        )


class CollectionApplication:
    def __init__(
        self,
        *,
        redis_client,
        schedule,
        owner_id: str,
        settings: CollectionApplicationSettings | None = None,
        plugin_factory=None,
        preflight=None,
        publisher=None,
        execution_plan_resolver=None,
        resource_sampler=None,
    ) -> None:
        self.settings = settings or CollectionApplicationSettings()
        self._access_check_lock = asyncio.Lock()
        self._access_check_active = 0
        self._access_check_limit = int(os.getenv("ACCESS_CHECK_MAX_ACTIVE", "4"))
        self._access_check_tasks: set[asyncio.Task] = set()
        self._schedule = schedule
        self._scan_publisher = None
        self._redis = redis_client
        self._metrics = CollectionMetrics()
        if plugin_factory is None:
            from service.collection_service import CollectionService
            from service.node_info_loader import load_node_infos

            plugin_factory = UnifiedPluginFactory(
                configuration_service_factory=CollectionService,
                configuration_node_info_loader=load_node_infos,
                metrics=self._metrics,
            )
        self._plugin_factory = plugin_factory
        self._preflight = preflight or AsyncProtocolPreflight()
        if publisher is None:
            publisher = NatsResultPublisher(
                round_metadata_store=RedisRoundMetadataStore(redis_client),
                metrics=self._metrics,
            )
        publish_capacity = self.settings.target_task_window or self.settings.max_active_targets or DEFAULT_TARGET_TASK_WINDOW
        self._publisher = (
            publisher
            if isinstance(publisher, BufferedResultPublisher)
            else BufferedResultPublisher(
                publisher,
                capacity=publish_capacity,
                worker_count=self.settings.publish_worker_count,
                metrics=self._metrics,
            )
        )
        self._execution_plan_resolver = execution_plan_resolver or ExecutionPlanResolver(
            defaults=TimeoutDefaults(
                preflight_seconds=self.settings.connect_timeout_seconds,
                probe_seconds=self.settings.probe_timeout_seconds,
                collection_seconds=self.settings.plugin_timeout_seconds,
                publish_seconds=self.settings.publish_timeout_seconds,
            ),
            metrics=self._metrics,
        )
        self._target_activity = TargetActivityTracker()
        scheduler_limit = min(
            self.settings.max_active_targets,
            self.settings.target_task_window,
        )
        self._scheduler = CollectionScheduler(
            max_in_flight=scheduler_limit,
            workload_weights={
                WorkloadClass.CONFIGURATION: self.settings.configuration_max_active_targets,
                WorkloadClass.MONITORING: self.settings.monitoring_max_active_targets,
                WorkloadClass.NETWORK_TOPOLOGY: self.settings.network_topology_max_active_targets,
                WorkloadClass.SCAN: self.settings.scan_max_active_targets,
            },
            capacity_group_limits={
                "sync_sdk": self.settings.sync_sdk_max_in_flight,
                "remote_job": self.settings.remote_job_max_in_flight,
                "default": self.settings.default_async_max_in_flight,
                "scan": self.settings.scan_max_active_targets,
                "scan_job": self.settings.scan_job_max_in_flight,
            },
            metrics=self._metrics,
        )
        self._submission_counts: dict[str, int] = {}
        self._capacity_counter_baseline: dict[str, int] = {}
        self._loop_lag = EventLoopLagMonitor(interval_seconds=float(os.getenv("EVENT_LOOP_LAG_INTERVAL", "1")))
        self._resource_sampler = resource_sampler or ProcessResourceSampler()
        self._capacity_reporter = CapacityUsageReporter(
            snapshot=self._capacity_log_snapshot,
            emit=self._emit_capacity_log,
            interval_seconds=self.settings.capacity_log_interval_seconds,
        )
        prefix = os.getenv("COLLECTION_REDIS_PREFIX", DEFAULT_COLLECTION_REDIS_PREFIX)
        self._credentials = RedisCredentialStateStore(redis_client, key_prefix=f"{prefix}:credential")
        self._credential_policy = CredentialPolicy(store=self._credentials)
        self._target_executor_settings = TargetExecutorSettings(
            max_active_targets=self.settings.max_active_targets,
            target_task_window=self.settings.target_task_window,
            connect_timeout_seconds=self.settings.connect_timeout_seconds,
            plugin_timeout_seconds=self.settings.plugin_timeout_seconds,
            publish_guard_seconds=self.settings.publish_timeout_seconds,
            publish_queue_timeout_seconds=self.settings.publish_queue_timeout_seconds,
            publish_total_timeout_seconds=self.settings.publish_total_timeout_seconds,
            max_no_response_attempts=self.settings.max_no_response_attempts,
            publish_max_attempts=self.settings.publish_max_attempts,
        )
        self.runtime = CollectionRuntime(
            state_store=RedisRunStateStore(redis_client, key_prefix=prefix),
            execute=self._execute,
            schedule=schedule,
            settings=CollectionRuntimeSettings(
                max_active_runs=self.settings.max_active_runs,
                max_active_run_targets=self.settings.max_active_run_targets,
                lease_ttl_seconds=self.settings.lease_ttl_seconds,
                lease_heartbeat_seconds=self.settings.lease_heartbeat_seconds,
                run_deadline_seconds=self.settings.run_deadline_seconds,
            ),
            owner_id=owner_id,
        )

    @property
    def active_runs(self) -> int:
        return self.runtime.active_runs

    async def submit(self, request: CollectionRequest) -> Submission:
        if _request_requires_metrics_stream(request) and not await metrics_transport_ready():
            logger.error(
                "event=metrics_transport_not_ready %s plugin_ref=%s failed_stage=run_admission error_type=MetricsTransportNotReady",
                _run_log_identity(request),
                safe_log_value(request.plugin_ref),
            )
            submission = Submission(
                task_id=request.task_id,
                status=SubmissionStatus.BUSY,
                reason="metrics_transport_not_ready",
            )
        else:
            submission = await self.runtime.submit(request)
        status = submission.status.value
        self._submission_counts[status] = self._submission_counts.get(status, 0) + 1
        return submission

    async def submit_scan(self, payload: dict) -> Submission:
        from core.scan.collect_plugin import collect_scan_plugin
        from core.scan.events import NatsScanPublisher
        from core.scan.orchestrator import ScanDiscoverRequest, ScanOrchestrator
        from core.scan.process_list import list_scan_processes

        request = ScanDiscoverRequest.from_payload(payload or {})
        hosts = request.hosts
        if request.execution_id in (None, ""):
            raise ValueError("execution_id is required")
        if not hosts:
            raise ValueError("at least one target is required")
        publisher = self._scan_publisher or NatsScanPublisher(request.credential_result_subject)
        host_login = request.host_login

        async def list_processes(host: str, node=None):
            return await list_scan_processes(host, host_login, access_point=request.access_point, node=node)

        async def collect_plugin(hit, pool):
            return await collect_scan_plugin(
                hit,
                pool,
                host_login=host_login,
                collect_task_id=request.execution_id,
            )

        orchestrator = ScanOrchestrator(
            self._scheduler,
            publisher,
            list_processes=list_processes if host_login else None,
            collect_plugin=collect_plugin,
        )
        self._schedule(
            orchestrator.run(request),
            name=f"scan-discover:{request.execution_id}",
        )
        submission = Submission(
            task_id=f"scan:{request.execution_id}",
            status=SubmissionStatus.ACCEPTED,
            fence=1,
            summary={"target_count": len(hosts), "workload_class": request.workload_class.value},
        )
        self._submission_counts[submission.status.value] = self._submission_counts.get(submission.status.value, 0) + 1
        return submission

    async def shutdown(self) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.settings.shutdown_grace_seconds
        await self._stop_access_checks(deadline)
        await self.runtime.shutdown(grace_seconds=max(0.0, deadline - loop.time()))
        await self._scheduler.shutdown()
        await self._publisher.shutdown(grace_seconds=max(0.0, deadline - loop.time()))
        await close_shared_nats()
        await self._capacity_reporter.stop()
        await self._loop_lag.stop()

    def start_observability(self) -> None:
        self._loop_lag.start()
        self._capacity_reporter.start()

    def capacity_snapshot(self) -> dict[str, float | int]:
        """返回 MAX_ACTIVE_TARGETS 全局异步槽位及发布背压的即时使用情况。"""
        metric_snapshot = self._metrics.snapshot()
        resource_snapshot = self._resource_sampler.sample()
        snmp_snapshot = snmp_engine_pool_snapshot()
        workload_pending = self._scheduler.pending_by_workload
        workload_borrowed = self._scheduler.borrowed_by_workload
        group_pending = self._scheduler.pending_by_capacity_group
        group_limits = self._scheduler.capacity_group_limits
        return with_capacity_utilization(
            {
                "active_runs": self.active_runs,
                "active_run_targets": self.runtime.active_run_targets,
                "configured_max_active_run_targets": self.settings.max_active_run_targets,
                "target_slots_used": self._scheduler.active,
                "target_slots_capacity": self._scheduler.capacity,
                "configured_max_active_targets": self.settings.max_active_targets,
                "configured_configuration_max_active_targets": self.settings.configuration_max_active_targets,
                "configured_monitoring_max_active_targets": self.settings.monitoring_max_active_targets,
                "configured_network_topology_max_active_targets": self.settings.network_topology_max_active_targets,
                "configured_scan_max_active_targets": self.settings.scan_max_active_targets,
                "configured_target_task_window": self.settings.target_task_window,
                "target_slots_peak": self._scheduler.peak,
                "network_topology_active_targets": self._scheduler.topology_active,
                "configuration_active_targets": self._scheduler.active_by_workload[WorkloadClass.CONFIGURATION],
                "monitoring_active_targets": self._scheduler.active_by_workload[WorkloadClass.MONITORING],
                **{f"workload_{workload.value}_active": self._scheduler.active_by_workload[workload] for workload in WorkloadClass},
                **{f"workload_{workload.value}_pending": workload_pending[workload] for workload in WorkloadClass},
                **{f"workload_{workload.value}_borrowed": workload_borrowed[workload] for workload in WorkloadClass},
                **{f"capacity_group_{group}_active": active for group, active in self._scheduler.active_by_capacity_group.items()},
                **{f"capacity_group_{group}_pending": pending for group, pending in group_pending.items()},
                **{f"capacity_group_{group}_limit": limit for group, limit in group_limits.items()},
                "active_targets": self._target_activity.active,
                "pending_targets": self._scheduler.pending,
                "completed_targets": self._scheduler.completed,
                "completed_targets_total": self._scheduler.completed_total,
                "pending_runs": self._scheduler.pending_runs,
                "publish_queue_depth": self._publisher.queue_depth,
                "publish_queue_capacity": self._publisher.capacity,
                "publish_payloads_pending": self._publisher.pending_payloads,
                "publish_payload_capacity": self._publisher.capacity,
                "configured_publish_total_timeout_ms": round(
                    self.settings.publish_total_timeout_seconds * 1000,
                    2,
                ),
                "publish_batch_age_ms": round(self._publisher.current_batch_age_seconds * 1000, 2),
                "publish_queue_residence_p99_ms": round(
                    metric_snapshot.get("publish_queue_residence_seconds_p99", 0.0) * 1000,
                    2,
                ),
                "result_deliveries_pending": int(metric_snapshot.get("result_deliveries_pending", 0)),
                "snmp_live_engines": int(snmp_snapshot["live_engines"]),
                "snmp_active_engines": int(snmp_snapshot["active_engines"]),
                "snmp_draining_engines": int(snmp_snapshot["draining_engines"]),
                "snmp_engine_capacity": int(snmp_snapshot["max_engines"]),
                "snmp_distinct_targets": int(snmp_snapshot["total_distinct_targets"]),
                "snmp_target_budget": int(snmp_snapshot["total_target_budget"]),
                "event_loop_lag_ms": round(self._loop_lag.latest_seconds * 1000, 2),
                "event_loop_lag_p99_ms": round(self._loop_lag.p99_seconds * 1000, 2),
                **nats_metrics_connection_stats(),
                **resource_snapshot,
            }
        )

    def _capacity_log_snapshot(self) -> dict[str, float | int]:
        """在即时容量快照上附加仅供周期日志使用的计数器增量。"""
        snapshot = self.capacity_snapshot()
        for total_key, delta_key in (
            ("nats_js_deadline_expired_total", "nats_js_deadline_expired_delta"),
            ("nats_js_credit_wait_timeout_total", "nats_js_credit_wait_timeout_delta"),
            ("nats_js_publish_call_timeout_total", "nats_js_publish_call_timeout_delta"),
            ("nats_js_puback_timeout_total", "nats_js_puback_timeout_delta"),
            ("nats_js_publish_retry_total", "nats_js_publish_retry_delta"),
            ("nats_js_publish_rejected_total", "nats_js_publish_rejected_delta"),
        ):
            current = int(snapshot.get(total_key, 0))
            previous = self._capacity_counter_baseline.get(total_key, current)
            snapshot[delta_key] = max(0, current - previous)
            self._capacity_counter_baseline[total_key] = current
        return snapshot

    @staticmethod
    def _emit_capacity_log(snapshot: dict[str, float | int]) -> None:
        status, hint = _capacity_status(snapshot)
        logger.info(
            "event=collection_capacity 状态=%s 提示=%s | "
            "采集任务[正在执行=%s 调度中=%s 准入目标=%s/%s] | "
            "目标任务[等待执行=%s 正在执行=%s 本轮已完成=%s 累计已完成=%s] | "
            "目标并发槽位[已用=%s/%s 可用=%s 使用率=%s 峰值=%s] | "
            "配置[最大目标并发=%s 任务窗口=%s] | "
            "发布队列[深度=%s/%s 使用率=%s 最老活动发布单元=%s 首次投递前P99=%s] | "
            "Payload[未终态=%s/%s] | "
            "JetStream[在途=%s 等待信贷=%s PubAck-P99=%s "
            "截止超时=%s(+%s) 信贷超时=%s(+%s) 调用超时=%s(+%s) "
            "PubAck超时=%s(+%s) 重试=%s(+%s) 未确认=%s(+%s)] | "
            "发布终态[等待=%s] | "
            "SNMP池[活跃Engine=%s 总Engine=%s 安全上限=%s 排空=%s 目标条目=%s/%s] | "
            "事件循环[当前延迟=%s P99延迟=%s] | "
            "进程[CPU=%s CPU配额使用率=%s RSS内存=%s 线程=%s FD=%s] | "
            "容器[内存=%s/%s 使用率=%s CPU限额=%s CPU限流增量=%s/%s]",
            status,
            hint,
            snapshot.get("active_runs", 0),
            snapshot.get("pending_runs", 0),
            snapshot.get("active_run_targets", 0),
            snapshot.get("configured_max_active_run_targets", 0),
            snapshot.get("pending_targets", 0),
            snapshot.get("target_slots_used", 0),
            snapshot.get("completed_targets", 0),
            snapshot.get("completed_targets_total", 0),
            snapshot.get("target_slots_used", 0),
            snapshot.get("target_slots_capacity", 0),
            snapshot.get("target_slots_available", 0),
            _capacity_value(snapshot, "target_slots_utilization_percent", "%", missing_default=0),
            snapshot.get("target_slots_peak", 0),
            snapshot.get("configured_max_active_targets", 0),
            snapshot.get("configured_target_task_window", 0),
            snapshot.get("publish_queue_depth", 0),
            snapshot.get("publish_queue_capacity", 0),
            _capacity_value(snapshot, "publish_queue_utilization_percent", "%", missing_default=0),
            _capacity_value(snapshot, "publish_batch_age_ms", "ms", missing_default=0),
            _capacity_value(snapshot, "publish_queue_residence_p99_ms", "ms", missing_default=0),
            snapshot.get("publish_payloads_pending", 0),
            snapshot.get("publish_payload_capacity", 0),
            snapshot.get("nats_js_publish_pending_messages", 0),
            snapshot.get("nats_js_publish_waiting_messages", 0),
            _capacity_value(
                {"puback_p99_ms": float(snapshot.get("nats_js_puback_duration_seconds_p99", 0.0)) * 1000},
                "puback_p99_ms",
                "ms",
                missing_default=0,
            ),
            snapshot.get("nats_js_deadline_expired_total", 0),
            snapshot.get("nats_js_deadline_expired_delta", 0),
            snapshot.get("nats_js_credit_wait_timeout_total", 0),
            snapshot.get("nats_js_credit_wait_timeout_delta", 0),
            snapshot.get("nats_js_publish_call_timeout_total", 0),
            snapshot.get("nats_js_publish_call_timeout_delta", 0),
            snapshot.get("nats_js_puback_timeout_total", 0),
            snapshot.get("nats_js_puback_timeout_delta", 0),
            snapshot.get("nats_js_publish_retry_total", 0),
            snapshot.get("nats_js_publish_retry_delta", 0),
            snapshot.get("nats_js_publish_rejected_total", 0),
            snapshot.get("nats_js_publish_rejected_delta", 0),
            snapshot.get("result_deliveries_pending", 0),
            snapshot.get("snmp_active_engines", 0),
            snapshot.get("snmp_live_engines", 0),
            snapshot.get("snmp_engine_capacity", 0),
            snapshot.get("snmp_draining_engines", 0),
            snapshot.get("snmp_distinct_targets", 0),
            snapshot.get("snmp_target_budget", 0),
            _capacity_value(snapshot, "event_loop_lag_ms", "ms", missing_default=0),
            _capacity_value(snapshot, "event_loop_lag_p99_ms", "ms", missing_default=0),
            _capacity_value(snapshot, "process_cpu_percent", "%"),
            _capacity_value(snapshot, "process_cpu_quota_utilization_percent", "%"),
            _capacity_value(snapshot, "process_rss_mb", "MiB"),
            _capacity_value(snapshot, "process_threads"),
            _capacity_value(snapshot, "process_open_fds"),
            _capacity_value(snapshot, "cgroup_memory_current_mb", "MiB"),
            _capacity_value(snapshot, "cgroup_memory_limit_mb", "MiB"),
            _capacity_value(snapshot, "cgroup_memory_utilization_percent", "%"),
            _capacity_value(snapshot, "cgroup_cpu_limit_cores", "核"),
            _capacity_value(snapshot, "cgroup_cpu_throttled_seconds_delta", "秒"),
            _capacity_value(snapshot, "cgroup_cpu_throttled_periods_delta", "次"),
        )

    async def admit_access_check(self, request: CollectionRequest) -> dict:
        """接纳连通性测试并立刻返回。探测在登记过的任务里继续。"""
        collect_task_id = str(request.params.get("collect_task_id") or "")
        if collect_task_id and self.runtime.formal_collect_active(collect_task_id):
            return {"status": "periodic_in_progress", "error_code": "periodic_in_progress"}
        async with self._access_check_lock:
            if self._access_check_active >= self._access_check_limit:
                return {"status": "busy", "error_code": "check_busy"}
            self._access_check_active += 1
        task = asyncio.get_running_loop().create_task(self._complete_access_check(request))
        self._access_check_tasks.add(task)
        task.add_done_callback(self._access_check_tasks.discard)
        return {"status": "accepted", "error_code": ""}

    async def _complete_access_check(self, request: CollectionRequest) -> None:
        try:

            async def publish(status, rows):
                return await self._publish_access_check_terminal(request, status, "", rows)

            await emit_access_check_batches(
                self._run_access_check(request),
                publish,
                total=access_row_count(request),
            )
        except asyncio.CancelledError:
            await self._publish_access_check_terminal(
                request,
                "failed",
                "stargazer_unavailable",
                (),
                attempts=1,
                timeout=2,
            )
            raise
        except Exception as exc:  # noqa: BLE001 - 终态由回程表达，不把异常正文送出
            logger.error(
                "event=access_check_failed %s failed_stage=access_check error_type=%s",
                _run_log_identity(request),
                type(exc).__name__,
                exc_info=safe_exception_info(exc),
            )
            await self._publish_access_check_terminal(request, "failed", "stargazer_unavailable", ())
        finally:
            async with self._access_check_lock:
                self._access_check_active = max(0, self._access_check_active - 1)

    async def _stop_access_checks(self, deadline: float) -> None:
        pending = [task for task in self._access_check_tasks if not task.done()]
        if not pending:
            return
        timeout = max(0.0, deadline - asyncio.get_running_loop().time())
        _done, not_done = await asyncio.wait(pending, timeout=timeout)
        for task in not_done:
            task.cancel()
        if not_done:
            await asyncio.wait(not_done, timeout=3)

    async def _publish_access_check_terminal(
        self,
        request: CollectionRequest,
        status: str,
        error_code: str,
        rows,
        attempts: int | None = None,
        timeout: float = 10,
    ) -> bool:
        from core.infra.control_transport import get_control_transport

        check_id = str(request.params.get("check_id") or "")
        payload = {
            "collect_task_id": str(request.params.get("collect_task_id") or ""),
            "check_id": check_id,
            "status": status,
            "error_code": error_code,
            "rows": [
                {
                    "target": row.target,
                    "credential_id": row.credential_id,
                    "credential_name": row.credential_name,
                    "conclusion": row.conclusion,
                    "detail_code": row.detail_code,
                    "attempted": row.attempted,
                }
                for row in rows
            ],
        }
        total = attempts if attempts is not None else max(1, int(self.settings.publish_max_attempts))
        for attempt in range(total):
            try:
                response = await get_control_transport().request_collection_callback(
                    "receive_access_check_result",
                    payload,
                    timeout=timeout,
                )
                result = response.get("result") if isinstance(response, dict) else None
                if (
                    isinstance(response, dict)
                    and response.get("success")
                    and isinstance(result, dict)
                    and result.get("accepted")
                    and str(result.get("check_id") or "") == check_id
                ):
                    return True
            except Exception as exc:  # noqa: BLE001 - 下一次重试或放弃
                logger.error(
                    "event=access_check_callback_failed check_id=%s failed_stage=callback error_type=%s",
                    check_id or "-",
                    type(exc).__name__,
                )
            if attempt + 1 < total:
                await asyncio.sleep(0.2)
        logger.error(
            "event=access_check_callback_failed check_id=%s failed_stage=callback error_type=not_accepted",
            check_id or "-",
        )
        return False

    async def _run_access_check(self, request: CollectionRequest):
        plugin = self._plugin_factory.resolve(request)
        prepare_plugin = getattr(plugin, "prepare", None)
        if callable(prepare_plugin):
            await prepare_plugin(request)
        prepared_executor_config = getattr(plugin, "prepared_executor_config", None)
        if prepared_executor_config is None:
            request = await apply_yaml_target_policy_async(request)
            plan = self._execution_plan_resolver.resolve(request)
        else:
            request = apply_executor_target_policy(request, prepared_executor_config)
            plan = self._execution_plan_resolver.resolve(
                request,
                executor_config=prepared_executor_config,
            )
        access_probe = None
        if callable(getattr(plugin, "probe", None)) and getattr(plugin, "supports_access_probe", True):
            access_probe = plugin
        executor = TargetCollectionExecutor(
            preflight=self._preflight,
            access_probe=access_probe,
            plugin=plugin,
            publisher=self._publisher,
            credential_policy=self._credential_policy,
            activity_tracker=self._target_activity,
            metrics=self._metrics,
            settings=self._target_executor_settings,
            plan=plan,
            scheduler=None,
        )
        lease = RunLease(
            task_id=request.task_id,
            request_digest=request.digest,
            owner_id="access-check",
            fence=0,
            expires_at=time.time() + 600,
            attempt_id=uuid.uuid4().hex,
        )
        try:
            async for rows in executor.execute_access_check(request, lease):
                yield rows
        finally:
            close_plugin = getattr(plugin, "close", None)
            if callable(close_plugin):
                try:
                    await close_plugin()
                except Exception as exc:  # noqa: BLE001 - 清理失败不覆盖探测结果
                    logger.error(
                        "event=access_check_plugin_close_failed %s plugin_ref=%s failed_stage=plugin_close error_type=%s",
                        _run_log_identity(request),
                        safe_log_value(request.plugin_ref),
                        type(exc).__name__,
                        exc_info=safe_exception_info(exc),
                    )

    async def _execute(self, request: CollectionRequest, lease: RunLease):
        plugin = self._plugin_factory.resolve(request)
        prepare_plugin = getattr(plugin, "prepare", None)
        if callable(prepare_plugin):
            await prepare_plugin(request)
        prepared_executor_config = getattr(plugin, "prepared_executor_config", None)
        if prepared_executor_config is None:
            # 非配置采集插件仍按 YAML 解析策略与执行计划。
            request = await apply_yaml_target_policy_async(request)
            plan = self._execution_plan_resolver.resolve(request)
        else:
            # Enterprise Collector 加载失败时，策略与计划必须跟随最终 OSS 配置。
            request = apply_executor_target_policy(request, prepared_executor_config)
            plan = self._execution_plan_resolver.resolve(
                request,
                executor_config=prepared_executor_config,
            )
        # 有 probe 且未显式关闭时启用廉价 AccessProbe；否则 CredentialAttempt=collect
        access_probe = None
        if callable(getattr(plugin, "probe", None)) and getattr(plugin, "supports_access_probe", True):
            access_probe = plugin
        executor = TargetCollectionExecutor(
            preflight=self._preflight,
            access_probe=access_probe,
            plugin=plugin,
            publisher=self._publisher,
            credential_policy=self._credential_policy,
            activity_tracker=self._target_activity,
            metrics=self._metrics,
            settings=self._target_executor_settings,
            plan=plan,
            scheduler=self._scheduler,
        )
        try:
            return await executor.execute(request, lease)
        finally:
            close_plugin = getattr(plugin, "close", None)
            if callable(close_plugin):
                try:
                    await close_plugin()
                except Exception as exc:  # noqa: BLE001 - 清理失败不覆盖 Run 原始结果
                    logger.exception(
                        "event=collection_plugin_close_failed %s plugin_ref=%s failed_stage=plugin_close error_type=PluginCloseFailure",
                        _run_log_identity(request),
                        safe_log_value(request.plugin_ref),
                        exc_info=safe_exception_info(exc),
                    )

    async def stats(self) -> dict:
        redis_ok = False
        try:
            redis_ok = bool(await self._redis.ping())
        except Exception:  # readiness 会据此返回 503
            pass
        capacity = self.capacity_snapshot()
        return {
            "healthy": redis_ok,
            "active_runs": self.active_runs,
            "active_targets": self._target_activity.active,
            "target_worker_tasks": self._scheduler.active,
            "pending_targets": self._scheduler.pending,
            "pending_runs": self._scheduler.pending_runs,
            "target_worker_tasks_peak": self._scheduler.peak,
            "publish_queue_depth": self._publisher.queue_depth,
            "publish_queue_peak": self._publisher.peak_queue_depth,
            "publish_queue_capacity": self._publisher.capacity,
            "publish_payloads_pending": self._publisher.pending_payloads,
            "publish_payloads_peak": self._publisher.peak_pending_payloads,
            "max_active_runs": self.settings.max_active_runs,
            "max_active_targets": self.settings.max_active_targets,
            "configuration_max_active_targets": self.settings.configuration_max_active_targets,
            "monitoring_max_active_targets": self.settings.monitoring_max_active_targets,
            "network_topology_max_active_targets": self.settings.network_topology_max_active_targets,
            "scan_max_active_targets": self.settings.scan_max_active_targets,
            "target_task_window": self.settings.target_task_window,
            **capacity,
            "event_loop_lag_seconds": self._loop_lag.latest_seconds,
            "event_loop_lag_p99_seconds": self._loop_lag.p99_seconds,
            "thread_count": threading.active_count(),
            "open_file_descriptors": _open_file_descriptor_count(),
            "submissions": dict(self._submission_counts),
            "redis_pool_wait_seconds_total": float(getattr(self._redis, "pool_wait_seconds_total", 0.0) or 0.0),
            "redis_pool_timeout_total": float(getattr(self._redis, "pool_timeout_total", 0) or 0),
            "redis_pool_exhaustion_total": float(getattr(self._redis, "pool_exhaustion_total", 0) or 0),
            **nats_metrics_connection_stats(),
            **self._metrics.snapshot(),
        }

    async def readiness(self) -> dict[str, bool]:
        """关键依赖就绪状态；metrics 检查只使用专用连接。"""

        redis_ready = False
        try:
            redis_ready = bool(await self._redis.ping())
        except Exception:
            pass
        return {
            "redis": redis_ready,
            "metrics_jetstream": await metrics_transport_ready(),
            "nats_subscriber": subscriber_transport_ready(),
        }


def _request_requires_metrics_stream(request: CollectionRequest) -> bool:
    params = request.params or {}
    plugin_ref = str(request.plugin_ref or "")
    model_id = str(params.get("model_id") or "")
    callback = str(params.get("callback_subject") or "")
    if callback == "receive_config_file_result":
        return False
    if "config_file" in plugin_ref or model_id in {"config_file", "network_config_file"}:
        return False
    return True


def _capacity_value(
    snapshot: dict[str, float | int],
    key: str,
    unit: str = "",
    *,
    missing_default: float | int = -1,
) -> str:
    value = snapshot.get(key, missing_default)
    if not isinstance(value, (int, float)) or value < 0:
        return "不可用"
    return f"{value}{unit}"


def _capacity_status(snapshot: dict[str, float | int]) -> tuple[str, str]:
    issues = []
    if snapshot.get("cgroup_cpu_throttled_seconds_delta", 0) > 0:
        issues.append("CPU发生限流")
    if snapshot.get("event_loop_lag_p99_ms", 0) >= 1000:
        issues.append("事件循环P99延迟超过1秒")
    if snapshot.get("process_cpu_quota_utilization_percent", 0) >= 80:
        issues.append("CPU配额使用率超过80%")
    if snapshot.get("cgroup_memory_utilization_percent", 0) >= 80:
        issues.append("容器内存使用率超过80%")
    if snapshot.get("publish_queue_utilization_percent", 0) >= 80:
        issues.append("发布队列使用率超过80%")
    payload_capacity = float(snapshot.get("publish_payload_capacity", 0) or 0)
    if payload_capacity > 0 and float(snapshot.get("publish_payloads_pending", 0) or 0) / payload_capacity >= 0.8:
        issues.append("Payload容量使用率超过80%")
    publish_deadline_ms = float(snapshot.get("configured_publish_total_timeout_ms", 0) or 0)
    if publish_deadline_ms > 0 and float(snapshot.get("publish_batch_age_ms", 0) or 0) > publish_deadline_ms:
        issues.append("发布活动单元驻留较久(含等待，非发送超时)")
    if snapshot.get("nats_js_publish_waiting_messages", 0) > 0:
        issues.append("JetStream等待信贷")
    if snapshot.get("nats_js_deadline_expired_delta", 0) > 0:
        issues.append("发布截止本周期发生超时")
    if snapshot.get("nats_js_credit_wait_timeout_delta", 0) > 0:
        issues.append("JetStream信贷等待本周期发生超时")
    if snapshot.get("nats_js_publish_call_timeout_delta", 0) > 0:
        issues.append("JetStream调用本周期发生超时")
    if snapshot.get("nats_js_puback_timeout_delta", 0) > 0:
        issues.append("PubAck本周期发生超时")
    if snapshot.get("nats_js_publish_rejected_delta", 0) > 0:
        issues.append("JetStream本周期存在未确认消息")
    if issues:
        return "需关注", "、".join(issues)
    if snapshot.get("active_runs", 0) == 0 and snapshot.get("target_slots_used", 0) == 0:
        return "空闲", "当前无采集任务"
    if snapshot.get("pending_targets", 0) > 0 or snapshot.get("target_slots_utilization_percent", 0) >= 80:
        return "繁忙", "存在排队目标或并发使用率较高"
    return "正常", "资源余量充足"


_application: CollectionApplication | None = None


def get_collection_application() -> CollectionApplication:
    if _application is None:
        raise RuntimeError("collection runtime is not initialized")
    return _application


def initialize_collection_application(app) -> None:
    @app.listener("before_server_start")
    async def start_collection_application(app, _loop):
        global _application
        redis_client = getattr(app.ctx, "redis", None)
        if redis_client is None:
            redis_client = await get_redis_client()
            await redis_client.ping()
            app.ctx.redis = redis_client
        owner_id = os.getenv("POD_NAME") or (f"{socket.gethostname()}:{os.getpid()}")
        _application = CollectionApplication(
            redis_client=redis_client,
            schedule=app.add_task,
            owner_id=owner_id,
            settings=CollectionApplicationSettings.from_env(),
        )
        app.ctx.collection_application = _application

    @app.listener("after_server_start")
    async def start_collection_observability(app, _loop):
        app.ctx.collection_application.start_observability()

    @app.listener("before_server_stop")
    async def stop_collection_application(app, _loop):
        global _application
        application = getattr(app.ctx, "collection_application", None)
        if application is not None:
            await application.shutdown()
        _application = None
