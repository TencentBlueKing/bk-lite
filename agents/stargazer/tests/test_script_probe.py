import pytest
from core.collection.contracts import AccessProbeStatus
from plugins.script_executor import SSHPlugin


@pytest.mark.asyncio
async def test_local_executor_runs_generic_script_and_reports_local_channel(monkeypatch):
    calls = []

    async def fake_request(subject, payload=None, timeout=None):
        calls.append((subject, payload.decode() if isinstance(payload, (bytes, bytearray)) else str(payload)))
        return {"success": True, "result": "ok"}

    monkeypatch.setattr("plugins.script_executor.nats_request", fake_request)
    plugin = SSHPlugin(
        {
            "host": "10.0.0.8",
            "model_id": "host",
            "node_id": "node-1",
            "node_info": {"id": "exec-1"},
            "username": "root",
            "password": "secret",
            "script_content": "echo user-script",
        }
    )

    result = await plugin.probe()

    assert [item[0] for item in calls] == ["local.execute.exec-1"]
    assert "true" in calls[0][1]
    assert "echo user-script" not in calls[0][1]
    assert result.status == AccessProbeStatus.READY
    assert result.error_code == "local_channel_ok"


@pytest.mark.asyncio
async def test_local_executor_falls_back_to_ssh_when_transport_fails(monkeypatch):
    calls = []

    async def fake_request(subject, payload=None, timeout=None):
        calls.append(subject)
        if subject.startswith("local.execute"):
            raise TimeoutError("nats down")
        return {"success": True, "result": "ok"}

    monkeypatch.setattr("plugins.script_executor.nats_request", fake_request)
    plugin = SSHPlugin(
        {
            "host": "10.0.0.8",
            "model_id": "host",
            "node_id": "node-1",
            "node_info": {"id": "exec-1"},
            "username": "root",
            "password": "secret",
            "script_content": "echo user-script",
        }
    )

    result = await plugin.probe()

    assert calls == ["local.execute.exec-1", "ssh.execute.node-1"]
    assert result.status == AccessProbeStatus.READY
    assert result.error_code != "local_channel_ok"


@pytest.mark.asyncio
async def test_redis_probe_checks_service_credentials_after_host_channel(monkeypatch):
    scripts = []

    async def fake_request(subject, payload=None, timeout=None):
        body = payload.decode() if isinstance(payload, (bytes, bytearray)) else str(payload)
        scripts.append(body)
        if "echo user-script" in body:
            raise AssertionError("user collect script must not run during probe")
        if "redis-cli" in body:
            return {"success": False, "error": "NOAUTH Authentication required"}
        return {"success": True, "result": "ok"}

    monkeypatch.setattr("plugins.script_executor.nats_request", fake_request)
    plugin = SSHPlugin(
        {
            "host": "10.0.0.8",
            "model_id": "redis",
            "node_id": "node-1",
            "username": "root",
            "password": "secret",
            "service_password": "wrong",
            "script_content": "echo user-script",
        }
    )

    result = await plugin.probe()

    assert any("true" in item or "redis-cli" in item for item in scripts)
    assert result.status == AccessProbeStatus.AUTH_FAILED
    assert result.error_code == "service_credential_rejected"


@pytest.mark.asyncio
async def test_redis_wrong_password_is_rejected_when_cli_exits_zero(monkeypatch):
    async def fake_request(subject, payload=None, timeout=None):
        body = payload.decode() if isinstance(payload, (bytes, bytearray)) else str(payload)
        if "redis-cli" in body:
            return {"success": True, "result": "NOAUTH Authentication required."}
        return {"success": True, "result": "ok"}

    monkeypatch.setattr("plugins.script_executor.nats_request", fake_request)
    plugin = SSHPlugin(
        {
            "host": "10.0.0.8",
            "model_id": "redis",
            "node_id": "node-1",
            "username": "root",
            "password": "secret",
            "service_password": "wrong",
            "script_content": "echo user-script",
        }
    )

    result = await plugin.probe()

    assert result.status == AccessProbeStatus.AUTH_FAILED
    assert result.error_code == "service_credential_rejected"


