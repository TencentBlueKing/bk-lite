"""补丁管理 Celery 任务入口（源连通性、周期评估）

涵盖：
  - check_patch_source_connectivity  源连通性探测入口
  - run_periodic_compliance_scan     周期性合规评估入口

不涵盖（由端到端集成接入）：
  - 实际 NATS/SSH 扫描/安装命令下发
  - 流式结果回调的完整解析逻辑
"""

import os
from copy import deepcopy
from datetime import timedelta
from uuid import uuid4

from celery import shared_task
from celery.exceptions import MaxRetriesExceededError, SoftTimeLimitExceeded
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.logger import patch_mgmt_logger as logger
from apps.rpc.system_mgmt import SystemMgmt

ALERT_CENTER_ACK_TOKEN = os.getenv("ALERTS_PER_EVENT_ACK_TOKEN", "")


@shared_task(max_retries=0)
def check_patch_source_connectivity(source_id: int, revision: int | None = None) -> None:
    """补丁源连通性探测 Celery 入口。

    执行真实 HTTP 探测（connectivity_prober.probe_source）：
      - 有 URL：探测可达性 → record_connectivity_result 写回 CONNECTED/FAILED。
      - 无 URL：无法探测 → 重置为 UNKNOWN。
      - 无 revision 且当前配置版本 > 0：fail-closed，不覆盖更新后的 UNKNOWN。

    Args:
        source_id: PatchSource.pk
        revision: 排队时的配置版本；旧任务可省略。
    """
    from apps.patch_mgmt.models import PatchSource
    from apps.patch_mgmt.services.connectivity_prober import probe_source
    from apps.patch_mgmt.services.source_sync_service import SourceSyncService

    logger.info("[check_patch_source_connectivity] 开始: source_id=%s revision=%s", source_id, revision)
    try:
        source = PatchSource.objects.get(pk=source_id)
    except PatchSource.DoesNotExist:
        logger.error("[check_patch_source_connectivity] 补丁源不存在: source_id=%s", source_id)
        return

    if revision is None:
        if source.connectivity_revision > 0:
            logger.info(
                "[check_patch_source_connectivity] 跳过无版本的旧探测: source_id=%s current_revision=%s",
                source_id,
                source.connectivity_revision,
            )
            return
        revision = source.connectivity_revision
    elif revision != source.connectivity_revision:
        logger.info(
            "[check_patch_source_connectivity] 跳过过期探测: source_id=%s task_revision=%s current_revision=%s",
            source_id,
            revision,
            source.connectivity_revision,
        )
        return

    result = probe_source(source)
    if result is None:
        # 源未配置 URL，无法探测，保持/置为 UNKNOWN。
        SourceSyncService.trigger_connectivity_check(source)
        logger.info(
            "[check_patch_source_connectivity] 无 URL 跳过探测: source_id=%s name=%s",
            source_id,
            source.name,
        )
        return

    SourceSyncService.record_connectivity_result(source, reachable=result.reachable, revision=revision)
    logger.info(
        "[check_patch_source_connectivity] 探测完成: source_id=%s name=%s %s",
        source_id,
        source.name,
        result.detail,
    )


@shared_task(max_retries=0)
def run_periodic_compliance_scan() -> None:
    """周期性合规评估入口。

    由全局扫描设置（ScanSetting）对应的 django_celery_beat 周期任务触发，
    为当前所有 PatchTarget 创建一条类型为 assess 的 GovernanceTask 记录。
    实际的扫描/评估执行逻辑由后续端到端集成补充。
    """
    from apps.patch_mgmt.constants import GovernanceTaskStatus, GovernanceTaskType
    from apps.patch_mgmt.models import GovernanceTask, PatchTarget, ScanSetting
    from apps.patch_mgmt.utils.i18n import patch_message

    setting = ScanSetting.get_singleton()
    if not setting.is_enabled:
        logger.info("[run_periodic_compliance_scan] 扫描设置已禁用，跳过本次评估")
        return

    target_ids = list(PatchTarget.objects.values_list("id", flat=True))
    if not target_ids:
        logger.info("[run_periodic_compliance_scan] 暂无目标主机，跳过本次评估")
        return

    task = GovernanceTask.objects.create(
        name=patch_message(
            None,
            "message.periodic_assessment_name",
            "Periodic compliance assessment ({time})",
            time=timezone.now().strftime("%Y-%m-%d %H:%M"),
        ),
        task_type=GovernanceTaskType.ASSESS,
        execution_mode="now",
        status=GovernanceTaskStatus.PENDING,
        target_list=target_ids,
        patch_list=[],
        trigger_source="periodic_scan",
        notification_snapshot={
            "enabled": bool(setting.notification_enabled),
            "rules": deepcopy(setting.notification_rules),
            "timezone": setting.timezone,
        },
    )
    execute_governance_task.delay(task.id)
    logger.info(
        "[run_periodic_compliance_scan] 已创建并触发评估任务: task_id=%s targets=%s",
        task.id,
        len(target_ids),
    )


