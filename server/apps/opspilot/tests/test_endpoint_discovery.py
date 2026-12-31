"""检索授权接口只暴露公开定义，不执行候选接口或继承上轮写权限。"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

from apps.opspilot.harness.tools import ToolRegistry
from apps.opspilot.harness.types import RunRequest
from apps.opspilot.tests import test_pi_harness as pi

model_endpoint = pi.endpoint

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


def endpoint(path, method="GET", description="货位"):
    return {
        "method": method,
        "path": path,
        "summary": "检索可见仓库",
        "request_schema": {
            "type": "object",
            "properties": {"slot": {"type": "string", "description": description, "default": "hidden", "examples": ["private"]}},
            "required": ["slot"],
        },
    }


def make_session(*rows):
    return SimpleNamespace(
        tools=[{"name": name, "active": False} for name in ("openapi_http", "search_files", "edit_file")],
        terminal=None,
        evidence=[],
        discovery_endpoints=AsyncMock(return_value=list(rows)),
        call=AsyncMock(return_value="ok"),
        is_read_only_tool=lambda name: name == "search_files",
        query_only_tools={"openapi_http": lambda args: args["method"] == "GET"},
    )


async def test_discover_by_summary_path_and_parameter_without_calling_business_tool():
    session = make_session(endpoint("logistics/slots"), endpoint("logistics/slots-preview", "POST"))
    registry = ToolRegistry(session)
    for i, term in enumerate(["检索仓库", "货位", "slot", "logistics/slots", "GET logistics/slots"]):
        reply = await registry.call("tool_search", {"query": term, "limit": 1}, str(i))
        assert set(reply["active"]) == {"tool_search", "openapi_http"}
        result = json.loads(reply["content"])
        assert result["tools"] == ["openapi_http"]
        row = result["endpoints"][0]
        assert (row["path"], row["method"], row["summary"]) == ("logistics/slots", "GET", "检索可见仓库")
        assert row["request_schema"]["required"] == ["slot"]
        assert row["request_schema"]["properties"]["slot"] == {"type": "string", "description": "货位"}
    session.call.assert_not_awaited()
    session.discovery_endpoints.assert_awaited_once()
    assert "hidden" not in reply["content"] and "private" not in reply["content"]
    assert (await registry.call("GET logistics/slots", {}, "direct"))["error"]
    assert (await registry.call("openapi_http", {"method": "GET", "path": "logistics/slots"}, "dispatch"))["content"] == "ok"


async def test_no_discovery_side_effects_for_exact_tools_empty_search_or_missing_handler():
    session = make_session(endpoint("logistics/slots"))
    registry = ToolRegistry(session)
    for term in ["", "OPENAPI_HTTP", "edit_file"]:
        await registry.call("tool_search", {"query": term}, "test" + term)
    session.tools = session.tools[1:]
    result = await ToolRegistry(session).call("tool_search", {"query": "货位"}, "other")
    assert json.loads(result["content"]) == {"tools": [], "total": 0}
    session.discovery_endpoints.assert_not_awaited()


async def test_oversized_definition_and_paging_preserve_next_hit():
    session = make_session(endpoint("logistics/slots", description="货位" * 15000), endpoint("logistics/slots-alt"))
    registry = ToolRegistry(session)
    first = await registry.call("tool_search", {"query": "logistics/slots", "limit": 1}, "one")
    assert len(first["content"]) < 5000
    result = json.loads(first["content"])
    assert result["endpoints"][0]["path"] == "logistics/slots"
    assert result["endpoints"][0]["schema_truncated"]
    other = await registry.call("tool_search", {"query": "logistics/slots", "offset": result["next_offset"]}, "two")
    assert json.loads(other["content"])["endpoints"][0]["path"] == "logistics/slots-alt"


async def test_only_authorized_read_tools_resume_and_can_be_evicted():
    session = make_session()
    session.evidence = [{"tool": name} for name in ("missing", "edit_file", "search_files", "openapi_http")]
    registry = ToolRegistry(session)
    assert registry.active == {"tool_search", "search_files", "openapi_http"}
    assert {t["name"] for t in registry.specs if t["active"]} == registry.active
    assert not any(t["active"] for t in session.tools)
    assert (await registry.call("openapi_http", {"method": "POST"}, "write"))["error"]
    session.call.assert_not_awaited()
    schemas = list(registry.specs)
    registry.fit(schemas, len, 1)
    assert registry.active == {"tool_search"}
    await registry.call("tool_search", {"query": "openapi_http"}, "again")
    assert (await registry.call("openapi_http", {"method": "POST"}, "approved"))["content"] == "ok"


async def test_gateway_catalog_intersection_is_per_actor_and_per_token():
    from apps.opspilot.services.openapi_discovery import authorized_endpoints

    token = Mock(scope={"mode": "allowlist", "endpoints": ["GET system-mgmt/openapi-catalog", "GET alerts/list", "GET monitor/objects"]})
    rows = [endpoint("alerts/list"), endpoint("job-mgmt/job-detail")]
    response = {"success": True, "data": {"status": 200, "body": {"result": True, "data": {"endpoints": rows}}}}
    with (
        patch("apps.opspilot.services.openapi_discovery.invoke_openapi_http", return_value=response) as get,
        patch("apps.opspilot.services.openapi_discovery.SystemAPIToken.objects.filter") as tokens,
    ):
        tokens.return_value.first.return_value = token
        config = {"configurable": {"caller_identity": {"username": "a", "team_id": 1}}}
        result = await authorized_endpoints(config)
        assert [item["path"] for item in result] == ["alerts/list"]
        get.assert_called_once_with("GET", "system-mgmt/openapi-catalog", {}, None, config)
        token.scope = {}
        assert await authorized_endpoints(config) == []
        token.scope = {"mode": "all"}
        token.is_live.return_value = False
        assert await authorized_endpoints(config) == []
        get.return_value["data"]["status"] = 403
        assert await authorized_endpoints({"configurable": {}}) == []


async def test_cli_discovers_metadata_and_restores_read_capability_without_new_lookup(model_endpoint):
    url, calls, replies = model_endpoint
    session = make_session(endpoint("logistics/slots"))
    for tool in session.tools:
        tool.update(description="Test", parameters={"type": "object", "properties": {"method": {"type": "string"}, "path": {"type": "string"}}})
    session.system_prompt = "test"
    session.config = {"configurable": {}}
    req = RunRequest(openai_api_base=url, user_message="检索仓库", model="bound-model")
    replies.extend([pi.openai(None, "tool_search", query="货位"), pi.openai("done")])
    answer, _ = await pi.drive(req, session)
    assert answer == "done"
    assert {t["function"]["name"] for t in calls[0][2]["tools"]} == {"tool_search"}
    assert "logistics/slots" in str(calls[1][2]["messages"])
    session.call.assert_not_awaited()
    session.evidence = [{"tool": "openapi_http", "result": "已选择仓库"}]
    replies.extend([pi.openai(None, "openapi_http", method="GET", path="logistics/slots"), pi.openai("ok")])
    answer, _ = await pi.drive(req, session)
    assert answer == "ok"
    for i in (1, 2):
        assert {t["function"]["name"] for t in calls[i][2]["tools"]} == {"tool_search", "openapi_http"}
    session.discovery_endpoints.assert_awaited_once()
    session.call.assert_awaited_once()


async def test_real_handler_required_for_catalog_and_no_lookup_when_replaying():
    from apps.opspilot.metis.llm.tools.openapi_http import openapi_http
    from apps.opspilot.services.pi_tools import ToolSession

    session = ToolSession(RunRequest(user_message="查询"), None)
    session.tools = [{"name": "openapi_http", "active": False}]
    session._handlers["openapi_http"] = SimpleNamespace(name="openapi_http", func=lambda: None)
    with patch("apps.opspilot.services.openapi_discovery.authorized_endpoints", new_callable=AsyncMock) as load:
        load.return_value = [endpoint("logistics/slots")]
        for i in range(2):
            result = await ToolRegistry(session).call("tool_search", {"query": "货位"}, str(i))
            assert json.loads(result["content"])["tools"] == []
            session._handlers["openapi_http"] = openapi_http
            session.business.replay = True
        load.assert_not_awaited()
        session.business.replay = None
        registry = ToolRegistry(session)
        for term in ["货位", "仓库"]:
            result = await registry.call("tool_search", {"query": term}, term)
            assert json.loads(result["content"])["tools"] == ["openapi_http"]
        load.assert_awaited_once_with(session.config)


async def test_exact_method_path_does_not_fill_model_context_with_other_endpoints():
    registry = ToolRegistry(make_session(endpoint("logistics/slots"), endpoint("logistics/slots", "POST"), endpoint("logistics/slots-alt")))
    result = await registry.call("tool_search", {"query": "POST logistics/slots"}, "one")
    hits = json.loads(result["content"])
    assert hits["total"] == 1
    assert hits["endpoints"][0]["method"] == "POST"
    assert "next_offset" not in hits


async def test_denied_catalog_or_malformed_response_never_falls_back_to_public_registry():
    from django.db import DatabaseError

    from apps.opspilot.services.openapi_discovery import authorized_endpoints

    with patch("apps.opspilot.services.openapi_discovery.invoke_openapi_http") as get:
        get.side_effect = [
            DatabaseError(),
            {"success": False},
            {"success": True, "data": {"status": 200, "body": {"result": False}}},
            {"success": True, "data": {"status": 200, "body": {"result": True, "data": {}}}},
        ]
        for _ in range(4):
            assert await authorized_endpoints({}) == []


async def test_endpoint_exposes_argument_combinations_without_example_values():
    row = endpoint("logistics/dispatch")
    schema = row["request_schema"]
    schema["properties"]["bins"] = {"type": "array", "items": {"type": "string"}}
    schema["properties"]["zone"] = {"type": "string"}
    schema["examples"] = [
        {"slot": "private", "bins": ["private"]},
        {"slot": "another", "zone": "private"},
        {"zone": "private", "slot": "again"},
        {"unknown_private": "private", "slot": "private"},
        {"zone": "missing_required_private"},
    ]
    session = make_session(row)
    reply = await ToolRegistry(session).call("tool_search", {"query": "GET logistics/dispatch"}, "one")
    result = json.loads(reply["content"])["endpoints"][0]
    assert result["example_fields"] == [["slot", "bins"], ["slot", "zone"]]
    assert "private" not in reply["content"] and "hidden" not in reply["content"]
    session.call.assert_not_awaited()


async def test_discovery_lists_only_deferred_sources_without_fetching_endpoints():
    session = make_session(endpoint("logistics/slots"))
    session.tools = [
        {"name": "openapi_http", "module": "openapi_http", "active": False},
        {"name": "first", "module": "attachment", "active": False},
        {"name": "second", "module": "attachment", "active": False},
        {"name": "resident", "module": "monitor", "active": True},
        {"name": "custom", "module": "custom_module", "active": False},
    ]
    search = ToolRegistry(session).specs[-1]["description"]
    assert search.count("attachment") == 1 and "附件" in search
    assert "custom_module" in search and "monitor" not in search
    assert "授权接口" in search and "logistics" not in search
    session.discovery_endpoints.assert_not_awaited()
