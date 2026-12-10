"""Sidecar 周期请求并发闸门。

覆盖 specs/changes/sidecar-db-concurrency-gate 的测试约定：路径范围、限流、
先到先得、排队超时、名额不泄漏、关闭开关、真实 ASGI 装配、同步客户端结果和超时日志。
"""

import asyncio
import json
import logging
import threading

import pytest
from asgiref.sync import iscoroutinefunction
from django.core.handlers.exception import convert_exception_to_response
from django.http import HttpResponse
from django.test import Client
from rest_framework.response import Response

from apps.core.middlewares.sidecar_gate_middleware import SidecarGateMiddleware

GATE_MIDDLEWARE = "apps.core.middlewares.sidecar_gate_middleware.SidecarGateMiddleware"
QUEUE_TIMEOUT_LOG = "event=sidecar_gate_queue_timeout timed_out=%s window_seconds=%s limit=%s queue_timeout_seconds=%s"
QUEUE_TIMEOUT_MESSAGE = "Sidecar request queue timeout"

SIDECAR_PATHS = (
    "/api/v1/node_mgmt/open_api/node",
    "/api/v1/node_mgmt/open_api/node/sidecar/collectors",
    "/api/v1/node_mgmt/open_api/node/sidecar/configurations/render/node-1/cfg-1",
    "/api/v1/node_mgmt/open_api/node/sidecar/env_config/node-1/cfg-1",
    "/api/v1/node_mgmt/open_api/node/sidecars/node-1",
)
OPEN_PATHS = (
    "/api/v1/node_mgmt/open_api/download/fusion_collector/1",
    "/api/v1/node_mgmt/open_api/installer/render",
    "/api/v1/node_mgmt/node/1",
    "/api/v1/system_mgmt/users/",
    "/api/v1/node_mgmt/open_api/nodex",
)
HOLDER_PATH = SIDECAR_PATHS[0]


class _Request:
    def __init__(self, path, *, meta=None, body=b""):
        self.path = path
        self.META = {} if meta is None else meta
        self.body = body


@pytest.fixture(autouse=True)
def _reset_gate_state():
    SidecarGateMiddleware._window_started_at = None
    SidecarGateMiddleware._window_timeouts = 0
    SidecarGateMiddleware._semaphores.clear()
    yield
    SidecarGateMiddleware._window_started_at = None
    SidecarGateMiddleware._window_timeouts = 0
    SidecarGateMiddleware._semaphores.clear()


def _configure(settings, limit, queue_timeout):
    settings.SIDECAR_GATE_CONCURRENCY_PER_WORKER = limit
    settings.SIDECAR_GATE_QUEUE_TIMEOUT_SECONDS = queue_timeout


def _http_response(body=b"ok", status=200, etag='"v"'):
    response = HttpResponse(body, status=status)
    response["ETag"] = etag
    return response


def _timeout_body(response):
    return json.loads(response.content)


def _gate_logs(caplog):
    return [record for record in caplog.records if record.msg == QUEUE_TIMEOUT_LOG]


def _full_log_text(record):
    formatter = logging.Formatter("%(levelname)s %(name)s %(pathname)s %(funcName)s %(message)s")
    text = formatter.format(record)
    if record.exc_info:
        text += "\n" + formatter.formatException(record.exc_info)
    if record.stack_info:
        text += "\n" + record.stack_info
    if isinstance(record.args, tuple):
        text += "\n" + " ".join(str(arg) for arg in record.args)
    return text


async def _spin_until(predicate):
    for _ in range(100):
        if predicate():
            return
        await asyncio.sleep(0)
    raise AssertionError("condition was not met")


async def _assert_exact_capacity(settings, limit, path):
    """放行中的请求结束后，同时在视图内的请求数必须正好是 limit。"""
    settings.SIDECAR_GATE_QUEUE_TIMEOUT_SECONDS = 5
    in_view = 0
    release = asyncio.Event()
    filled = asyncio.Event()

    async def get_response(request):
        nonlocal in_view
        in_view += 1
        if in_view >= limit:
            filled.set()
        await release.wait()
        in_view -= 1
        return HttpResponse(b"ok", status=200)

    middleware = SidecarGateMiddleware(get_response)
    admitted = [asyncio.create_task(middleware(_Request(path))) for _ in range(limit)]
    await asyncio.wait_for(filled.wait(), timeout=2)
    waiting_before = len(_waiter_count(asyncio.get_running_loop()))
    extra = asyncio.create_task(middleware(_Request(path)))
    await _spin_until(lambda: extra.done() or len(_waiter_count(asyncio.get_running_loop())) > waiting_before)
    assert in_view == limit
    assert extra.done() is False
    release.set()
    results = await asyncio.gather(*admitted, extra)
    assert [result.status_code for result in results] == [200] * (limit + 1)
    assert [result.content for result in results] == [b"ok"] * (limit + 1)