def _channel_delivery_succeeded(result, *, delivery_key: str | None = None) -> bool:
    if not isinstance(result, dict):
        return False
    if result.get("code") == "not_applicable":
        return False
    event_results = (result.get("data") or {}).get("event_results") or []
    if delivery_key and event_results:
        for item in event_results:
            if isinstance(item, dict) and item.get("delivery_id") == delivery_key:
                return item.get("status") in {"accepted", "duplicate"}
        return False
    if result.get("result") is True:
        return True
    if result.get("result") is False:
        return False
    if result.get("errcode") not in (None, 0):
        return False
    if result.get("code") not in (None, 0):
        return False
    return True


@shared_task(max_retries=0)
def send_assessment_notification_delivery(delivery_id: int) -> None:
    """投递一条周期评估通知；通过栅栏令牌防止并发结果覆盖。"""
    from apps.patch_mgmt.models import AssessmentNotificationDelivery

    claim_token = uuid4().hex
    with transaction.atomic():
        delivery = AssessmentNotificationDelivery.objects.select_for_update().filter(pk=delivery_id).first()
        if delivery is None or delivery.status not in {
            AssessmentNotificationDelivery.Status.PENDING,
            AssessmentNotificationDelivery.Status.RETRY,
        }:
            return
        if delivery.status == AssessmentNotificationDelivery.Status.RETRY and delivery.next_retry_at and delivery.next_retry_at > timezone.now():
            return
        delivery.status = AssessmentNotificationDelivery.Status.SENDING
        delivery.attempts += 1
        delivery.claim_token = claim_token
        delivery.last_error = ""
        delivery.save(
            update_fields=[
                "status",
                "attempts",
                "claim_token",
                "last_error",
                "updated_at",
            ]
        )

    try:
        client = SystemMgmt()
        capability = None
        event_delivery_key = None
        if delivery.channel_type == "nats":
            capability = client.probe_notification_channel(
                delivery.channel_id,
                capability_only=True,
            )
            if not _channel_delivery_succeeded(capability):
                raise RuntimeError(str((capability or {}).get("message") or "无法识别 NATS 渠道能力"))

        if capability and capability.get("delivery_mode") == "alert_event_copy":
            finished_at = delivery.task.finished_at or timezone.now()
            delivery_key = f"patch-periodic-assessment:{delivery.id}"
            event_delivery_key = delivery_key
            attention_count = int(delivery.summary.get("non_compliant_count", 0)) + int(delivery.summary.get("failed_count", 0))
            event_payload = {
                "title": delivery.title,
                "description": delivery.content,
                "level": "1",
                "item": "patch_periodic_assessment",
                "value": attention_count,
                "start_time": str(int(finished_at.timestamp())),
                "action": "created",
                "external_id": f"patch-periodic-assessment-{delivery.task_id}",
                "service": "patch_mgmt",
                "organizations": [delivery.team_id],
                "delivery_id": delivery_key,
                "labels": {
                    "resource_id": str(delivery.task_id),
                    "resource_type": "patch_assessment",
                    "resource_name": delivery.task.name,
                },
            }
            dispatch_kwargs = {
                "delivery_key": delivery_key,
                "channel_id": delivery.channel_id,
                "organization_ids": [delivery.team_id],
                "recipients": [],
                "title": delivery.title,
                "body": delivery.content,
                "event_payload": event_payload,
                "required_delivery_mode": "alert_event_copy",
                "producer": "lite-patch",
                "internal_caller": "lite-patch",
            }
            if ALERT_CENTER_ACK_TOKEN:
                dispatch_kwargs.update(
                    ack_mode="per_event_v1",
                    ack_token=ALERT_CENTER_ACK_TOKEN,
                )
            result = client.dispatch_notification(**dispatch_kwargs)
        else:
            content = delivery.content
            if delivery.channel_type == "nats":
                content = {
                    "message": delivery.content,
                    "team": delivery.team_id,
                    "user_ids": [],
                }
            result = client.send_msg_with_channel(
                channel_id=delivery.channel_id,
                title=delivery.title,
                content=content,
                receivers=delivery.receivers,
            )
        if not _channel_delivery_succeeded(
            result,
            delivery_key=event_delivery_key,
        ):
            raise RuntimeError(str((result or {}).get("message") or "通知渠道返回失败"))
    except Exception as exc:  # noqa: BLE001
        failed = delivery.attempts >= delivery.max_attempts
        next_retry_at = None
        if not failed:
            delay_seconds = min(15 * 60, 60 * (2 ** (delivery.attempts - 1)))
            next_retry_at = timezone.now() + timedelta(seconds=delay_seconds)
        AssessmentNotificationDelivery.objects.filter(
            pk=delivery_id,
            status=AssessmentNotificationDelivery.Status.SENDING,
            claim_token=claim_token,
        ).update(
            status=(AssessmentNotificationDelivery.Status.FAILED if failed else AssessmentNotificationDelivery.Status.RETRY),
            next_retry_at=next_retry_at,
            last_error=str(exc)[:2000],
            updated_at=timezone.now(),
        )
        logger.warning(
            "周期评估通知投递失败 delivery=%s channel=%s attempts=%s/%s error=%s",
            delivery.id,
            delivery.channel_id,
            delivery.attempts,
            delivery.max_attempts,
            exc,
        )
        return

    delivered_at = timezone.now()
    AssessmentNotificationDelivery.objects.filter(
        pk=delivery_id,
        status=AssessmentNotificationDelivery.Status.SENDING,
        claim_token=claim_token,
    ).update(
        status=AssessmentNotificationDelivery.Status.DELIVERED,
        delivered_at=delivered_at,
        next_retry_at=None,
        last_error="",
        updated_at=delivered_at,
    )


