import base64

import pytest
import requests

from apps.core.utils import safe_requests
from apps.core.utils.ssrf_validator import SSRFError, ValidatedTarget
from apps.operation_analysis.models.datasource_models import DataSourceAPIModel
from apps.operation_analysis.services.datasource_preview import prometheus_client
from apps.operation_analysis.services.datasource_preview.base import ConnectorError, PreviewResult
from apps.operation_analysis.services.datasource_preview.prometheus import PrometheusConnectorExecutor
from apps.operation_analysis.services.datasource_preview.prometheus_client import (
    PrometheusHttpClient,
    build_auth_headers,
    normalize_prometheus_origin,
)
from apps.operation_analysis.services.datasource_preview.prometheus_transform import apply_legend, clamp_max_series, format_series_legend
from apps.operation_analysis.services.datasource_preview.registry import get_preview_executor
from apps.operation_analysis.services.datasource_preview.rest_api import MAX_RESPONSE_BYTES


class _TimeoutGateway:
    def __init__(self, message):
        self.message = message

    def send(self, *args, **kwargs):
        raise requests.Timeout(self.message)


def test_prometheus_source_type_constant():
    assert DataSourceAPIModel.SOURCE_TYPE_PROMETHEUS == "prometheus"
    assert ("prometheus", "Prometheus") in DataSourceAPIModel.SOURCE_TYPE_CHOICES


def test_preview_result_includes_optional_warnings():
    result = PreviewResult(items=[{"a": 1}], count=1, fields=[], warnings=["truncated"])
    assert result.as_dict()["warnings"] == ["truncated"]


@pytest.mark.parametrize(
    "raw",
    [
        "https://prom.example.com",
        "https://prom.example.com/",
        "http://10.0.0.1:9090",
    ],
)
def test_normalize_prometheus_origin_accepts_origin(raw):
    origin = normalize_prometheus_origin(raw)
    assert origin.startswith("http")
    assert "/api/v1" not in origin


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "ftp://x",
        "https://user:pass@host",
        "https://prom.example.com/api/v1/query",
        "not-a-url",
    ],
)
def test_normalize_prometheus_origin_rejects_invalid(raw):
    with pytest.raises(ConnectorError):
        normalize_prometheus_origin(raw)


def test_build_auth_headers_basic_and_bearer():
    assert build_auth_headers({}) == {}
    assert build_auth_headers({"auth_type": "none"}) == {}
    basic = build_auth_headers({"auth_type": "basic", "username": "u", "password": "p"})
    assert basic["Authorization"].startswith("Basic ")
    expected = base64.b64encode(b"u:p").decode("ascii")
    assert basic["Authorization"] == f"Basic {expected}"
    bearer = build_auth_headers({"auth_type": "bearer", "token": "tok"})
    assert bearer == {"Authorization": "Bearer tok"}


@pytest.mark.parametrize(
    "config",
    [
        {"auth_type": "basic", "username": "u"},
        {"auth_type": "basic", "password": "p"},
        {"auth_type": "bearer"},
    ],
)
def test_build_auth_headers_missing_credentials_raises(config):
    with pytest.raises(ConnectorError):
        build_auth_headers(config)


def test_query_range_sends_expected_request():
    calls = []

    class FakeResponse:
        status_code = 200
        headers = {"content-length": "32"}

        def iter_content(self, chunk_size):
            yield b'{"status":"success","data":{"resultType":"matrix","result":[]}}'

        def close(self):
            return None

        def json(self):
            return {"status": "success", "data": {"resultType": "matrix", "result": []}}

    class FakeClient:
        def request(self, **kwargs):
            calls.append(kwargs)
            return FakeResponse()

    client = PrometheusHttpClient(request_func=FakeClient().request)
    payload = client.query_range(
        {"url": "https://prom.example.com", "auth_type": "bearer", "token": "t", "timeout_seconds": 15},
        query="up",
        start="1700000000",
        end="1700003600",
        step="1m",
    )
    assert payload["status"] == "success"
    assert calls[0]["url"] == "https://prom.example.com/api/v1/query_range"
    assert calls[0]["params"]["query"] == "up"
    assert calls[0]["headers"]["Authorization"] == "Bearer t"
    assert calls[0]["allow_redirects"] is False
    assert calls[0]["stream"] is True