@pytest.mark.asyncio
async def test_mongodb_probe_checks_service_credentials_after_host_channel(monkeypatch):
    scripts = []

    async def fake_request(subject, payload=None, timeout=None):
        body = payload.decode() if isinstance(payload, (bytes, bytearray)) else str(payload)
        scripts.append(body)
        if "echo user-script" in body:
            raise AssertionError("user collect script must not run during probe")
        if "mongosh" in body or "db.getSiblingDB" in body:
            return {"success": False, "error": "Authentication failed"}
        return {"success": True, "result": "ok"}

    monkeypatch.setattr("plugins.script_executor.nats_request", fake_request)
    plugin = SSHPlugin(
        {
            "host": "10.0.0.8",
            "model_id": "mongodb",
            "node_id": "node-1",
            "username": "root",
            "password": "secret",
            "service_username": "mongo",
            "service_password": "wrong",
            "script_content": "echo user-script",
        }
    )

    result = await plugin.probe()

    assert any("true" in item for item in scripts)
    assert any("mongosh" in item or "db.getSiblingDB" in item for item in scripts)
    assert result.status == AccessProbeStatus.AUTH_FAILED
    assert result.error_code == "service_credential_rejected"


@pytest.mark.asyncio
async def test_redis_sentinel_uses_service_credentials(monkeypatch):
    scripts = []

    async def fake_request(subject, payload=None, timeout=None):
        body = payload.decode() if isinstance(payload, (bytes, bytearray)) else str(payload)
        scripts.append(body)
        if "redis-cli" in body:
            return {"success": False, "error": "NOAUTH Authentication required"}
        return {"success": True, "result": "ok"}

    monkeypatch.setattr("plugins.script_executor.nats_request", fake_request)
    plugin = SSHPlugin(
        {
            "host": "10.0.0.8",
            "model_id": "redis_sentinel",
            "node_id": "node-1",
            "username": "root",
            "password": "secret",
            "service_password": "wrong",
            "script_content": "echo user-script",
        }
    )

    result = await plugin.probe()

    assert any("redis-cli" in item and "REDISCLI_AUTH" in item for item in scripts)
    assert result.error_code == "service_credential_rejected"


@pytest.mark.asyncio
async def test_missing_redis_client_is_not_a_rejected_service_password(monkeypatch):
    async def fake_request(subject, payload=None, timeout=None):
        body = payload.decode() if isinstance(payload, (bytes, bytearray)) else str(payload)
        if "redis-cli" in body:
            return {"success": False, "error": "command not found"}
        return {"success": True, "result": "ok"}

    monkeypatch.setattr("plugins.script_executor.nats_request", fake_request)
    plugin = SSHPlugin(
        {
            "host": "10.0.0.8",
            "model_id": "redis",
            "node_id": "node-1",
            "username": "root",
            "password": "secret",
            "service_password": "secret",
            "script_content": "echo user-script",
        }
    )

    result = await plugin.probe()

    assert result.error_code != "service_credential_rejected"


@pytest.mark.asyncio
@pytest.mark.parametrize("model_id", ["aix", "hpux", "hmc"])
async def test_unix_host_probe_uses_generic_true_not_discover_script(monkeypatch, model_id):
    scripts = []

    async def fake_request(subject, payload=None, timeout=None):
        body = payload.decode() if isinstance(payload, (bytes, bytearray)) else str(payload)
        scripts.append(body)
        return {"success": True, "result": "ok"}

    monkeypatch.setattr("plugins.script_executor.nats_request", fake_request)
    plugin = SSHPlugin(
        {
            "host": "10.0.0.8",
            "model_id": model_id,
            "node_id": "node-1",
            "username": "root",
            "password": "secret",
            "script_content": "echo user-discover-script",
        }
    )

    result = await plugin.probe()

    assert result.status == AccessProbeStatus.READY
    assert any("true" in item for item in scripts)
    assert all("echo user-discover-script" not in item for item in scripts)