@shared_task(queue="patch_maintenance", max_retries=0)
def reconcile_assessment_notification_deliveries() -> None:
    """运行期补偿终态任务的缺失意图、到期重试和过期投递租约。"""
    from apps.patch_mgmt.constants import GovernanceTaskStatus, GovernanceTaskType
    from apps.patch_mgmt.models import AssessmentNotificationDelivery, GovernanceTask
    from apps.patch_mgmt.services.assessment_notification import reconcile_periodic_assessment_notification_intent

    now = timezone.now()
    unreconciled_tasks = GovernanceTask.objects.filter(
        task_type=GovernanceTaskType.ASSESS,
        trigger_source="periodic_scan",
        status__in=GovernanceTaskStatus.TERMINAL_STATES,
        notification_reconciled_at__isnull=True,
    ).order_by("id")[:200]
    for task in unreconciled_tasks:
        try:
            reconcile_periodic_assessment_notification_intent(
                task,
                schedule=False,
            )
        except Exception:  # noqa: BLE001
            logger.exception("补偿周期评估通知意图失败 task=%s", task.id)

    lease_deadline = now - timedelta(minutes=5)
    stale_deliveries = AssessmentNotificationDelivery.objects.filter(
        status=AssessmentNotificationDelivery.Status.SENDING,
        updated_at__lte=lease_deadline,
    ).order_by("id")[:200]
    for delivery in stale_deliveries:
        next_status = (
            AssessmentNotificationDelivery.Status.FAILED
            if delivery.attempts >= delivery.max_attempts
            else AssessmentNotificationDelivery.Status.RETRY
        )
        AssessmentNotificationDelivery.objects.filter(
            pk=delivery.pk,
            status=AssessmentNotificationDelivery.Status.SENDING,
            claim_token=delivery.claim_token,
        ).update(
            status=next_status,
            next_retry_at=(now if next_status == AssessmentNotificationDelivery.Status.RETRY else None),
            last_error="投递租约过期，已由补偿任务接管",
            updated_at=now,
        )

    ready_ids = list(
        AssessmentNotificationDelivery.objects.filter(
            Q(status=AssessmentNotificationDelivery.Status.PENDING)
            | Q(
                status=AssessmentNotificationDelivery.Status.RETRY,
                next_retry_at__lte=now,
            )
        )
        .order_by("id")
        .values_list("id", flat=True)[:500]
    )
    for delivery_id in ready_ids:
        try:
            send_assessment_notification_delivery.delay(delivery_id)
        except Exception:  # noqa: BLE001
            logger.exception("补偿通知任务投递到 broker 失败 delivery=%s", delivery_id)


@shared_task(bind=True, max_retries=5)
def execute_governance_task(self, task_id: int) -> None:
    """启动治理父任务，并将每台主机拆成独立 Celery 子任务。"""
    from apps.patch_mgmt.config import CHAIN_TIMEOUT, get_host_task_limits
    from apps.patch_mgmt.constants import GovernanceTaskStatus
    from apps.patch_mgmt.models import GovernanceTask, GovernanceTaskHost, PatchTarget
    from apps.patch_mgmt.services.governance_convergence import reconcile_stale_history
    from apps.patch_mgmt.services.patch_execution_service import finalize_governance_task
    from apps.patch_mgmt.utils.i18n import patch_message

    try:
        task = GovernanceTask.objects.get(pk=task_id)
    except GovernanceTask.DoesNotExist as exc:
        try:
            logger.debug(
                "[execute_governance_task] 任务暂不可见，将重试: task_id=%s retries=%s",
                task_id,
                self.request.retries,
            )
            raise self.retry(exc=exc, countdown=1) from exc
        except MaxRetriesExceededError:
            logger.error("[execute_governance_task] 任务不存在: task_id=%s", task_id)
            return

    targets = {target.id: target for target in PatchTarget.objects.filter(pk__in=task.target_list or [])}
    if task.status == GovernanceTaskStatus.PENDING:
        # 先建齐主机记录再对账：对账可能触发自动重启，重启任务要看得到本任务才会等待。
        recorded_ids = set(GovernanceTaskHost.objects.filter(task=task).values_list("target_id", flat=True))
        for target_id in dict.fromkeys(task.target_list or []):
            if target_id in recorded_ids:
                continue
            target = targets.get(target_id)
            GovernanceTaskHost.objects.create(
                task=task,
                target_id=target_id,
                target_name=target.name if target else "",
                target_ip=target.ip if target else "",
                stage="waiting",
                stage_color="default",
            )

    reconcile_stale_history(limit=1000, target_ids=task.target_list, continue_chain=True)
    task.refresh_from_db()
    if task.status not in (GovernanceTaskStatus.PENDING,):
        logger.info(
            "[execute_governance_task] 任务非待执行状态: task_id=%s status=%s",
            task_id,
            task.status,
        )
        return

    now = timezone.now()
    task.status = GovernanceTaskStatus.RUNNING
    task.started_at = task.started_at or now
    chain_fields = []
    if task.task_type == "install" and task.chain_started_at is None:
        task.chain_started_at = now
        task.chain_deadline_at = now + timedelta(seconds=CHAIN_TIMEOUT)
        chain_fields = ["chain_started_at", "chain_deadline_at"]
    task.save(update_fields=["status", "started_at", *chain_fields, "updated_at"])
    logger.info(
        "[execute_governance_task] 已切到 running: task_id=%s type=%s targets=%s",
        task_id,
        task.task_type,
        len(task.target_list or []),
    )

    existing_hosts = {host.target_id: host for host in GovernanceTaskHost.objects.filter(task=task)}
    soft_limit, hard_limit = get_host_task_limits(task.task_type)
    dispatched = 0

    for target_id in task.target_list or []:
        target = targets.get(target_id)
        host = existing_hosts[target_id]

        if target is None:
            GovernanceTaskHost.objects.filter(pk=host.pk, stage="waiting").update(
                stage="failed",
                stage_color="error",
                failed_stage="dispatch",
                reason=patch_message(None, "error.target_missing", "The target does not exist or has been deleted"),
                can_retry=False,
                updated_at=timezone.now(),
            )
            continue
        if host.stage != "waiting":
            continue

        try:
            execute_governance_host.apply_async(
                args=[task.id, target_id],
                soft_time_limit=soft_limit,
                time_limit=hard_limit,
            )
            dispatched += 1
        except Exception as exc:  # noqa: BLE001
            logger.exception(
                "[execute_governance_task] 主机子任务投递失败: task_id=%s target_id=%s",
                task.id,
                target_id,
            )
            GovernanceTaskHost.objects.filter(pk=host.pk, stage="waiting").update(
                stage="failed",
                stage_color="error",
                failed_stage="dispatch",
                reason=patch_message(
                    None,
                    "error.host_dispatch_failed",
                    "Failed to dispatch the host subtask: {detail}",
                    detail=exc,
                ),
                can_retry=True,
                updated_at=timezone.now(),
            )

    if dispatched == 0:
        finalize_governance_task(task.id)