def _success_json_response(body: bytes | None = None):
    payload = body or b'{"status":"success","data":{"resultType":"vector","result":[]}}'

    class FakeResponse:
        status_code = 200
        headers = {"content-length": str(len(payload))}

        def iter_content(self, chunk_size):
            yield payload

        def close(self):
            return None

    return FakeResponse()


def test_query_sends_expected_request():
    calls = []

    class FakeClient:
        def request(self, **kwargs):
            calls.append(kwargs)
            return _success_json_response()

    client = PrometheusHttpClient(request_func=FakeClient().request)
    payload = client.query({"url": "https://prom.example.com"}, query="up{job='api'}")
    assert payload["status"] == "success"
    assert calls[0]["url"] == "https://prom.example.com/api/v1/query"
    assert calls[0]["params"] == {"query": "up{job='api'}"}


@pytest.mark.parametrize(
    ("operation", "expected_url"),
    [
        ("healthy", "https://prom.example.com/-/healthy"),
        ("query", "https://prom.example.com/api/v1/query"),
        ("query_range", "https://prom.example.com/api/v1/query_range"),
    ],
)
def test_prometheus_outbound_operations_use_safe_request(monkeypatch, operation, expected_url):
    calls = []

    def fake_safe_request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return _success_json_response(b"OK" if operation == "healthy" else None)

    monkeypatch.setattr(prometheus_client, "safe_request", fake_safe_request)
    client = PrometheusHttpClient()

    if operation == "healthy":
        client.healthy({"url": "https://prom.example.com"})
    elif operation == "query":
        client.query({"url": "https://prom.example.com"}, query="up")
    else:
        client.query_range(
            {"url": "https://prom.example.com"},
            query="up",
            start="1700000000",
            end="1700003600",
            step="1m",
        )

    assert calls[0][0] == "GET"
    assert calls[0][1] == expected_url
    assert calls[0][2]["allow_redirects"] is False


def test_prometheus_maps_outbound_policy_rejection(monkeypatch):
    def reject_private_target(*args, **kwargs):
        raise SSRFError("目标地址被禁止", code="NETWORK_WHITELIST_REQUIRED")

    monkeypatch.setattr(prometheus_client, "safe_request", reject_private_target)
    client = PrometheusHttpClient()

    with pytest.raises(ConnectorError) as exc_info:
        client.query({"url": "http://10.0.0.1:9090"}, query="up")

    assert exc_info.value.status_code == 400
    assert exc_info.value.code == "NETWORK_WHITELIST_REQUIRED"


def test_healthy_succeeds_via_health_endpoint():
    calls = []

    class FakeClient:
        def request(self, **kwargs):
            calls.append(kwargs)
            return _success_json_response(b"OK")

    client = PrometheusHttpClient(request_func=FakeClient().request)
    client.healthy({"url": "https://prom.example.com"})
    assert len(calls) == 1
    assert calls[0]["url"] == "https://prom.example.com/-/healthy"


def test_healthy_falls_back_to_buildinfo():
    calls = []

    class UnhealthyResponse:
        status_code = 503
        headers = {}

        def close(self):
            return None

    class FakeClient:
        def request(self, **kwargs):
            calls.append(kwargs)
            if kwargs["url"].endswith("/-/healthy"):
                return UnhealthyResponse()
            return _success_json_response()

    client = PrometheusHttpClient(request_func=FakeClient().request)
    client.healthy({"url": "https://prom.example.com"})
    assert len(calls) == 2
    assert calls[0]["url"] == "https://prom.example.com/-/healthy"
    assert calls[1]["url"] == "https://prom.example.com/api/v1/status/buildinfo"


def test_request_json_maps_http_401_to_auth_failed():
    class FakeResponse:
        status_code = 401
        headers = {}

        def iter_content(self, chunk_size):
            return iter([])

        def close(self):
            return None

    class FakeClient:
        def request(self, **kwargs):
            return FakeResponse()

    client = PrometheusHttpClient(request_func=FakeClient().request)
    with pytest.raises(ConnectorError) as exc_info:
        client.query({"url": "https://prom.example.com"}, query="up")
    assert exc_info.value.code == "prometheus_auth_failed"
    assert exc_info.value.status_code == 400


