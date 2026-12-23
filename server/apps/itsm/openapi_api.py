from types import SimpleNamespace

from django.db.models import F, Q

from apps.core.openapi.decorators import openapi_expose
from apps.core.openapi.envelope import ErrorCode
from apps.core.openapi.serializers import PaginatedRequestSerializer
from apps.core.utils.viewset_utils import build_json_membership_query
from apps.itsm.flowable.client import FlowableError
from apps.itsm.models import FormModel, Service, Ticket, TicketTask, Workflow
from apps.itsm.openapi_serializers import (
    CatalogPageSerializer,
    TicketCreatedSerializer,
    TicketCreateRequestSerializer,
    TicketOperatedSerializer,
    TicketOperateRequestSerializer,
    TicketPageSerializer,
)
from apps.itsm.services.notify.recipients import active_users
from apps.itsm.services.service_access import visible_services
from apps.itsm.views.access import ticket_scope
from apps.system_mgmt.services.credential_scope import is_current_team_authorized


def _request(team, user_info):
    if not team or len(team) != 1 or type(team[0]) is not int or not user_info:
        return None
    username, domain = user_info.get("user"), user_info.get("domain")
    if not username or not domain:
        return None
    groups = active_users(domain).filter(username=username).values_list("group_list", flat=True).first()
    if not is_current_team_authorized(team[0], groups, is_superuser=False):
        return None
    return SimpleNamespace(user=SimpleNamespace(username=username, domain=domain, group_list=team), _api_current_team=team[0])


def _denied():
    return {"result": False, "code": ErrorCode.TEAM_OUT_OF_SCOPE, "message": "无权访问该组织或资源"}


def _by_team(rows, team):
    return rows.filter(build_json_membership_query(rows, "team", team))


def _page(rows, page, page_size, fields):
    start = (page - 1) * page_size
    return {"count": rows.count(), "items": list(rows.order_by("-id").values(*fields)[start : start + page_size])}


@openapi_expose(
    path="itsp/tickets",
    method="GET",
    schema=PaginatedRequestSerializer,
    response_schema=TicketPageSerializer,
    inject="team_list_with_user",
    permission="ticket-View",
    permission_app="itsp",
    summary="按组织查询工单",
)
def openapi_list_tickets(page=1, page_size=20, *, team=None, user_info=None):
    request = _request(team, user_info)
    if not request:
        return _denied()
    return _page(_by_team(ticket_scope(request), team), page, page_size, ("id", "sn", "title"))


@openapi_expose(
    path="itsp/tickets",
    method="POST",
    schema=TicketCreateRequestSerializer,
    response_schema=TicketCreatedSerializer,
    inject="team_list_with_user",
    permission="ticket-Add",
    permission_app="itsp",
    summary="按组织创建工单",
)
def openapi_create_ticket(workflow_key, title, *, team=None, user_info=None):
    request = _request(team, user_info)
    if not request:
        return _denied()
    domain = request.user.domain
    workflows = Workflow.objects.select_related("current_version").filter(
        domain=domain,
        key=workflow_key,
        is_enabled=True,
        current_version__domain=domain,
        current_version__workflow_id=F("pk"),
        current_version__is_published=True,
    )
    try:
        workflow = _by_team(workflows, team).get()
        services = visible_services(request, workflow_id=workflow.pk)
        service = services.get(Q(team=[]) | build_json_membership_query(services, "team", team))
        from apps.itsm.views.tickets import _service

        ticket = _service(request).create(workflow.current_version, {"title": title}, request.user.username, service=service, team_id=team[0])
    except (Workflow.DoesNotExist, Service.DoesNotExist, PermissionError):
        return _denied()
    except Service.MultipleObjectsReturned:
        return {"result": False, "message": "流程存在多个可申请服务，请从门户选择具体服务"}
    except ValueError:
        return {"result": False, "message": "服务配置或工单内容无效"}
    except FlowableError:
        return {"result": False, "message": "流程启动结果待核对，请先检查工单"}
    return {"id": ticket.id, "sn": ticket.sn}


@openapi_expose(
    path="itsp/tickets/operate",
    method="POST",
    schema=TicketOperateRequestSerializer,
    response_schema=TicketOperatedSerializer,
    inject="team_list_with_user",
    permission="ticket-Operate",
    permission_app="itsp",
    summary="按组织处理工单",
)
def openapi_operate_ticket(ticket_id, action, task_id=None, *, team=None, user_info=None):
    request = _request(team, user_info)
    if not request:
        return _denied()
    try:
        ticket = _by_team(ticket_scope(request).filter(pk=ticket_id), team).get()
        task = ticket.tasks.get(pk=task_id) if task_id is not None else None
        from apps.itsm.views.tickets import _service

        updated = _service(request).operate(ticket, task, action, {}, request.user.username)
    except (Ticket.DoesNotExist, TicketTask.DoesNotExist, PermissionError):
        return _denied()
    except ValueError:
        return {"result": False, "message": "工单操作无效"}
    except FlowableError:
        return {"result": False, "message": "办理结果待核对，请先检查工单"}
    return {"id": updated.id, "status": updated.status.key if updated.status_id else ""}


@openapi_expose(
    path="itsp/workflows",
    method="GET",
    schema=PaginatedRequestSerializer,
    response_schema=CatalogPageSerializer,
    inject="team_list_with_user",
    permission="workflow-View",
    permission_app="itsp",
    summary="按组织查询流程",
)
def openapi_list_workflows(page=1, page_size=20, *, team=None, user_info=None):
    request = _request(team, user_info)
    if not request:
        return _denied()
    rows = Workflow.objects.filter(domain=request.user.domain)
    return _page(_by_team(rows, team), page, page_size, ("id", "key", "name"))


@openapi_expose(
    path="itsp/forms",
    method="GET",
    schema=PaginatedRequestSerializer,
    response_schema=CatalogPageSerializer,
    inject="team_list_with_user",
    permission="form-View",
    permission_app="itsp",
    summary="按组织查询表单",
)
def openapi_list_forms(page=1, page_size=20, *, team=None, user_info=None):
    request = _request(team, user_info)
    if not request:
        return _denied()
    rows = FormModel.objects.filter(domain=request.user.domain)
    return _page(_by_team(rows, team), page, page_size, ("id", "key", "name"))
