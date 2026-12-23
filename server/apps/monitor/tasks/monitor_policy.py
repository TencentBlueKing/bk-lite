import time
from collections import defaultdict
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone

from celery import shared_task
from celery_singleton import Singleton
from django.db.models import F

from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.logger import celery_logger as logger
from apps.core.logger import monitor_logger
from apps.monitor.constants.alert_policy import AlertConstants
from apps.monitor.models import MonitorPolicy
from apps.monitor.services.policy_scan_record import (
    log_policy_scan_failure,
    reason_code_for,
    record_scan_failure,
    record_scan_locked,
    stamp_scan_exception,
    success_scan_fields,
)
from apps.monitor.services.policy_methods import period_to_seconds, source_has_dispatch_targets

_pending_policy_id = ContextVar("monitor_scan_policy_id", default=None)
_pending_scan_call = ContextVar("monitor_scan_lock_call", default=None)

_RELEASE_OWN_LOCK_SCRIPT = "if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) else return 0 end"


class _PolicyScanRedisUnavailable(Exception):
    """singleton backend 上没有可用的 redis 客户端。"""


class PolicyScanSingleton(Singleton):
    """重复投递时记下被锁跳过。锁会过期；结束时只释放自己仍持有的锁。"""

    lock_expiry = 30 * 60

    def apply_async(self, args=None, kwargs=None, **options):
        policy_id = None
        if args:
            policy_id = args[0]
        elif kwargs:
            policy_id = kwargs.get("policy_id")
        token = _pending_policy_id.set(policy_id)
        call_token = _pending_scan_call.set((list(args or []), dict(kwargs or {})))
        try:
            return super().apply_async(args=args, kwargs=kwargs, **options)
        finally:
            _pending_policy_id.reset(token)
            _pending_scan_call.reset(call_token)

    def on_duplicate(self, existing_task_id):
        policy_id = _pending_policy_id.get()
        if policy_id not in (None, ""):
            _expire_legacy_policy_scan_lock(self, policy_id)
            record_scan_locked(policy_id)
        return super().on_duplicate(existing_task_id)

    def on_success(self, retval, task_id, args, kwargs):
        _release_policy_scan_lock_if_owner(self, task_id, args, kwargs)

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        _release_policy_scan_lock_if_owner(self, task_id, args, kwargs)


def _policy_scan_redis(task):
    try:
        backend = task.singleton_backend
        client = getattr(backend, "redis", None)
    except Exception as exc:
        raise _PolicyScanRedisUnavailable() from exc
    if client is None:
        raise _PolicyScanRedisUnavailable()
    return client


def _duplicate_policy_scan_lock(task, policy_id):
    pending = _pending_scan_call.get()
    if pending is None:
        args, kwargs = [policy_id], {}
    else:
        args, kwargs = pending
    return task.generate_lock(task.name, args, kwargs)


def _running_policy_scan_lock(task, policy_id):
    request = task.request
    args = getattr(request, "args", None)
    kwargs = getattr(request, "kwargs", None)
    if args or kwargs:
        return task.generate_lock(task.name, list(args), dict(kwargs or {}))
    return task.generate_lock(task.name, [policy_id], {})


def _expire_legacy_policy_scan_lock(task, policy_id):
    """旧锁 TTL 恰好为 -1 时补上过期时间，不删除。失败只记类型，然后照常被锁跳过。"""
    try:
        client = _policy_scan_redis(task)
        lock = _duplicate_policy_scan_lock(task, policy_id)
        if client.ttl(lock) == -1:
            client.expire(lock, task.lock_expiry)
            logger.info("event=policy_scan_lock_expiry_set policy_id=%s", policy_id)
    except Exception as exc:
        logger.warning(
            "event=policy_scan_lock_expiry_failed policy_id=%s error_type=%s",
            policy_id,
            type(exc).__name__,
        )


