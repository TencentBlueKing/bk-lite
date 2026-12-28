"""运营分析数据权限：实例规则 ∪ 整组织授权，目录只做分组。"""

from django.db.models import Q
from rest_framework.exceptions import PermissionDenied

from apps.core.utils.permission_utils import get_permission_rules, grant_team_ids, grant_team_permissions, union_grant_permissions
from apps.core.utils.platform_scope import has_unrestricted_org_scope
from apps.core.utils.team_utils import get_current_team
from apps.core.utils.viewset_utils import AuthViewSet, build_json_membership_query
from apps.operation_analysis.services.canvas.registry import CANVAS_TYPE_REGISTRY
from apps.operation_analysis.services.user_messages import oa_message

APP_NAME = "operation_analysis"
DATASOURCE_PERMISSION_KEY = "datasource"


def _include_children(request) -> bool:
    cookies = getattr(request, "COOKIES", None) or {}
    return cookies.get("include_children", "0") == "1"


def current_team_id(request) -> int:
    return int(get_current_team(request))


def load_rules(user, current_team, permission_key, include_children=False):
    return get_permission_rules(user, current_team, APP_NAME, permission_key, include_children) or {}


def user_has_unrestricted_canvas_scope(request) -> bool:
    user = getattr(request, "user", None)
    if getattr(user, "is_superuser", False) or has_unrestricted_org_scope(user, "ops-analysis"):
        return True
    try:
        team_id = current_team_id(request)
    except (TypeError, ValueError):
        return False
    include_children = _include_children(request)
    for meta in CANVAS_TYPE_REGISTRY.values():
        rules = load_rules(user, team_id, meta.permission_key, include_children)
        if team_id not in set(grant_team_ids(rules.get("team", []), "View")):
            return False
    return True


def apply_instance_or_team_filter(queryset, rules, org_field="groups"):
    instance_ids = [item["id"] for item in rules.get("instance", []) if isinstance(item, dict) and "id" in item]
    team_ids = grant_team_ids(rules.get("team", []), "View")
    if not instance_ids and not team_ids:
        return queryset.none()
    permission_query = Q()
    if instance_ids:
        permission_query |= Q(id__in=instance_ids)
    if team_ids:
        permission_query |= build_json_membership_query(queryset, org_field, team_ids)
    return queryset.filter(permission_query)


def filter_canvas_queryset(request, queryset, permission_key):
    """组织范围内：内置画布保持既定可见，非内置按实例 ∪ 整组织授权收缩。"""
    user = getattr(request, "user", None)
    if getattr(user, "is_superuser", False):
        return queryset
    rules = load_rules(user, current_team_id(request), permission_key, _include_children(request))
    permitted = apply_instance_or_team_filter(queryset, rules)
    builtins = queryset.filter(is_build_in=True)
    return (permitted | builtins).distinct()


def filter_datasource_queryset(request, queryset):
    """数据源/连接管理列表：内置保持既定可见，非内置按数据源规则收缩。"""
    user = getattr(request, "user", None)
    if getattr(user, "is_superuser", False):
        return queryset
    rules = load_rules(user, current_team_id(request), DATASOURCE_PERMISSION_KEY, _include_children(request))
    permitted = apply_instance_or_team_filter(queryset, rules)
    builtins = queryset.filter(is_build_in=True) if hasattr(queryset.model, "is_build_in") else queryset.none()
    return (permitted | builtins).distinct()


class DatasourceDataPermissionMixin:
    """数据源详情：内置保持既定组织可见，不走数据规则收缩。"""

    def get_queryset_by_permission(self, request, queryset, permission_key=None):
        permitted = AuthViewSet.get_queryset_by_permission(self, request, queryset, permission_key)
        if not hasattr(queryset.model, "is_build_in"):
            return permitted
        _ct, _ic, _of, org_query = self.filter_by_group(queryset, request, request.user)
        builtins = queryset.filter(org_query, is_build_in=True)
        return (permitted | builtins).distinct()

    def get_has_permission(self, user, instance, current_team, is_list=False, is_check=False, include_children=False):
        if not is_list and getattr(instance, "is_build_in", False):
            org_field = getattr(self, "ORGANIZATION_FIELD", "groups")
            org_value = getattr(instance, org_field, []) or []
            try:
                team_id = int(current_team)
            except (TypeError, ValueError):
                return False
            return team_id in org_value or not org_value
        return AuthViewSet.get_has_permission(
            self,
            user,
            instance,
            current_team,
            is_list=is_list,
            is_check=is_check,
            include_children=include_children,
        )


def instance_permissions(request, instance, permission_key):
    if getattr(instance, "is_build_in", False):
        return ["View", "Operate"]
    user = getattr(request, "user", None)
    if getattr(user, "is_superuser", False) or has_unrestricted_org_scope(user, "ops-analysis"):
        return ["View", "Operate"]
    rules = load_rules(user, current_team_id(request), permission_key, _include_children(request))
    team_permissions = grant_team_permissions(rules.get("team", []), getattr(instance, "groups", None) or [])
    explicit = None
    for item in rules.get("instance", []) or []:
        if not isinstance(item, dict):
            continue
        try:
            if int(item["id"]) == int(instance.id):
                explicit = item.get("permission") or []
                break
        except (TypeError, ValueError, KeyError):
            continue
    if explicit is not None:
        return union_grant_permissions(team_permissions, explicit) or list(explicit)
    if team_permissions:
        return team_permissions
    return []


def user_can_operate_instance(request, instance, permission_key) -> bool:
    user = getattr(request, "user", None)
    if getattr(user, "is_superuser", False):
        return True
    if getattr(instance, "is_build_in", False):
        return False
    return "Operate" in instance_permissions(request, instance, permission_key)


def require_operate(request, instance, permission_key, message=None):
    if user_can_operate_instance(request, instance, permission_key):
        return
    raise PermissionDenied(message or oa_message("messages.canvas_edit_denied", "无权编辑该画布"))


def require_datasource_operate(request, instance):
    user = getattr(request, "user", None)
    if getattr(user, "is_superuser", False):
        return
    if getattr(instance, "is_build_in", False):
        raise PermissionDenied(oa_message("messages.datasource_access_denied", "无权访问当前数据源"))
    if "Operate" not in instance_permissions(request, instance, DATASOURCE_PERMISSION_KEY):
        raise PermissionDenied(oa_message("messages.datasource_access_denied", "无权访问当前数据源"))
