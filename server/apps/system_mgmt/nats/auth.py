# flake8: noqa
from django.db import InterfaceError, OperationalError

from apps.core.constants import PASSWORD_CHANGED_ERROR_CODE, PASSWORD_CHANGED_TOKEN_MESSAGE
from apps.core.utils.module_scope import module_apps_from_roles, overlay_module_permissions
from apps.core.utils.request_stages import note_auth, stage
from apps.system_mgmt.services.platform_roles import is_platform_admin, is_platform_auditor, view_permission_map
from apps.system_mgmt.services.user_access import is_account_expired, is_user_access_disabled

from .common import *  # noqa: F401,F403
from .common import _collect_ancestor_group_ids, _verify_token


def build_user_authorization_context(user):
    """Build the current authorization context without relying on a login token cache."""
    all_role_ids = get_user_all_roles(user)
    role_list = Role.objects.filter(id__in=all_role_ids)
    role_names = [f"{role.app}--{role.name}" if role.app else role.name for role in role_list]
    is_superuser = is_platform_admin(role_names)
    is_auditor = (not is_superuser) and is_platform_auditor(role_names)
    unrestricted_scope = is_superuser or is_auditor

    if unrestricted_scope:
        queryset = list(GroupUtils.active_queryset().prefetch_related("roles").order_by("id"))
        groups = [{"id": group.id, "name": group.name, "parent_id": group.parent_id, "is_builtin": group.is_builtin} for group in queryset]
    else:
        visible_ids = _collect_ancestor_group_ids(user.group_list)
        queryset = list(GroupUtils.active_queryset(id__in=visible_ids).prefetch_related("roles").order_by("id"))
        direct_group_ids = set(user.group_list)
        groups = [
            {"id": group.id, "name": group.name, "parent_id": group.parent_id, "is_builtin": group.is_builtin}
            for group in queryset
            if group.id in direct_group_ids
        ]

    group_tree = GroupUtils.build_group_tree(queryset, unrestricted_scope, [group["id"] for group in groups])
    admin_apps, auditor_apps = module_apps_from_roles(role_list)
    module_group_list = []
    module_group_tree = []
    if admin_apps or auditor_apps:
        full_queryset = list(GroupUtils.active_queryset().prefetch_related("roles").order_by("id"))
        module_group_list = [{"id": group.id, "name": group.name, "parent_id": group.parent_id} for group in full_queryset]
        module_group_tree = GroupUtils.build_group_tree(full_queryset, True, [group["id"] for group in module_group_list])
    permissions = {}
    if is_auditor:
        permissions = view_permission_map()
    elif not is_superuser:
        menu_ids = {menu_id for menu_list in role_list.values_list("menu_list", flat=True) for menu_id in menu_list}
        for app, name in Menu.objects.filter(id__in=menu_ids).values_list("app", "name"):
            permissions.setdefault(app, []).append(name)
        permissions = overlay_module_permissions(permissions, admin_apps, auditor_apps)

    return {
        "username": user.username,
        "display_name": user.display_name,
        "domain": user.domain,
        "email": user.email,
        "is_superuser": is_superuser,
        "is_auditor": is_auditor,
        "group_list": groups,
        "group_tree": group_tree,
        "roles": role_names,
        "role_ids": all_role_ids,
        "locale": user.locale,
        "permission": permissions,
        "timezone": user.timezone,
        "module_admin_apps": sorted(admin_apps),
        "module_auditor_apps": sorted(auditor_apps),
        "module_group_list": module_group_list,
        "module_group_tree": module_group_tree,
    }


