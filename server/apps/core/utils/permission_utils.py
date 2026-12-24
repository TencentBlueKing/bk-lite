from django.db.models import Q

from apps.core.constants import DEFAULT_PERMISSION
from apps.core.logger import nats_logger as logger
from apps.core.utils.permission_cache import get_cached_permission_rules, get_user_permission_version, set_cached_permission_rules
from apps.core.utils.request_stages import note_auth, stage
from apps.rpc.system_mgmt import SystemMgmt

_PERMISSION_RPC_FAILED = "event=permission_rpc_failed username=%s domain=%s team=%s app=%s permission_key=%s failed_stage=%s error_type=%s"


def _log_permission_rpc_failure(exc, *, user, current_team, app_name, permission_key, failed_stage):
    logger.exception(
        _PERMISSION_RPC_FAILED,
        user.username,
        user.domain,
        current_team,
        app_name,
        permission_key,
        failed_stage,
        type(exc).__name__,
    )


def get_permission_rules(user, current_team, app_name, permission_key, include_children=False):
    """获取某app某类权限的某个对象的规则"""
    with stage("auth"):
        return _get_permission_rules(user, current_team, app_name, permission_key, include_children)


def _get_permission_rules(user, current_team, app_name, permission_key, include_children=False):
    rpc_params = None
    for _attempt in range(2):
        permission_version = get_user_permission_version(user.username, user.domain)
        cached = get_cached_permission_rules(
            username=user.username,
            domain=user.domain,
            current_team=int(current_team),
            app_name=app_name,
            permission_key=permission_key,
            include_children=include_children,
            permission_version=permission_version,
        )
        if cached is not None:
            note_auth(hit=True)
            return cached
        note_auth(hit=False)

        try:
            if rpc_params is None:
                rpc_params = set_rules_module_params(app_name, permission_key)
            app, child_module, client, module = rpc_params
            permission_data = client.get_user_rules_by_app(
                int(current_team),
                user.username,
                app,
                module,
                child_module,
                user.domain,
                include_children,
            )
            if set_cached_permission_rules(
                username=user.username,
                domain=user.domain,
                current_team=int(current_team),
                app_name=app_name,
                permission_key=permission_key,
                permission_data=permission_data,
                include_children=include_children,
                permission_version=permission_version,
            ):
                return permission_data
        except Exception as exc:
            _log_permission_rpc_failure(
                exc,
                user=user,
                current_team=current_team,
                app_name=app_name,
                permission_key=permission_key,
                failed_stage="get_user_rules_by_app",
            )
            return {}
    return {}


def set_rules_module_params(app_name, permission_key):
    app_name_map = {
        "system_mgmt": "system-manager",
        "node_mgmt": "node",
        "console_mgmt": "ops-console",
        "mlops": "mlops",
        "operation_analysis": "ops-analysis",
        "job_mgmt": "job",
        "patch_mgmt": "patch",
    }
    client = SystemMgmt(is_local_client=True)
    app_name = app_name_map.get(app_name, app_name)
    module = permission_key
    child_module = ""
    if "." in permission_key:
        module, child_module = permission_key.split(".")
    return app_name, child_module, client, module


def get_permissions_rules(user, current_team, app_name, permission_key, include_children=False):
    """获取某app某类权限规则"""
    with stage("auth"):
        return _get_permissions_rules(user, current_team, app_name, permission_key, include_children)


def _get_permissions_rules(user, current_team, app_name, permission_key, include_children=False):
    cache_app_name = app_name
    app_name_map = {
        "system_mgmt": "system-manager",
        "node_mgmt": "node",
        "console_mgmt": "ops-console",
        "mlops": "mlops",
        "operation_analysis": "ops-analysis",
        "job_mgmt": "job",
        "patch_mgmt": "patch",
    }
    app_name = app_name_map.get(app_name, app_name)
    module = permission_key
    client = None
    for _attempt in range(2):
        permission_version = None
        try:
            permission_version = get_user_permission_version(user.username, user.domain)
            cached = get_cached_permission_rules(
                username=user.username,
                domain=user.domain,
                current_team=int(current_team),
                app_name=cache_app_name,
                permission_key=permission_key,
                include_children=include_children,
                permission_version=permission_version,
                query_scope="module",
            )
        except Exception:
            logger.exception("Failed to read module permission cache")
            cached = None
        if cached is not None:
            note_auth(hit=True)
            return cached
        note_auth(hit=False)

        try:
            if client is None:
                client = SystemMgmt(is_local_client=True)
            permission_data = client.get_user_rules_by_module(
                int(current_team),
                user.username,
                app_name,
                module,
                user.domain,
                include_children,
            )
        except Exception as exc:
            _log_permission_rpc_failure(
                exc,
                user=user,
                current_team=current_team,
                app_name=cache_app_name,
                permission_key=permission_key,
                failed_stage="get_user_rules_by_module",
            )
            return {}

        if permission_version is None:
            return permission_data
        try:
            if set_cached_permission_rules(
                username=user.username,
                domain=user.domain,
                current_team=int(current_team),
                app_name=cache_app_name,
                permission_key=permission_key,
                permission_data=permission_data,
                include_children=include_children,
                permission_version=permission_version,
                query_scope="module",
            ):
                return permission_data
        except Exception:
            logger.exception("Failed to write module permission cache")
            return permission_data
    return {}