def host_execution_blocked(task, target_id: int) -> bool:
    """这台主机上是否已有应先执行的其他补丁任务。"""
    from apps.patch_mgmt.constants import GovernanceTaskStatus, GovernanceTaskType
    from apps.patch_mgmt.models import GovernanceTaskHost

    is_window = task.execution_mode == "window"
    is_follow_up = task.parent_task_id is not None
    # 自动重启和验证是上一步的延续，先于还没开始的窗口任务；其余按创建先后。
    ahead = Q(task__created_at__lt=task.created_at) | Q(task__created_at=task.created_at, task_id__lt=task.id)
    if is_follow_up:
        ahead &= ~Q(stage="waiting", task__execution_mode="window", task__parent_task__isnull=True)
    elif is_window:
        ahead |= Q(task__parent_task__isnull=False)
    # 立即安装还没结束时，重启先等它。还没开始的窗口安装不挡住重启。
    if task.task_type == GovernanceTaskType.REBOOT:
        ahead |= Q(task__task_type=GovernanceTaskType.INSTALL) & ~Q(stage="waiting", task__execution_mode="window")
    blocked = (
        GovernanceTaskHost.objects.filter(
            target_id=target_id,
            task__status__in=GovernanceTaskStatus.ACTIVE_STATES,
        )
        .exclude(task_id=task.id)
        .exclude(
            stage__in=(
                "completed",
                "failed",
                "cancelled",
                "reboot_failed",
                "pending_confirmation",
            )
        )
        # 安装任务的待重启是在等用户；重启任务的待重启表示主机正在重启，仍算忙。
        .exclude(Q(stage="pending_reboot") & ~Q(task__task_type=GovernanceTaskType.REBOOT))
        .filter(ahead)
    )
    if blocked.exists():
        return True
    # 已经领走、正在执行的其他任务，即使创建得更晚，也不能再并行下发。
    return (
        GovernanceTaskHost.objects.filter(
            target_id=target_id,
            task__status__in=GovernanceTaskStatus.ACTIVE_STATES,
            stage__in=("scanning", "installing", "rebooting", "reconciling", "reboot_recovering"),
        )
        .exclude(task_id=task.id)
        .exists()
        or GovernanceTaskHost.objects.filter(
            target_id=target_id,
            task__status__in=GovernanceTaskStatus.ACTIVE_STATES,
            task__task_type=GovernanceTaskType.REBOOT,
            stage="pending_reboot",
        )
        .exclude(task_id=task.id)
        .exists()
    )


