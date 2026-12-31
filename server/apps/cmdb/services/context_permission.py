"""CMDB 跨模块身份与团队授权，沿用消息入口的角色判定。"""

from types import SimpleNamespace

from apps.base.models import User as AuthUser
from apps.cmdb.constants.constants import APP_NAME, PERMISSION_INSTANCES, PERMISSION_MODEL
from apps.cmdb.utils.permission_util import CmdbRulesFormatUtil, InstanceCountPermission
from apps.core.utils.module_scope import effective_module_privilege
from apps.core.utils.permission_utils import get_permission_rules, get_permissions_rules
from apps.system_mgmt.models import User
from apps.system_mgmt.models.role import Role
from apps.system_mgmt.utils.group_utils import GroupUtils


def normalize_permission_user(user, domain=None):
    if hasattr(user, "username") and hasattr(user, "domain"):
        return user
    if isinstance(user, str) and user:
        return SimpleNamespace(username=user, domain=domain)
    return user


def get_authorized_team_ids(user_obj, current_team, include_children=False):
    user_group_ids = [group["id"] if isinstance(group, dict) else group for group in (user_obj.group_list or [])]

    role_ids = set(getattr(user_obj, "role_list", []) or [])
    if role_ids:
        role_names = {f"{role.app}--{role.name}" if role.app else role.name for role in Role.objects.filter(id__in=role_ids).only("name", "app")}
    else:
        role_names = set()

    if {"admin", "system-manager--admin"}.intersection(role_names):
        return GroupUtils.get_group_with_descendants(current_team) if include_children else [current_team]

    return GroupUtils.get_user_authorized_child_groups(
        user_group_list=user_group_ids,
        target_group_id=current_team,
        include_children=include_children,
    )


def authorized_teams_for_identity(user_obj, team, include_children=False):
    """按身份重查用户，不采用调用方传入的角色或组织列表。"""
    user_filters = {"username": user_obj.username}
    if getattr(user_obj, "domain", None):
        user_filters["domain"] = user_obj.domain
    real_user = User.objects.filter(**user_filters).first()
    if not real_user:
        return None

    return get_authorized_team_ids(real_user, int(team), include_children=include_children)


def build_permission_map(user_info, model_id="", permission_type=PERMISSION_INSTANCES):
    user_info = user_info or {}
    team = user_info.get("team")
    user = user_info.get("user")
    domain = user_info.get("domain")
    include_children = user_info.get("include_children", False)

    if not user or team is None:
        return None

    user_obj = normalize_permission_user(user, domain=domain)
    current_team = int(team)
    authorized_team_ids = authorized_teams_for_identity(user_obj, current_team, include_children)
    if not authorized_team_ids:
        return None

    if permission_type == PERMISSION_MODEL:
        user_filters = {"username": user_obj.username}
        if getattr(user_obj, "domain", None):
            user_filters["domain"] = user_obj.domain
        real_user = User.objects.filter(**user_filters).first()
        if not real_user:
            return None
        permission_map = CmdbRulesFormatUtil.format_user_context_permissions(
            real_user,
            current_team,
            include_children,
            model_id,
            permission_type,
        )
        return permission_map or None

    permission_key = f"{permission_type}.{model_id}" if model_id else permission_type
    permission_rules = get_permission_rules(
        user=user_obj,
        current_team=current_team,
        app_name=APP_NAME,
        permission_key=permission_key,
        include_children=include_children,
    )
    if not isinstance(permission_rules, dict):
        permission_rules = {}

    permission_map = CmdbRulesFormatUtil.build_permission_rule_map(
        user_teams=authorized_team_ids,
        permission_rules=permission_rules,
        fallback_team_id=current_team,
    )

    return permission_map or None


def build_instance_count_permission(user_info):
    user_info = user_info or {}
    team = user_info.get("team")
    user = user_info.get("user")
    domain = user_info.get("domain")
    include_children = user_info.get("include_children", False)

    if not user or team is None:
        return None

    user_obj = normalize_permission_user(user, domain=domain)
    current_team = int(team)
    authorized_team_ids = authorized_teams_for_identity(user_obj, current_team, include_children)
    if not authorized_team_ids:
        return None

    shared_permissions_map = build_permission_map(user_info)
    if shared_permissions_map is None:
        return None

    auth_filters = {"username": user_obj.username}
    if getattr(user_obj, "domain", None):
        auth_filters["domain"] = user_obj.domain
    auth_user = AuthUser.objects.filter(**auth_filters).first()
    if auth_user and (getattr(auth_user, "is_superuser", False) or effective_module_privilege(auth_user, "cmdb")):
        return InstanceCountPermission(permissions_map=shared_permissions_map)

    payload = get_permissions_rules(
        user=user_obj,
        current_team=current_team,
        app_name=APP_NAME,
        permission_key=PERMISSION_INSTANCES,
        include_children=include_children,
    )
    return CmdbRulesFormatUtil.count_permission_from_module_payload(
        payload,
        user_teams=authorized_team_ids,
        fallback_team_id=current_team,
        shared_permissions_map=shared_permissions_map,
    )


def build_model_picker_permission_map(user_info):
    user_info = user_info or {}
    team = user_info.get("team")
    user = user_info.get("user")
    domain = user_info.get("domain")
    include_children = user_info.get("include_children", False)

    if not user or team is None:
        return None

    user_obj = normalize_permission_user(user, domain=domain)
    authorized_team_ids = authorized_teams_for_identity(user_obj, int(team), include_children)
    if not authorized_team_ids:
        return None
    return {int(team_id): {"permission_instances_map": {}, "inst_names": []} for team_id in authorized_team_ids}
