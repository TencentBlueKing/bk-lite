"""日志告警认领 / 分派，与处理人名单同一事务写认领 / 分派事件。"""

import uuid

from django.db import transaction
from django.utils import timezone

from apps.core.logger import log_logger as logger
from apps.core.services.alert_handlers import (
    AlertHandlerConflict,
    AlertHandlerLocks,
    normalize_assign_handlers,
)
from apps.core.services.alert_handlers import AlertHandlerForbidden as AlertHandlerForbidden
from apps.core.services.alert_handlers import AlertHandlerInvalid as AlertHandlerInvalid
from apps.core.services.alert_handlers import is_my_alert_query as is_my_alert_query
from apps.core.services.alert_handlers import normalize_policy_handlers as normalize_policy_handlers
from apps.core.utils.user_lookup import is_int_identifier
from apps.core.utils.user_lookup import resolve_actor_user_id as current_handler_identifier
from apps.core.utils.viewset_utils import build_json_membership_query
from apps.log.constants.alert_policy import AlertConstants
from apps.log.models.policy import Alert, Event, Policy
from apps.log.services.alert_lifecycle_notify import LogAlertLifecycleNotifier
from apps.log.utils.user_display import format_user_identifiers


def _non_numeric_username(value) -> str | None:
    if isinstance(value, str) and value and not is_int_identifier(value):
        return value
    return None


def handler_match_values(actor) -> list:
    """用户 ID 与非数字用户名分开收集。数字用户名不能当成别人的 ID。"""
    values = []
    identifier = current_handler_identifier(actor)
    if isinstance(identifier, int) and not isinstance(identifier, bool):
        values.append(identifier)
    else:
        name = _non_numeric_username(identifier)
        if name is not None:
            values.append(name)
    username = _non_numeric_username(getattr(actor, "username", None))
    if username and username not in values:
        values.append(username)
    return values


def filter_my_handler_alerts(queryset, actor):
    return queryset.filter(build_json_membership_query(queryset, "handlers", handler_match_values(actor)))


def ensure_manual_close_allowed(handlers, actor) -> None:
    if list(handlers or []) and not _actor_in_handlers(handlers, actor):
        raise AlertHandlerConflict("只有当前处理人可以关闭该告警")


def _actor_in_handlers(handlers, actor) -> bool:
    actor_ids = set()
    actor_names = set()
    for value in handler_match_values(actor):
        if isinstance(value, int) and not isinstance(value, bool):
            actor_ids.add(value)
        elif isinstance(value, str):
            actor_names.add(value)
    for item in handlers or []:
        if item in (None, ""):
            continue
        if is_int_identifier(item):
            if int(item) in actor_ids:
                return True
            continue
        if str(item) in actor_names:
            return True
    return False


_locks = AlertHandlerLocks(Alert, AlertConstants.STATUS_NEW, _actor_in_handlers)


def _schedule_assign_notification(alert: Alert, *, action="assigned") -> None:
    policy_id = alert.policy_id
    alert_id = alert.id

    def _notify():
        policy = Policy.objects.filter(id=policy_id).first() if policy_id else None
        if policy is None or not policy.notice:
            logger.debug(
                "event=assign_notify_skipped alert_id=%s reason=%s",
                alert_id,
                "policy_deleted" if policy is None else "notice_off",
            )
            return
        current = Alert.objects.filter(id=alert_id).first()
        if current is None:
            return
        LogAlertLifecycleNotifier(policy).notify_assigned(current, action=action)

    transaction.on_commit(_notify)


def _actor_name(actor) -> str:
    return getattr(actor, "username", "") or str(actor)


def _handler_event_content(action, *, actor, handlers) -> str:
    names = "、".join(format_user_identifiers(handlers)) or str(handlers)
    operator = _actor_name(actor)
    if action == Event.Action.CLAIMED:
        return f"{operator} 认领，处理人变为 {names}"
    if action == Event.Action.ASSIGNED:
        return f"{operator} 分派给 {names}"
    if action == Event.Action.REASSIGNED:
        return f"{operator} 转派给 {names}"
    return f"{operator} 关闭"


def _write_lifecycle_event(
    alert: Alert,
    *,
    action,
    actor,
    event_time=None,
    content="",
    skip_if_exists=False,
) -> Event | None:
    if skip_if_exists and Event.objects.filter(alert_id=alert.pk, action=action).exists():
        return None
    occurred_at = event_time or timezone.now()
    return Event.objects.create(
        id=uuid.uuid4().hex,
        policy_id=alert.policy_id,
        source_id=alert.source_id,
        alert=alert,
        event_time=occurred_at,
        value=alert.value,
        level=alert.level or "",
        action=action,
        content=content or _handler_event_content(action, actor=actor, handlers=alert.handlers),
        notice_result=[],
        notified=True,
    )


def record_closed_events(alerts, *, operator, event_time, reason="") -> None:
    for alert in alerts:
        content = _handler_event_content(Event.Action.CLOSED, actor=operator, handlers=alert.handlers)
        if reason:
            content = f"{reason}: {content}"
        _write_lifecycle_event(
            alert,
            action=Event.Action.CLOSED,
            actor=operator,
            event_time=event_time,
            content=content,
            skip_if_exists=True,
        )


def claim_alert(alert: Alert, *, actor, operable_qs=None) -> Alert:
    with transaction.atomic():
        locked = _locks.assignable(alert.pk, operable_qs=operable_qs)
        locked.handlers = [current_handler_identifier(actor)]
        locked.save(update_fields=["handlers", "updated_at"])
        _write_lifecycle_event(locked, action=Event.Action.CLAIMED, actor=actor)
    logger.info("event=alert_claimed alert_id=%s", alert.pk)
    return Alert.objects.get(pk=alert.pk)


def assign_alert(alert: Alert, *, handlers, actor, operable_qs=None) -> Alert:
    with transaction.atomic():
        locked = _locks.assignable(alert.pk, operable_qs=operable_qs)
        locked.handlers = normalize_assign_handlers(handlers, locked.organizations)
        locked.save(update_fields=["handlers", "updated_at"])
        _write_lifecycle_event(locked, action=Event.Action.ASSIGNED, actor=actor)
        _schedule_assign_notification(locked)
    logger.info("event=alert_assigned alert_id=%s handler_count=%s", alert.pk, len(locked.handlers))
    return Alert.objects.get(pk=alert.pk)


def reassign_alert(alert: Alert, *, handlers, actor, operable_qs=None) -> Alert:
    with transaction.atomic():
        locked = _locks.reassignable(alert.pk, actor=actor, operable_qs=operable_qs)
        locked.handlers = normalize_assign_handlers(handlers, locked.organizations)
        locked.save(update_fields=["handlers", "updated_at"])
        _write_lifecycle_event(locked, action=Event.Action.REASSIGNED, actor=actor)
        _schedule_assign_notification(locked, action="reassigned")
    logger.info("event=alert_reassigned alert_id=%s handler_count=%s", alert.pk, len(locked.handlers))
    return Alert.objects.get(pk=alert.pk)