def _defer_or_fail_busy_host(task, target_id: int) -> None:
    from apps.patch_mgmt.config import get_host_task_limits
    from apps.patch_mgmt.models import GovernanceTaskHost
    from apps.patch_mgmt.services.patch_execution_service import finalize_governance_task

    is_window = task.execution_mode == "window"
    is_follow_up = task.parent_task_id is not None
    retry_seconds = 10
    now = timezone.now()
    can_wait = is_window and (not task.execution_window_end or now <= task.execution_window_end)
    if is_follow_up:
        # 安装最长可以超过派发时限，后续重启和验证要一直等到主机空出来。
        can_wait = GovernanceTaskHost.objects.filter(task=task, target_id=target_id, stage="waiting").exists()
    if can_wait:
        if is_follow_up:
            GovernanceTaskHost.objects.filter(task=task, target_id=target_id, stage="waiting").update(
                last_heartbeat_at=now,
                updated_at=now,
            )
        soft_limit, hard_limit = get_host_task_limits(task.task_type)
        execute_governance_host.apply_async(
            args=[task.id, target_id],
            countdown=retry_seconds,
            soft_time_limit=soft_limit,
            time_limit=hard_limit,
        )
        logger.info(
            "[execute_governance_host] 主机忙，稍后重试 task_id=%s target_id=%s",
            task.id,
            target_id,
        )
        return
    GovernanceTaskHost.objects.filter(task=task, target_id=target_id, stage="waiting").update(
        stage="failed",
        stage_color="error",
        failed_stage="dispatch",
        error_code="host_busy",
        reason="主机正在执行其他补丁任务，未能在允许时间内开始",
        can_retry=True,
        updated_at=timezone.now(),
    )
    finalize_governance_task(task.id)


@shared_task(max_retries=0)
def execute_governance_host(task_id: int, target_id: int) -> None:
    """执行治理任务中的一台主机；不自动重试有副作用的操作。"""
    from apps.patch_mgmt.models import GovernanceTask, GovernanceTaskHost
    from apps.patch_mgmt.services.patch_execution_service import finalize_governance_task, handle_host_execution_timeout, run_governance_host
    from apps.patch_mgmt.utils.i18n import patch_message

    try:
        task = GovernanceTask.objects.get(pk=task_id)
    except GovernanceTask.DoesNotExist:
        logger.error(
            "[execute_governance_host] 任务不存在: task_id=%s target_id=%s",
            task_id,
            target_id,
        )
        return

    try:
        if task.execution_mode == "window" and task.execution_window_end and timezone.now() > task.execution_window_end:
            GovernanceTaskHost.objects.filter(task=task, target_id=target_id, stage="waiting").update(
                stage="failed",
                stage_color="error",
                failed_stage="dispatch",
                error_code="execution_window_expired",
                reason=patch_message(
                    None,
                    "error.execution_window_expired",
                    "The execution window ended before the host task started",
                ),
                can_retry=True,
                updated_at=timezone.now(),
            )
            return

        if host_execution_blocked(task, target_id):
            _defer_or_fail_busy_host(task, target_id)
            return
        run_governance_host(task, target_id)
        # 领取之后再看一次：检查通过到领取之间，另一台任务可能已经开始。
        current = GovernanceTaskHost.objects.filter(task=task, target_id=target_id).first()
        if current and current.stage == "waiting" and host_execution_blocked(task, target_id):
            _defer_or_fail_busy_host(task, target_id)
    except SoftTimeLimitExceeded:
        logger.warning(
            "[execute_governance_host] 主机子任务触发 soft time limit: task_id=%s target_id=%s",
            task_id,
            target_id,
        )
        handle_host_execution_timeout(task_id, target_id)
    finally:
        finalize_governance_task(task_id)


@shared_task(max_retries=0)
def reconcile_governance_host(task_id: int, target_id: int) -> None:
    """对安装或重启超时的单台主机执行只读结果核验。"""
    from apps.patch_mgmt.services.patch_execution_service import reconcile_host_result

    reconcile_host_result(task_id, target_id)


