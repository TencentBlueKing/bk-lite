import os
import re
from typing import Any, Dict, List, Optional, Set

import pytz
from django.contrib.auth.backends import ModelBackend
from django.core.cache import cache
from django.core.exceptions import MultipleObjectsReturned, ObjectDoesNotExist
from django.db import IntegrityError, InterfaceError, OperationalError
from django.utils import timezone as django_timezone
from django.utils import translation

from apps.base.models import User, UserAPISecret
from apps.core.constants import VERIFY_TOKEN_USER_NOT_FOUND_CODE, VERIFY_TOKEN_USER_NOT_FOUND_MESSAGE
from apps.core.logger import logger
from apps.core.utils.custom_error import DoesNotExist
from apps.core.utils.permission_cache import API_TOKEN_PERMISSION_CACHE_PREFIX, get_user_permission_version, register_api_token_permission_cache_key
from apps.rpc.system_mgmt import SystemMgmt
from apps.system_mgmt.models import Menu, Role
from apps.system_mgmt.models import User as SystemUser
from apps.system_mgmt.services.platform_roles import is_platform_admin, is_platform_auditor, view_permission_map
from apps.system_mgmt.services.user_access import is_account_expired
from apps.system_mgmt.utils.group_utils import GroupUtils

# 常量定义
DEFAULT_LOCALE = "en"
CHINESE_LOCALE_MAPPING = {"zh-CN": "zh-Hans"}
COOKIE_CURRENT_TEAM = "current_team"
CLIENT_ID_ENV_KEY = "CLIENT_ID"


def _normalize_group_ids(group_ids) -> Set[int]:
    normalized: Set[int] = set()
    for group_id in group_ids or []:
        if isinstance(group_id, dict):
            group_id = group_id.get("id")
        if type(group_id) is int and group_id > 0:
            normalized.add(group_id)
        elif type(group_id) is str and re.fullmatch(r"[1-9][0-9]*", group_id):
            normalized.add(int(group_id))
    return normalized


def _collect_ancestor_group_ids(seed_ids: List) -> Set[int]:
    """
    从 seed_ids 出发，沿 parent_id 链向上收集所有祖先组 ID（含自身）。

    仅使用轻量级 values_list 查询（不加载角色关联），避免全表 prefetch。
    返回的集合可用于后续有针对性地加载完整 Group 对象。

    算法与 system_mgmt/nats_api.py 中的 _collect_ancestor_group_ids 保持一致。
    默认只投影活动组织；归档节点不进入祖先链。
    """
    if not seed_ids:
        return set()
    # 一次轻量查询：只取活动组织的 (id, parent_id, allow_inherit_roles)
    all_meta = {row[0]: (row[1], row[2]) for row in GroupUtils.active_queryset().values_list("id", "parent_id", "allow_inherit_roles")}
    result: Set[int] = set()
    stack = list(seed_ids)
    while stack:
        gid = stack.pop()
        if gid in result:
            continue
        meta = all_meta.get(gid)
        if not meta:
            continue
        result.add(gid)
        parent_id, _allow_inherit = meta
        if parent_id and parent_id not in result:
            stack.append(parent_id)
    return result