def _queued(loop):
    cached = SidecarGateMiddleware._semaphores.get(id(loop))
    if cached is None:
        return False
    waiters = cached[1]._waiters
    return bool(waiters) and any(not waiter.done() for waiter in waiters)


def test_only_sidecar_periodic_paths_take_permits(settings):
    _configure(settings, limit=1, queue_timeout=5)

    async def scenario():
        entered = []
        release = asyncio.Event()

        async def get_response(request):
            entered.append(request.path)
            response = HttpResponse(request.path.encode(), status=200)
            response["ETag"] = '"open"'
            if request.path in SIDECAR_PATHS:
                await release.wait()
            return response

        middleware = SidecarGateMiddleware(get_response)
        holder = asyncio.create_task(middleware(_Request(HOLDER_PATH)))
        await _spin_until(lambda: HOLDER_PATH in entered)

        open_tasks = [asyncio.create_task(middleware(_Request(path))) for path in OPEN_PATHS]
        open_results = await asyncio.wait_for(asyncio.gather(*open_tasks), timeout=1)
        for path, result in zip(OPEN_PATHS, open_results):
            assert result.status_code == 200
            assert result.content == path.encode()
            assert result["ETag"] == '"open"'

        other_paths = SIDECAR_PATHS[1:]
        other_tasks = [asyncio.create_task(middleware(_Request(path))) for path in other_paths]
        await _spin_until(lambda: _queued(asyncio.get_running_loop()))
        assert entered.count(HOLDER_PATH) == 1
        assert [path for path in entered if path in OPEN_PATHS] == list(OPEN_PATHS)
        assert all(path not in entered for path in other_paths)

        release.set()
        holder_result = await holder
        other_results = await asyncio.gather(*other_tasks)
        assert holder_result.content == HOLDER_PATH.encode()
        assert [result.content.decode() for result in other_results] == list(other_paths)

    asyncio.run(scenario())


def test_concurrency_limit_returns_the_view_response(settings):
    _configure(settings, limit=2, queue_timeout=5)

    async def scenario():
        in_view = 0
        max_in_view = 0
        reached = asyncio.Event()
        release = asyncio.Event()
        issued = {}

        async def get_response(request):
            nonlocal in_view, max_in_view
            in_view += 1
            max_in_view = max(max_in_view, in_view)
            response = HttpResponse(b"payload", status=200)
            response["ETag"] = '"etag-keep"'
            issued[id(response)] = response
            if in_view >= 2:
                reached.set()
            await release.wait()
            in_view -= 1
            return response

        middleware = SidecarGateMiddleware(get_response)
        tasks = [asyncio.create_task(middleware(_Request(SIDECAR_PATHS[index % 5]))) for index in range(5)]
        try:
            await asyncio.wait_for(reached.wait(), timeout=2)
            await _spin_until(lambda: _queued(asyncio.get_running_loop()))
            assert in_view == 2
            assert max_in_view == 2
        finally:
            release.set()
        results = await asyncio.gather(*tasks)
        assert max_in_view == 2
        assert len(issued) == 5
        for result in results:
            assert issued[id(result)] is result
            assert result.status_code == 200
            assert result.content == b"payload"
            assert result["ETag"] == '"etag-keep"'
            assert not hasattr(result, "_has_been_logged")

    asyncio.run(scenario())


def test_waiting_requests_enter_in_arrival_order(settings):
    _configure(settings, limit=1, queue_timeout=5)

    async def scenario():
        entered = []
        releases = []

        async def get_response(request):
            entered.append(request.path)
            release = asyncio.Event()
            releases.append(release)
            await release.wait()
            return HttpResponse(request.path.encode(), status=200)

        middleware = SidecarGateMiddleware(get_response)
        paths = [f"/api/v1/node_mgmt/open_api/node/sidecars/{label}" for label in ("a", "b", "c")]
        first = asyncio.create_task(middleware(_Request(paths[0])))
        await _spin_until(lambda: entered == [paths[0]])
        second = asyncio.create_task(middleware(_Request(paths[1])))
        await _spin_until(lambda: _queued(asyncio.get_running_loop()))
        third = asyncio.create_task(middleware(_Request(paths[2])))
        await _spin_until(lambda: len(_waiter_count(asyncio.get_running_loop())) == 2)
        assert entered == [paths[0]]

        releases[0].set()
        await _spin_until(lambda: entered == paths[:2])
        releases[1].set()
        await _spin_until(lambda: entered == paths)
        releases[2].set()
        results = await asyncio.gather(first, second, third)
        assert [result.content.decode() for result in results] == paths
        assert entered == paths

    asyncio.run(scenario())