@shared_task(queue="patch_maintenance", max_retries=0)
def watch_governance_timeouts() -> None:
    """周期收口调度/阶段超时；安装和重启只进入结果确认，不直接判失败。"""
    from apps.patch_mgmt.config import DISPATCH_TIMEOUT, RECONCILE_TIMEOUT
    from apps.patch_mgmt.constants import GovernanceTaskStatus, GovernanceTaskType
    from apps.patch_mgmt.models import GovernanceTask, GovernanceTaskHost
    from apps.patch_mgmt.services.patch_execution_service import cancel_windows_host_jobs, finalize_governance_task
    from apps.patch_mgmt.services.windows_package import expire_stale_windows_package_uploads
    from apps.patch_mgmt.utils.i18n import patch_message

    now = timezone.now()
    changed_task_ids: set[int] = set()

    expire_stale_windows_package_uploads(now=now)

    GovernanceTask.objects.filter(
        status__in=GovernanceTaskStatus.ACTIVE_STATES,
        chain_deadline_at__lt=now,
        overdue_at__isnull=True,
    ).update(overdue_at=now, updated_at=now)

    waiting_ids = list(
        GovernanceTaskHost.objects.filter(
            stage="waiting",
            task__status__in=GovernanceTaskStatus.ACTIVE_STATES,
            created_at__lt=now - timedelta(seconds=DISPATCH_TIMEOUT),
        )
        .exclude(
            task__execution_mode="window",
            task__execution_window_end__gt=now,
        )
        .values_list("id", flat=True)
    )
    for host_id in waiting_ids:
        with transaction.atomic():
            host = GovernanceTaskHost.objects.select_for_update().select_related("task").get(pk=host_id)
            if host.stage != "waiting":
                continue
            if host.task.parent_task_id and (
                host_execution_blocked(host.task, host.target_id)
                or (host.last_heartbeat_at and host.last_heartbeat_at > now - timedelta(seconds=DISPATCH_TIMEOUT))
            ):
                continue
            host.stage = "failed"
            host.stage_color = "error"
            host.failed_stage = "dispatch"
            host.error_code = "dispatch_timeout"
            host.reason = "主机任务超过 5 分钟未被执行器领取"
            host.timeout_reason = host.reason
            host.can_retry = True
            host.save(
                update_fields=[
                    "stage",
                    "stage_color",
                    "failed_stage",
                    "error_code",
                    "reason",
                    "timeout_reason",
                    "can_retry",
                    "updated_at",
                ]
            )
            changed_task_ids.add(host.task_id)

    expired_ids = list(
        GovernanceTaskHost.objects.filter(
            stage__in=["scanning", "installing", "rebooting"],
            stage_deadline_at__lt=now,
            task__status__in=GovernanceTaskStatus.ACTIVE_STATES,
        ).values_list("id", flat=True)
    )
    for host_id in expired_ids:
        should_reconcile = False
        with transaction.atomic():
            host = GovernanceTaskHost.objects.select_for_update().select_related("task").get(pk=host_id)
            if host.stage not in {"scanning", "installing", "rebooting"}:
                continue
            task_type = host.task.task_type
            task_type_label = patch_message(None, f"status.task_type.{task_type}", host.task.get_task_type_display())
            host.timeout_reason = patch_message(
                None,
                "error.stage_timeout",
                "{task_type} stage exceeded the time limit",
                task_type=task_type_label,
            )
            host.reason = host.timeout_reason
            if task_type in (GovernanceTaskType.INSTALL, GovernanceTaskType.REBOOT):
                host.stage = "reconciling"
                host.stage_color = "processing"
                host.error_code = f"{task_type}_timeout_unknown"
                host.failed_stage = task_type
                host.reconcile_deadline_at = now + timedelta(seconds=RECONCILE_TIMEOUT)
                host.can_retry = False
                should_reconcile = True
            else:
                host.stage = "failed"
                host.stage_color = "error"
                host.error_code = f"{task_type}_timeout"
                host.failed_stage = task_type
                host.can_retry = True
            host.last_heartbeat_at = now
            host.save(
                update_fields=[
                    "stage",
                    "stage_color",
                    "error_code",
                    "failed_stage",
                    "reason",
                    "timeout_reason",
                    "reconcile_deadline_at",
                    "can_retry",
                    "last_heartbeat_at",
                    "updated_at",
                ]
            )
            changed_task_ids.add(host.task_id)
            task_id = host.task_id
            target_id = host.target_id
        if task_type == GovernanceTaskType.INSTALL:
            cancel_windows_host_jobs(task_id, target_id, install=True)
        elif task_type == GovernanceTaskType.ASSESS:
            cancel_windows_host_jobs(task_id, target_id, scan=True)
        if should_reconcile:
            reconcile_governance_host.apply_async(args=[task_id, target_id])

    for task in GovernanceTask.objects.filter(pk__in=changed_task_ids):
        finalize_governance_task(task.id)

    # 只收敛已被父 worker 领取的任务；PENDING -> RUNNING 只能由父任务入口完成，
    # 否则巡检会让仍在 Celery 队列中的父任务误以为已启动并跳过子任务派发。
    inconsistent_tasks = (
        GovernanceTask.objects.filter(
            status=GovernanceTaskStatus.RUNNING,
            host_results__isnull=False,
        )
        .distinct()
        .order_by("id")[:500]
    )
    for task in inconsistent_tasks:
        finalize_governance_task(task.id)


@shared_task(max_retries=0)
def ingest_patch_source(source_id: int, keys: list) -> dict:
    """补丁源「同步入库」异步入口（当前用于 WSUS 元数据入库）。

    Linux yum/dnf/apt 走同步入库即可（只写元数据），本任务也兼容调用。

    Args:
        source_id: PatchSource.pk
        keys: 候选补丁 key 列表（Linux 为 advisory_id，WSUS 为 update_id）。

    Returns:
        ingest_selected 的返回结果，或失败时返回 {"error": ...}。
    """
    from apps.patch_mgmt.models import PatchSource
    from apps.patch_mgmt.services.source_sync_service import SourceSyncError, SourceSyncService

    logger.info("[ingest_patch_source] 开始: source_id=%s keys=%s", source_id, len(keys))
    try:
        source = PatchSource.objects.get(pk=source_id)
    except PatchSource.DoesNotExist:
        logger.error("[ingest_patch_source] 补丁源不存在: source_id=%s", source_id)
        from apps.patch_mgmt.utils.i18n import patch_message

        return {
            "error": patch_message(None, "error.source_not_found", "Patch source not found"),
        }

    try:
        try:
            result = SourceSyncService.ingest_selected(source, [str(k) for k in keys])
        except (SourceSyncError,) as exc:
            logger.warning("[ingest_patch_source] 同步入库失败: source_id=%s %s", source_id, exc)
            return {"error": str(exc)}
        except Exception as exc:  # noqa: BLE001
            logger.warning("[ingest_patch_source] 同步入库异常: source_id=%s", source_id, exc_info=True)
            from apps.patch_mgmt.utils.i18n import patch_message

            return {
                "error": patch_message(
                    None,
                    "error.ingest_exception",
                    "Ingestion failed: {detail}",
                    detail=str(exc),
                ),
            }
    finally:
        PatchSource.objects.filter(pk=source_id).update(sync_in_progress=False)

    logger.info("[ingest_patch_source] 完成: source_id=%s result=%s", source_id, result)
    return result


