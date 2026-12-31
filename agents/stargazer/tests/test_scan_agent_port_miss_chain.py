import asyncio
from types import SimpleNamespace

import api.collect as collect_api
import pytest
from tests.scan_agent_port_miss_harness import (
    AGENT_HOST,
    MYSQL_LINE,
    PORT_HIT_HOST,
    SKIP_HOST,
    UNMANAGED_HOST,
    WINDOWS_HOST,
    default_payload,
    run_scenario,
)


def _stages(result):
    return [(event.get("stage"), event.get("status"), event.get("host"), event.get("target_type")) for event in result["events"]]


def _done(result):
    assert result["events"], "scan published no events"
    event = result["events"][-1]
    assert event["stage"] == "done"
    return event


@pytest.mark.asyncio
async def test_port_miss_agent_mysql_lists_process_and_finishes():
    result = await run_scenario("port_miss_agent_mysql")
    process = next(event for event in result["events"] if event["stage"] == "process")
    assert process["host"] == AGENT_HOST
    assert process["target_type"] == "mysql"
    assert process["port"] == 0
    assert process["snapshot"]["process"] == MYSQL_LINE
    assert result["listed_hosts"] == [AGENT_HOST]
    assert result["subjects"] == ["local.execute.node-62"]
    assert any(item["model_id"] == "host" and item["host"] == AGENT_HOST for item in result["collected"])
    done = _done(result)
    assert done["status"] == "success"
    assert done["collect_task_id"] == 1238


@pytest.mark.asyncio
async def test_port_miss_agent_no_match_still_finishes_without_mysql_hit():
    result = await run_scenario("port_miss_agent_no_match")
    assert all(event.get("target_type") != "mysql" for event in result["events"] if event["stage"] != "done")
    assert result["listed_hosts"] == [AGENT_HOST]
    done = _done(result)
    assert done["status"] == "success"


@pytest.mark.asyncio
async def test_port_miss_empty_process_list_finishes_without_collect():
    result = await run_scenario("port_miss_agent_empty_ps")
    assert [event["stage"] for event in result["events"]] == ["done"]
    assert result["collected"] == []
    assert _done(result)["status"] == "success"


@pytest.mark.asyncio
async def test_port_miss_without_agent_finishes_with_no_hits():
    result = await run_scenario("port_miss_no_agent")
    assert [event["stage"] for event in result["events"]] == ["done"]
    assert result["listed_hosts"] == []
    assert result["subjects"] == []
    assert _done(result)["status"] == "success"


@pytest.mark.asyncio
async def test_unmanaged_ssh_host_without_port_hit_is_not_listed():
    result = await run_scenario("port_miss_ssh_unmanaged")
    assert [event["stage"] for event in result["events"]] == ["done"]
    assert result["listed_hosts"] == []
    assert result["subjects"] == []
    assert _done(result)["status"] == "success"


@pytest.mark.asyncio
async def test_mixed_subnet_lists_agent_and_port_hit_but_skips_others():
    result = await run_scenario("mixed_subnet")
    process_hosts = {event["host"] for event in result["events"] if event["stage"] == "process"}
    port_hosts = {event["host"] for event in result["events"] if event["stage"] == "port"}
    assert port_hosts == {PORT_HIT_HOST}
    assert process_hosts == {AGENT_HOST}
    assert SKIP_HOST not in result["listed_hosts"]
    assert UNMANAGED_HOST not in result["listed_hosts"]
    assert PORT_HIT_HOST not in result["listed_hosts"]
    assert "local.execute.node-62" in result["subjects"]
    assert "local.execute.node-63" not in result["subjects"]
    assert "ssh.execute.ap-1" not in result["subjects"]
    assert _done(result)["status"] == "success"


@pytest.mark.asyncio
async def test_skip_host_agent_is_not_listed():
    result = await run_scenario("skip_host_agent")
    assert result["listed_hosts"] == [AGENT_HOST]
    assert all(event.get("host") != SKIP_HOST for event in result["events"] if event["stage"] != "done")
    assert _done(result)["status"] == "success"


@pytest.mark.asyncio
async def test_windows_agent_port_miss_finishes_without_process_hit():
    result = await run_scenario("windows_agent")
    assert [event["stage"] for event in result["events"]] == ["done"]
    assert result["subjects"] == []
    assert all(event.get("host") != WINDOWS_HOST for event in result["events"] if event["stage"] != "done")
    assert _done(result)["status"] == "success"