def _release_policy_scan_lock_if_owner(task, task_id, args, kwargs):
    """比较本次回调的 task_id 后删除。不调用 Singleton.on_success / on_failure。"""
    if not task_id:
        return
    try:
        client = _policy_scan_redis(task)
    except _PolicyScanRedisUnavailable:
        return
    lock = task.generate_lock(task.name, args, kwargs)
    client.eval(_RELEASE_OWN_LOCK_SCRIPT, 1, lock, task_id)


def _policy_scan_still_owned(task, policy_id, task_id):
    try:
        client = _policy_scan_redis(task)
    except _PolicyScanRedisUnavailable:
        return False
    lock = _running_policy_scan_lock(task, policy_id)
    owner = client.get(lock)
    if owner == task_id:
        return True
    if owner is not None:
        return False
    return bool(task.aquire_lock(lock, task_id))


def _policy_scan_lock_lost_result(policy_id, started_at):
    """request.id 为空时不查 Redis。锁不是本任务的则本轮不扫描。"""
    task_id = getattr(scan_policy_task.request, "id", None)
    if not task_id:
        return None
    if _policy_scan_still_owned(scan_policy_task, policy_id, task_id):
        return None
    logger.info("event=policy_scan_lock_lost policy_id=%s", policy_id)
    return {"success": False, "duration": time.time() - started_at, "message": "lock lost"}


def _run_scan_and_record_success(policy_obj, scan_time, *, record_outcome=True):
    """Run one policy scan window and advance the watermark only after success."""
    policy_obj.last_run_time = scan_time
    scanner = None
    try:
        from apps.monitor.tasks.services.policy_scan import MonitorPolicyScan

        scanner = MonitorPolicyScan(policy_obj)
        outcome = scanner.run()
    except Exception as exc:
        stamp_scan_exception(exc, scanner, scan_time)
        raise
    updates = {"last_run_time": scan_time}
    if record_outcome and isinstance(outcome, dict) and outcome.get("result"):
        updates.update(success_scan_fields(scan_time, outcome))
    MonitorPolicy.objects.filter(id=policy_obj.id).update(**updates)
    return outcome


def _persist_pending_scan_outcome(policy_id, pending):
    """软时限提前停住时，把最后一个已完成窗口的结果补写上。水位已在该窗口推进。"""
    if not pending:
        return
    scan_time, outcome = pending
    if not isinstance(outcome, dict) or not outcome.get("result"):
        return
    fields = success_scan_fields(scan_time, outcome)
    fields.pop("last_run_time", None)
    MonitorPolicy.objects.filter(id=policy_id, last_run_time=scan_time).update(**fields)


def _legacy_alert_center_retry_statuses(*, outbox_enabled, created_retry_enabled):
    # active outbox 在进入 legacy 查询前已返回；其余 disabled/shadow/rollback
    # 阶段都必须继续补偿首次告警，不能因只开启 outbox 双写而退化。
    return ["new", "recovered", "closed"]