def _waiter_count(loop):
    cached = SidecarGateMiddleware._semaphores.get(id(loop))
    if cached is None or not cached[1]._waiters:
        return []
    return [waiter for waiter in cached[1]._waiters if not waiter.done()]


def test_queue_timeout_returns_503_without_calling_the_view(settings):
    _configure(settings, limit=1, queue_timeout=0.01)

    async def scenario():
        calls = []
        entered = asyncio.Event()
        release = asyncio.Event()
        view_response = _http_response(b"held", status=200, etag='"held"')

        async def get_response(request):
            calls.append(request.path)
            entered.set()
            await release.wait()
            return view_response

        middleware = SidecarGateMiddleware(get_response)
        holder = asyncio.create_task(middleware(_Request(HOLDER_PATH)))
        await entered.wait()
        rejected = await asyncio.wait_for(middleware(_Request(SIDECAR_PATHS[1])), timeout=2)
        assert rejected.status_code == 503
        assert _timeout_body(rejected) == {"data": {}, "result": False, "message": QUEUE_TIMEOUT_MESSAGE}
        assert calls == [HOLDER_PATH]
        release.set()
        assert await holder is view_response

    asyncio.run(scenario())


def test_view_exception_keeps_its_identity_and_releases_the_permit(settings):
    _configure(settings, limit=2, queue_timeout=5)
    boom = RuntimeError("boom")

    async def scenario():
        async def get_response(request):
            raise boom

        middleware = SidecarGateMiddleware(get_response)
        with pytest.raises(RuntimeError) as caught:
            await middleware(_Request(HOLDER_PATH))
        assert caught.value is boom
        await _assert_exact_capacity(settings, 2, HOLDER_PATH)

    asyncio.run(scenario())


def test_queue_timeout_does_not_leak_a_permit(settings):
    _configure(settings, limit=2, queue_timeout=0.01)

    async def scenario():
        entered = 0
        release = asyncio.Event()

        async def get_response(request):
            nonlocal entered
            entered += 1
            await release.wait()
            return HttpResponse(b"held", status=200)

        middleware = SidecarGateMiddleware(get_response)
        holders = [asyncio.create_task(middleware(_Request(HOLDER_PATH))) for _ in range(2)]
        await _spin_until(lambda: entered == 2)
        rejected = await asyncio.wait_for(middleware(_Request(SIDECAR_PATHS[1])), timeout=2)
        assert rejected.status_code == 503
        assert _timeout_body(rejected)["message"] == QUEUE_TIMEOUT_MESSAGE
        assert entered == 2
        release.set()
        await asyncio.gather(*holders)
        await _assert_exact_capacity(settings, 2, HOLDER_PATH)

    asyncio.run(scenario())


def test_cancel_while_queued_does_not_leak_a_permit(settings):
    _configure(settings, limit=2, queue_timeout=5)

    async def scenario():
        entered = 0
        release = asyncio.Event()

        async def get_response(request):
            nonlocal entered
            entered += 1
            await release.wait()
            return HttpResponse(b"held", status=200)

        middleware = SidecarGateMiddleware(get_response)
        holders = [asyncio.create_task(middleware(_Request(HOLDER_PATH))) for _ in range(2)]
        await _spin_until(lambda: entered == 2)
        waiter = asyncio.create_task(middleware(_Request(SIDECAR_PATHS[2])))
        await _spin_until(lambda: _queued(asyncio.get_running_loop()))
        assert entered == 2
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter
        assert entered == 2
        release.set()
        await asyncio.gather(*holders)
        await _assert_exact_capacity(settings, 2, HOLDER_PATH)

    asyncio.run(scenario())


@pytest.mark.parametrize("limit", [0, -1])
def test_non_positive_limit_lets_requests_through(settings, limit):
    _configure(settings, limit=limit, queue_timeout=0.01)

    async def scenario():
        current = 0
        peak = 0
        opened = asyncio.Event()

        async def get_response(request):
            nonlocal current, peak
            current += 1
            peak = max(peak, current)
            if current == 8:
                opened.set()
            await opened.wait()
            current -= 1
            return HttpResponse(b"open", status=200)

        middleware = SidecarGateMiddleware(get_response)
        tasks = [asyncio.create_task(middleware(_Request(SIDECAR_PATHS[index % 5]))) for index in range(8)]
        await asyncio.wait_for(opened.wait(), timeout=2)
        assert peak == 8
        results = await asyncio.gather(*tasks)
        assert [result.status_code for result in results] == [200] * 8
        assert [result.content for result in results] == [b"open"] * 8

    asyncio.run(scenario())


