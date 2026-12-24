from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.db.models import Q, QuerySet

from apps.core.constants import DEFAULT_PERMISSION
from apps.core.utils.permission_utils import (
    get_instance_permission_map,
    get_permission_rules,
    grant_team_ids,
    grant_team_permissions,
    union_grant_permissions,
)
from apps.core.utils.platform_scope import has_unrestricted_org_scope, is_readonly_scope
from apps.core.utils.viewset_utils import AuthViewSet, build_json_membership_query

APP_NAME = "workflow"
PERMISSION_KEY = "workflow"
_CACHE_ATTRIBUTE = "_workflow_permission_scope"


def _normalized_ids(values) -> set[str]:
    result = set()
    for value in values or []:
        if isinstance(value, dict):
            value = value.get("id")
        if value not in (None, ""):
            result.add(str(value))
    return result


@dataclass(frozen=True)
class WorkflowPermissionScope:
    organization_ids: set[str]
    team_rule_ids: set[str]
    operate_team_rule_ids: set[str]
    team_grants: list
    instance_permissions: dict[str, list[str]]


def _scope_for_user(user, current_team: int, *, include_children: bool = False) -> WorkflowPermissionScope:
    organization_ids = {str(current_team)}
    if include_children:
        if has_unrestricted_org_scope(user, APP_NAME):
            from apps.system_mgmt.utils.group_utils import GroupUtils

            child_ids = GroupUtils.get_group_with_descendants(current_team)
        else:
            child_ids = AuthViewSet.extract_child_group_ids(
                getattr(user, "group_tree", []),
                current_team,
            )
        organization_ids.update(_normalized_ids(child_ids))

    rules = get_permission_rules(
        user,
        current_team,
        APP_NAME,
        PERMISSION_KEY,
        include_children,
    )
    if not isinstance(rules, dict):
        rules = {}
    team_grants = rules.get("team") or []
    return WorkflowPermissionScope(
        organization_ids=organization_ids,
        team_rule_ids={str(team_id) for team_id in grant_team_ids(team_grants, "View")},
        operate_team_rule_ids={str(team_id) for team_id in grant_team_ids(team_grants, "Operate")},
        team_grants=team_grants if isinstance(team_grants, list) else [],
        instance_permissions=get_instance_permission_map(rules),
    )


def _scope(request, current_team: int) -> WorkflowPermissionScope:
    cached = getattr(request, _CACHE_ATTRIBUTE, None)
    if cached is not None and cached[0] == current_team:
        return cached[1]

    include_children = request.COOKIES.get("include_children", "0") == "1"
    scope = _scope_for_user(request.user, current_team, include_children=include_children)
    setattr(request, _CACHE_ATTRIBUTE, (current_team, scope))
    return scope


def _permissions_from_scope(scope: WorkflowPermissionScope, workflow, user=None) -> list[str]:
    workflow_teams = _normalized_ids(getattr(workflow, "team", []))
    if not (workflow_teams & scope.organization_ids):
        return []
    team_permissions = []
    if workflow_teams & scope.team_rule_ids:
        team_permissions = grant_team_permissions(scope.team_grants, workflow_teams) or list(DEFAULT_PERMISSION)
    named = scope.instance_permissions.get(str(workflow.pk))
    if named is not None:
        permissions = union_grant_permissions(team_permissions, named) or list(named)
    else:
        permissions = team_permissions
    if is_readonly_scope(user, APP_NAME):
        return [item for item in permissions if item != "Operate"]
    return permissions


def filter_workflow_queryset(
    request,
    queryset: QuerySet,
    current_team: int,
    *,
    require_operate: bool = False,
) -> QuerySet:
    """Apply organization and workflow-instance data scope, failing closed."""

    if getattr(request.user, "is_superuser", False):
        return queryset.filter(build_json_membership_query(queryset, "team", [current_team]))
    if require_operate and is_readonly_scope(request.user, APP_NAME):
        return queryset.none()

    scope = _scope(request, current_team)
    organization_query = build_json_membership_query(queryset, "team", scope.organization_ids)

    permitted_instances = [
        instance_id
        for instance_id, permissions in scope.instance_permissions.items()
        if ("Operate" if require_operate else "View") in permissions or (not require_operate and "Operate" in permissions)
    ]
    permission_query = Q(pk__in=permitted_instances)
    team_ids = scope.operate_team_rule_ids if require_operate else scope.team_rule_ids
    if team_ids:
        permission_query |= build_json_membership_query(queryset, "team", team_ids)
    return queryset.filter(organization_query & permission_query)


def workflow_permissions(request, workflow, current_team: int | None = None) -> list[str]:
    if request is None:
        return []
    if getattr(request.user, "is_superuser", False):
        return list(DEFAULT_PERMISSION)
    if current_team is None:
        try:
            current_team = int(request.COOKIES.get("current_team"))
        except (TypeError, ValueError):
            return []
    return _permissions_from_scope(_scope(request, current_team), workflow, request.user)


def resolve_permission_actor(*, username: str, domain: str):
    """Resolve a permission actor for shared REST/OpenAPI instance checks."""

    user = get_user_model().objects.filter(username=username, domain=domain).first()
    if user is not None:
        return user
    return SimpleNamespace(username=username, domain=domain, is_superuser=False, group_tree=[])


def actor_can_access_workflow(
    *,
    username: str,
    domain: str,
    current_team: int,
    workflow,
    require_operate: bool = False,
    include_children: bool = False,
) -> bool:
    """Shared instance-scope gate used by REST-equivalent OpenAPI entrypoints."""

    user = resolve_permission_actor(username=username, domain=domain)
    return user_can_access_workflow(
        user, current_team=current_team, workflow=workflow, require_operate=require_operate, include_children=include_children
    )


def user_can_access_workflow(user, *, current_team: int, workflow, require_operate: bool = False, include_children: bool = False) -> bool:
    if getattr(user, "is_superuser", False):
        workflow_teams = {int(item) for item in (getattr(workflow, "team", []) or []) if str(item).isdigit() or isinstance(item, int)}
        return int(current_team) in workflow_teams

    permissions = _permissions_from_scope(
        _scope_for_user(user, int(current_team), include_children=include_children),
        workflow,
        user,
    )
    needed = "Operate" if require_operate else "View"
    return needed in permissions or (not require_operate and "Operate" in permissions)
