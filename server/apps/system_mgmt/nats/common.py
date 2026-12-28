# flake8: noqa
import base64
import io
import json
import os
import time
from datetime import timedelta

import jwt
import pyotp
import qrcode
from django.contrib.auth.hashers import check_password, make_password
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

import nats_client
from apps.core.constants import PASSWORD_CHANGED_TOKEN_MESSAGE, VERIFY_TOKEN_USER_NOT_FOUND_CODE, VERIFY_TOKEN_USER_NOT_FOUND_MESSAGE
from apps.core.logger import system_mgmt_logger as logger
from apps.core.utils.loader import LanguageLoader
from apps.core.utils.permission_cache import (
    clear_token_info_cache,
    clear_users_permission_cache,
    get_cached_token_info,
    get_user_permission_version,
    set_cached_token_info,
)
from apps.system_mgmt.guest_menus import CMDB_MENUS, MONITOR_MENUS, OPSPILOT_GUEST_MENUS
from apps.system_mgmt.models import (
    App,
    Channel,
    ChannelChoices,
    ErrorLog,
    Group,
    GroupDataRule,
    LoginModule,
    Menu,
    OperationLog,
    Role,
    User,
    UserRule,
)
from apps.system_mgmt.models.system_settings import SystemSettings
from apps.system_mgmt.otp_challenge import (
    RATE_LIMIT_MAX_ATTEMPTS,
    check_otp_login_account_rate_limit,
    check_rate_limit,
    create_challenge,
    invalidate_challenge,
    record_failed_attempt,
    reserve_otp_login_account_attempt,
    reset_otp_login_account_rate_limit,
    reset_rate_limit,
    verify_challenge,
)
from apps.system_mgmt.services.role_manage import RoleManage
from apps.system_mgmt.utils.bk_user_utils import get_bk_user_info
from apps.system_mgmt.utils.channel_utils import (
    send_by_custom_webhook,
    send_by_dingtalk_bot,
    send_by_feishu_bot,
    send_by_teams_bot,
    send_by_wecom_bot,
    send_email,
    send_email_to_user,
    send_nats_message,
    send_wechat,
)
from apps.core.utils.user_group import ancestor_ids, inherited_role_ids
from apps.system_mgmt.utils.group_utils import GroupUtils
from apps.system_mgmt.utils.password_validator import PasswordValidator
from apps.system_mgmt.utils.pwd_policy_cache import get_pwd_policy_settings as _get_pwd_policy_settings
from apps.system_mgmt.utils.token_blacklist import blacklist_token, is_blacklisted


def _collect_ancestor_group_ids(seed_ids):
    """
    从 seed_ids 出发，沿 parent_id 链向上收集所有祖先组 ID（含自身）。

    仅使用轻量级 values_list 查询（不加载角色关联），避免全表 prefetch。
    返回的集合可用于后续有针对性地加载完整 Group 对象。
    默认只投影活动组织；归档节点不进入祖先链。

    :param seed_ids: 起始组 ID 列表（通常为 user.group_list）
    :return: 包含 seed_ids 及其所有祖先的 ID set（仅活动组织）
    """
    if not seed_ids:
        return set()
    rows = GroupUtils.active_queryset().values_list("id", "parent_id", "allow_inherit_roles")
    return ancestor_ids(seed_ids, rows)


def get_user_all_roles(user):
    """
    获取用户的所有角色（个人角色 + 组角色，含完整继承链）

    继承规则：沿 parent_id 链向上追溯，只要父级 allow_inherit_roles=True，
    就收集该父级的角色并继续向上，直到某层 allow_inherit_roles=False 或到达根节点为止。

    :param user: User实例
    :return: 包含所有角色ID的列表
    """
    # 用户直接授权的角色
    personal_role_ids = set(user.role_list)

    group_role_ids = set()
    if user.group_list:
        # 先收集祖先组 ID（轻量查询），再按需加载完整对象（含角色关联）
        visible_ids = _collect_ancestor_group_ids(user.group_list)
        groups = GroupUtils.active_queryset(id__in=visible_ids).prefetch_related("roles")
        group_role_ids = inherited_role_ids(user.group_list, groups)

    # 合并去重
    return list(personal_role_ids | group_role_ids)


def _build_jwt_payload(user_id):
    """构建控制台登录 JWT。过期时间是 7 天硬上限，空闲另算。"""
    from apps.system_mgmt.utils.login_session import console_claims, remember_console_login

    claims = console_claims(user_id)
    remember_console_login(claims["jti"], claims["login_time"])
    return claims


def _verify_token(token):
    token = token.split("Basic ")[-1]
    secret_key = os.getenv("SECRET_KEY")
    algorithm = os.getenv("JWT_ALGORITHM", "HS256")
    user_info = jwt.decode(token, key=secret_key, algorithms=[algorithm], options={"verify_exp": False})
    # Render JWT 只能经 AuthMiddleware + Render Scope 白名单使用，不得作为
    # 普通登录 / api_exempt / NATS verify_token 凭证。
    if user_info.get("token_type") == "dashboard_report_render" or "render_execution_id" in user_info:
        raise Exception("Render token is not accepted as a login credential")
    time_now = int(time.time())

    # New-format token (with jti + exp): use PyJWT exp validation + blacklist check
    if "jti" in user_info and "exp" in user_info:
        # Re-decode with exp verification enabled
        jwt.decode(token, key=secret_key, algorithms=[algorithm])
        if is_blacklisted(user_info["jti"]):
            raise Exception("Token has been revoked")
    else:
        # Legacy token: fall back to login_time-based expiry check
        login_expired_time_set = SystemSettings.objects.filter(key="login_expired_time").first()
        login_expired_time = 3600 * 24
        if login_expired_time_set:
            login_expired_time = float(login_expired_time_set.value) * 3600
        if time_now - login_expired_time > user_info["login_time"]:
            raise Exception("Token is invalid")

    user = User.objects.filter(id=user_info["user_id"]).first()
    if not user or user.disabled:
        raise Exception(VERIFY_TOKEN_USER_NOT_FOUND_MESSAGE)
    # 改密会使此前签发的登录 JWT 失效。同一秒内改密后新签发的 token 仍有效。
    if user.password_last_modified:
        pwd_mod_ts = int(user.password_last_modified.timestamp())
        token_login_time = user_info.get("login_time")
        if token_login_time is not None and int(token_login_time) < pwd_mod_ts:
            raise Exception(PASSWORD_CHANGED_TOKEN_MESSAGE)
    from apps.system_mgmt.utils.login_session import reject_if_console_idle

    reject_if_console_idle(user_info, time_now)
    return user