def _asgi_scope(path):
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [(b"host", b"testserver")],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
        "root_path": "",
    }


async def _invoke_asgi(app, path):
    messages = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        messages.append(message)

    await app(_asgi_scope(path), receive, send)
    status = next(message["status"] for message in messages if message["type"] == "http.response.start")
    body = b"".join(message.get("body", b"") for message in messages if message["type"] == "http.response.body")
    return status, body


@pytest.mark.django_db
def test_asgi_entrypoint_loads_async_gate_and_times_out_the_second_sidecar(settings, monkeypatch, caplog):
    """经过真实 load_middleware(is_async=True) 后，闸门必须是最外层协程。"""
    caplog.set_level(logging.DEBUG, logger="django.request")
    _configure(settings, limit=1, queue_timeout=0.05)
    entered = threading.Event()
    release = threading.Event()

    def holding_server_info(self, request):
        entered.set()
        release.wait(timeout=5)
        return Response({"version": "held"})

    # 路由在首次导入 urls 时按 @action 注册。先解析真实路由，再替换视图。
    from django.urls import resolve

    assert resolve(HOLDER_PATH).url_name == "open_node-server-info"
    monkeypatch.setattr("apps.node_mgmt.views.sidecar.OpenSidecarViewSet.server_info", holding_server_info)
    from apps.core.asgi import get_asgi_application

    app = get_asgi_application()
    chain = app._middleware_chain
    wrapped = chain.__wrapped__
    assert iscoroutinefunction(chain)
    assert isinstance(wrapped, SidecarGateMiddleware)
    assert iscoroutinefunction(wrapped)
    assert SidecarGateMiddleware.sync_capable is False
    assert SidecarGateMiddleware.async_capable is True

    async def scenario():
        holder = asyncio.create_task(_invoke_asgi(app, HOLDER_PATH))
        try:
            entered_in_time = await asyncio.to_thread(entered.wait, 2)
            if not entered_in_time:
                status, body = await holder
                raise AssertionError((status, body[:800]))
            other = asyncio.create_task(_invoke_asgi(app, OPEN_PATHS[-1]))
            second = asyncio.create_task(_invoke_asgi(app, SIDECAR_PATHS[1]))
            other_status, other_body = await asyncio.wait_for(other, timeout=2)
            assert release.is_set() is False
            assert other_status != 503
            assert QUEUE_TIMEOUT_MESSAGE.encode() not in other_body
            second_status, second_body = await asyncio.wait_for(second, timeout=2)
            assert second_status == 503
            assert json.loads(second_body) == {"data": {}, "result": False, "message": QUEUE_TIMEOUT_MESSAGE}
            assert release.is_set() is False
        finally:
            release.set()
        holder_status, holder_body = await asyncio.wait_for(holder, timeout=2)
        assert holder_status == 200
        assert b"held" in holder_body

    asyncio.run(scenario())
    django_request_errors = [record.getMessage() for record in caplog.records if record.name == "django.request" and record.levelno >= logging.ERROR]
    assert django_request_errors == []


@pytest.mark.django_db
def test_sync_client_sidecar_response_matches_without_gate(settings):
    _configure(settings, limit=1, queue_timeout=0.01)
    path = "/api/v1/node_mgmt/open_api/node?node_id=node-sync-1"
    gated = Client().get(path)
    settings.MIDDLEWARE = tuple(item for item in settings.MIDDLEWARE if item != GATE_MIDDLEWARE)
    plain = Client().get(path)
    assert (gated.status_code, gated.content) == (plain.status_code, plain.content)
    assert QUEUE_TIMEOUT_MESSAGE.encode() not in gated.content


def test_successful_async_request_is_not_logged(settings, caplog):
    _configure(settings, limit=1, queue_timeout=5)
    caplog.set_level(logging.DEBUG, logger="app")
    response = _http_response(b"served", status=200, etag='"served"')

    async def scenario():
        async def get_response(request):
            return response

        middleware = SidecarGateMiddleware(get_response)
        request = _Request(HOLDER_PATH, meta={"HTTP_AUTHORIZATION": "Bearer quiet-token"}, body=b"quiet-body")
        assert iscoroutinefunction(middleware) is True
        wrapped = convert_exception_to_response(middleware)
        assert iscoroutinefunction(wrapped) is True
        assert await wrapped(request) is response

    asyncio.run(scenario())
    assert _gate_logs(caplog) == []
    assert response.status_code == 200
    assert response["ETag"] == '"served"'