@pytest.mark.asyncio
async def test_node_lookup_failure_keeps_port_hit_and_publishes_failed_done():
    result = await run_scenario("node_lookup_failure")
    assert ("port", "success", AGENT_HOST, "mysql") in _stages(result)
    assert result["listed_hosts"] == []
    done = _done(result)
    assert done["status"] == "failed"
    assert done["error_code"] == "node_lookup_failed"
    assert result["error_type"] == "ScanNodeLookupError"


@pytest.mark.asyncio
async def test_without_host_login_port_miss_does_not_list_processes():
    result = await run_scenario("without_host_login")
    assert [event["stage"] for event in result["events"]] == ["done"]
    assert result["listed_hosts"] == []
    assert _done(result)["status"] == "success"


@pytest.mark.asyncio
async def test_agent_exec_failure_still_publishes_done():
    result = await run_scenario("agent_exec_failure")
    assert [event["stage"] for event in result["events"]] == ["done"]
    assert result["subjects"] == ["local.execute.node-62"]
    assert _done(result)["status"] == "success"


@pytest.mark.asyncio
async def test_ssh_fallback_runs_only_after_port_hit():
    result = await run_scenario("ssh_fallback_on_port_hit")
    assert ("port", "success", PORT_HIT_HOST, "mysql") in _stages(result)
    process = next(event for event in result["events"] if event["stage"] == "process")
    assert process["host"] == PORT_HIT_HOST
    assert process["port"] == 3306
    assert result["subjects"] == ["ssh.execute.ap-1"]
    assert _done(result)["status"] == "success"


@pytest.mark.asyncio
async def test_empty_collect_with_credentials_does_not_hang():
    result = await asyncio.wait_for(run_scenario("empty_collect_with_credentials"), timeout=8)
    assert [event["stage"] for event in result["events"]] == ["done"]
    assert result["collected"] == []
    assert _done(result)["status"] == "success"


@pytest.mark.asyncio
async def test_http_scan_discover_runs_real_application_and_publishes_done(monkeypatch):
    from core.collection.application import CollectionApplication
    from core.scan.events import MemoryScanPublisher
    from tests.scan_agent_port_miss_harness import (
        _DummyPublisher,
        _DummyRedis,
        _FakeCollectionService,
    )

    publisher = MemoryScanPublisher()
    scheduled = []

    def schedule(coroutine, *, name):
        task = asyncio.create_task(coroutine, name=name)
        scheduled.append(task)
        return task

    application = CollectionApplication(
        redis_client=_DummyRedis(),
        schedule=schedule,
        owner_id="scan-port-miss-http",
        plugin_factory=SimpleNamespace(),
        preflight=SimpleNamespace(),
        publisher=_DummyPublisher(),
        resource_sampler=SimpleNamespace(),
    )
    application._scan_publisher = publisher
    monkeypatch.setattr(collect_api, "get_collection_application", lambda: application)

    async def fake_open_connection(host, port):
        del host, port
        raise ConnectionRefusedError("closed")

    async def fake_load_node_infos(ips, *, collect_task_id=None, cloud_region_id=None, timeout_seconds=10.0):
        del collect_task_id, cloud_region_id, timeout_seconds
        wanted = {str(ip).strip() for ip in ips}
        if AGENT_HOST in wanted:
            return [{"id": "node-62", "ip": AGENT_HOST, "operating_system": "linux"}]
        return []

    async def fake_nats_request(subject, payload, timeout=30.0):
        del payload, timeout
        assert subject == "local.execute.node-62"
        return {"success": True, "result": MYSQL_LINE}

    monkeypatch.setattr("core.scan.tcp_probe.asyncio.open_connection", fake_open_connection)
    monkeypatch.setattr("service.node_info_loader.load_node_infos", fake_load_node_infos)
    monkeypatch.setattr("core.infra.nats_utils.nats_request", fake_nats_request)
    monkeypatch.setattr("service.collection_service.CollectionService", _FakeCollectionService)

    async def receive_body():
        return None

    payload = default_payload()
    request = SimpleNamespace(
        method="POST",
        path="/api/collect/scan_discover",
        json=payload,
        receive_body=receive_body,
        headers={},
    )
    response = await collect_api.scan_discover(request)
    assert response.status == 202
    await asyncio.wait_for(asyncio.gather(*scheduled), timeout=8)
    await application._scheduler.shutdown()
    process = next(event for event in publisher.events if event["stage"] == "process")
    assert process["host"] == AGENT_HOST
    assert process["port"] == 0
    assert publisher.events[-1]["stage"] == "done"
    assert publisher.events[-1]["status"] == "success"