def _grant_permissions(value):
    if isinstance(value, (list, tuple)) and value:
        return [item for item in value if item]
    return list(DEFAULT_PERMISSION)


def iter_grant_teams(team):
    """Yield (org_id, permissions) from a grant team list.

    An object carries its own permission. A bare org id still means full
    permission, which is the previous grant shape.
    """
    if not isinstance(team, list):
        return
    for item in team:
        if isinstance(item, dict):
            raw_id = item.get("id")
            permissions = _grant_permissions(item.get("permission"))
        else:
            raw_id = item
            permissions = list(DEFAULT_PERMISSION)
        try:
            org_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        yield org_id, permissions


def grant_allows(permissions, required):
    if required == "View":
        return "View" in permissions or "Operate" in permissions
    return required in permissions


def grant_team_ids(team, required=None):
    ids = []
    seen = set()
    for org_id, permissions in iter_grant_teams(team):
        if required and not grant_allows(permissions, required):
            continue
        if org_id in seen:
            continue
        seen.add(org_id)
        ids.append(org_id)
    return ids


def grant_team_permissions(team, org_ids):
    wanted = set()
    for value in org_ids or []:
        try:
            wanted.add(int(value))
        except (TypeError, ValueError):
            continue
    merged = []
    for org_id, permissions in iter_grant_teams(team):
        if org_id not in wanted:
            continue
        for item in permissions:
            if item not in merged:
                merged.append(item)
    return merged


def union_grant_permissions(*permission_lists):
    merged = []
    for permissions in permission_lists:
        for item in permissions or []:
            if item and item not in merged:
                merged.append(item)
    ordered = [name for name in DEFAULT_PERMISSION if name in merged]
    extras = [name for name in merged if name not in ordered]
    return ordered + extras


def permission_for_listed_instance(permission, instance_id, org_ids, instance_permission_map=None):
    permission = permission if isinstance(permission, dict) else {}
    if instance_permission_map is None:
        instance_permission_map = {
            item["id"]: item.get("permission") or list(DEFAULT_PERMISSION)
            for item in permission.get("instance", [])
            if isinstance(item, dict) and "id" in item
        }
    named = None
    if instance_id in instance_permission_map:
        named = instance_permission_map[instance_id]
    else:
        text_id = str(instance_id)
        if text_id in instance_permission_map:
            named = instance_permission_map[text_id]
    granted = grant_team_permissions(permission.get("team", []), org_ids or [])
    if named is not None:
        named_permissions = list(named or DEFAULT_PERMISSION)
        return union_grant_permissions(granted, named_permissions) or named_permissions
    return granted or list(DEFAULT_PERMISSION)


def permission_with_team_operation(permission, required):
    if not isinstance(permission, dict):
        return permission
    filtered = dict(permission)
    filtered["team"] = [
        {"id": org_id, "permission": permissions}
        for org_id, permissions in iter_grant_teams(permission.get("team", []))
        if grant_allows(permissions, required)
    ]
    return filtered