@shared_task(max_retries=0)
def probe_target_connectivity(target_id: int) -> None:
    """沿补丁真实执行链路异步探测目标，结果写回 connectivity_status。"""
    from apps.patch_mgmt.constants import ConnectivityStatus
    from apps.patch_mgmt.models import PatchTarget
    from apps.patch_mgmt.services.target_connectivity import probe_target

    try:
        target = PatchTarget.objects.get(pk=target_id)
    except PatchTarget.DoesNotExist:
        logger.warning("[probe_target_connectivity] 目标不存在: target_id=%s", target_id)
        return

    result = probe_target(target)
    target.connectivity_status = ConnectivityStatus.CONNECTED if result.reachable else ConnectivityStatus.FAILED
    target.last_checked_at = timezone.now()
    target.save(update_fields=["connectivity_status", "last_checked_at", "updated_at"])
    logger.info(
        "[probe_target_connectivity] target_id=%s reachable=%s detail=%s",
        target_id,
        result.reachable,
        result.detail,
    )


_REBOOT_RECOVERING_STAGE = "reboot_recovering"
_REBOOT_RECOVERING_LEASE = timedelta(seconds=180)


def _recycle_expired_reboot_recovering_leases(now) -> None:
    from apps.patch_mgmt.constants import GovernanceTaskType
    from apps.patch_mgmt.models import GovernanceTaskHost

    cutoff = now - _REBOOT_RECOVERING_LEASE
    GovernanceTaskHost.objects.filter(
        stage=_REBOOT_RECOVERING_STAGE,
        task__task_type=GovernanceTaskType.REBOOT,
    ).filter(
        Q(last_heartbeat_at__isnull=True) | Q(last_heartbeat_at__lte=cutoff)
    ).update(stage="pending_reboot")


def _claim_pending_reboot_host(host, now) -> bool:
    from apps.patch_mgmt.models import GovernanceTaskHost

    return bool(
        GovernanceTaskHost.objects.filter(pk=host.pk, stage="pending_reboot").update(
            stage=_REBOOT_RECOVERING_STAGE,
            last_heartbeat_at=now,
        )
    )


def _release_reboot_recovering_claim(host) -> None:
    from apps.patch_mgmt.models import GovernanceTaskHost

    GovernanceTaskHost.objects.filter(pk=host.pk, stage=_REBOOT_RECOVERING_STAGE).update(stage="pending_reboot")


def _existing_reboot_verify_task(host):
    from apps.patch_mgmt.constants import GovernanceTaskType
    from apps.patch_mgmt.models import GovernanceTask

    return (
        GovernanceTask.objects.filter(
            task_type=GovernanceTaskType.VERIFY,
            parent_task=host.task,
            host_results__target_id=host.target_id,
        )
        .order_by("id")
        .first()
    )


