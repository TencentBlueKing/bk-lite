"""告警中心统一 OpenAPI 网关端点。"""

from apps.alerts import openapi_responses as responses
from apps.alerts.open_api.auth import AlertsOpenAPIContext
from apps.alerts.open_api.errors import AlertsOpenAPIError
from apps.alerts.open_api.services import GATEWAY_MAX_PAGE_SIZE, AlertsOpenAPIService
from apps.alerts.openapi_serializers import (
    AlertAcknowledgeRequestSerializer,
    AlertAssignRequestSerializer,
    AlertBatchActionRequestSerializer,
    AlertCloseRequestSerializer,
    AlertEventsRequestSerializer,
    AlertIdRequestSerializer,
    AlertListRequestSerializer,
    AlertShieldCreateRequestSerializer,
    AlertShieldDeleteRequestSerializer,
    AlertShieldOperateRequestSerializer,
    AlertShieldUpdateRequestSerializer,
)
from apps.core.openapi.decorators import openapi_expose

_ORG_SCOPE = "组织口径：API 令牌绑定组织精确匹配，不级联子组织"


def _run_alerts_openapi(handler):
    try:
        return handler()
    except AlertsOpenAPIError as exc:
        return {"result": False, "message": exc.message}


def _service(team, user_info):
    return AlertsOpenAPIService(AlertsOpenAPIContext.from_gateway(user_info=user_info, team_ids=team))


def _omit_blank(params):
    return {key: value for key, value in params.items() if value not in (None, "")}


@openapi_expose(
    path="alerts/list",
    method="GET",
    schema=AlertListRequestSerializer,
    response_schema=responses.AlertPage,
    inject="team_list_with_user",
    permission="Alarms-View",
    permission_app="alarm",
    summary=f"分页查询告警列表，筛选与告警中心页面一致（{_ORG_SCOPE}）",
)
def openapi_list_alerts(
    page=1,
    page_size=20,
    ordering="-created_at",
    title="",
    content="",
    alert_id="",
    activate="",
    my_alert="",
    level="",
    status="",
    source_name="",
    created_at_after="",
    created_at_before="",
    incident_id="",
    has_incident="",
    rule_id="",
    resource_type="",
    resource_id="",
    resource_name="",
    resource_names="",
    *,
    team=None,
    user_info=None,
):
    query = _omit_blank(
        {
            "page": page,
            "page_size": page_size,
            "ordering": ordering,
            "title": title,
            "content": content,
            "alert_id": alert_id,
            "activate": activate,
            "my_alert": my_alert,
            "level": level,
            "status": status,
            "source_name": source_name,
            "created_at_after": created_at_after,
            "created_at_before": created_at_before,
            "incident_id": incident_id,
            "has_incident": has_incident,
            "rule_id": rule_id,
            "resource_type": resource_type,
            "resource_id": resource_id,
            "resource_name": resource_name,
            "resource_names": resource_names,
        }
    )
    return _run_alerts_openapi(lambda: _service(team, user_info).list_alerts(query, max_page_size=GATEWAY_MAX_PAGE_SIZE))


@openapi_expose(
    path="alerts/detail",
    method="GET",
    schema=AlertIdRequestSerializer,
    response_schema=responses.AlertDetail,
    inject="team_list_with_user",
    permission="Alarms-View",
    permission_app="alarm",
    summary=f"按业务告警 ID 查询告警详情（{_ORG_SCOPE}）",
)
def openapi_get_alert(alert_id, *, team=None, user_info=None):
    return _run_alerts_openapi(lambda: _service(team, user_info).get_alert(alert_id))


@openapi_expose(
    path="alerts/events",
    method="GET",
    schema=AlertEventsRequestSerializer,
    response_schema=responses.EventPage,
    inject="team_list_with_user",
    permission="Alarms-View",
    permission_app="alarm",
    summary=f"按业务告警 ID 分页查询关联事件（{_ORG_SCOPE}）",
)
def openapi_list_alert_events(alert_id, page=1, page_size=20, *, team=None, user_info=None):
    query = {"page": page, "page_size": page_size}
    return _run_alerts_openapi(lambda: _service(team, user_info).list_alert_events(alert_id, query, max_page_size=GATEWAY_MAX_PAGE_SIZE))


def _operate(team, user_info, alert_id, action, data):
    return _run_alerts_openapi(lambda: _service(team, user_info).operate_alert(alert_id, action, data))


@openapi_expose(
    path="alerts/assign",
    method="POST",
    schema=AlertAssignRequestSerializer,
    response_schema=responses.Assigned,
    inject="team_list_with_user",
    permission="Alarms-Edit",
    permission_app="alarm",
    summary=f"按业务告警 ID 分派告警（{_ORG_SCOPE}）",
)
def openapi_assign_alert(alert_id, assignee, assignment_id=None, *, team=None, user_info=None):
    data = {"assignee": assignee}
    if assignment_id is not None:
        data["assignment_id"] = assignment_id
    return _operate(team, user_info, alert_id, "assign", data)


