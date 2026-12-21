"""
请求耗时记录中间件
记录每个请求的处理时间，并可选记录慢请求
"""
import time

from django.conf import settings
from django.db import connection
from django.utils.deprecation import MiddlewareMixin

from apps.core.logger import logger
from apps.core.utils.request_stages import begin_stages, end_stages, record_query, server_timing_header, stage_log_text, stage_timing_enabled


class RequestTimingMiddleware(MiddlewareMixin):
    """记录请求处理耗时的中间件"""

    # 慢请求阈值（毫秒），超过此阈值会记录WARNING日志
    SLOW_REQUEST_THRESHOLD_MS = getattr(settings, "SLOW_REQUEST_THRESHOLD_MS", 1000)

    # 是否在响应头中添加耗时信息（开发环境建议开启）
    ADD_TIMING_HEADER = getattr(settings, "ADD_REQUEST_TIMING_HEADER", settings.DEBUG)

    # 排除路径（不记录日志的路径前缀）
    EXCLUDE_PATHS = [
        "/static/",
        "/media/",
        "/favicon.ico",
        "/health/",
        "/ping/",
    ]

    # 精确匹配排除路径（完全匹配才排除）
    EXCLUDE_EXACT_PATHS = [
        "/",  # 排除根路径（通常是健康检查或负载均衡器探针）
    ]

    SIDECAR_OPEN_API_PATH_PREFIXES = [
        "/node_mgmt/open_api/node",
        "/api/v1/node_mgmt/open_api/node",
    ]

    def process_request(self, request):
        """记录请求开始时间"""
        request._start_time = time.time()
        if stage_timing_enabled():
            request._stage_token = begin_stages()
            request._stage_db_wrapper = _db_execute_wrapper
            connection.execute_wrappers.append(request._stage_db_wrapper)
        return None

    def process_response(self, request, response):
        """计算并记录请求耗时"""
        self._clear_stage_wrapper(request)
        if not hasattr(request, "_start_time"):
            self._end_stages(request)
            return response

        # 计算耗时（毫秒）
        elapsed_time = (time.time() - request._start_time) * 1000

        # 检查是否需要排除
        if self._should_exclude(request.path):
            self._end_stages(request)
            return response

        # 添加响应头（可选）
        if self.ADD_TIMING_HEADER:
            response["X-Request-Time"] = f"{elapsed_time:.2f}ms"
        if getattr(request, "_stage_token", None) is not None:
            header = server_timing_header()
            if header:
                response["Server-Timing"] = header

        # 记录日志
        self._log_request(request, response, elapsed_time)
        self._end_stages(request)

        return response

    def process_exception(self, request, exception):
        self._clear_stage_wrapper(request)
        return None

    @staticmethod
    def _clear_stage_wrapper(request):
        wrapper = getattr(request, "_stage_db_wrapper", None)
        if wrapper is None:
            return
        try:
            connection.execute_wrappers.remove(wrapper)
        except ValueError:
            pass
        request._stage_db_wrapper = None

    @staticmethod
    def _end_stages(request):
        token = getattr(request, "_stage_token", None)
        if token is None:
            return
        end_stages(token)
        request._stage_token = None

    def _should_exclude(self, path):
        """判断是否应该排除此路径"""
        # 精确匹配排除
        if path in self.EXCLUDE_EXACT_PATHS:
            return True
        # 前缀匹配排除
        return any(path.startswith(prefix) for prefix in self.EXCLUDE_PATHS)

    def _is_sidecar_open_api_path(self, path):
        return any(path.startswith(prefix) for prefix in self.SIDECAR_OPEN_API_PATH_PREFIXES)

    def _log_request(self, request, response, elapsed_time_ms):
        """记录请求日志"""
        method = request.method
        path = request.path
        status_code = response.status_code

        # 构建日志消息
        log_message = f"Request: {method} {path} - {status_code} - {elapsed_time_ms:.2f}ms"

        # 根据耗时和状态码选择日志级别
        if elapsed_time_ms > self.SLOW_REQUEST_THRESHOLD_MS:
            stages = stage_log_text() if getattr(request, "_stage_token", None) is not None else ""
            if stages:
                logger.warning(
                    "Slow %s (threshold: %sms) stages=%s",
                    log_message,
                    self.SLOW_REQUEST_THRESHOLD_MS,
                    stages,
                )
            else:
                logger.warning("Slow %s (threshold: %sms)", log_message, self.SLOW_REQUEST_THRESHOLD_MS)
        elif status_code >= 500:
            logger.error(log_message)
        elif status_code >= 400:
            logger.warning(log_message)
        elif self._is_sidecar_open_api_path(path):
            # Sidecar 会高频轮询这些接口，成功请求不逐条记录，避免淹没异常日志。
            return
        else:
            logger.info(log_message)


def _db_execute_wrapper(execute, sql, params, many, context):
    started = time.perf_counter()
    try:
        return execute(sql, params, many, context)
    finally:
        record_query(time.perf_counter() - started)