def permission_filter(model, permission, team_key="teams__id__in", id_key="id__in"):
    """
    模型权限过滤（单对象查询）
    model: Django model to filter.
    permission: {
        "instance":[{"id": 1, permission: ["view", "Operate"]}],
        "team":[{"id": 1, "permission": ["View"]}]
    }
    """

    qs = model.objects.all()

    per_instance_ids = [i["id"] for i in permission.get("instance", [])]
    per_team_ids = grant_team_ids(permission.get("team", []), "View")

    if not per_instance_ids and not per_team_ids:
        return qs.none()

    # 实例权限过滤
    if per_team_ids and not per_instance_ids:
        qs = qs.filter(Q(**{team_key: per_team_ids}) | Q(**{id_key: per_instance_ids}))
    elif per_instance_ids and not per_team_ids:
        qs = qs.filter(**{id_key: per_instance_ids})
    else:
        qs = qs.filter(Q(**{team_key: per_team_ids}) | Q(**{id_key: per_instance_ids}))

    return qs


def delete_instance_rules(app_name, permission_key, instance_id, group_ids):
    app, child_module, client, module = set_rules_module_params(app_name, permission_key)
    result = client.delete_rules(group_ids, instance_id, app, module, child_module)
    return result


def _normalize_permission_ids(values):
    result = set()
    if not isinstance(values, list):
        return result

    for value in values:
        if isinstance(value, dict):
            value = value.get("id")
        if value is None:
            continue
        result.add(value)
        result.add(str(value))

    return result


def _normalize_instance_permissions(values):
    permission_map = {}
    if not isinstance(values, list):
        return permission_map

    for value in values:
        if not isinstance(value, dict) or "id" not in value:
            continue
        instance_id = str(value["id"])
        current_permissions = permission_map.get(instance_id, [])
        next_permissions = value.get("permission") or DEFAULT_PERMISSION
        merged_permissions = []
        for permission in list(current_permissions) + list(next_permissions):
            if permission not in merged_permissions:
                merged_permissions.append(permission)
        permission_map[instance_id] = merged_permissions or DEFAULT_PERMISSION

    return permission_map


def get_instance_permission_map(permission):
    """从权限规则中提取实例权限映射，并合并重复实例权限。"""
    if not isinstance(permission, dict):
        return {}
    return _normalize_instance_permissions(permission.get("instance", []))


def get_instance_permissions(object_type_id, instance_id, teams, permissions, cur_team):
    """返回实例具备的权限列表，无权限时返回空列表。"""
    teams = {team for team in teams if team is not None}

    admin_permissions = grant_team_permissions(permissions.get("all", {}).get("team", []), teams)
    if admin_permissions:
        return admin_permissions

    permission = permissions.get(str(object_type_id))
    if not permission:
        return DEFAULT_PERMISSION if teams & set(cur_team) else []

    instance_permissions = get_instance_permission_map(permission)
    normalized_instance_id = str(instance_id)
    named = instance_permissions.get(normalized_instance_id)
    team_permissions = grant_team_permissions(permission.get("team", []), teams)
    if named is not None:
        return union_grant_permissions(team_permissions, named) or list(named)
    if team_permissions:
        return team_permissions

    return []


def check_instance_permission(object_type_id, instance_id, teams, permissions, cur_team):
    """
    通用实例权限检查逻辑

    Args:
        object_type_id: 对象类型ID（如monitor_object_id, collect_type_id）
        instance_id: 实例ID（如策略ID、监控实例ID）
        teams: 实例关联的团队集合
        permissions: 权限数据结构
        cur_team: 当前用户团队

    Returns:
        bool: 是否有权限

    Examples:
        # 监控模块使用
        has_permission = check_instance_permission(monitor_object_id, instance_id, teams, permissions, cur_team)

        # 日志模块使用
        has_permission = check_instance_permission(collect_type_id, policy_id, teams, permissions, cur_team)
    """
    return bool(get_instance_permissions(object_type_id, instance_id, teams, permissions, cur_team))


def filter_instances_with_permissions(instances_result, policy_permissions, current_teams):
    """
    过滤实例并返回权限映射

    Args:
        instances_result: 实例列表，格式: [{'instance_id': 'xxx', 'organizations': [1,2], 'collect_type_id': 1}]
        policy_permissions: 权限数据结构
        current_teams: 当前用户团队列表

    Returns:
        dict: {instance_id: [permissions]} 格式的权限映射
    """
    result = {}
    current_teams_set = set(current_teams)

    for item in instances_result:
        collect_type_id_str = str(item["collect_type_id"])
        instance_id = item["instance_id"]
        organizations_set = set(item["organizations"])

        permissions = get_instance_permissions(
            collect_type_id_str,
            instance_id,
            organizations_set,
            policy_permissions,
            current_teams_set,
        )
        if permissions:
            result[instance_id] = permissions

    return result