@shared_task(base=PolicyScanSingleton, raise_on_duplicate=False)
def scan_policy_task(policy_id):
    """扫描监控策略

    Args:
        policy_id: 监控策略ID

    Returns:
        dict: 执行结果 {"success": bool, "duration": float, "message": str}
    """
    start_time = time.time()
    stopped = _policy_scan_lock_lost_result(policy_id, start_time)
    if stopped is not None:
        return stopped
    logger.info(f"开始执行监控策略扫描任务，策略ID: {policy_id}")

    try:
        policy_obj = MonitorPolicy.objects.filter(id=policy_id).select_related("monitor_object").first()
        if not policy_obj:
            raise BaseAppException(f"未找到ID为 {policy_id} 的监控策略")

        if not policy_obj.enable:
            duration = time.time() - start_time
            logger.info(f"监控策略 [{policy_id}] 未启用，跳过执行，耗时: {duration:.2f}s")
            return {"success": True, "duration": duration, "message": "策略未启用"}

        if not source_has_dispatch_targets(policy_obj.source):
            duration = time.time() - start_time
            logger.info(
                "event=policy_scan_skipped policy_id=%s reason=no_instances duration=%.2fs",
                policy_id,
                duration,
            )
            return {"success": True, "duration": duration, "message": "没有可扫描实例"}

        current_time = datetime.now(timezone.utc)

        if not policy_obj.last_run_time:
            logger.info(f"监控策略 [{policy_id}] 首次执行，扫描时间点: {current_time}")
            _run_scan_and_record_success(policy_obj, current_time)
        else:
            period_seconds = period_to_seconds(policy_obj.period)
            gap_seconds = (current_time - policy_obj.last_run_time).total_seconds()

            gap_seconds = min(gap_seconds, AlertConstants.MAX_BACKFILL_SECONDS)

            backfill_count = int(gap_seconds // period_seconds)

            if backfill_count <= 1:
                _run_scan_and_record_success(policy_obj, current_time)
            else:
                backfill_count = min(backfill_count, AlertConstants.MAX_BACKFILL_COUNT)
                planned = min(backfill_count, AlertConstants.MAX_BACKFILL_PER_TASK)
                logger.info(
                    "event=policy_backfill_planned policy_id=%s pending=%s planned=%s",
                    policy_id,
                    backfill_count,
                    planned,
                )

                completed = 0
                pending_outcome = None
                for i in range(planned):
                    if i > 0 and time.time() - start_time >= AlertConstants.BACKFILL_SOFT_TIME_LIMIT_SECONDS:
                        break
                    scan_time = policy_obj.last_run_time + timedelta(seconds=period_seconds)
                    record_outcome = i + 1 == planned
                    outcome = _run_scan_and_record_success(
                        policy_obj,
                        scan_time,
                        record_outcome=record_outcome,
                    )
                    pending_outcome = None if record_outcome else (scan_time, outcome)
                    completed += 1
                    logger.debug(
                        "event=policy_backfill_window_done policy_id=%s index=%s planned=%s",
                        policy_id,
                        completed,
                        planned,
                    )
                _persist_pending_scan_outcome(policy_id, pending_outcome)

                remaining = backfill_count - completed
                if remaining > 0:
                    # 剩余窗口由下一次 Beat 调度继续；last_run_time 已单调推进，不会重扫。
                    logger.info(
                        "event=policy_backfill_deferred policy_id=%s completed=%s remaining=%s",
                        policy_id,
                        completed,
                        remaining,
                    )

        duration = time.time() - start_time
        logger.info(f"监控策略 [{policy_id}] 扫描完成，耗时: {duration:.2f}s")
        return {"success": True, "duration": duration, "message": "执行成功"}

    except Exception as exc:
        duration = time.time() - start_time
        stage = getattr(exc, "scan_failed_stage", None)
        if not isinstance(stage, str) or not stage:
            stage = "pre_check" if isinstance(exc, BaseAppException) else "detect"
        covered = getattr(exc, "scan_covered", 0)
        if not isinstance(covered, int):
            covered = 0
        window_end = getattr(exc, "scan_window_end", None)
        try:
            record_scan_failure(
                policy_id,
                stage=stage,
                error_type=type(exc).__name__,
                reason_code=reason_code_for(exc, stage),
                covered=covered,
                window_end=window_end,
            )
        except Exception as record_exc:
            monitor_logger.error(
                "event=policy_scan_record_failed policy_id=%s failed_stage=%s error_type=%s",
                policy_id,
                "persist",
                type(record_exc).__name__,
            )
        log_policy_scan_failure(policy_id, exc, failed_stage=stage, duration=duration)
        raise


@shared_task(base=Singleton, raise_on_duplicate=False)
def retry_alert_center_lifecycle_notify_task():
    """补偿任务：重试推送到告警中心失败的告警通知（每5分钟执行，每次最多处理200条）"""
    from apps.monitor.services.alert_center_delivery import (
        ALERT_CENTER_OUTBOX_DELIVERY_ENABLED,
        ALERT_CENTER_OUTBOX_ENABLED,
        backfill_legacy_alerts,
        due_delivery_ids,
    )

    if ALERT_CENTER_OUTBOX_ENABLED:
        backfilled = backfill_legacy_alerts()
        if ALERT_CENTER_OUTBOX_DELIVERY_ENABLED:
            delivery_ids = due_delivery_ids()
            for delivery_id in delivery_ids:
                deliver_alert_center_lifecycle_delivery.delay(delivery_id)
            return {
                "success": True,
                "backfilled": backfilled,
                "scheduled": len(delivery_ids),
            }

    from apps.monitor.models import MonitorAlert, MonitorPolicy
    from apps.monitor.services.alert_lifecycle_notify import ALERT_CENTER_CREATED_RETRY_ENABLED, AlertLifecycleNotifier

    retry_statuses = _legacy_alert_center_retry_statuses(
        outbox_enabled=ALERT_CENTER_OUTBOX_ENABLED,
        created_retry_enabled=ALERT_CENTER_CREATED_RETRY_ENABLED,
    )
    retry_alerts = MonitorAlert.objects.filter(
        status__in=retry_statuses,
        alert_center_notified=False,
        alert_center_retry_count__lt=10,
    )
    if ALERT_CENTER_OUTBOX_DELIVERY_ENABLED:
        # active 阶段不得按当前状态越过 outbox 中尚未完成的 created 代次；
        # shadow/rollback 阶段仍由 legacy 补偿负责实际送达。
        retry_alerts = retry_alerts.exclude(alert_center_deliveries__status__in=["pending", "delivering"])
    alerts = list(retry_alerts.order_by("id")[:200])
    if not alerts:
        return {"success": True, "message": "no alerts to retry"}

    logger.info(f"告警中心补偿任务：发现 {len(alerts)} 条待重试告警")

    new_policy_ids = {alert.policy_id for alert in alerts if alert.status == "new" and alert.policy_id}
    policies_by_id = MonitorPolicy.objects.in_bulk(new_policy_ids)

    groups = defaultdict(list)
    for alert in alerts:
        groups[alert.status].append(alert)

    notifier = AlertLifecycleNotifier(policies_by_id=policies_by_id)
    success_ids = []
    fail_ids = []

    for status, group_alerts in groups.items():
        # 单组异常隔离：一组毒数据不应崩溃整个任务，否则该批次会被反复取回永久楔死
        try:
            action = "created" if status == "new" else status
            results = notifier.push_to_alert_center_only(group_alerts, action=action)
        except Exception:
            logger.exception(f"告警中心补偿任务：status={status} 推送异常，本组按失败处理")
            fail_ids.extend(alert.id for alert in group_alerts)
            continue
        for alert, pushed_ok in results:
            if pushed_ok:
                success_ids.append(alert.id)
            else:
                fail_ids.append(alert.id)

    if success_ids:
        notifier._mark_alert_center_notified(success_ids)
        from apps.monitor.services.notice_state import refresh_notice_states

        refresh_notice_states(success_ids)

    if fail_ids:
        # F() 原子递增，避免与并发的即时层回写（置 0）竞态丢失更新
        MonitorAlert.objects.filter(id__in=fail_ids).update(alert_center_retry_count=F("alert_center_retry_count") + 1)
        from apps.monitor.services.notice_state import refresh_notice_states

        refresh_notice_states(fail_ids)
        # 即将达到重试上限（10）的告警在此处汇总告警，否则它们会静默从补偿查询中消失
        alerts_by_id = {a.id: a for a in alerts}
        exhausted_ids = [aid for aid in fail_ids if alerts_by_id[aid].alert_center_retry_count + 1 >= 10]
        if exhausted_ids:
            logger.error(f"告警中心补偿任务：以下 {len(exhausted_ids)} 条告警已达最大重试次数(10)，" f"将不再补偿，需人工介入：{exhausted_ids}")

    logger.info(f"告警中心补偿任务完成：成功 {len(success_ids)} 条，失败 {len(fail_ids)} 条")
    return {"success": True, "total": len(alerts), "succeeded": len(success_ids), "failed": len(fail_ids)}


@shared_task(autoretry_for=(Exception,), retry_backoff=True, retry_kwargs={"max_retries": 5})
def deliver_alert_center_lifecycle_delivery(delivery_id):
    from apps.monitor.services.alert_center_delivery import deliver_alert_center_delivery

    return deliver_alert_center_delivery(delivery_id)
