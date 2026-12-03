from django.conf import settings
from django.contrib import auth
from django.db import InterfaceError, OperationalError
from django.utils.deprecation import MiddlewareMixin
from ipware import get_client_ip
from rest_framework import status

from apps.core.logger import logger
from apps.core.utils.loader import LanguageLoader
from apps.core.utils.web_utils import WebUtils


class APISecretMiddleware(MiddlewareMixin):
    """API令牌认证中间件"""

    API_PASS_ATTR = "api_pass"

    def _get_loader(self, request=None, *, use_user=True) -> LanguageLoader:
        """获取基于用户locale的LanguageLoader"""
        locale = getattr(request, "LANGUAGE_CODE", None) or "en"
        if use_user and request and hasattr(request, "user") and hasattr(request.user, "locale"):
            locale = request.user.locale or "en"
        return LanguageLoader(app="core", default_lang=locale)

    def process_request(self, request):
        """处理请求的API令牌验证"""
        # 获取API令牌
        token = self._get_api_token(request)
        if token is None:
            setattr(request, self.API_PASS_ATTR, False)
            return None

        # 验证令牌并进行用户认证
        try:
            user = auth.authenticate(request=request, api_token=token)
            if user is not None:
                return self._handle_successful_auth(request, user)
            else:
                return self._handle_failed_auth(request)

        except (OperationalError, InterfaceError):
            logger.exception("API令牌验证期间数据库暂不可用")
            loader = self._get_loader(request, use_user=False)
            return WebUtils.response_error(
                error_message=loader.get("error.service_unavailable", "Service temporarily unavailable"),
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except Exception as e:
            logger.error("API令牌验证异常: %s", str(e))
            loader = self._get_loader(request, use_user=False)
            return WebUtils.response_error(
                error_message=loader.get("error.token_validation_failed", "Token validation failed"),
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def _get_api_token(self, request):
        """从请求头中获取API令牌"""
        header_name = getattr(settings, "API_TOKEN_HEADER_NAME", None)
        if not header_name:
            logger.error("API_TOKEN_HEADER_NAME配置缺失")
            return None

        return request.META.get(header_name)

    def _handle_successful_auth(self, request, user):
        """处理认证成功的情况"""
        setattr(request, self.API_PASS_ATTR, True)
        auth.login(request, user)

        # 确保会话密钥存在
        if not request.session.session_key:
            request.session.cycle_key()

        # API Key 调用不携带 current_team cookie，用 API Key 绑定的组织自动填充
        # 使用 request._api_current_team 属性（而非直接写 request.COOKIES 只读 dict）
        # 下游通过 apps.core.utils.team_utils.get_current_team(request) 统一读取
        if not request.COOKIES.get("current_team"):
            group_list = getattr(user, "group_list", [])
            if group_list:
                request._api_current_team = str(group_list[0])

        return None

    def _handle_failed_auth(self, request):
        """处理认证失败的情况"""
        client_ip, _ = get_client_ip(request)
        logger.warning("API令牌验证失败 - IP: %s, 路径: %s", client_ip or "unknown", request.path)

        loader = self._get_loader(request, use_user=False)
        return WebUtils.response_error(
            error_message=loader.get("error.token_validation_failed", "Token validation failed"), status_code=status.HTTP_403_FORBIDDEN
        )