@openapi_expose(
    path="alerts/acknowledge",
    method="POST",
    schema=AlertAcknowledgeRequestSerializer,
    response_schema=responses.Operation,
    inject="team_list_with_user",
    permission="Alarms-Edit",
    permission_app="alarm",
    summary=f"按业务告警 ID 认领告警（{_ORG_SCOPE}）",
)
def openapi_acknowledge_alert(alert_id, *, team=None, user_info=None):
    return _operate(team, user_info, alert_id, "acknowledge", {})


@openapi_expose(
    path="alerts/reassign",
    method="POST",
    schema=AlertAssignRequestSerializer,
    response_schema=responses.Reassigned,
    inject="team_list_with_user",
    permission="Alarms-Edit",
    permission_app="alarm",
    summary=f"按业务告警 ID 转派告警（{_ORG_SCOPE}）",
)
def openapi_reassign_alert(alert_id, assignee, assignment_id=None, *, team=None, user_info=None):
    data = {"assignee": assignee}
    if assignment_id is not None:
        data["assignment_id"] = assignment_id
    return _operate(team, user_info, alert_id, "reassign", data)


@openapi_expose(
    path="alerts/close",
    method="POST",
    schema=AlertCloseRequestSerializer,
    response_schema=responses.Closed,
    inject="team_list_with_user",
    permission="Alarms-Edit",
    permission_app="alarm",
    summary=f"按业务告警 ID 关闭告警；待响应/处理中可关，不校验是否处理人（{_ORG_SCOPE}）",
)
def openapi_close_alert(alert_id, reason="", *, team=None, user_info=None):
    data = _omit_blank({"reason": reason})
    return _operate(team, user_info, alert_id, "close", data)


@openapi_expose(
    path="alerts/batch-action",
    method="POST",
    schema=AlertBatchActionRequestSerializer,
    response_schema=responses.BatchResult,
    inject="team_list_with_user",
    permission="Alarms-Edit",
    permission_app="alarm",
    summary=f"按业务告警 ID 批量操作告警（{_ORG_SCOPE}）",
)
def openapi_batch_alert_action(action, alert_ids, assignee=None, assignment_id=None, reason="", *, team=None, user_info=None):
    data = {"alert_ids": alert_ids}
    if assignee:
        data["assignee"] = assignee
    if assignment_id is not None:
        data["assignment_id"] = assignment_id
    if reason:
        data["reason"] = reason
    return _run_alerts_openapi(lambda: _service(team, user_info).operate_alerts_batch(action, data))


@openapi_expose(
    path="alerts/shield-create",
    method="POST",
    schema=AlertShieldCreateRequestSerializer,
    response_schema=responses.Shield,
    inject="team_list_with_user",
    permission="shield_strategy-Add",
    permission_app="alarm",
    summary=f"创建告警屏蔽策略，归属当前认证用户（{_ORG_SCOPE}）",
)
def openapi_create_shield(
    name,
    match_type,
    match_rules=None,
    suppression_time=None,
    is_active=True,
    *,
    team=None,
    user_info=None,
):
    data = {
        "name": name,
        "match_type": match_type,
        "match_rules": match_rules or [],
        "suppression_time": suppression_time or {},
        "is_active": is_active,
    }
    return _run_alerts_openapi(lambda: _service(team, user_info).create_shield(data))


@openapi_expose(
    path="alerts/shield-operate",
    method="POST",
    schema=AlertShieldOperateRequestSerializer,
    response_schema=responses.Shield,
    inject="team_list_with_user",
    permission="shield_strategy-Edit",
    permission_app="alarm",
    summary=f"启用或停用本人创建的告警屏蔽策略（{_ORG_SCOPE}）",
)
def openapi_operate_shield(name, is_active, *, team=None, user_info=None):
    return _run_alerts_openapi(lambda: _service(team, user_info).operate_shield(name, is_active))


@openapi_expose(
    path="alerts/shield",
    method="PUT",
    schema=AlertShieldUpdateRequestSerializer,
    response_schema=responses.Shield,
    inject="team_list_with_user",
    permission="shield_strategy-Edit",
    permission_app="alarm",
    summary=f"按名称修改本人创建的告警屏蔽策略（{_ORG_SCOPE}）",
)
def openapi_update_shield(name, match_type, match_rules=None, suppression_time=None, *, team=None, user_info=None):
    data = {
        "name": name,
        "match_type": match_type,
        "match_rules": match_rules or [],
        "suppression_time": suppression_time or {},
    }
    return _run_alerts_openapi(lambda: _service(team, user_info).update_shield(data))


@openapi_expose(
    path="alerts/shield",
    method="DELETE",
    schema=AlertShieldDeleteRequestSerializer,
    response_schema=responses.Shield,
    inject="team_list_with_user",
    permission="shield_strategy-Delete",
    permission_app="alarm",
    summary=f"按名称删除本人创建的告警屏蔽策略；跨组织与不可见按不存在处理（{_ORG_SCOPE}）",
)
def openapi_delete_shield(name, *, team=None, user_info=None):
    return _run_alerts_openapi(lambda: _service(team, user_info).delete_shield(name))