def test_request_json_maps_prometheus_error_status():
    class FakeResponse:
        status_code = 200
        headers = {"content-length": "52"}

        def iter_content(self, chunk_size):
            yield b'{"status":"error","errorType":"bad_data","error":"parse error at 1:1"}'

        def close(self):
            return None

    class FakeClient:
        def request(self, **kwargs):
            return FakeResponse()

    client = PrometheusHttpClient(request_func=FakeClient().request)
    with pytest.raises(ConnectorError) as exc_info:
        client.query({"url": "https://prom.example.com"}, query="bad{")
    assert exc_info.value.status_code == 400
    assert exc_info.value.code == "prometheus_query_error"
    assert "parse error at 1:1" in exc_info.value.message


def test_request_json_maps_safe_request_wrapped_timeout_to_502(monkeypatch):
    monkeypatch.setattr(
        safe_requests.SSRFValidator,
        "validate_target",
        lambda url, allowlist=None: ValidatedTarget(url, "prom.example.com", "https", ("192.0.2.1",)),
    )
    monkeypatch.setattr(
        safe_requests,
        "get_egress_gateway",
        lambda: _TimeoutGateway("read timed out"),
    )

    client = PrometheusHttpClient()
    with pytest.raises(ConnectorError) as exc_info:
        client.query({"url": "https://prom.example.com"}, query="up")
    assert exc_info.value.code == "prometheus_timeout"
    assert exc_info.value.status_code == 502


def test_health_check_maps_safe_request_wrapped_timeout_to_502(monkeypatch):
    monkeypatch.setattr(
        safe_requests.SSRFValidator,
        "validate_target",
        lambda url, allowlist=None: ValidatedTarget(url, "prom.example.com", "https", ("192.0.2.1",)),
    )
    monkeypatch.setattr(
        safe_requests,
        "get_egress_gateway",
        lambda: _TimeoutGateway("connect timed out"),
    )

    client = PrometheusHttpClient()
    with pytest.raises(ConnectorError) as exc_info:
        client.healthy({"url": "https://prom.example.com"})
    assert exc_info.value.code == "prometheus_timeout"
    assert exc_info.value.status_code == 502


@pytest.mark.parametrize("timeout_seconds", ["abc", {}, []])
def test_resolve_timeout_rejects_invalid_values(timeout_seconds):
    client = PrometheusHttpClient()
    with pytest.raises(ConnectorError) as exc_info:
        client._resolve_timeout({"timeout_seconds": timeout_seconds})
    assert exc_info.value.status_code == 400


@pytest.mark.parametrize(
    ("timeout_seconds", "expected_read_timeout"),
    [
        (None, 30),
        (0, 1),
        (-5, 1),
        (15, 15),
        (120, 60),
    ],
)
def test_resolve_timeout_clamps_read_timeout(timeout_seconds, expected_read_timeout):
    client = PrometheusHttpClient()
    config = {} if timeout_seconds is None else {"timeout_seconds": timeout_seconds}
    _, read_timeout = client._resolve_timeout(config)
    assert read_timeout == expected_read_timeout


def test_request_json_maps_invalid_json_to_502():
    class FakeResponse:
        status_code = 200
        headers = {"content-length": "4"}

        def iter_content(self, chunk_size):
            yield b"not-json"

        def close(self):
            return None

    class FakeClient:
        def request(self, **kwargs):
            return FakeResponse()

    client = PrometheusHttpClient(request_func=FakeClient().request)
    with pytest.raises(ConnectorError) as exc_info:
        client.query({"url": "https://prom.example.com"}, query="up")
    assert exc_info.value.status_code == 502
    assert exc_info.value.code == "prometheus_invalid_response"


def test_request_json_rejects_oversized_streamed_response():
    class FakeResponse:
        status_code = 200
        headers = {}
        closed = False

        def iter_content(self, chunk_size):
            yield b"{"
            yield b" " * MAX_RESPONSE_BYTES

        def close(self):
            self.closed = True

    response = FakeResponse()
    client = PrometheusHttpClient(request_func=lambda **kwargs: response)
    with pytest.raises(ConnectorError) as exc_info:
        client.query({"url": "https://prom.example.com"}, query="up")
    assert exc_info.value.code == "rest_response_too_large"
    assert exc_info.value.status_code == 400
    assert response.closed is True


