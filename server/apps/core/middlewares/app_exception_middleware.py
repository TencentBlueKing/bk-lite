from typing import Optional

from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.logger import logger, safe_exception_info, safe_log_value
from apps.core.utils.web_utils import WebUtils
from django.http import HttpRequest, HttpResponse
from django.utils.deprecation import MiddlewareMixin
from ipware import get_client_ip
from rest_framework.exceptions import APIException


class AppExceptionMiddleware(MiddlewareMixin):
    def process_exception(self, request: HttpRequest, exception: Exception) -> Optional[HttpResponse]:
        """
        app后台错误统一处理

        Args:
            request: Django请求对象
            exception: 捕获的异常对象

        Returns:
            HttpResponse: 错误响应或None
        """
        try:
            # 处理用户主动抛出的异常
            if isinstance(exception, BaseAppException):
                return self._handle_app_exception(request, exception)

            # 处理 DRF APIException（包括 PermissionDenied, AuthenticationFailed 等）
            if isinstance(exception, APIException):
                return self._handle_api_exception(request, exception)

            # 处理未捕获的系统异常
            return self._handle_system_exception(request, exception)

        except Exception as middleware_error:
            logger.critical(
                "exception_middleware_failed failed_stage=render_response error_type=%s original_error_type=%s path=%s",
                type(middleware_error).__name__,
                type(exception).__name__,
                safe_log_value(getattr(request, "path", "unknown")),
                exc_info=safe_exception_info(middleware_error),
            )
            return WebUtils.response_error(error_message="系统异常,请联系管理员处理", status_code=500)

    def _handle_app_exception(self, request: HttpRequest, exception: BaseAppException) -> HttpResponse:
        """
        处理业务异常

        Args:
            request: Django请求对象
            exception: 业务异常对象

        Returns:
            HttpResponse: 错误响应
        """
        logger.log(
            exception.LOG_LEVEL,
            "app_exception_response error_type=%s error_code=%s method=%s path=%s",
            type(exception).__name__,
            exception.ERROR_CODE,
            safe_log_value(getattr(request, "method", "unknown"), max_length=16),
            safe_log_value(getattr(request, "path", "unknown")),
        )

        return WebUtils.response_error(error_message=exception.message, status_code=exception.STATUS_CODE)

    def _handle_api_exception(self, request: HttpRequest, exception: APIException) -> HttpResponse:
        """
        处理 DRF APIException

        Args:
            request: Django请求对象
            exception: DRF APIException 对象

        Returns:
            HttpResponse: 错误响应
        """
        client_ip, _ = get_client_ip(request)
        username = self._get_username(request)

        # 获取异常消息
        detail = exception.detail
        if isinstance(detail, dict):
            error_message = str(detail)
        elif isinstance(detail, list):
            error_message = "; ".join(str(d) for d in detail)
        else:
            error_message = str(detail)

        logger.warning(
            "API异常 - %s [%s] %s %s - 用户: %s - %s",
            type(exception).__name__,
            client_ip or "unknown",
            getattr(request, "method", "unknown"),
            getattr(request, "path", "unknown"),
            username,
            error_message,
        )

        return WebUtils.response_error(error_message=error_message, status_code=exception.status_code)

    def _handle_system_exception(self, request: HttpRequest, exception: Exception) -> HttpResponse:
        """
        处理系统异常

        Args:
            request: Django请求对象
            exception: 系统异常对象

        Returns:
            HttpResponse: 错误响应
        """
        client_ip, _ = get_client_ip(request)
        username = self._get_username(request)

        logger.error(
            "系统异常 - %s [%s] %s %s - 用户: %s - %s",
            type(exception).__name__,
            client_ip or "unknown",
            getattr(request, "method", "unknown"),
            getattr(request, "path", "unknown"),
            username,
            str(exception),
            exc_info=True,
        )

        return WebUtils.response_error(error_message="系统异常,请联系管理员处理", status_code=500)

    def _get_username(self, request: HttpRequest) -> str:
        """
        安全获取用户名

        Args:
            request: Django请求对象

        Returns:
            str: 用户名或匿名标识
        """
        try:
            if hasattr(request, "user") and hasattr(request.user, "username"):
                return request.user.username
        except Exception:
            # 防止用户对象访问异常
            pass
        return "anonymous"
