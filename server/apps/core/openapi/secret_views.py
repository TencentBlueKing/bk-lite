"""保留 api/open 路由的 API Secret 权限与响应格式。统一网关另有独立的 envelope。"""

from django.http import JsonResponse
from rest_framework.exceptions import APIException, MethodNotAllowed, NotAuthenticated, PermissionDenied, ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.views import APIView

from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.openapi.team_context import SecretTeamContext


def open_api_success(data=None, *, status_code=200):
    return JsonResponse(
        {"result": True, "data": data if data is not None else {}, "message": "", "code": "ok"},
        status=status_code,
    )


def open_api_error(error):
    return JsonResponse(
        {"result": False, "data": error.data, "message": error.message, "code": error.code},
        status=error.status_code,
    )


class APISecretRequired(BasePermission):
    def has_permission(self, request, view):
        return bool(getattr(request, "api_pass", False))


class SecretAPIView(APIView):
    context_class: type[SecretTeamContext]

    def permission_denied(self, request, message=None, code=None):
        if not getattr(request, "api_pass", False):
            raise self.context_class.error("auth.api_secret_required", "必须使用 API Secret", 403)
        return super().permission_denied(request, message=message, code=code)

    def handle_exception(self, exc):
        if isinstance(exc, self.context_class.error_type):
            return open_api_error(exc)
        if isinstance(exc, BaseAppException):
            return open_api_error(self.context_class.error("validation.failed", exc.message, 400))
        if isinstance(exc, NotAuthenticated):
            return open_api_error(self.context_class.error("auth.authentication_required", "需要认证", exc.status_code))
        if isinstance(exc, PermissionDenied):
            return open_api_error(self.context_class.error("permission.denied", "权限不足", exc.status_code))
        if isinstance(exc, MethodNotAllowed):
            return open_api_error(self.context_class.error("request.method_not_allowed", "请求方法不被允许", exc.status_code))
        if isinstance(exc, ValidationError):
            return open_api_error(self.context_class.error("validation.failed", "请求参数非法", exc.status_code))
        if isinstance(exc, APIException):
            return open_api_error(self.context_class.error("request.failed", "请求处理失败", exc.status_code))
        return super().handle_exception(exc)
