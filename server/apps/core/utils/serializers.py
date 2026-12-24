from django.db.models import Q
from rest_framework import serializers
from rest_framework.fields import empty

from apps.core.utils.permission_utils import get_permission_rules, grant_team_permissions, union_grant_permissions
from apps.core.utils.team_utils import get_current_team
from apps.system_mgmt.models import Group, User

_DEFAULT_DOMAIN = "domain.com"


def group_name_map(groups):
    """网页登录的组织带 name，API Key 只有整数 ID，后者再查组织名。"""
    group_map = {}
    bare_ids = []
    for group in groups or []:
        if isinstance(group, dict):
            group_id = group.get("id")
            if group_id is None:
                continue
            group_map[group_id] = group.get("name")
            continue
        try:
            bare_ids.append(int(group))
        except (TypeError, ValueError):
            continue
    if bare_ids:
        rows = Group.objects.filter(id__in=bare_ids).values("id", "name")
        group_map.update({row["id"]: row["name"] for row in rows})
    return group_map


class UsernameSerializer(serializers.ModelSerializer):
    def __init__(self, instance=None, data=empty, **kwargs):
        super().__init__(instance=instance, data=data, **kwargs)
        self.user_map = {}
        need_created = "created_by" in self.fields
        need_updated = "updated_by" in self.fields
        if not need_created and not need_updated:
            return
        pairs = self._collect_author_pairs(instance, need_created, need_updated)
        if not pairs:
            return
        query = Q()
        for username, domain in pairs:
            query |= Q(username=username, domain=domain)
        user_list = User.objects.filter(query).values("username", "display_name", "domain")
        for i in user_list:
            self.user_map[f"{i['username']}@{i['domain']}"] = i["display_name"]

    @staticmethod
    def _iter_instances(instance):
        if instance is None:
            return ()
        if hasattr(instance, "_meta"):
            return (instance,)
        if isinstance(instance, (list, tuple)):
            return instance
        if hasattr(instance, "__iter__") and not isinstance(instance, (str, bytes, dict)):
            return instance
        return (instance,)

    @classmethod
    def _collect_author_pairs(cls, instance, need_created, need_updated):
        pairs = set()
        for obj in cls._iter_instances(instance):
            if need_created:
                username = getattr(obj, "created_by", None)
                if username:
                    pairs.add((username, getattr(obj, "domain", None) or _DEFAULT_DOMAIN))
            if need_updated:
                username = getattr(obj, "updated_by", None)
                if username:
                    pairs.add((username, getattr(obj, "updated_by_domain", None) or _DEFAULT_DOMAIN))
        return pairs

    def to_representation(self, instance):
        response = super().to_representation(instance)
        if "created_by" in list(response.keys()):
            username = f"{response['created_by']}@{response.get('domain', 'domain.com')}"
            response["created_by"] = self.user_map.get(username, response["created_by"])
        if "updated_by" in list(response.keys()):
            username = f"{response['updated_by']}@{response.get('updated_by_domain', 'domain.com')}"
            response["updated_by"] = self.user_map.get(username, response["updated_by"])
        return response


class TeamSerializer(UsernameSerializer):
    team_name = serializers.SerializerMethodField()

    def __init__(self, instance=None, data=empty, **kwargs):
        super().__init__(instance=instance, data=data, **kwargs)
        request = self.context["request"]
        self.group_map = group_name_map(getattr(request.user, "group_list", None))

    def get_team_name(self, instance):
        return [self.group_map.get(i) for i in instance.team if i in self.group_map]


class TeamNameSerializerMixin:
    """给已声明的 team_name 字段解析名称，不改 created_by 的展示名。"""

    def __init__(self, instance=None, data=empty, **kwargs):
        super().__init__(instance=instance, data=data, **kwargs)
        request = self.context.get("request") if self.context else None
        user = getattr(request, "user", None)
        self.group_map = group_name_map(getattr(user, "group_list", None))
        self._visible_org_names_filled = False

    def get_team_name(self, instance):
        team = getattr(instance, "team", None)
        if not isinstance(team, (list, tuple)):
            return []
        if any(team_id not in self.group_map for team_id in team):
            self._fill_visible_org_names()
        return [self.group_map.get(i) for i in team if i in self.group_map]

    def _fill_visible_org_names(self):
        """模块管理员和模块审计员补当前组织及下级的名称。

        平台超管、平台审计员的直接所属列表里已经有全部名称。普通用户仍只解析自己直接所属的组织，
        避免把当前看不到的组织名带出去。不改 TeamSerializer 给脚本库、目标和 Playbook 用的解析。
        """
        if self._visible_org_names_filled:
            return
        self._visible_org_names_filled = True
        request = self.context.get("request") if self.context else None
        user = getattr(request, "user", None) if request is not None else None
        if user is None or getattr(user, "is_superuser", False) or getattr(user, "is_auditor", False):
            return
        from apps.core.utils.module_scope import client_id_from_module
        from apps.core.utils.platform_scope import has_unrestricted_org_scope

        app_name = client_id_from_module(self.__class__.__module__)
        if not has_unrestricted_org_scope(user, app_name):
            return
        visible_ids = _visible_org_ids(request)
        missing = [team_id for team_id in visible_ids if team_id not in self.group_map]
        if not missing:
            return
        from apps.system_mgmt.utils.group_utils import GroupUtils

        rows = GroupUtils.active_queryset(id__in=missing).values("id", "name")
        for row in rows:
            self.group_map[row["id"]] = row["name"]


def _visible_org_ids(request):
    """当前请求能看到的组织：当前组织；勾选包含下级时再加上下级。"""
    current = get_current_team(request)
    try:
        current_id = int(current)
    except (TypeError, ValueError):
        return []
    cookies = getattr(request, "COOKIES", None) or {}
    if cookies.get("include_children", "0") != "1":
        return [current_id]
    from apps.system_mgmt.utils.group_utils import GroupUtils

    return GroupUtils.get_group_with_descendants(current_id)


class AuthSerializer(UsernameSerializer):
    permissions = serializers.SerializerMethodField()

    def __init__(self, instance=None, data=empty, **kwargs):
        super().__init__(instance=instance, data=data, **kwargs)
        request = self.context["request"]
        self.rule_map = {}
        current_team = get_current_team(request, "0")
        include_children = request.COOKIES.get("include_children", "0") == "1"
        app_name = self.get_app_name()
        permission_rules = get_permission_rules(request.user, current_team, app_name, self.permission_key, include_children)
        self.auth_team = permission_rules.get("team", [])
        self.rule_map = {}
        for i in permission_rules.get("instance", []):
            if int(i["id"]) in self.rule_map:
                permission = list(set(self.rule_map[int(i["id"])] + i["permission"]))
                self.rule_map[int(i["id"])] = permission
            else:
                self.rule_map[int(i["id"])] = i["permission"]

    def get_app_name(self):
        """获取当前序列化器所属的应用名称"""
        module_path = self.__class__.__module__
        if "apps." in module_path:
            # 从模块路径中提取应用名称，如 apps.opspilot.serializers -> opspilot
            parts = module_path.split(".")
            if len(parts) >= 2 and parts[0] == "apps":
                return parts[1]
        return None

    def get_permissions(self, instance):
        team_permissions = []
        if hasattr(instance, "team"):
            team_permissions = grant_team_permissions(self.auth_team, instance.team or [])
        explicit = self.rule_map.get(instance.id)
        if explicit is not None:
            return union_grant_permissions(team_permissions, explicit) or list(explicit)
        if team_permissions:
            return team_permissions
        return ["View", "Operate"]
