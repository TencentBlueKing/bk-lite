"""Sidecar 周期请求的进程内并发闸门。

只声明异步：每个事件循环最多放行固定数量的 sidecar 周期请求。
同步栈由 Django 用 async_to_sync 适配，每次调用使用新的事件循环，不会跨请求排队。
"""

import asyncio
import time
from typing import ClassVar

from asgiref.sync import iscoroutinefunction, markcoroutinefunction
from django.conf import settings

from apps.core.logger import logger
from apps.core.utils.web_utils import WebUtils

# server/urls.py 的 api/{API_VERSION}/{app}/ 与 node_mgmt open_api 路由拼出的周期接口前缀。
SIDECAR_PERIODIC_PATH = "/api/v1/node_mgmt/open_api/node"
_SIDECAR_PERIODIC_PREFIX = SIDECAR_PERIODIC_PATH + "/"
_QUEUE_TIMEOUT_WINDOW_SECONDS = 60
_QUEUE_TIMEOUT_LOG = "event=sidecar_gate_queue_timeout timed_out=%s window_seconds=%s limit=%s queue_timeout_seconds=%s"


def _is_sidecar_periodic_path(path):
    return path == SIDECAR_PERIODIC_PATH or path.startswith(_SIDECAR_PERIODIC_PREFIX)


def _monotonic():
    return time.monotonic()


class SidecarGateMiddleware:
    """异步闸门。同步调用方由 Django 的 async_to_sync 包住本实例。"""

    sync_capable = False
    async_capable = True

    # 每个事件循环一份。闭环后的循环在下次取用时丢掉，避免信号量绑到旧循环。
    _semaphores: ClassVar[dict] = {}
    _window_started_at = None
    _window_timeouts = 0

    def __init__(self, get_response):
        self.get_response = get_response
        if iscoroutinefunction(self.get_response):
            markcoroutinefunction(self)

    def __call__(self, request):
        return self._handle_async(request)

    async def _handle_async(self, request):
        if not _is_sidecar_periodic_path(request.path):
            return await self.get_response(request)

        limit = settings.SIDECAR_GATE_CONCURRENCY_PER_WORKER
        if limit <= 0:
            return await self.get_response(request)

        queue_timeout = settings.SIDECAR_GATE_QUEUE_TIMEOUT_SECONDS
        semaphore = self._semaphore(limit)
        acquired = False
        try:
            async with asyncio.timeout(queue_timeout):
                await semaphore.acquire()
                acquired = True
        except TimeoutError:
            if acquired:
                semaphore.release()
        except asyncio.CancelledError:
            if acquired:
                semaphore.release()
            raise
        else:
            try:
                return await self.get_response(request)
            finally:
                semaphore.release()

        # 只有排队超时会落到这里。取消继续上抛，已拿到名额的请求在 else 中返回。
        self._record_queue_timeout(limit, queue_timeout)
        response = WebUtils.response_error(error_message="Sidecar request queue timeout", status_code=503)
        # django.request 会把每个 5xx 记成 ERROR，排队超时只由窗口日志汇总。
        response._has_been_logged = True
        return response

    @classmethod
    def _semaphore(cls, limit):
        loop = asyncio.get_running_loop()
        for loop_id, (cached_loop, _cached_semaphore) in list(cls._semaphores.items()):
            if cached_loop.is_closed():
                del cls._semaphores[loop_id]

        cached = cls._semaphores.get(id(loop))
        if cached is not None and cached[0] is loop:
            return cached[1]

        semaphore = asyncio.Semaphore(limit)
        cls._semaphores[id(loop)] = (loop, semaphore)
        return semaphore

    @classmethod
    def _record_queue_timeout(cls, limit, queue_timeout_seconds):
        """每个进程 60 秒一个窗口：窗口内第一次超时立即记，其余只计数。

        进程里的第一条把 timed_out 记为 1。之后每个新窗口的第一条记上个窗口的累计次数。
        """
        now = _monotonic()
        started_at = cls._window_started_at
        if started_at is not None and now - started_at < _QUEUE_TIMEOUT_WINDOW_SECONDS:
            cls._window_timeouts += 1
            return

        timed_out = 1 if started_at is None else cls._window_timeouts
        cls._window_started_at = now
        cls._window_timeouts = 1
        logger.warning(_QUEUE_TIMEOUT_LOG, timed_out, _QUEUE_TIMEOUT_WINDOW_SECONDS, limit, queue_timeout_seconds)
