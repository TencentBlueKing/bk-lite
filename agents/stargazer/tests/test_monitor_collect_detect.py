"""监控入口：异步受理 200、传输未就绪 503、X-Collect-Detect 同步探测。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import api.monitor as monitor_api
import pytest
from core.collection.monitor_detect import (
    header_requests_collect_detect,
    run_inprocess_monitor_collect,
)
from core.collection.runtime import Submission, SubmissionStatus
from sanic.exceptions import SanicException

_PROMETHEUS_TYPE = "text/plain; version=0.0.4; charset=utf-8"
_METRIC = 'vmware_cpu_usage_percent{host="vc"} 1\n'


class _Application:
    def __init__(self, submission):
        self.submission = submission
        self.requests = []

    async def submit(self, request):
        self.requests.append(request)
        return self.submission


class _Collector:
    def __init__(self, params, result=None, error=None, delay=0):
        self.params = params
        self._result = _METRIC if result is None else result
        self._error = error
        self._delay = delay

    async def collect(self):
        if self._delay:
            await asyncio.sleep(self._delay)
        if self._error is not None:
            raise self._error
        return self._result


def _factory(collector):
    def resolve(monitor_type, factories=None):
        assert monitor_type == "vmware"
        return lambda params: collector if not isinstance(collector, type) else collector(params)

    return resolve


def _request(headers=None, *, path="/api/monitor/vmware/metrics"):
    return SimpleNamespace(
        method="GET",
        path=path,
        query_string="",
        headers=headers or {},
        args={},
    )


def _body(result) -> str:
    body = result.body
    if isinstance(body, bytes):
        return body.decode()
    return str(body)


def _patch_collector(monkeypatch, collector):
    monkeypatch.setattr(
        "core.collection.monitor_detect._resolve_monitor_collector",
        _factory(collector),
    )


@pytest.mark.asyncio
async def test_monitor_async_accept_returns_200_with_task_headers(monkeypatch):
    app = _Application(Submission(task_id="task-200", status=SubmissionStatus.ACCEPTED, fence=9))
    monkeypatch.setattr(monitor_api, "get_collection_application", lambda: app)

    result = await monitor_api.vmware_metrics(_request({"host": "vc.local", "username": "user", "password": "secret"}))

    body = _body(result)
    assert result.status == 200
    assert result.content_type == _PROMETHEUS_TYPE
    assert "monitor_request_accepted" in body
    assert 'monitor_type="vmware"' in body
    assert 'task_id="task-200"' in body
    assert 'status="accepted"' in body
    assert result.headers["x-task-id"] == "task-200"
    assert result.headers["x-task-status"] == "accepted"
    assert result.headers["x-fencing-token"] == "9"
    assert len(app.requests) == 1


@pytest.mark.asyncio
async def test_metrics_transport_not_ready_returns_503_and_real_busy_returns_429(monkeypatch):
    transport = _Application(
        Submission(
            task_id="task-503",
            status=SubmissionStatus.BUSY,
            fence=0,
            reason="metrics_transport_not_ready",
        )
    )
    monkeypatch.setattr(monitor_api, "get_collection_application", lambda: transport)
    headers = {"host": "vc.local", "username": "user", "password": "secret"}

    unavailable = await monitor_api.vmware_metrics(_request(headers))

    assert unavailable.status == 503
    assert unavailable.content_type == _PROMETHEUS_TYPE
    assert 'error="metrics-transport-not-ready"' in _body(unavailable)
    assert "monitor_request_error" in _body(unavailable)
    assert "monitor_request_accepted" not in _body(unavailable)

    busy = _Application(
        Submission(
            task_id="task-429",
            status=SubmissionStatus.BUSY,
            fence=2,
            reason="collection runtime capacity is full",
        )
    )
    monkeypatch.setattr(monitor_api, "get_collection_application", lambda: busy)
    with pytest.raises(SanicException) as raised:
        await monitor_api.vmware_metrics(_request(headers))
    assert raised.value.status_code == 429

    wmi_transport = _Application(
        Submission(
            task_id="wmi-503",
            status=SubmissionStatus.BUSY,
            reason="metrics_transport_not_ready",
        )
    )
    monkeypatch.setattr(monitor_api, "get_collection_application", lambda: wmi_transport)
    wmi = await monitor_api.windows_wmi_metrics(
        _request(
            {"host": "10.0.0.8", "username": "administrator", "password": "secret"},
            path="/api/monitor/windows/wmi/metrics",
        )
    )
    assert wmi.status == 503
    assert 'error="metrics-transport-not-ready"' in _body(wmi)


@pytest.mark.parametrize(
    "header_name,header_value",
    [
        ("X-Collect-Detect", "true"),
        ("x-collect-detect", " TRUE "),
        ("X-COLLECT-DETECT", "1"),
        ("X-Collect-Detect", "Yes"),
        ("x-Collect-Detect", "on"),
    ],
)
def test_collect_detect_header_truthy_values(header_name, header_value):
    assert header_requests_collect_detect({header_name: header_value}) is True


@pytest.mark.parametrize("header_value", [None, "", "false", "0", "no", "off", "trueish"])
def test_collect_detect_header_rejects_other_values(header_value):
    headers = {} if header_value is None else {"X-Collect-Detect": header_value}
    assert header_requests_collect_detect(headers) is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "header_name,header_value",
    [
        ("X-Collect-Detect", "true"),
        ("x-collect-detect", "1"),
        ("X-COLLECT-DETECT", "yes"),
        ("X-Collect-Detect", " ON "),
    ],
)
async def test_collect_detect_runs_in_process_without_nats(monkeypatch, header_name, header_value):
    async def not_ready():
        return False

    def forbid_submit():
        raise AssertionError("detect must not submit to the collection runtime")

    async def forbid_nats(*_args, **_kwargs):
        raise AssertionError("detect must not write NATS")

    monkeypatch.setattr("core.collection.application.metrics_transport_ready", not_ready)
    monkeypatch.setattr(monitor_api, "get_collection_application", forbid_submit)
    monkeypatch.setattr("core.infra.nats_utils.nats_request", forbid_nats)
    monkeypatch.setattr("core.infra.ansible_rpc.nats_request", forbid_nats)
    _patch_collector(monkeypatch, _Collector({}))

    result = await monitor_api.vmware_metrics(
        _request({header_name: header_value, "host": "vc.local", "username": "user", "password": "secret"})
    )

    body = _body(result)
    assert result.status == 200
    assert result.content_type == _PROMETHEUS_TYPE
    assert "vmware_cpu_usage_percent" in body
    assert "monitor_request_accepted" not in body
    assert "x-task-id" not in {key.lower() for key in result.headers}


@pytest.mark.asyncio
async def test_collect_detect_false_header_stays_on_async_accept(monkeypatch):
    app = _Application(Submission(task_id="async-1", status=SubmissionStatus.DUPLICATE_ACTIVE, fence=4))
    monkeypatch.setattr(monitor_api, "get_collection_application", lambda: app)
    _patch_collector(monkeypatch, _Collector({}))

    result = await monitor_api.vmware_metrics(
        _request({"X-Collect-Detect": "false", "host": "vc.local", "username": "user", "password": "secret"})
    )

    assert result.status == 200
    assert "monitor_request_accepted" in _body(result)
    assert len(app.requests) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("outcome", "status", "reason"),
    [
        (RuntimeError("401 Unauthorized"), 401, "401 Unauthorized"),
        (RuntimeError("connection refused"), 503, "connection refused"),
        (RuntimeError("collection failed"), 500, "collection failed"),
        ("", 502, "empty-collection-result"),
        ('up{collect_status="failed",collect_error="authentication failed"} 1\n', 401, "authentication failed"),
    ],
)
async def test_collect_detect_failure_uses_monitor_error_response(monkeypatch, outcome, status, reason):
    if isinstance(outcome, Exception):
        collector = _Collector({}, error=outcome)
    else:
        collector = _Collector({}, result=outcome)
    _patch_collector(monkeypatch, collector)
    monkeypatch.setattr(monitor_api, "get_collection_application", lambda: (_ for _ in ()).throw(AssertionError("submit")))

    result = await monitor_api.vmware_metrics(
        _request({"X-Collect-Detect": "true", "host": "vc.local", "username": "user", "password": "secret"})
    )

    body = _body(result)
    assert result.status == status
    assert result.content_type == _PROMETHEUS_TYPE
    assert "monitor_request_error" in body
    assert f'error="{reason}"' in body
    assert "monitor_request_accepted" not in body


@pytest.mark.asyncio
async def test_collect_detect_timeout_is_bounded(monkeypatch):
    _patch_collector(monkeypatch, _Collector({}, delay=30))

    result = await asyncio.wait_for(
        monitor_api.vmware_metrics(
            _request(
                {
                    "X-Collect-Detect": "true",
                    "timeout": "1",
                    "host": "vc.local",
                    "username": "user",
                    "password": "secret",
                }
            )
        ),
        timeout=3,
    )

    assert result.status == 504
    assert 'error="collect-detect-timeout"' in _body(result)
    assert "monitor_request_error" in _body(result)


@pytest.mark.asyncio
async def test_windows_wmi_collect_detect_returns_real_metrics(monkeypatch):
    class WmiCollector:
        def __init__(self, params):
            self.params = params

        async def collect(self):
            assert self.params["monitor_type"] == "windows_wmi"
            return 'windows_cpu_time_active{host="10.0.0.8"} 1\n'

    monkeypatch.setattr(
        "core.collection.monitor_detect._resolve_monitor_collector",
        lambda monitor_type, factories=None: WmiCollector,
    )
    monkeypatch.setattr(
        monitor_api,
        "get_collection_application",
        lambda: (_ for _ in ()).throw(AssertionError("wmi detect must not submit")),
    )

    result = await monitor_api.windows_wmi_metrics(
        _request(
            {
                "X-Collect-Detect": "true",
                "host": "10.0.0.8",
                "username": "administrator",
                "password": "secret",
            },
            path="/api/monitor/windows/wmi/metrics",
        )
    )

    assert result.status == 200
    assert "windows_cpu_time_active" in _body(result)


@pytest.mark.asyncio
async def test_inprocess_collect_classifies_timeout_without_nats(monkeypatch):
    calls = {"nats": 0}

    async def forbid_nats(*_args, **_kwargs):
        calls["nats"] += 1
        raise AssertionError("nats")

    monkeypatch.setattr("core.infra.nats_utils.nats_request", forbid_nats)

    class Slow:
        def __init__(self, params):
            del params

        async def collect(self):
            await asyncio.sleep(5)

    result = await run_inprocess_monitor_collect(
        {"monitor_type": "vmware"},
        timeout_seconds=0.2,
        collector_factories={"vmware": Slow},
    )

    assert result.success is False
    assert result.http_status == 504
    assert result.error == "collect-detect-timeout"
    assert calls["nats"] == 0
