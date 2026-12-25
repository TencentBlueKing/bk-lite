"""补丁管理与系统管理数据权限交互的 NATS API。"""

import nats_client
from apps.core.openapi.decorators import openapi_expose
from apps.core.openapi.envelope import ErrorCode
from apps.core.utils.viewset_utils import build_json_membership_query
from apps.patch_mgmt.models import PatchTarget
from apps.patch_mgmt.openapi_serializers import ModuleDataQuerySerializer, ModuleDataResponseSerializer
from apps.patch_mgmt.utils.i18n import patch_message


@nats_client.register
def get_patch_mgmt_module_list():
    return [{"name": "patch_target", "display_name": "目标管理"}]


@nats_client.register
@openapi_expose(
    path="patch-mgmt/module-data",
    method="GET",
    schema=ModuleDataQuerySerializer,
    response_schema=ModuleDataResponseSerializer,
    inject="team_list",
    summary="数据权限规则可选的补丁管理实例（组织口径：注入集合精确成员匹配，不级联子组织）",
)
def get_patch_mgmt_module_data(module, child_module, page, page_size, group_id, *, team=None):
    """返回数据权限规则可选的补丁管理实例。"""
    del child_module

    if module != "patch_target":
        return {"result": False, "message": f"Unknown module: {module}"}

    try:
        normalized_group_id = int(group_id)
        normalized_page = max(int(page), 1)
        normalized_page_size = min(max(int(page_size), 1), 500)
    except (TypeError, ValueError):
        return {
            "result": False,
            "message": "group_id, page and page_size must be integers",
        }

    authorized_team_ids = {int(team_id) for team_id in (team or []) if str(team_id).isdigit()}
    if normalized_group_id not in authorized_team_ids:
        return {
            "result": False,
            "code": ErrorCode.TEAM_OUT_OF_SCOPE,
            "message": patch_message(
                None,
                "error.org_access_denied",
                "You do not have access to this organization data",
            ),
        }

    queryset = PatchTarget.objects.filter(build_json_membership_query(PatchTarget.objects.all(), "team", [normalized_group_id]))
    queryset = queryset.order_by("id")
    start = (normalized_page - 1) * normalized_page_size
    rows = queryset.values("id", "name")[start : start + normalized_page_size]
    return {
        "count": queryset.count(),
        "page": normalized_page,
        "page_size": normalized_page_size,
        "items": [{"id": row["id"], "name": row["name"]} for row in rows],
    }
