"""rpc.log 转发契约测试。

覆盖 Log 客户端的告警中心回写方法名 + 参数转发契约。替换 self.client 为记录器，不触达真实 NATS。
"""

import pydantic.root_model  # noqa
import pytest

from apps.rpc.log import Log

pytestmark = pytest.mark.unit


class _Recorder:
    def __init__(self):
        self.calls = []

    def run(self, method_name, *args, **kwargs):
        self.calls.append((method_name, args, kwargs))
        return {"result": True}


def _last(rec):
    return rec.calls[-1]


@pytest.fixture
def log_client(monkeypatch):
    monkeypatch.setenv("IS_LOCAL_RPC", "0")
    client = Log(is_local_client=False)
    client.client = _Recorder()
    client.ingest_client = client.client
    return client


def test_log_query_active_alerts_from_alert_center(log_client, monkeypatch):
    monkeypatch.setenv("ALERTS_INTERNAL_EVENT_AUTH_LITE_ALERTS_KEY", "alerts-secret")
    log_client.query_active_alerts_from_alert_center(["a" * 32])
    method, args, kwargs = _last(log_client.client)
    assert method == "log_query_active_alerts_from_alert_center"
    assert args == ()
    assert kwargs["params"]["alert_ids"] == ["a" * 32]
    assert kwargs["params"]["internal_auth"]["caller"] == "lite-alerts"


def test_log_close_alerts_from_alert_center(log_client, monkeypatch):
    monkeypatch.setenv("ALERTS_INTERNAL_EVENT_AUTH_LITE_ALERTS_KEY", "alerts-secret")
    log_client.close_alerts_from_alert_center(["b" * 32], operator="op1", reason="alert_center_manual_close")
    method, args, kwargs = _last(log_client.client)
    assert method == "log_close_alerts_from_alert_center"
    assert args == ()
    assert kwargs["params"]["alert_ids"] == ["b" * 32]
    assert kwargs["params"]["operator"] == "op1"
    assert kwargs["params"]["reason"] == "alert_center_manual_close"
    assert kwargs["params"]["internal_auth"]["caller"] == "lite-alerts"


def test_log_local_client_appclient_path(monkeypatch):
    monkeypatch.setenv("IS_LOCAL_RPC", "0")
    client = Log(is_local_client=True)
    assert client.client.path == "apps.log.nats.permission"
    assert client.ingest_client.path == "apps.log.nats.log"
