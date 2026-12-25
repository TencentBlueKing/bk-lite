"""监控、日志和 APM 告警的处理人解析、组织校验和加锁规则。"""

from collections.abc import Callable
from dataclasses import dataclass

from django.db.models import Model

from apps.core.utils.user_lookup import find_user, is_int_identifier, resolve_actor_user_id
from apps.core.utils.viewset_utils import build_json_membership_query


class AlertHandlerConflict(Exception):
    """已有处理人或告警非活跃。"""


class AlertHandlerInvalid(Exception):
    """分派名单校验失败。"""


class AlertHandlerForbidden(Exception):
    """看不见或无操作权限。"""


def is_my_alert_query(request) -> bool:
    query_params = getattr(request, "query_params", None)
    if query_params is not None:
        value = query_params.get("my_alert")
    else:
        value = request.GET.get("my_alert")
    return str(value or "").strip().lower() in {"1", "true", "yes"}


def handler_match_values(actor) -> list:
    values = []
    identifier = resolve_actor_user_id(actor)
    if identifier not in (None, ""):
        values.append(identifier)
    username = getattr(actor, "username", None)
    if username and username not in values:
        values.append(username)
    return values


def filter_my_handler_alerts(queryset, actor):
    return queryset.filter(build_json_membership_query(queryset, "handlers", handler_match_values(actor)))


def ensure_manual_close_allowed(handlers, actor) -> None:
    if list(handlers or []) and not actor_in_handlers(handlers, actor):
        raise AlertHandlerConflict("只有当前处理人可以关闭该告警")


def actor_in_handlers(handlers, actor) -> bool:
    allowed = set()
    for item in handlers or []:
        if item in (None, ""):
            continue
        allowed.add(item)
        allowed.add(str(item))
        if is_int_identifier(item):
            allowed.add(int(item))
    for value in handler_match_values(actor):
        if value in allowed or str(value) in allowed:
            return True
        if is_int_identifier(value) and int(value) in allowed:
            return True
    return False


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
        user = find_user(raw)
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


@dataclass(frozen=True)
class AlertHandlerLocks:
    """调用方在业务事务内加锁，并提供本模块的处理人身份匹配规则。"""

    model: type[Model]
    active_status: str
    actor_in_handlers: Callable[[list, object], bool]

    def _lock(self, alert_id, operable_qs):
        try:
            locked = self.model.objects.select_for_update().get(pk=alert_id)
        except self.model.DoesNotExist as exc:
            raise AlertHandlerForbidden("没有操作该告警的权限") from exc
        if operable_qs is not None and not operable_qs.filter(pk=locked.pk).exists():
            raise AlertHandlerForbidden("没有操作该告警的权限")
        return locked

    def assignable(self, alert_id, *, operable_qs):
        locked = self._lock(alert_id, operable_qs)
        if locked.status != self.active_status:
            raise AlertHandlerConflict("只有空处理人的活跃告警可以认领或分派")
        if list(locked.handlers or []):
            raise AlertHandlerConflict("告警已有处理人")
        return locked

    def reassignable(self, alert_id, *, actor, operable_qs):
        locked = self._lock(alert_id, operable_qs)
        if locked.status != self.active_status:
            raise AlertHandlerConflict("只有活跃告警可以转派")
        if not list(locked.handlers or []):
            raise AlertHandlerConflict("告警没有处理人，请先认领或分派")
        if not self.actor_in_handlers(locked.handlers, actor):
            raise AlertHandlerConflict("只有当前处理人可以把告警转派给其他人")
        return locked