def test_format_series_legend():
    assert format_series_legend({"__name__": "up", "job": "a", "instance": "1"}) == 'up{instance="1",job="a"}'
    assert format_series_legend({}) == "series"
    assert format_series_legend({"__name__": "up"}) == "up"
    assert format_series_legend({"job": "x"}) == '{job="x"}'


def test_clamp_max_series():
    assert clamp_max_series(None) == 20
    assert clamp_max_series(100) == 100
    assert clamp_max_series(600) == 500
    assert clamp_max_series(0) == 1
    assert clamp_max_series("abc") == 20


def test_apply_legend_uses_series_labels():
    metric = {"__name__": "node_network_receive_bytes_total", "device": "eth0", "instance": "a"}
    assert apply_legend("{{device}}_in下载", metric, 2) == "eth0_in下载"
    assert apply_legend("{{ __name__ }}", metric, 2) == "node_network_receive_bytes_total"
    assert apply_legend("{{missing}}", metric, 2) == 'node_network_receive_bytes_total{device="eth0",instance="a"}'
    assert apply_legend("已用", metric, 1) == "已用"
    assert apply_legend("已用", metric, 2) == '已用 node_network_receive_bytes_total{device="eth0",instance="a"}'
    assert apply_legend("", metric, 2) == 'node_network_receive_bytes_total{device="eth0",instance="a"}'


class FakeClientUnused:
    def query_range(self, *args, **kwargs):
        raise AssertionError("query_range should not be called")

    def query(self, *args, **kwargs):
        raise AssertionError("query should not be called")

    def healthy(self, connection_config):
        raise AssertionError("healthy should not be called")


def test_registry_returns_prometheus_executor():
    assert isinstance(get_preview_executor("prometheus"), PrometheusConnectorExecutor)


def test_executor_execute_instant_uses_time_range_end():
    class FakeClient:
        def query(self, connection_config, query, time=None):
            assert query == "up"
            assert time == "1767229200"
            return {
                "status": "success",
                "data": {
                    "resultType": "vector",
                    "result": [{"metric": {"__name__": "up"}, "value": [1700, "1"]}],
                },
            }

        def healthy(self, connection_config):
            return None

    executor = PrometheusConnectorExecutor(client=FakeClient())
    result = executor.execute(
        {"url": "https://prom.example.com", "auth_type": "none"},
        {
            "query": "up",
            "query_type": "instant",
            "time_range": ["2026-01-01T00:00:00Z", "2026-01-01T01:00:00Z"],
        },
    )
    assert result.data == [
        {"name": 1700, "value": "1", "series": "up"},
    ]
    assert result.warnings is None


def test_executor_execute_instant_without_time_range_omits_time():
    class FakeClient:
        def query(self, connection_config, query, time=None):
            assert query == "up"
            assert time is None
            return {
                "status": "success",
                "data": {
                    "resultType": "vector",
                    "result": [{"metric": {"__name__": "up"}, "value": [1700, "1"]}],
                },
            }

        def healthy(self, connection_config):
            return None

    executor = PrometheusConnectorExecutor(client=FakeClient())
    result = executor.execute(
        {"url": "https://prom.example.com", "auth_type": "none"},
        {"query": "up", "query_type": "instant"},
    )
    assert result.data == [
        {"name": 1700, "value": "1", "series": "up"},
    ]
    assert result.warnings is None


def test_executor_execute_range_passes_params():
    class FakeClient:
        def query_range(self, connection_config, query, start, end, step):
            assert query == "up"
            assert step == "1m"
            return {
                "status": "success",
                "data": {
                    "resultType": "matrix",
                    "result": [{"metric": {"__name__": "up"}, "values": [[1700, "1"]]}],
                },
            }

        def healthy(self, connection_config):
            return None

    executor = PrometheusConnectorExecutor(client=FakeClient())
    result = executor.execute(
        {"url": "https://prom.example.com", "auth_type": "none"},
        {
            "query": "up",
            "query_type": "range",
            "time_range": ["2026-01-01T00:00:00Z", "2026-01-01T01:00:00Z"],
            "step": "1m",
            "max_series": 20,
        },
    )
    assert result.data == [
        {"name": 1700, "value": "1", "series": "up"},
    ]
    assert result.warnings is None


