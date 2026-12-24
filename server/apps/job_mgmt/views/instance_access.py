"""作业自定义动作共用的实例数据权限校验。"""

from django.core.exceptions import PermissionDenied

from apps.core.utils.module_scope import client_id_from_module
from apps.core.utils.platform_scope import bypasses_write_guard, has_unrestricted_org_scope
from apps.core.utils.viewset_utils import team_access_denied_message, user_group_id_set
from apps.job_mgmt.services.instance_permission import JobPermissionProbe


def authorize_job_instance(view, request, *, view_only, instance=None, permission_key=None):
    """校验当前用户对实例具备 View 或 Operate。未授权时返回与详情相同的拒绝响应。"""
    user = getattr(request, "user", None)
    instance = instance if instance is not None else view.get_object()
    app_name = client_id_from_module(view.__class__.__module__)
    if view_only and has_unrestricted_org_scope(user, app_name):
        return instance, None
    if not view_only and bypasses_write_guard(user, app_name):
        return instance, None

    current_team = view._parse_current_team_cookie(request)
    if current_team not in user_group_id_set(user):
        raise PermissionDenied(team_access_denied_message(request, getattr(view, "loader", None)))

    checker = view
    if permission_key and permission_key != getattr(view, "permission_key", None):
        checker = JobPermissionProbe()
        checker.permission_key = permission_key
        checker.loader = getattr(view, "loader", None)
        checker.request = request
    include_children = request.COOKIES.get("include_children", "0") == "1"
    if not checker.get_has_permission(user, instance, current_team, is_check=view_only, include_children=include_children):
        message_key = "error.no_permission_view" if view_only else "error.no_permission_update"
        message = view.loader.get(message_key) if getattr(view, "loader", None) else "permission denied"
        return None, view.value_error(message)
    return instance, None