class APISecretAuthBackend(ModelBackend):
    """API密钥认证后端"""

    # 缓存配置：默认 600s，可通过 API_TOKEN_PERMISSION_CACHE_TTL 环境变量覆盖
    PERMISSION_CACHE_TTL = int(os.getenv("API_TOKEN_PERMISSION_CACHE_TTL", "600"))
    PERMISSION_CACHE_KEY_PREFIX = API_TOKEN_PERMISSION_CACHE_PREFIX

    def authenticate(self, request=None, username=None, password=None, api_token=None, **kwargs) -> Optional[User]:
        """使用API token进行用户认证"""
        if not api_token:
            return None

        user_secret = None
        try:
            user_secret = UserAPISecret.find_by_api_secret(api_token)
            if user_secret is None:
                return None
            user = User._default_manager.get(username=user_secret.username, domain=user_secret.domain)
            if not user.is_active:
                logger.warning(
                    "API token base user is inactive: %s@%s",
                    user_secret.username,
                    user_secret.domain,
                )
                return None
            if not SystemUser.objects.filter(
                username=user_secret.username,
                domain=user_secret.domain,
                disabled=False,
            ).exists():
                logger.warning(
                    "API token system user is missing or disabled: %s@%s",
                    user_secret.username,
                    user_secret.domain,
                )
                return None
            system_user = (
                SystemUser.objects.filter(
                    username=user_secret.username,
                    domain=user_secret.domain,
                )
                .only("account_expires_at")
                .first()
            )
            if system_user is not None and is_account_expired(system_user):
                return None
            user.group_list = []
            user._api_secret_team_scope = True
            user._api_secret_team = user_secret.team
            user._api_secret_id = user_secret.pk
            user._api_secret_name = user_secret.name or ""

            # 填充用户权限信息
            self._populate_user_permissions(user, user_secret.team)
            user._api_secret_scope = user_secret.scope

            return user

        except ObjectDoesNotExist:
            return None
        except MultipleObjectsReturned:
            logger.error("Duplicate API token records detected")
            return None
        except (OperationalError, InterfaceError):
            raise
        except Exception as e:
            if user_secret is not None:
                logger.error("API token authentication failed for %s@%s: %s", user_secret.username, user_secret.domain, str(e))
            else:
                logger.error(f"API token authentication failed: {e}")
            return None

    def _get_permission_cache_key(self, username: str, domain: str, team: int, permission_version: int = None) -> str:
        """生成权限缓存 key"""
        if permission_version is None:
            permission_version = get_user_permission_version(username, domain)
        return f"{self.PERMISSION_CACHE_KEY_PREFIX}:{username}:{domain}:v{permission_version}:{team}"

    def _populate_user_permissions(self, user: User, team: int) -> None:
        """
        为 API Token 用户填充权限信息

        复用 system_mgmt/nats_api.py 中的权限计算逻辑，
        确保 API Token 用户与 Web Token 用户的权限模型一致。
        """
        try:
            # 尝试从缓存获取
            permission_version = get_user_permission_version(user.username, user.domain)
            cache_key = self._get_permission_cache_key(user.username, user.domain, team, permission_version)
            cached = cache.get(cache_key)
            cache_snapshot_complete = not getattr(user, "_api_secret_team_scope", False) or "group_list" in (cached or {})
            if cached and cache_snapshot_complete:
                if get_user_permission_version(user.username, user.domain) != permission_version:
                    raise RuntimeError("Permission version changed while reading API token snapshot")
                user.roles = cached.get("roles", [])
                from apps.core.utils.license_capacity import filter_permission_map

                stored = cached.get("permission", {})
                user.permission = filter_permission_map({key: set(value) for key, value in stored.items()})
                user.is_superuser = cached.get("is_superuser", False)
                user.is_auditor = cached.get("is_auditor", False)
                user.role_ids = cached.get("role_ids", [])
                user.group_list = cached.get("group_list", user.group_list)
                return

            # 获取用户所有角色
            all_role_ids = self._get_user_all_roles(user)

            # 获取角色名称
            role_list = Role.objects.filter(id__in=all_role_ids)
            role_names = [f"{role.app}--{role.name}" if role.app else role.name for role in role_list]

            is_superuser = is_platform_admin(role_names)
            is_auditor = (not is_superuser) and is_platform_auditor(role_names)

            permission: Dict[str, Set[str]] = {}
            if is_auditor:
                permission = {app: set(names) for app, names in view_permission_map().items()}
            elif not is_superuser:
                menu_list = role_list.values_list("menu_list", flat=True)
                menu_ids: List[int] = []
                for i in menu_list:
                    if i:
                        menu_ids.extend(i)
                menu_data = Menu.objects.filter(id__in=list(set(menu_ids))).values_list("app", "name")
                for app, name in menu_data:
                    permission.setdefault(app, set()).add(name)
                from apps.core.utils.module_scope import module_apps_from_roles, overlay_module_permissions

                admin_apps, auditor_apps = module_apps_from_roles(role_list)
                permission = {app: set(names) for app, names in overlay_module_permissions(permission, admin_apps, auditor_apps).items()}

            # 设置到用户对象
            user.roles = role_names
            user.permission = permission
            user.is_superuser = is_superuser
            user.is_auditor = is_auditor
            user.role_ids = list(all_role_ids)

            try:
                register_api_token_permission_cache_key(
                    user.username,
                    user.domain,
                    cache_key,
                    self.PERMISSION_CACHE_TTL,
                )
            except Exception as e:
                # 索引仅用于回收旧条目；权限代际保证旧快照不可达。
                logger.warning(
                    "Failed to register API token permission cache key for %s@%s: %s",
                    user.username,
                    user.domain,
                    e,
                )
            cache.set(
                cache_key,
                {
                    "roles": role_names,
                    "permission": {k: list(v) for k, v in permission.items()},
                    "is_superuser": is_superuser,
                    "is_auditor": is_auditor,
                    "role_ids": list(all_role_ids),
                    "group_list": user.group_list,
                },
                self.PERMISSION_CACHE_TTL,
            )
            from apps.core.utils.license_capacity import filter_permission_map

            user.permission = filter_permission_map(permission)
            if get_user_permission_version(user.username, user.domain) != permission_version:
                raise RuntimeError("Permission version changed while calculating API token permissions")

        except (OperationalError, InterfaceError):
            raise
        except Exception as e:
            logger.error(f"Failed to populate user permissions for {user.username}@{user.domain}: {e}")
            # 设置空权限，让权限检查正常拒绝
            user.roles = []
            user.permission = {}
            user.is_superuser = False
            user.is_auditor = False
            user.role_ids = []
            if getattr(user, "_api_secret_team_scope", False):
                user.group_list = []

    def _get_user_all_roles(self, user: User) -> Set[int]:
        """
        获取用户的所有角色（个人角色 + 组角色，含完整继承链）

        继承规则：沿 parent_id 链向上追溯，只要父级 allow_inherit_roles=True，
        就收集该父级的角色并继续向上，直到某层 allow_inherit_roles=False 或到达根节点为止。

        复用 system_mgmt/nats_api.py 中 get_user_all_roles 的逻辑。
        """
        # 用户直接授权的角色：base.User 存储的是 role_names，需从 system_mgmt.User 获取 role_list（ID 列表）
        try:
            sys_user = SystemUser.objects.filter(username=user.username, domain=user.domain).first()
            personal_role_ids = set(sys_user.role_list if sys_user and sys_user.role_list else [])
        except Exception:
            personal_role_ids = set()

        group_role_ids: Set[int] = set()
        user_groups = user.group_list or []
        if getattr(user, "_api_secret_team_scope", False):
            system_group_ids = _normalize_group_ids(sys_user.group_list if sys_user else [])
            requested_group_ids = _normalize_group_ids([getattr(user, "_api_secret_team", None)])
            user_groups = list(requested_group_ids & system_group_ids)
            user.group_list = user_groups

        if user_groups:
            # 两步有界查询，避免全表 prefetch（修复 thundering herd）：
            # 1. 轻量 values_list 找出用户相关祖先组 ID（见 _collect_ancestor_group_ids）
            # 2. 按 ID 集合有界加载含角色关联的 Group 对象
            seed_ids = [gid.get("id") if isinstance(gid, dict) else gid for gid in user_groups if gid]
            ancestor_ids = _collect_ancestor_group_ids(seed_ids)
            all_groups = {g.id: g for g in GroupUtils.active_queryset(id__in=ancestor_ids).prefetch_related("roles")}
            visited: Set[int] = set()

            def collect_roles(group_id: int) -> None:
                if group_id in visited:
                    return
                visited.add(group_id)

                group = all_groups.get(group_id)
                if not group:
                    return

                # 收集自身角色
                for role in group.roles.all():
                    group_role_ids.add(role.id)

                # 向上追溯：父级 allow_inherit_roles=True 才继续继承
                parent_id = group.parent_id
                if parent_id:
                    parent = all_groups.get(parent_id)
                    if parent and parent.allow_inherit_roles:
                        collect_roles(parent_id)

            for gid in seed_ids:
                collect_roles(gid)

        return personal_role_ids | group_role_ids


