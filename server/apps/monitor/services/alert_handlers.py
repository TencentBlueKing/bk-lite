"""监控告警认领 / 分派，与处理人名单同一事务写认领 / 分派事件。"""

import uuid

from django.db import transaction
from django.utils import timezone

from apps.core.logger import monitor_logger as logger
from apps.core.services.alert_handlers import (
    AlertHandlerConflict,
    AlertHandlerForbidden,
    AlertHandlerInvalid,
    AlertHandlerLocks,
    actor_in_handlers,
    ensure_manual_close_allowed,
    filter_my_handler_alerts,
    handler_match_values,
    is_my_alert_query,
    normalize_assign_handlers,
    normalize_policy_handlers,
)
from apps.core.utils.user_lookup import resolve_actor_user_id as current_handler_identifier
from apps.monitor.models import MonitorAlert, MonitorEvent, MonitorPolicy
from apps.monitor.services.alert_lifecycle_notify import AlertLifecycleNotifier
from apps.monitor.utils.user_display import format_notice_users

__all__ = [
    "AlertHandlerConflict",
    "AlertHandlerForbidden",
    "AlertHandlerInvalid",
    "assign_alert",
    "claim_alert",
    "current_handler_identifier",
    "ensure_manual_close_allowed",
    "filter_my_handler_alerts",
    "handler_match_values",
    "is_my_alert_query",
    "normalize_assign_handlers",
    "normalize_policy_handlers",
    "reassign_alert",
]

ACTIVE_STATUS = "new"
_locks = AlertHandlerLocks(MonitorAlert, ACTIVE_STATUS, actor_in_handlers)


def _schedule_assign_notification(alert: MonitorAlert, *, action="assigned") -> None:
    policy_id = alert.policy_id
    alert_id = alert.id

    def _notify():
        policy = MonitorPolicy.objects.filter(id=policy_id).first()
        if policy is None or not policy.notice:
            logger.debug(
                "event=assign_notify_skipped alert_id=%s reason=%s",
                alert_id,
                "policy_deleted" if policy is None else "notice_off",
            )
            return
        current = MonitorAlert.objects.filter(id=alert_id).first()
        if current is None:
            return
        AlertLifecycleNotifier(policy).notify_assigned([current], action=action)

    transaction.on_commit(_notify)


def _actor_name(actor) -> str:
    return getattr(actor, "username", "") or str(actor)


def _handler_event_content(action, *, actor, handlers) -> str:
    names = "、".join(format_notice_users(handlers)) or str(handlers)
    operator = _actor_name(actor)
    if action == MonitorEvent.Action.CLAIMED:
        return f"{operator} 认领，处理人变为 {names}"
    if action == MonitorEvent.Action.REASSIGNED:
        return f"{operator} 转派给 {names}"
    return f"{operator} 分派给 {names}"


def _write_handler_event(alert: MonitorAlert, *, action, actor) -> None:
    MonitorEvent.objects.create(
        id=uuid.uuid4().hex,
        alert_id=alert.id,
        policy_id=alert.policy_id,
        monitor_instance_id=alert.monitor_instance_id,
        metric_instance_id=alert.metric_instance_id or "",
        dimensions=alert.dimensions or {},
        value=alert.value,
        level=alert.level or "info",
        action=action,
        content=_handler_event_content(action, actor=actor, handlers=alert.handlers),
        notice_result=[],
        event_time=timezone.now(),
    )


def claim_alert(alert: MonitorAlert, *, actor, operable_qs=None) -> MonitorAlert:
    with transaction.atomic():
        locked = _locks.assignable(alert.pk, operable_qs=operable_qs)
        locked.handlers = [current_handler_identifier(actor)]
        locked.save(update_fields=["handlers", "updated_at"])
        _write_handler_event(locked, action=MonitorEvent.Action.CLAIMED, actor=actor)
    logger.info("event=alert_claimed alert_id=%s", alert.pk)
    return MonitorAlert.objects.get(pk=alert.pk)


def assign_alert(alert: MonitorAlert, *, handlers, actor, operable_qs=None) -> MonitorAlert:
    with transaction.atomic():
        locked = _locks.assignable(alert.pk, operable_qs=operable_qs)
        locked.handlers = normalize_assign_handlers(handlers, locked.organizations)
        locked.save(update_fields=["handlers", "updated_at"])
        _write_handler_event(locked, action=MonitorEvent.Action.ASSIGNED, actor=actor)
        _schedule_assign_notification(locked)
    logger.info("event=alert_assigned alert_id=%s handler_count=%s", alert.pk, len(locked.handlers))
    return MonitorAlert.objects.get(pk=alert.pk)


def reassign_alert(alert: MonitorAlert, *, handlers, actor, operable_qs=None) -> MonitorAlert:
    with transaction.atomic():
        locked = _locks.reassignable(alert.pk, actor=actor, operable_qs=operable_qs)
        locked.handlers = normalize_assign_handlers(handlers, locked.organizations)
        locked.save(update_fields=["handlers", "updated_at"])
        _write_handler_event(locked, action=MonitorEvent.Action.REASSIGNED, actor=actor)
        _schedule_assign_notification(locked, action="reassigned")
    logger.info("event=alert_reassigned alert_id=%s handler_count=%s", alert.pk, len(locked.handlers))
    return MonitorAlert.objects.get(pk=alert.pk)