@shared_task(max_retries=0)
def verify_pending_reboot_hosts() -> None:
    """扫描 pending_reboot 状态的 reboot 任务主机，探测连通性后自动创建验证任务。

    由 CELERY_BEAT_SCHEDULE 每 60 秒触发一次。只处理 task_type=reboot 的主机
    （install 的 pending_reboot 表示等待用户触发重启，不在此处理）。
    """
    from apps.patch_mgmt.config import REBOOT_VERIFY_MAX_WAIT
    from apps.patch_mgmt.constants import GovernanceTaskStatus, GovernanceTaskType
    from apps.patch_mgmt.models import GovernanceTask, GovernanceTaskHost, PatchTarget
    from apps.patch_mgmt.services.patch_execution_service import finalize_governance_task, inspect_reboot_recovery

    now = timezone.now()
    _recycle_expired_reboot_recovering_leases(now)

    pending_hosts = GovernanceTaskHost.objects.filter(
        stage="pending_reboot",
        task__task_type=GovernanceTaskType.REBOOT,
    ).select_related("task")

    if not pending_hosts.exists():
        return

    logger.info(
        "[verify_pending_reboot_hosts] 发现 %s 台 pending_reboot 主机",
        pending_hosts.count(),
    )

    max_wait = timedelta(seconds=REBOOT_VERIFY_MAX_WAIT)
    min_wait = timedelta(seconds=60)  # reboot 命令发出后至少等 60 秒再探测

    for host in pending_hosts:
        wait_duration = now - host.updated_at

        # 刚发完 reboot 命令，机器还在关机过程中，跳过
        if wait_duration < min_wait:
            continue

        # 逐台探测可能很久，租约要从认领这台主机时算起。
        if not _claim_pending_reboot_host(host, timezone.now()):
            continue

        recovered = False
        created_verify_id = None
        try:
            try:
                target = PatchTarget.objects.get(pk=host.target_id)
            except PatchTarget.DoesNotExist:
                host.stage = "reboot_failed"
                host.stage_color = "error"
                host.reason = "重启后目标主机已不存在，无法确认恢复"
                host.can_retry = True
                host.failed_stage = "reboot"
                host.save(
                    update_fields=[
                        "stage",
                        "stage_color",
                        "reason",
                        "can_retry",
                        "failed_stage",
                        "updated_at",
                    ]
                )
                logger.warning(
                    "[verify_pending_reboot_hosts] 目标已删除 task_id=%s target_id=%s failed_stage=reboot error_type=target_missing",
                    host.task_id,
                    host.target_id,
                )
                finalize_governance_task(host.task_id)
                recovered = True
                continue

            recovery_status, recovery_reason = inspect_reboot_recovery(
                target,
                host,
                execution_id=f"reboot-verify:{host.task_id}:{host.target_id}",
            )
            if recovery_status != "recovered":
                if wait_duration > max_wait:
                    host.stage = "reboot_failed"
                    host.stage_color = "error"
                    host.reason = f"{recovery_reason}；重启后主机超过 {REBOOT_VERIFY_MAX_WAIT // 60} 分钟未恢复"
                    host.can_retry = True
                    host.failed_stage = "reboot"
                    host.save(
                        update_fields=[
                            "stage",
                            "stage_color",
                            "reason",
                            "can_retry",
                            "failed_stage",
                            "updated_at",
                        ]
                    )
                    logger.warning(
                        "[verify_pending_reboot_hosts] 超时未恢复 task_id=%s target_id=%s failed_stage=reboot error_type=%s",
                        host.task_id,
                        host.target_id,
                        recovery_status,
                    )
                    finalize_governance_task(host.task_id)
                    recovered = True
                    continue
                if host.reason != recovery_reason:
                    GovernanceTaskHost.objects.filter(
                        pk=host.pk,
                        stage=_REBOOT_RECOVERING_STAGE,
                    ).update(reason=recovery_reason)
                logger.debug(
                    "[verify_pending_reboot_hosts] 尚未确认恢复 task_id=%s target_id=%s status=%s",
                    host.task_id,
                    host.target_id,
                    recovery_status,
                )
                continue

            with transaction.atomic():
                locked = (
                    GovernanceTaskHost.objects.select_for_update().select_related("task").filter(pk=host.pk, stage=_REBOOT_RECOVERING_STAGE).first()
                )
                if locked is None:
                    continue

                verify_task = _existing_reboot_verify_task(locked)
                if verify_task is None:
                    verify_task = GovernanceTask.objects.create(
                        name=f"重启后自动验证 · {locked.target_name} · {now.strftime('%m-%d %H:%M')}",
                        task_type=GovernanceTaskType.VERIFY,
                        execution_mode="now",
                        status=GovernanceTaskStatus.PENDING,
                        target_list=[locked.target_id],
                        patch_list=list(
                            dict.fromkeys(
                                int(item["patch_id"])
                                for item in (locked.task.risk_snapshot or [])
                                if int(item.get("host_id") or 0) == locked.target_id and item.get("patch_id")
                            )
                        ),
                        risk_snapshot=[item for item in (locked.task.risk_snapshot or []) if int(item.get("host_id") or 0) == locked.target_id],
                        team=locked.task.team or [],
                        created_by=locked.task.created_by,
                        timeout=locked.task.timeout or 3600,
                        parent_task=locked.task,
                        chain_started_at=locked.task.chain_started_at,
                        chain_deadline_at=locked.task.chain_deadline_at,
                    )
                    GovernanceTaskHost.objects.create(
                        task=verify_task,
                        target_id=locked.target_id,
                        target_name=locked.target_name,
                        target_ip=locked.target_ip,
                        stage="waiting",
                        stage_color="default",
                    )
                    created_verify_id = verify_task.id

                updated = GovernanceTaskHost.objects.filter(
                    pk=locked.pk,
                    stage=_REBOOT_RECOVERING_STAGE,
                ).update(
                    stage="completed",
                    stage_color="success",
                    reason=f"主机已恢复，已创建自动验证任务 {verify_task.id}",
                )
                if not updated:
                    transaction.set_rollback(True)
                    created_verify_id = None
                    continue
                recovered = True

            finalize_governance_task(host.task_id)
            if created_verify_id:
                try:
                    execute_governance_task.delay(created_verify_id)
                except Exception as exc:  # noqa: BLE001
                    logger.exception(
                        "[verify_pending_reboot_hosts] 验证任务投递失败 task_id=%s verify_task=%s failed_stage=%s error_type=%s",
                        host.task_id,
                        created_verify_id,
                        "dispatch",
                        type(exc).__name__,
                    )
                    failed_at = timezone.now()
                    with transaction.atomic():
                        GovernanceTask.objects.filter(pk=created_verify_id, status=GovernanceTaskStatus.PENDING).update(
                            status=GovernanceTaskStatus.FAILED,
                            finished_at=failed_at,
                            updated_at=failed_at,
                        )
                        GovernanceTaskHost.objects.filter(task_id=created_verify_id, stage="waiting").update(
                            stage="failed",
                            stage_color="error",
                            failed_stage="dispatch",
                            reason="验证任务投递失败",
                            can_retry=True,
                            updated_at=failed_at,
                        )
                    continue
            logger.info(
                "[verify_pending_reboot_hosts] 主机 %s 已恢复，创建验证任务 %s",
                host.target_name,
                created_verify_id or verify_task.id,
            )
        finally:
            if not recovered:
                _release_reboot_recovering_claim(host)
