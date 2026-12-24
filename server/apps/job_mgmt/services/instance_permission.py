"""作业实例数据权限：目录键与 AuthViewSet.get_has_permission 对齐。"""

from apps.core.utils.permission_utils import get_instance_permission_map, get_permission_rules, grant_team_ids
from apps.core.utils.platform_scope import bypasses_write_guard, has_unrestricted_org_scope
from apps.core.utils.user_group import normalize_user_group_ids
from apps.core.utils.viewset_utils import AuthViewSet


class JobPermissionProbe(AuthViewSet):
    """给服务层复用实例规则判断。"""

    ORGANIZATION_FIELD = "team"
    permission_key = ""


def job_instance_allowed(user, current_team, permission_key, instance, *, operate, include_children=False):
    """判断用户对指定目录键下的实例是否具备 View 或 Operate。"""
    if user is None or current_team is None or instance is None:
        return False
    if operate and bypasses_write_guard(user, "job"):
        return True
    if not operate and has_unrestricted_org_scope(user, "job"):
        return True
    probe = JobPermissionProbe()
    probe.permission_key = permission_key
    return probe.get_has_permission(user, instance, current_team, is_check=not operate, include_children=include_children)


def load_actor_user(actor):
    from apps.system_mgmt.models import User
    from apps.system_mgmt.services.user_access import is_account_expired

    user = User.objects.filter(username=actor["user"], domain=actor["domain"], disabled=False).first()
    if user is None or is_account_expired(user):
        return None
    user.group_list = normalize_user_group_ids(user.group_list)
    return user


def actor_instance_allowed(actor, permission_key, instance, *, operate):
    """OpsPilot 入口：账号存在时按目录键校验实例规则；账号缺失时拒绝。"""
    user = load_actor_user(actor)
    if user is None:
        return False
    return job_instance_allowed(user, actor["team"], permission_key, instance, operate=operate)


def filter_actor_queryset(queryset, actor, permission_key):
    """OpsPilot 列表按目录键收缩；无账号时返回空集。"""
    user = load_actor_user(actor)
    if user is None:
        return queryset.none()
    if has_unrestricted_org_scope(user, "job"):
        return queryset
    team = actor["team"]
    rules = get_permission_rules(user, team, "job_mgmt", permission_key)
    if not isinstance(rules, dict):
        return queryset.none()
    if team in grant_team_ids(rules.get("team"), "View"):
        return queryset
    return queryset.filter(pk__in=get_instance_permission_map(rules))


def filter_manual_execution_results(results, denied_target_ids):
    """手工目标执行结果去掉当前用户无权查看的目标；目标已删除时保留历史结果。"""
    denied = {str(target_id) for target_id in denied_target_ids}
    filtered = []
    for item in results or []:
        if not isinstance(item, dict):
            continue
        key = str(item.get("target_key") or item.get("target_id") or "")
        if key:
            if key not in denied:
                filtered.append(item)
            continue
        if not denied:
            filtered.append(item)
    return filtered
