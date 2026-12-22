from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from api import monitor


@pytest.fixture
def request_headers():
    return {"host": "host", "username": "user", "password": "password-marker", "ansible_node_id": "node"}


@pytest.mark.asyncio
@pytest.mark.parametrize("os_type", ["aix", "freebsd", "solaris", "hpux"])
async def test_remote_unix_task_and_logs(monkeypatch, os_type, request_headers):
    submit = AsyncMock(return_value={"task_id": "task", "status": "accepted", "fence": 5, "http_status": 200})
    monkeypatch.setattr(monitor, "_submit_monitor_request", submit)
    monkeypatch.setattr(monitor, "logger", Mock())
    route = getattr(monitor, f"host_{os_type}_remote_metrics")
    result = await route(SimpleNamespace(headers=request_headers))
    assert result.status == 200
    params = submit.await_args.args[1]
    assert params["os_type"] == os_type
    assert params["monitor_type"] == "host"
    assert params["password"] == request_headers["password"]
    assert params["tags"]["config_type"] == f"host_{os_type}_remote"
    assert params["credential_encoding"] == "url"
    assert params["port"] == "22"
    log = monitor.logger.info if os_type == "aix" else monitor.logger.debug
    message, host, config = log.call_args_list[0].args
    assert message == f"event={os_type}_os_monitor_request host=%s config_type=%s monitor_type=host"
    assert (host, config) == ("host", f"host_{os_type}_remote")
    assert message % (host, config) == f"event={os_type}_os_monitor_request host=host config_type=host_{os_type}_remote monitor_type=host"
    assert "password-marker" not in str(monitor.logger.mock_calls)
    assert b"password-marker" not in result.body


@pytest.mark.asyncio
async def test_private_key_validation_and_queue_failure(monkeypatch, request_headers):
    submit = AsyncMock(side_effect=RuntimeError("offline"))
    monkeypatch.setattr(monitor, "_submit_monitor_request", submit)
    monkeypatch.setattr(monitor, "logger", Mock())
    request_headers.update(auth_type="private_key", private_key_passphrase="phrase-marker")
    request = SimpleNamespace(headers=request_headers)
    invalid = await monitor.host_freebsd_remote_metrics(request)
    assert invalid.status == 400
    assert b"missing required headers: private_key_content" in invalid.body
    submit.assert_not_awaited()
    request_headers.update(private_key_content="key-marker", config_type="custom")
    failed = await monitor.host_freebsd_remote_metrics(request)
    assert failed.status == 500
    assert submit.await_args.args[1]["tags"]["config_type"] == "custom"
    monitor.logger.error.assert_called_once_with(
        "Error queuing %s metrics task: %s", "HostFreeBSDRemote", submit.side_effect, exc_info=True
    )
    assert "marker" not in str(monitor.logger.mock_calls)
    assert b"marker" not in failed.body
