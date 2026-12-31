import json
from types import SimpleNamespace

import api.collect as collect_api
import pytest
from core.collection.enums import SubmissionStatus
from core.collection.runtime import Submission
from core.collection.task_hosts import TaskHostsLookupError, resolve_query_task_hosts


class Application:
    def __init__(self):
        self.requests = []
        self.admitted = []

    async def submit(self, request):
        self.requests.append(request)
        return Submission(task_id=request.task_id, status=SubmissionStatus.ACCEPTED, fence=1)

    async def admit_access_check(self, request):
        self.admitted.append(request)
        return {"status": "accepted", "error_code": ""}


def _collect_request(headers):
    async def receive_body():
        return None

    return SimpleNamespace(
        method="GET",
        path="/api/collect/collect_info",
        query_string="",
        query_args=[],
        headers=headers,
        receive_body=receive_body,
    )


@pytest.mark.asyncio
async def test_inline_hosts_do_not_query_nats(monkeypatch):
    calls = []

    async def fake_nats(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("inline hosts must not query task hosts")

    monkeypatch.setattr("core.infra.nats_utils.nats_request", fake_nats)

    resolved = await resolve_query_task_hosts({"hosts": "10.0.0.1,10.0.0.2", "collect_task_id": "35"})

    assert resolved["hosts"] == "10.0.0.1,10.0.0.2"
    assert calls == []


@pytest.mark.asyncio
async def test_query_flag_restores_hosts_from_nats(monkeypatch):
    async def fake_nats(subject, payload, timeout):
        body = json.loads(payload)
        assert subject.endswith(".cmdb_get_collect_task_hosts")
        assert body["args"][0]["collect_task_id"] == "35"
        return {"success": True, "result": {"host_field": "hosts", "hosts": "10.0.0.1,10.0.0.2,10.0.0.3"}}

    monkeypatch.setattr("core.infra.nats_utils.nats_request", fake_nats)

    resolved = await resolve_query_task_hosts({"query_task_hosts": "1", "collect_task_id": "35", "model_id": "host"})

    assert resolved["hosts"] == "10.0.0.1,10.0.0.2,10.0.0.3"
    assert "query_task_hosts" not in resolved


@pytest.mark.asyncio
async def test_query_flag_restores_vmware_hostname(monkeypatch):
    async def fake_nats(subject, payload, timeout):
        return {"success": True, "result": {"host_field": "hostname", "hosts": "192.168.1.10"}}

    monkeypatch.setattr("core.infra.nats_utils.nats_request", fake_nats)

    resolved = await resolve_query_task_hosts({"query_task_hosts": "1", "collect_task_id": "6"})

    assert resolved["hostname"] == "192.168.1.10"
    assert "hosts" not in resolved


@pytest.mark.asyncio
async def test_query_flag_fails_closed_when_nats_fails(monkeypatch, caplog):
    sentinel_hosts = "10.9.8.7,10.9.8.8"

    async def fake_nats(subject, payload, timeout):
        raise RuntimeError(sentinel_hosts)

    monkeypatch.setattr("core.infra.nats_utils.nats_request", fake_nats)

    with pytest.raises(TaskHostsLookupError):
        await resolve_query_task_hosts({"query_task_hosts": "1", "collect_task_id": "35"})

    records = [
        record
        for record in caplog.records
        if str(record.msg).startswith("event=collect_task_hosts_lookup_failed")
    ]
    assert len(records) == 1
    assert records[0].msg == (
        "event=collect_task_hosts_lookup_failed collect_task_id=%s failed_stage=nats_lookup error_type=%s"
    )
    assert records[0].args[0] == "35"
    assert records[0].args[1] == "RuntimeError"
    assert records[0].getMessage() == (
        "event=collect_task_hosts_lookup_failed collect_task_id=35 failed_stage=nats_lookup error_type=RuntimeError"
    )
    assert sentinel_hosts not in caplog.text


@pytest.mark.asyncio
async def test_collect_info_uses_nats_hosts_when_query_flag_set(monkeypatch):
    app = Application()
    monkeypatch.setattr(collect_api, "get_collection_application", lambda: app)

    async def fake_nats(subject, payload, timeout):
        return {"success": True, "result": {"host_field": "hosts", "hosts": "10.0.0.8,10.0.0.9"}}

    monkeypatch.setattr("core.infra.nats_utils.nats_request", fake_nats)

    result = await collect_api.collect(
        _collect_request(
            {
                "cmdbmodel_id": "host",
                "cmdbplugin_name": "host_info",
                "cmdbquery_task_hosts": "1",
                "cmdbcollect_task_id": "35",
            }
        )
    )

    assert result.status == 202
    assert app.requests[0].targets == ("10.0.0.8", "10.0.0.9")


@pytest.mark.asyncio
async def test_collect_info_fails_closed_when_task_hosts_lookup_fails(monkeypatch):
    app = Application()
    monkeypatch.setattr(collect_api, "get_collection_application", lambda: app)

    async def fake_nats(subject, payload, timeout):
        return {"success": False}

    monkeypatch.setattr("core.infra.nats_utils.nats_request", fake_nats)

    result = await collect_api.collect(
        _collect_request(
            {
                "cmdbmodel_id": "host",
                "cmdbplugin_name": "host_info",
                "cmdbquery_task_hosts": "1",
                "cmdbcollect_task_id": "35",
            }
        )
    )

    assert result.status == 503
    assert app.requests == []


@pytest.mark.asyncio
async def test_probe_uses_nats_hosts_when_query_flag_set(monkeypatch):
    app = Application()
    monkeypatch.setattr(collect_api, "get_collection_application", lambda: app)

    async def fake_nats(subject, payload, timeout):
        return {"success": True, "result": {"host_field": "hosts", "hosts": "10.0.0.8"}}

    monkeypatch.setattr("core.infra.nats_utils.nats_request", fake_nats)

    class Request:
        method = "GET"
        path = "/api/collect/probe"
        query_string = ""
        headers = {
            "cmdbmodel_id": "host",
            "cmdbplugin_name": "host_info",
            "cmdbquery_task_hosts": "1",
            "cmdbcollect_task_id": "35",
            "cmdbcheck_id": "6",
        }

        async def receive_body(self):
            return b""

    result = await collect_api.probe(Request())

    assert result.status == 202
    assert app.admitted[0].targets == ("10.0.0.8",)


def _legacy_collect_params(headers):
    return {key.split("cmdb", 1)[-1]: value for key, value in dict(headers).items() if key.startswith("cmdb")}


def _probe_request(headers):
    class Request:
        method = "GET"
        path = "/api/collect/probe"
        query_string = ""

        async def receive_body(self):
            return b""

    request = Request()
    request.headers = headers
    return request


@pytest.mark.asyncio
async def test_old_producer_inline_headers_are_accepted_without_nats(monkeypatch):
    app = Application()
    monkeypatch.setattr(collect_api, "get_collection_application", lambda: app)
    calls = []

    async def fake_nats(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("old producer headers must not query task hosts")

    monkeypatch.setattr("core.infra.nats_utils.nats_request", fake_nats)

    result = await collect_api.collect(
        _collect_request(
            {
                "cmdbmodel_id": "host",
                "cmdbplugin_name": "host_info",
                "cmdbhosts": "10.0.0.1,10.0.0.2",
                "cmdbcollect_task_id": "35",
            }
        )
    )

    assert result.status == 202
    assert app.requests[0].targets == ("10.0.0.1", "10.0.0.2")
    assert calls == []


def test_new_producer_query_headers_are_not_understood_by_old_consumer():
    headers = {
        "cmdbmodel_id": "host",
        "cmdbplugin_name": "host_info",
        "cmdbquery_task_hosts": "1",
        "cmdbcollect_task_id": "35",
        "instance_id": "cmdb_35",
    }
    old_params = _legacy_collect_params(headers)
    old_params["tags"] = {"instance_id": headers["instance_id"]}

    collection_request = collect_api._prepare_collection_request(
        old_params,
        purpose="collect",
        task_id="legacy-consumer",
    )

    assert "hosts" not in old_params
    assert collection_request.targets == ("cmdb_35",)
    assert collection_request.targets != ("10.0.0.1", "10.0.0.2")


@pytest.mark.asyncio
async def test_rollback_inline_headers_still_collect_original_hosts(monkeypatch):
    app = Application()
    monkeypatch.setattr(collect_api, "get_collection_application", lambda: app)
    hosts = ",".join(f"10.1.{index // 256}.{index % 256}" for index in range(1, 401))

    async def fake_nats(*args, **kwargs):
        raise AssertionError("rollback inline headers must not query task hosts")

    monkeypatch.setattr("core.infra.nats_utils.nats_request", fake_nats)

    result = await collect_api.collect(
        _collect_request(
            {
                "cmdbmodel_id": "host",
                "cmdbplugin_name": "host_info",
                "cmdbhosts": hosts,
                "cmdbcollect_task_id": "35",
            }
        )
    )

    assert result.status == 202
    assert len(app.requests[0].targets) == 400
    assert app.requests[0].targets[0] == "10.1.0.1"
    assert app.requests[0].targets[-1] == "10.1.1.144"


@pytest.mark.asyncio
async def test_duplicate_lookup_restores_the_same_hosts(monkeypatch):
    async def fake_nats(subject, payload, timeout):
        return {"success": True, "result": {"host_field": "hosts", "hosts": "10.0.0.1,10.0.0.2"}}

    monkeypatch.setattr("core.infra.nats_utils.nats_request", fake_nats)
    params = {"query_task_hosts": "1", "collect_task_id": "35"}

    first = await resolve_query_task_hosts(params)
    second = await resolve_query_task_hosts(params)

    assert first["hosts"] == second["hosts"] == "10.0.0.1,10.0.0.2"


@pytest.mark.asyncio
async def test_query_flag_fails_closed_when_collect_task_id_missing(monkeypatch):
    async def fake_nats(*args, **kwargs):
        raise AssertionError("missing collect_task_id must not query NATS")

    monkeypatch.setattr("core.infra.nats_utils.nats_request", fake_nats)

    with pytest.raises(TaskHostsLookupError, match="missing_collect_task_id"):
        await resolve_query_task_hosts({"query_task_hosts": "1"})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "result",
    [
        {"host_field": "ip_addr", "hosts": "10.0.0.1"},
        {"host_field": "hosts", "hosts": ""},
        {"host_field": "hosts", "hosts": "   "},
        {"host_field": "hosts"},
    ],
)
async def test_query_flag_fails_closed_when_nats_reply_is_invalid(monkeypatch, result):
    async def fake_nats(subject, payload, timeout):
        return {"success": True, "result": result}

    monkeypatch.setattr("core.infra.nats_utils.nats_request", fake_nats)

    with pytest.raises(TaskHostsLookupError, match="invalid_hosts_payload"):
        await resolve_query_task_hosts({"query_task_hosts": "1", "collect_task_id": "35"})


@pytest.mark.asyncio
async def test_collect_info_fails_closed_when_collect_task_id_missing(monkeypatch):
    app = Application()
    monkeypatch.setattr(collect_api, "get_collection_application", lambda: app)

    async def fake_nats(*args, **kwargs):
        raise AssertionError("missing collect_task_id must not query NATS")

    monkeypatch.setattr("core.infra.nats_utils.nats_request", fake_nats)

    result = await collect_api.collect(
        _collect_request(
            {
                "cmdbmodel_id": "host",
                "cmdbplugin_name": "host_info",
                "cmdbquery_task_hosts": "1",
            }
        )
    )

    assert result.status == 503
    assert app.requests == []


@pytest.mark.asyncio
async def test_collect_info_fails_closed_when_nats_reply_field_is_invalid(monkeypatch):
    app = Application()
    monkeypatch.setattr(collect_api, "get_collection_application", lambda: app)

    async def fake_nats(subject, payload, timeout):
        return {"success": True, "result": {"host_field": "ip_addr", "hosts": "10.0.0.1"}}

    monkeypatch.setattr("core.infra.nats_utils.nats_request", fake_nats)

    result = await collect_api.collect(
        _collect_request(
            {
                "cmdbmodel_id": "host",
                "cmdbplugin_name": "host_info",
                "cmdbquery_task_hosts": "1",
                "cmdbcollect_task_id": "35",
            }
        )
    )

    assert result.status == 503
    assert app.requests == []


@pytest.mark.asyncio
async def test_probe_fails_closed_when_task_hosts_lookup_fails(monkeypatch):
    app = Application()
    monkeypatch.setattr(collect_api, "get_collection_application", lambda: app)

    async def fake_nats(subject, payload, timeout):
        return {"success": False}

    monkeypatch.setattr("core.infra.nats_utils.nats_request", fake_nats)

    result = await collect_api.probe(
        _probe_request(
            {
                "cmdbmodel_id": "host",
                "cmdbplugin_name": "host_info",
                "cmdbquery_task_hosts": "1",
                "cmdbcollect_task_id": "35",
                "cmdbcheck_id": "6",
            }
        )
    )

    assert result.status == 503
    assert app.admitted == []


@pytest.mark.asyncio
async def test_access_check_restores_hosts_when_query_flag_set(monkeypatch):
    import importlib
    import sys

    from core.infra import nats as nats_module

    class FakeNatsRegistry:
        service_name = "default_stargazer"

        def register_handler(self, _subject, queue=None):
            return lambda handler: handler

    previous = nats_module._nats_instance
    nats_module._nats_instance = FakeNatsRegistry()
    sys.modules.pop("service.nats_server", None)
    access_check = importlib.import_module("service.nats_server").access_check
    nats_module._nats_instance = previous

    app = Application()
    monkeypatch.setattr(collect_api, "get_collection_application", lambda: app)

    async def fake_nats(subject, payload, timeout):
        return {"success": True, "result": {"host_field": "hosts", "hosts": "10.0.0.8,10.0.0.9"}}

    monkeypatch.setattr("core.infra.nats_utils.nats_request", fake_nats)

    result = await access_check(
        {
            "model_id": "host",
            "plugin_name": "host_info",
            "check_id": "6",
            "collect_task_id": "35",
            "query_task_hosts": "1",
        }
    )

    assert result["status"] == "accepted"
    assert app.admitted[0].targets == ("10.0.0.8", "10.0.0.9")
    assert app.requests == []


@pytest.mark.asyncio
async def test_access_check_fails_closed_when_task_hosts_lookup_fails(monkeypatch):
    import importlib
    import sys

    from core.infra import nats as nats_module

    class FakeNatsRegistry:
        service_name = "default_stargazer"

        def register_handler(self, _subject, queue=None):
            return lambda handler: handler

    previous = nats_module._nats_instance
    nats_module._nats_instance = FakeNatsRegistry()
    sys.modules.pop("service.nats_server", None)
    access_check = importlib.import_module("service.nats_server").access_check
    nats_module._nats_instance = previous

    app = Application()
    monkeypatch.setattr(collect_api, "get_collection_application", lambda: app)

    async def fake_nats(subject, payload, timeout):
        return {"success": False}

    monkeypatch.setattr("core.infra.nats_utils.nats_request", fake_nats)

    result = await access_check(
        {
            "model_id": "host",
            "plugin_name": "host_info",
            "check_id": "6",
            "collect_task_id": "35",
            "query_task_hosts": "1",
        }
    )

    assert result == {"status": "rejected", "error_code": "stargazer_unavailable"}
    assert app.admitted == []
    assert app.requests == []
