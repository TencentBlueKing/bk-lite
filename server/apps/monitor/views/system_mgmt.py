from rest_framework.decorators import action
from rest_framework.viewsets import ViewSet

from apps.core.decorators.api_permission import HasPermission
from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.utils.module_scope import client_id_from_request
from apps.core.utils.team_utils import get_current_team
from apps.core.utils.user_group import normalize_user_group_ids
from apps.core.utils.web_utils import WebUtils
from apps.monitor.utils.system_mgmt_api import SystemMgmtUtils
from apps.system_mgmt.services.notification_recipients import get_users_by_organizations


def _build_actor_context(request):
    current_team = get_current_team(request)
    if current_team in (None, ""):
        raise BaseAppException("缺少 current_team 参数")

    try:
        current_team = int(current_team)
    except (TypeError, ValueError):
        raise BaseAppException("current_team 参数非法")

    return {
        "username": request.user.username,
        "domain": request.user.domain,
        "current_team": current_team,
        "app": client_id_from_request(request),
        "include_children": request.COOKIES.get("include_children", "0") == "1",
        "is_superuser": request.user.is_superuser,
        # 与 monitor_instance/node_mgmt 两处保持一致：用户面 scoped 查询（get_group_users_scoped /
        # search_channel_list_scoped）依赖 group_list 做组织范围判断，此前缺失会导致 scope 判错（#3334）
        "group_list": normalize_user_group_ids(getattr(request.user, "group_list", [])),
    }


_MONITOR_READER = (
    "search-View,view_list-View,alert_list-View,strategy_list-View,"
    "object-View,integration_list-View,integration_metric-View,integration_configure-View"
)


class SystemMgmtView(ViewSet):
    @action(methods=["get"], detail=False, url_path="user_all")
    @HasPermission(_MONITOR_READER)
    def get_user_all(self, request):
        # 通知人列表必须收口到调用方授权范围，避免把全平台用户暴露给任意登录用户（#3140）
        actor_context = _build_actor_context(request)
        organization_ids = request.GET.get("organization_ids")
        if organization_ids not in (None, ""):
            # 策略编辑：按策略所属组织（∩ 可分配组织）渲染通知人
            data = get_users_by_organizations(
                actor_context=actor_context,
                organization_ids=organization_ids,
            )
            return WebUtils.response_success(data)

        data = SystemMgmtUtils.get_user_all(
            actor_context=actor_context,
            include_children=actor_context["include_children"],
        )
        return WebUtils.response_success(data)

    @action(methods=["get"], detail=False, url_path="search_channel_list")
    @HasPermission(_MONITOR_READER)
    def search_channel_list(self, request):
        actor_context = _build_actor_context(request)
        include_children = request.COOKIES.get("include_children", "0") == "1"
        query = getattr(request, "GET", None)
        channel_type = ""
        channel_method = ""
        if query is not None:
            channel_type = query.get("channel_type") or ""
            channel_method = query.get("channel_method") or ""
        kwargs = {
            "teams": [actor_context["current_team"]],
            "include_children": include_children,
        }
        if channel_type:
            kwargs["channel_type"] = channel_type
        if channel_method:
            kwargs["channel_method"] = channel_method
        data = SystemMgmtUtils.search_channel_list(actor_context, **kwargs)
        return WebUtils.response_success(data)
