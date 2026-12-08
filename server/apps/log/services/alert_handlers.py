"""日志告警认领 / 分派，与处理人名单同一事务写认领 / 分派事件。"""

import uuid

from django.db import transaction
from django.utils import timezone

from apps.core.logger import log_logger as logger
from apps.core.utils.viewset_utils import build_json_membership_query
from apps.log.constants.alert_policy import AlertConstants
from apps.log.models.policy import Alert, Event, Policy
from apps.log.services.alert_lifecycle_notify import LogAlertLifecycleNotifier
from apps.log.utils.user_display import format_user_identifiers
from apps.system_mgmt.models import User


class AlertHandlerConflict(Exception):
    """已有处理人或告警非活跃。"""


class AlertHandlerInvalid(Exception):
    """分派名单校验失败。"""


class AlertHandlerForbidden(Exception):
    """看不见或无操作权限。"""


def _is_int_identifier(value) -> bool:
    if isinstance(value, bool):
        return False
    return isinstance(value, int) or (isinstance(value, str) and value.isdigit())


def current_handler_identifier(actor) -> int | str:
    queryset = User.objects.filter(username=actor.username)
    domain = getattr(actor, "domain", None)
    if domain:
        matched = queryset.filter(domain=domain).first()
        if matched is not None:
            return matched.id
    matched = queryset.first()
    if matched is not None:
        return matched.id
    return actor.username


def is_my_alert_query(request) -> bool:
    query_params = getattr(request, "query_params", None)
    if query_params is not None:
        value = query_params.get("my_alert")
    else:
        value = request.GET.get("my_alert")
    return str(value or "").strip().lower() in {"1", "true", "yes"}


def _non_numeric_username(value) -> str | None:
    if isinstance(value, str) and value and not _is_int_identifier(value):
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


def _lookup_user(identifier) -> User | None:
    if identifier in (None, "") or isinstance(identifier, bool):
        return None
    if _is_int_identifier(identifier):
        user = User.objects.filter(id=int(identifier)).first()
        if user is not None:
            return user
    return User.objects.filter(username=str(identifier)).first()


def _user_in_organizations(user, organization_ids) -> bool:
    allowed = {int(item) for item in organization_ids or [] if item not in (None, "")}
    if not allowed:
        return False
    for item in user.group_list or []:
        group_id = item.get("id") if isinstance(item, dict) else item
        if group_id in (None, ""):
            continue
        try:
            if int(group_id) in allowed:
                return True
        except (TypeError, ValueError):
            continue
    return False


def _normalize_handlers(identifiers, organization_ids, *, allow_empty: bool, scope_label: str) -> list:
    if not identifiers:
        if allow_empty:
            return []
        raise AlertHandlerInvalid("至少指定一名处理人")
    resolved = []
    seen = set()
    for raw in identifiers:
        user = _lookup_user(raw)
        if user is None:
            raise AlertHandlerInvalid("处理人不存在")
        if user.disabled:
            raise AlertHandlerInvalid("处理人已禁用")
        if not _user_in_organizations(user, organization_ids):
            raise AlertHandlerInvalid(f"处理人不属于{scope_label}所属组织")
        if user.id in seen:
            continue
        seen.add(user.id)
        resolved.append(user.id)
    if not resolved:
        raise AlertHandlerInvalid("至少指定一名处理人")
    return resolved


def normalize_assign_handlers(identifiers, organization_ids) -> list:
    return _normalize_handlers(identifiers, organization_ids, allow_empty=False, scope_label="告警")


def normalize_policy_handlers(identifiers, organization_ids) -> list:
    return _normalize_handlers(identifiers, organization_ids, allow_empty=True, scope_label="策略")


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
        if _is_int_identifier(item):
            if int(item) in actor_ids:
                return True
            continue
        if str(item) in actor_names:
            return True
    return False


def _lock_alert(alert_id, *, operable_qs=None) -> Alert:
    try:
        locked = Alert.objects.select_for_update().get(pk=alert_id)
    except Alert.DoesNotExist as exc:
        raise AlertHandlerForbidden("没有操作该告警的权限") from exc
    if operable_qs is not None and not operable_qs.filter(pk=locked.pk).exists():
        raise AlertHandlerForbidden("没有操作该告警的权限")
    return locked


def _lock_assignable_alert(alert_id, *, operable_qs=None) -> Alert:
    locked = _lock_alert(alert_id, operable_qs=operable_qs)
    if locked.status != AlertConstants.STATUS_NEW:
        raise AlertHandlerConflict("只有空处理人的活跃告警可以认领或分派")
    if list(locked.handlers or []):
        raise AlertHandlerConflict("告警已有处理人")
    return locked


def _lock_reassignable_alert(alert_id, *, actor, operable_qs=None) -> Alert:
    locked = _lock_alert(alert_id, operable_qs=operable_qs)
    if locked.status != AlertConstants.STATUS_NEW:
        raise AlertHandlerConflict("只有活跃告警可以转派")
    if not list(locked.handlers or []):
        raise AlertHandlerConflict("告警没有处理人，请先认领或分派")
    if not _actor_in_handlers(locked.handlers, actor):
        raise AlertHandlerConflict("只有当前处理人可以把告警转派给其他人")
    return locked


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
        locked = _lock_assignable_alert(alert.pk, operable_qs=operable_qs)
        locked.handlers = [current_handler_identifier(actor)]
        locked.save(update_fields=["handlers", "updated_at"])
        _write_lifecycle_event(locked, action=Event.Action.CLAIMED, actor=actor)
    logger.info("event=alert_claimed alert_id=%s", alert.pk)
    return Alert.objects.get(pk=alert.pk)


def assign_alert(alert: Alert, *, handlers, actor, operable_qs=None) -> Alert:
    with transaction.atomic():
        locked = _lock_assignable_alert(alert.pk, operable_qs=operable_qs)
        locked.handlers = normalize_assign_handlers(handlers, locked.organizations)
        locked.save(update_fields=["handlers", "updated_at"])
        _write_lifecycle_event(locked, action=Event.Action.ASSIGNED, actor=actor)
        _schedule_assign_notification(locked)
    logger.info("event=alert_assigned alert_id=%s handler_count=%s", alert.pk, len(locked.handlers))
    return Alert.objects.get(pk=alert.pk)


def reassign_alert(alert: Alert, *, handlers, actor, operable_qs=None) -> Alert:
    with transaction.atomic():
        locked = _lock_reassignable_alert(alert.pk, actor=actor, operable_qs=operable_qs)
        locked.handlers = normalize_assign_handlers(handlers, locked.organizations)
        locked.save(update_fields=["handlers", "updated_at"])
        _write_lifecycle_event(locked, action=Event.Action.REASSIGNED, actor=actor)
        _schedule_assign_notification(locked, action="reassigned")
    logger.info("event=alert_reassigned alert_id=%s handler_count=%s", alert.pk, len(locked.handlers))
    return Alert.objects.get(pk=alert.pk)