def test_executor_truncates_series_across_queries():
    class FakeClient:
        def query_range(self, connection_config, query, start, end, step):
            return {
                "status": "success",
                "data": {
                    "resultType": "matrix",
                    "result": [
                        {"metric": {"instance": "a"}, "values": [[1700, "1"]]},
                        {"metric": {"instance": "b"}, "values": [[1700, "2"]]},
                    ],
                },
            }

    result = PrometheusConnectorExecutor(client=FakeClient()).execute(
        {"url": "https://prom.example.com", "auth_type": "none"},
        {
            "query": [
                {"legend": "已用", "query": "used"},
                {"legend": "总量", "query": "total"},
            ],
            "query_type": "range",
            "time_range": ["2026-01-01T00:00:00Z", "2026-01-01T01:00:00Z"],
            "max_series": 1,
        },
    )
    assert result.data == [
        {"name": 1700, "value": "1", "series": '已用 {instance="a"}', "instance": "a"},
        {"name": 1700, "value": "1", "series": '总量 {instance="a"}', "instance": "a"},
    ]
    assert result.warnings == [
        "已用：结果共 2 条序列，已截断为 1 条",
        "总量：结果共 2 条序列，已截断为 1 条",
    ]


def test_executor_rejects_range_over_31_days():
    executor = PrometheusConnectorExecutor(client=FakeClientUnused())
    with pytest.raises(ConnectorError) as exc:
        executor.execute(
            {"url": "https://prom.example.com", "auth_type": "none"},
            {
                "query": "up",
                "query_type": "range",
                "time_range": ["2026-01-01T00:00:00Z", "2026-03-01T00:00:00Z"],
                "step": "1m",
            },
        )
    assert exc.value.status_code == 400
    assert exc.value.code == "prometheus_range_too_large"


def test_executor_test_connection_calls_healthy():
    calls = []

    class FakeClient:
        def healthy(self, connection_config):
            calls.append(connection_config)

        def query_range(self, *args, **kwargs):
            raise AssertionError("query_range should not be called")

        def query(self, *args, **kwargs):
            raise AssertionError("query should not be called")

    config = {"url": "https://prom.example.com", "auth_type": "none"}
    executor = PrometheusConnectorExecutor(client=FakeClient())
    executor.test_connection(config)
    assert calls == [config]


def test_executor_preview_flattens_multi_series():
    class FakeClient:
        def query_range(self, connection_config, query, start, end, step):
            return {
                "status": "success",
                "data": {
                    "resultType": "matrix",
                    "result": [
                        {
                            "metric": {"__name__": "up", "instance": "a"},
                            "values": [[1700, "1"], [1701, "0"]],
                        },
                        {
                            "metric": {"__name__": "up", "instance": "b"},
                            "values": [[1700, "1"]],
                        },
                    ],
                },
            }

        def healthy(self, connection_config):
            return None

    executor = PrometheusConnectorExecutor(client=FakeClient())
    result = executor.preview(
        {"url": "https://prom.example.com", "auth_type": "none"},
        {
            "query": "up",
            "query_type": "range",
            "time_range": ["2026-01-01T00:00:00Z", "2026-01-01T01:00:00Z"],
            "step": "1m",
        },
    )
    assert result.count == 3
    assert len(result.items) == 3
    assert all({"series", "name", "value"} <= set(item.keys()) for item in result.items)
    assert result.fields
    field_keys = {field["key"] for field in result.fields}
    assert {"series", "name", "value", "instance"} <= field_keys
    executed = executor.execute(
        {"url": "https://prom.example.com", "auth_type": "none"},
        {
            "query": "up",
            "query_type": "range",
            "time_range": ["2026-01-01T00:00:00Z", "2026-01-01T01:00:00Z"],
            "step": "1m",
        },
    )
    assert executed.data == result.items
