"""ITSM 请求边界：统一对象范围与预期错误响应。"""

import json
from functools import wraps

from django.core.exceptions import ObjectDoesNotExist
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404
from minio.error import S3Error
from urllib3.exceptions import HTTPError

from apps.core.utils.web_utils import WebUtils
from apps.itsm.flowable.client import FlowableError
from apps.itsm.models import Ticket
from apps.itsm.services.ticket.actions import NodeActionValidationError
from apps.itsm.utils.i18n import itsm_message, localize_itsm_error_detail, localize_itsm_exception


def api_errors(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        request = args[0] if args else None
        try:
            return view(*args, **kwargs)
        except (ObjectDoesNotExist, Http404):
            return WebUtils.response_error(itsm_message(request, "error.record_not_found", "记录不存在"), status_code=404)
        except (S3Error, HTTPError):
            return WebUtils.response_error(itsm_message(request, "error.attachment_storage_unavailable", "附件存储暂不可用，请重试"), status_code=502)
        except FlowableError:
            return WebUtils.response_error(itsm_message(request, "error.flowable_unavailable", "流程引擎暂不可用，操作未完成"), status_code=502)
        except PermissionError:
            return WebUtils.response_403(itsm_message(request, "error.permission_denied", "无权执行此操作"))
        except NodeActionValidationError as exc:
            return WebUtils.response_error(error_message=localize_itsm_exception(request, exc))
        except (ValueError, KeyError, TypeError) as exc:
            errors = exc.args[0] if exc.args and isinstance(exc.args[0], dict) else {}
            errors = localize_itsm_error_detail(request, errors)
            return WebUtils.response_error({"errors": errors}, itsm_message(request, "error.request_validation_failed", "请求参数或表单校验失败"))

    return wrapped


def json_object(request):
    if not request.body:
        return {}
    payload = json.loads(request.body.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError({"body": ["请求体必须为 JSON 对象"]})
    return payload


def domain_of(request):
    return getattr(request.user, "domain", "") or ""


def ticket_scope(request):
    return Ticket.objects.filter(domain=domain_of(request)).visible_to(
        getattr(request.user, "username", ""),
        see_all=bool(getattr(request.user, "is_superuser", False)),
        domain=domain_of(request),
    )


def get_ticket(request, ticket_id):
    return get_object_or_404(ticket_scope(request), id=ticket_id)


def has_permission(request, permission):
    if getattr(request.user, "is_superuser", False):
        return True
    permissions = getattr(request.user, "permission", {})
    return permission in (permissions.get("itsp", set()) if isinstance(permissions, dict) else permissions)


def method_permission(read, write):
    """同一资源的查询与写入使用各自的菜单权限。"""
    from apps.core.decorators.api_permission import HasPermission

    def decorate(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            request = args[0] if hasattr(args[0], "method") else args[1]
            permission = read if request.method in {"GET", "HEAD"} else write
            return HasPermission(permission)(view)(*args, **kwargs)

        return wrapped

    return decorate


def list_page(params, rows, *, prefix=""):
    size = int(params.get(f"{prefix}page_size", 20))
    number = int(params.get(f"{prefix}page", 1))
    if size not in (10, 20, 50, 100) or number < 1:
        raise ValueError("分页参数无效")
    return Paginator(rows, size).get_page(number)
