from django.db import connection
from django.db.models import Exists, OuterRef, Q
from django.http import JsonResponse
from rest_framework.exceptions import PermissionDenied

from apps.core.utils.team_utils import get_current_team
from apps.core.utils.viewset_utils import build_json_membership_query
from apps.system_mgmt.models import User
from apps.system_mgmt.utils.group_utils import GroupUtils
from apps.system_mgmt.utils.i18n import system_mgmt_request_message


def normalize_group_id_set(group_list):
    group_ids = set()
    for group in group_list or []:
        group_id = group.get("id") if isinstance(group, dict) else group
        try:
            group_ids.add(int(group_id))
        except (TypeError, ValueError):
            continue
    return group_ids


def get_user_group_ids(user):
    """获取用户有权限的组ID集合；超管返回 None 表示全量权限。"""
    if getattr(user, "is_superuser", False):
        return None
    return normalize_group_id_set(getattr(user, "group_list", []))


def get_unauthorized_group_ids(user, group_ids):
    accessible_group_ids = get_user_group_ids(user)
    if accessible_group_ids is None:
        return []
    requested_group_ids = normalize_group_id_set(group_ids)
    return sorted(requested_group_ids - accessible_group_ids)


def filter_queryset_by_group_ids(queryset, group_ids, group_field="group_list"):
    if not group_ids:
        return queryset.none()

    if connection.features.supports_json_field_contains:
        query = Q()
        for group_id in group_ids:
            query |= Q(**{f"{group_field}__contains": group_id})
        return queryset.filter(query)

    matched_ids = [item.id for item in queryset.only("id", group_field) if normalize_group_id_set(getattr(item, group_field)).intersection(group_ids)]
    return queryset.filter(id__in=matched_ids)


class GroupPermissionMixin:
    """
    组权限校验混入类

    为 ViewSet 提供基于用户 group_list 的权限校验功能。
    用于校验用户是否有权限访问指定的组、用户或数据。

    主要方法：
    - _get_user_group_ids: 获取用户有权限的组ID集合
    - _validate_group_permission: 校验用户是否有权限访问指定组
    - _validate_user_in_accessible_groups: 校验目标用户是否属于当前用户有权限的组
    - _filter_by_accessible_groups: 按用户有权限的组筛选查询集
    """

    def _get_user_group_ids(self, user):
        """获取用户有权限的组ID集合

        Args:
            user: 当前用户对象

        Returns:
            set: 用户有权限的组ID集合
        """
        return get_user_group_ids(user)

    def _validate_group_permission(self, user, group_id, loader=None):
        """校验用户是否有权限访问指定组

        Args:
            user: 当前用户对象
            group_id: 要校验的组ID
            loader: 语言加载器（可选）

        Returns:
            tuple: (is_valid, error_response)
                   is_valid: 是否有权限
                   error_response: 错误响应（如果无权限）
        """
        if getattr(user, "is_superuser", False):
            return True, None

        user_group_ids = self._get_user_group_ids(user)
        if group_id not in user_group_ids:
            message = loader.get("error.no_permission_access_group") if loader else "无权访问该组织"
            return False, JsonResponse({"result": False, "message": message}, status=403)
        return True, None

    def _validate_user_in_accessible_groups(self, current_user, target_user, loader=None):
        """校验目标用户是否属于当前用户有权限的组

        Args:
            current_user: 当前用户对象
            target_user: 目标用户对象（User model instance）
            loader: 语言加载器（可选）

        Returns:
            tuple: (is_valid, error_response)
                   is_valid: 是否有权限
                   error_response: 错误响应（如果无权限）
        """
        if getattr(current_user, "is_superuser", False):
            return True, None

        user_group_ids = self._get_user_group_ids(current_user)
        target_group_ids = normalize_group_id_set(target_user.group_list)

        # 检查目标用户的组是否与当前用户的组有交集
        if not user_group_ids.intersection(target_group_ids):
            message = loader.get("error.no_permission_access_user") if loader else "无权访问该用户"
            return False, JsonResponse({"result": False, "message": message}, status=403)
        return True, None

    def _filter_by_accessible_groups(self, queryset, user, group_field="group_list"):
        """按用户有权限的组筛选查询集

        Args:
            queryset: 原始查询集
            user: 当前用户对象
            group_field: 组字段名（默认 group_list）

        Returns:
            QuerySet: 筛选后的查询集
        """
        if getattr(user, "is_superuser", False):
            return queryset

        user_group_ids = self._get_user_group_ids(user)
        if not user_group_ids:
            return queryset.none()

        return filter_queryset_by_group_ids(queryset, user_group_ids, group_field=group_field)


class GroupFilterMixin:
    """
    组过滤混入类

    为日志类ViewSet提供基于current_team cookie的组过滤功能。
    通过username+domain组合条件筛选组内用户的日志。
    支持递归获取子组用户（通过include_children cookie控制）。

    安全机制：
    - 验证 current_team 必须存在且有效
    - 验证 current_team 必须属于当前用户的 group_list（superuser 豁免）
    - 防止跨组织数据泄露
    """

    def _parse_current_team_cookie(self, request, default=0):
        """解析 current_team（优先读 API Key 注入属性，回退到 cookie）"""
        current_team = get_current_team(request, str(default))
        try:
            return int(current_team)
        except (TypeError, ValueError):
            return default

    def _validate_current_team_permission(self, request):
        """验证用户有权限访问 current_team，返回 current_team 值

        - 如果 current_team 无效或用户无权访问，抛出 PermissionDenied
        - 已归档或不存在的组织一律拒绝（含超管）
        - superuser 跳过 group_list 验证，但仍需要有效的活动 current_team
        """
        current_team = self._parse_current_team_cookie(request)
        if not current_team:
            raise PermissionDenied(system_mgmt_request_message(request, "error.no_permission_access_team"))
        if not GroupUtils.active_queryset(id=current_team).exists():
            raise PermissionDenied(system_mgmt_request_message(request, "error.current_team_archived_or_missing"))
        if not getattr(request.user, "is_superuser", False):
            user_group_ids = {g["id"] for g in getattr(request.user, "group_list", [])}
            if current_team not in user_group_ids:
                raise PermissionDenied(system_mgmt_request_message(request, "error.no_permission_access_team"))
        return current_team

    def get_queryset(self):
        """
        重写queryset获取逻辑，添加组过滤
        从request.COOKIES.get('current_team')获取当前组，筛选组下用户的日志
        支持递归获取子组用户（通过include_children cookie控制）

        安全机制：
        - 验证 current_team 必须属于当前用户的 group_list
        - 无效或无权限的 current_team 将抛出 PermissionDenied
        """
        queryset = super().get_queryset()
        team_id = self._validate_current_team_permission(self.request)
        include_children = self.request.COOKIES.get("include_children", "0") == "1"
        if include_children:
            group_ids = GroupUtils.get_group_with_descendants(team_id)
        else:
            group_ids = [team_id]
        membership = build_json_membership_query(User.objects.all(), "group_list", group_ids)
        return queryset.filter(
            Exists(
                User.objects.filter(
                    membership,
                    username=OuterRef("username"),
                    domain=OuterRef("domain"),
                )
            )
        )