class AuthBackend(ModelBackend):
    """标准认证后端"""

    def authenticate(self, request=None, username=None, password=None, token=None, **kwargs) -> Optional[User]:
        """使用token进行用户认证"""
        if not token:
            return None

        try:
            result = self._verify_token_with_system_mgmt(token, request)
            if not result:
                return None

            user_info = result.get("data")
            if not user_info:
                logger.error("Token verification returned empty user info")
                return None

            self._handle_user_locale(user_info)
            rules = self._get_user_rules(request, user_info)

            return self.set_user_info(request, user_info, rules)

        except (DoesNotExist, OperationalError, InterfaceError):
            raise
        except Exception as e:
            logger.error(f"Token authentication failed: {e}")
            return None

    def _verify_token_with_system_mgmt(self, token: str, request=None) -> Optional[Dict[str, Any]]:
        """使用SystemMgmt验证token"""
        try:
            client = SystemMgmt()
            result = client.verify_token(token)
            if not isinstance(result, dict):
                logger.error("Token verification returned invalid result type: %s", type(result).__name__)
                return None
            if not result.get("result"):
                error_code = result.get("error_code", "")
                error_message = result.get("message", "")
                if error_code == VERIFY_TOKEN_USER_NOT_FOUND_CODE or error_message == VERIFY_TOKEN_USER_NOT_FOUND_MESSAGE:
                    raise DoesNotExist(error_message)
            if not result.get("result"):
                if request is not None and result.get("error_code") == "PASSWORD_CHANGED":
                    request.auth_error_code = "PASSWORD_CHANGED"
                return None

            return result

        except (DoesNotExist, OperationalError, InterfaceError):
            raise
        except Exception as e:
            logger.error(f"Token verification failed: {e}")
            raise

    def _handle_user_locale(self, user_info: Dict[str, Any]) -> None:
        """处理用户locale设置"""
        locale = user_info.get("locale")
        if not locale:
            return

        if locale in CHINESE_LOCALE_MAPPING:
            user_info["locale"] = CHINESE_LOCALE_MAPPING[locale]
            locale = user_info["locale"]

        try:
            translation.activate(locale)
        except Exception:
            pass  # 忽略locale设置失败

        # 处理用户时区设置
        timezone = user_info.get("timezone")
        if not timezone:
            return

        try:
            tz = pytz.timezone(timezone)
            django_timezone.activate(tz)
        except Exception as e:
            logger.warning(f"Failed to activate timezone {timezone}: {e}")

    def _get_user_rules(self, request, user_info: Dict[str, Any]) -> Dict[str, Any]:
        """获取用户规则权限"""
        if not request or not hasattr(request, "COOKIES"):
            return {}

        current_group = request.COOKIES.get(COOKIE_CURRENT_TEAM)
        username = user_info.get("username")

        if not current_group or not username:
            return {}

        try:
            client = SystemMgmt()
            rules = client.get_user_rules(current_group, username)
            if not isinstance(rules, dict):
                return {}
            return rules or {}
        except (OperationalError, InterfaceError):
            raise
        except Exception as e:
            logger.error(f"Failed to get user rules for {username}: {e}")
            return {}

    # URL 前缀 → 角色名前缀映射（仅对命名不一致的应用需要映射）
    _APP_NAME_MAP = {
        "system_mgmt": "system-manager",
        "node_mgmt": "node",
        "console_mgmt": "ops-console",
        "operation_analysis": "ops-analysis",
        "job_mgmt": "job",
        "patch_mgmt": "patch",
    }

    # 匹配 /api/v1/<app_name>/ 格式的路径（锚定起始 /）
    _API_V1_PATH_RE = re.compile(r"^/api/v1/([^/]+)/")

    @classmethod
    def _extract_app_name_from_request(cls, request) -> str:
        """从请求中提取应用名。

        优先使用 request.resolver_match.route（Django 路由解析后的稳定路由前缀），
        其次使用锚定正则对 request.path 做匹配。
        两种方式均锚定路径起点，避免多段 api/v1/ 被末段覆盖的问题。
        """
        # 优先：使用已路由解析的 route（process_view 阶段 resolver_match 已就绪）
        resolver_match = getattr(request, "resolver_match", None)
        if resolver_match is not None:
            route = getattr(resolver_match, "route", None)
            # route 格式：'api/v1/<app_name>/...' （不含前导 /）；仅在为字符串时使用
            if isinstance(route, str) and route:
                m = re.match(r"^api/v1/([^/]+)/", route)
                if m:
                    return m.group(1)

        # 兜底：对 request.path 做锚定正则匹配
        m = cls._API_V1_PATH_RE.match(request.path)
        return m.group(1) if m else ""

    @classmethod
    def get_is_superuser(cls, request, user_info) -> bool:
        """检查用户是否为超级用户"""
        is_superuser = bool(user_info.get("is_superuser", False))
        if is_superuser:
            return True
        app_name = cls._extract_app_name_from_request(request)
        if not app_name:
            return False
        app_name = cls._APP_NAME_MAP.get(app_name, app_name)
        app_admin = f"{app_name}--admin"
        return app_admin in user_info.get("roles", [])

    def set_user_info(self, request, user_info: Dict[str, Any], rules: Dict[str, Any]) -> Optional[User]:
        """设置用户信息"""
        username = user_info.get("username")
        if not username:
            logger.error("Username not provided in user_info")
            return None

        try:
            domain = user_info.get("domain", "domain.com")
            user, created = User._default_manager.get_or_create(username=username, domain=domain)
            is_superuser = self.get_is_superuser(request, user_info)
            # 计算各字段新值
            new_email = user_info.get("email", "")
            new_group_list = user_info.get("group_list", [])
            new_roles = user_info.get("roles", [])
            new_locale = user_info.get("locale", DEFAULT_LOCALE)
            # 仅在有字段实际变化时才写库，避免认证热路径产生无谓 DB UPDATE
            update_fields = []
            if user.email != new_email:
                user.email = new_email
                update_fields.append("email")
            if user.is_superuser != is_superuser:
                user.is_superuser = is_superuser
                update_fields.append("is_superuser")
            if user.is_staff != is_superuser:
                user.is_staff = is_superuser
                update_fields.append("is_staff")
            if not user.is_active:
                user.is_active = True
                update_fields.append("is_active")
            if user.group_list != new_group_list:
                user.group_list = new_group_list
                update_fields.append("group_list")
            if user.roles != new_roles:
                user.roles = new_roles
                update_fields.append("roles")
            # 不强制从 token 覆盖 user.locale(用户可自行在设置中切换,避免每次登录
            # 把 LOCALE=en 切换后的状态强制重置回 zh-Hans)。仅新建用户采用 token 的 locale。
            if created and user.locale != new_locale:
                user.locale = new_locale
                update_fields.append("locale")
            if created or update_fields:
                user.save(update_fields=update_fields if not created else None)
            # 设置运行时属性（不持久化到 DB）
            # locale 必须跟 verify_token 带回的账号语言，否则 CMDB 等按 request.user.locale
            # 覆盖展示名的接口会一直用 AUTH_USER_MODEL 默认的 zh-CN，英文界面仍返回中文内置名。
            user.locale = user_info.get("locale") or user.locale
            user.timezone = user_info.get("timezone", "Asia/Shanghai")
            user.rules = rules
            from apps.core.utils.license_capacity import filter_permission_map

            stored = user_info.get("permission", {})
            user.permission = filter_permission_map({key: set(value) for key, value in stored.items()})
            user.role_ids = user_info.get("role_ids", [])
            user.display_name = user_info.get("display_name", "")
            user.group_tree = user_info.get("group_tree", [])
            user.module_group_tree = user_info.get("module_group_tree", [])
            user.module_admin_apps = user_info.get("module_admin_apps", [])
            user.module_auditor_apps = user_info.get("module_auditor_apps", [])
            user.is_auditor = bool(user_info.get("is_auditor")) and not is_superuser
            return user

        except (OperationalError, InterfaceError):
            raise
        except MultipleObjectsReturned:
            domain = user_info.get("domain", "domain.com")
            logger.error("Duplicate users detected for token owner: %s@%s", username, domain)
            return None
        except IntegrityError as e:
            logger.error(f"Database integrity error for user {username}: {e}")
            return None
        except Exception as e:
            logger.error(f"Failed to create/update user {username}: {e}")
            return None