def test_sidecar_gate_is_the_outermost_middleware():
    from django.conf import settings

    assert settings.MIDDLEWARE[0] == GATE_MIDDLEWARE
    assert settings.MIDDLEWARE.count(GATE_MIDDLEWARE) == 1
    assert len(settings.MIDDLEWARE) > 1


def test_semaphore_is_bound_to_the_running_loop(settings):
    _configure(settings, limit=1, queue_timeout=5)

    async def contend():
        release = asyncio.Event()
        entered = asyncio.Event()

        async def get_response(request):
            entered.set()
            await release.wait()
            return HttpResponse(b"ok", status=200)

        middleware = SidecarGateMiddleware(get_response)
        first = asyncio.create_task(middleware(_Request(HOLDER_PATH)))
        await entered.wait()
        second = asyncio.create_task(middleware(_Request(SIDECAR_PATHS[1])))
        await _spin_until(lambda: _queued(asyncio.get_running_loop()))
        release.set()
        first_response, second_response = await asyncio.gather(first, second)
        assert first_response.content == b"ok"
        assert second_response.content == b"ok"

    asyncio.run(contend())
    asyncio.run(contend())


def test_queue_timeout_log_is_one_warning_per_window_and_hides_request_data(settings, caplog, monkeypatch):
    _configure(settings, limit=1, queue_timeout=0.01)
    caplog.set_level(logging.DEBUG, logger="app")
    clock = {"now": 1_000_000.0}
    monkeypatch.setattr("apps.core.middlewares.sidecar_gate_middleware._monotonic", lambda: clock["now"])
    sentinel_node = "SENTINEL_NODE_9f3a2c"
    sentinel_token = "SENTINEL_TOKEN_9f3a2c"
    sentinel_body = "SENTINEL_BODY_9f3a2c"
    sentinel_path = f"/api/v1/node_mgmt/open_api/node/sidecars/{sentinel_node}"
    sentinel_meta = {"HTTP_AUTHORIZATION": f"Bearer {sentinel_token}"}
    sentinel_body_bytes = sentinel_body.encode()

    async def reject_while_held(reject_count):
        entered = asyncio.Event()
        release = asyncio.Event()
        view_response = _http_response(b"held", status=202, etag='"held"')
        calls = []

        async def get_response(request):
            calls.append(request.path)
            entered.set()
            await release.wait()
            return view_response

        middleware = SidecarGateMiddleware(get_response)
        holder = asyncio.create_task(middleware(_Request(HOLDER_PATH)))
        await entered.wait()
        rejected = []
        for _ in range(reject_count):
            response = await middleware(_Request(sentinel_path, meta=sentinel_meta, body=sentinel_body_bytes))
            rejected.append(response)
        release.set()
        held = await holder
        return held, rejected, calls

    async def scenario():
        held, rejected, calls = await reject_while_held(3)
        assert held.status_code == 202
        assert held["ETag"] == '"held"'
        assert calls == [HOLDER_PATH]
        assert [response.status_code for response in rejected] == [503, 503, 503]
        assert [_timeout_body(response)["result"] is False for response in rejected] == [True, True, True]
        assert [_timeout_body(response)["message"] for response in rejected] == [QUEUE_TIMEOUT_MESSAGE] * 3
        first_logs = _gate_logs(caplog)
        assert len(first_logs) == 1
        assert first_logs[0].args == (1, 60, 1, 0.01)
        assert first_logs[0].getMessage() == QUEUE_TIMEOUT_LOG % first_logs[0].args

        clock["now"] += 60
        held, rejected, calls = await reject_while_held(1)
        assert held.content == b"held"
        assert calls == [HOLDER_PATH]
        assert rejected[0].status_code == 503
        second_logs = _gate_logs(caplog)
        assert len(second_logs) == 2
        assert second_logs[1].args == (3, 60, 1, 0.01)
        assert second_logs[1].getMessage() == QUEUE_TIMEOUT_LOG % (3, 60, 1, 0.01)

    asyncio.run(scenario())
    logs = _gate_logs(caplog)
    assert [record.levelno for record in logs] == [logging.WARNING, logging.WARNING]
    for record in logs:
        assert record.msg == QUEUE_TIMEOUT_LOG
        assert record.name == "app"
        assert record.exc_info is None
        rendered = _full_log_text(record)
        assert sentinel_node not in rendered
        assert sentinel_token not in rendered
        assert sentinel_body not in rendered
        assert sentinel_node not in caplog.text
        assert sentinel_token not in caplog.text
        assert sentinel_body not in caplog.text
