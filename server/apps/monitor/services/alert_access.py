"""告警可见性：组织在生成时快照，与策略当前组织权限解耦。"""

from django.db.models import Q

from apps.core.constants import DEFAULT_PERMISSION
from apps.core.utils.current_team_scope import resolve_current_team_data_scope
from apps.core.utils.permission_utils import get_instance_permissions, get_permissions_rules
from apps.core.utils.permission_utils import grant_team_ids
from apps.core.utils.viewset_utils import build_json_membership_query
from apps.monitor.constants.permission import PermissionConstants
from apps.monitor.models.monitor_policy import MonitorAlert, MonitorPolicy


def snapshot_policy_organization_ids(policy) -> list[int]:
    related = getattr(policy, "policyorganization_set", None)
    ids = []
    if related is not None:
        ids = [int(value) for value in related.values_list("organization", flat=True)]
    if ids:
        return sorted(set(ids))
    extra = getattr(policy, "organizations", None) or []
    return sorted({int(value) for value in extra if value not in (None, "")})


def filter_alerts_by_organizations(queryset, organization_ids, *, field_name="organizations"):
    return queryset.filter(build_json_membership_query(queryset, field_name, organization_ids))


def orphaned_monitor_policy_q():
    return ~Q(policy_id__in=MonitorPolicy.objects.values("id"))


def instance_permission_alert_q(permissions_data, organization_ids, *, require_operate=False):
    """在组织快照已过滤的前提下，叠加对象级策略权限；策略已删除的告警仍可见。"""
    if not isinstance(permissions_data, dict) or not permissions_data:
        return Q(pk__in=[])

    scope_ids = {int(value) for value in organization_ids or [] if value not in (None, "")}
    admin_teams = set(grant_team_ids((permissions_data.get("all") or {}).get("team", []), "Operate" if require_operate else "View"))
    if admin_teams & scope_ids:
        return Q()

    granted_policy_ids = []
    team_level_object_ids = []
    for object_type_id, permission in permissions_data.items():
        if object_type_id == "all" or not isinstance(permission, dict):
            continue
        team_perm = set(grant_team_ids(permission.get("team") or [], "Operate" if require_operate else "View"))
        if team_perm & scope_ids:
            try:
                team_level_object_ids.append(int(object_type_id))
            except (TypeError, ValueError):
                pass
        for instance in permission.get("instance") or []:
            if not isinstance(instance, dict):
                continue
            perms = instance.get("permission") or DEFAULT_PERMISSION
            if require_operate and "Operate" not in perms:
                continue
            if not perms:
                continue
            instance_id = instance.get("id")
            if instance_id in (None, ""):
                continue
            granted_policy_ids.append(instance_id)

    query = Q(policy_id__in=granted_policy_ids)
    if team_level_object_ids:
        query |= Q(policy_id__in=MonitorPolicy.objects.filter(monitor_object_id__in=team_level_object_ids).values("id"))
    return query | orphaned_monitor_policy_q()


def visible_monitor_alerts(queryset, *, organization_ids, is_superuser, permissions_data=None, require_operate=False):
    queryset = filter_alerts_by_organizations(queryset, organization_ids)
    if is_superuser:
        return queryset
    return queryset.filter(
        instance_permission_alert_q(
            permissions_data,
            organization_ids,
            require_operate=require_operate,
        )
    ).distinct()


def accessible_monitor_policies(request, *, scope=None, require_operate=False):
    """策略按当前组织归属与对象权限求交集。"""
    scope = scope if scope is not None else resolve_current_team_data_scope(request)
    policy_qs = (
        MonitorPolicy.objects.filter(policyorganization__organization__in=list(scope.data_team_ids))
        .select_related("monitor_object")
        .prefetch_related("policyorganization_set")
        .distinct()
    )
    if request.user.is_superuser:
        return policy_qs

    permissions_result = get_permissions_rules(
        request.user,
        scope.current_team,
        "monitor",
        PermissionConstants.POLICY_MODULE,
        include_children=scope.include_children,
    )
    if not isinstance(permissions_result, dict):
        return policy_qs.none()
    policy_permissions = permissions_result.get("data", {})
    cur_team = permissions_result.get("team", [])
    if not isinstance(policy_permissions, dict) or not isinstance(cur_team, list):
        return policy_qs.none()

    if "all" not in policy_permissions:
        known_object_type_ids = [int(key) for key in policy_permissions if str(key).isdigit()]
        policy_qs = policy_qs.filter(monitor_object_id__in=known_object_type_ids)

    accessible_policy_ids = []
    for policy in policy_qs:
        teams = {org.organization for org in policy.policyorganization_set.all()}
        permissions = get_instance_permissions(
            str(policy.monitor_object_id), policy.id, teams, policy_permissions, cur_team
        )
        if permissions and (not require_operate or "Operate" in permissions):
            accessible_policy_ids.append(policy.id)
    return policy_qs.filter(id__in=accessible_policy_ids)


def visible_monitor_alerts_for_request(request, *, scope=None, require_operate=False):
    """告警按生成时组织快照与对象权限求交集。"""
    scope = scope if scope is not None else resolve_current_team_data_scope(request)
    permissions_data = None
    if not request.user.is_superuser:
        permissions_result = get_permissions_rules(
            request.user,
            scope.current_team,
            "monitor",
            PermissionConstants.POLICY_MODULE,
            include_children=scope.include_children,
        )
        permissions_data = permissions_result.get("data") if isinstance(permissions_result, dict) else None
    return visible_monitor_alerts(
        MonitorAlert.objects.all(),
        organization_ids=list(scope.data_team_ids),
        is_superuser=request.user.is_superuser,
        permissions_data=permissions_data,
        require_operate=require_operate,
    )