@nats_client.register
def get_pilot_permission_by_token(token, bot_id, group_list):
    try:
        user = _verify_token(token)
    except Exception:
        return {"result": False}

    # 获取用户所有角色（个人角色 + 组角色）
    all_role_ids = get_user_all_roles(user)
    role_list = Role.objects.filter(id__in=all_role_ids)
    role_names = {f"{role.app}--{role.name}" if role.app else role.name for role in role_list}
    if {"admin", "system-manager--admin", "opspilot--admin"}.intersection(role_names):
        return {"result": True, "data": {"username": user.username}}
    real_groups = set(group_list).intersection(user.group_list)
    if not real_groups:
        return {"result": False}
    rules = UserRule.objects.filter(
        username=user.username,
        domain=user.domain,
        group_rule__app="opspilot",
        group_rule__group_id__in=list(real_groups),
    )
    if not rules:
        return {"result": True, "data": {"username": user.username}}
    for i in rules:
        rule_obj = i.group_rule.rules.get("bot")
        if rule_obj is None:
            return {"result": True, "data": {"username": user.username}}
        bot_ids = [u["id"] for u in rule_obj]
        if bot_id in bot_ids or 0 in bot_ids:
            return {"result": True, "data": {"username": user.username}}
    return {"result": False}


@nats_client.register
def verify_token(token):
    if not token:
        return {"result": False, "message": "Token is missing"}

    try:
        user = _verify_token(token)
    except (OperationalError, InterfaceError):
        # 数据库故障不是凭据失效，由 HTTP / RPC 边界处理服务异常。
        raise
    except Exception as e:
        error_message = str(e)
        return_data = {"result": False, "message": error_message}
        if error_message == VERIFY_TOKEN_USER_NOT_FOUND_MESSAGE:
            return_data["error_code"] = VERIFY_TOKEN_USER_NOT_FOUND_CODE
        elif error_message == PASSWORD_CHANGED_TOKEN_MESSAGE:
            return_data["error_code"] = PASSWORD_CHANGED_ERROR_CODE
        return return_data

    user_id = user.id
    for _attempt in range(2):
        identity = User.objects.filter(id=user_id).values("username", "domain").first()
        if identity is None:
            return {
                "result": False,
                "message": VERIFY_TOKEN_USER_NOT_FOUND_MESSAGE,
                "error_code": VERIFY_TOKEN_USER_NOT_FOUND_CODE,
            }
        permission_version = get_user_permission_version(identity["username"], identity["domain"])
        user = User.objects.filter(id=user_id).first()
        if user is None:
            return {
                "result": False,
                "message": VERIFY_TOKEN_USER_NOT_FOUND_MESSAGE,
                "error_code": VERIFY_TOKEN_USER_NOT_FOUND_CODE,
            }
        if (user.username, user.domain) != (identity["username"], identity["domain"]):
            continue
        if is_user_access_disabled(user):
            return {"result": False, "message": "User is disabled"}
        if is_account_expired(user):
            return {"result": False, "message": "Account has expired"}
        with stage("auth"):
            cached = get_cached_token_info(
                user.username,
                user.domain,
                permission_version=permission_version,
            )
            if cached is not None:
                note_auth(hit=True)
                return cached
            note_auth(hit=False)

            result = {"result": True, "data": build_user_authorization_context(user)}
            if set_cached_token_info(
                user.username,
                user.domain,
                result,
                permission_version=permission_version,
            ):
                return result

    return {"result": False, "message": "User permissions changed during token verification"}


@nats_client.register
def revoke_token(token):
    """撤销 token：将 jti 加入黑名单并清除用户验证缓存。"""
    if not token:
        return {"result": False, "message": "Token is missing"}

    try:
        token = token.split("Basic ")[-1]
        secret_key = os.getenv("SECRET_KEY")
        algorithm = os.getenv("JWT_ALGORITHM", "HS256")
        user_info = jwt.decode(token, key=secret_key, algorithms=[algorithm], options={"verify_exp": False})
    except Exception as e:
        return {"result": False, "message": f"Invalid token: {e}"}

    jti = user_info.get("jti")
    exp = user_info.get("exp")
    if not jti or not exp:
        return {"result": False, "message": "Token does not support revocation (missing jti/exp)"}

    blacklist_token(jti, exp)

    # Clear verify_token cache for this user
    user = User.objects.filter(id=user_info.get("user_id")).first()
    if user:
        clear_token_info_cache(user.username, user.domain)

    return {"result": True, "message": "Token revoked"}
