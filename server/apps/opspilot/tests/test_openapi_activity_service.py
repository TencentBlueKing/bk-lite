import asyncio
import json

import pytest

from apps.core.openapi.registry import default_registry
from apps.opspilot.harness import events
from apps.opspilot.harness.delivery import _Presentation
from apps.opspilot.harness.types import RunContext, RunEvent, RunRequest
from apps.opspilot.metis.llm.common.token_usage import TokenUsageAccumulator

ARGS = {"method": "get", "path": "/openapi/v1/monitor/objects?keyword=hidden"}
ROW = {"method": "GET", "path": "monitor/objects", "summary": "查询监控对象"}
SUCCESS = {"success": True, "data": {"status": 200, "body": {"result": True, "data": {"summary": "伪造"}}}}


def _steps(*stream):
    presentation = _Presentation(RunRequest(), TokenUsageAccumulator(), "thread", "run")
    return [frame.value for event in stream for frame in presentation.present(event) if getattr(frame, "name", "") == "planned_execution_step"]


@pytest.mark.asyncio
async def test_authorized_call_survives_catalog_offload_without_exposing_schema_or_payload():
    queue = asyncio.Queue()
    output = events.Events(RunContext(RunRequest()), queue)
    call = {"toolCallId": "a", "toolName": "openapi_http", "openapi": {**ROW, "summary": "伪造"}}
    row = events.openapi_metadata(ARGS, [{**ROW, "request_schema": {"internal": "omitted"}}])
    await output.accept({"type": "tool_execution_start", **call, "args": ARGS}, set(), openapi=row)
    result = {"content": [{"type": "text", "text": "Tool result too large, saved to a file"}]}
    await output.accept({"type": "tool_execution_end", **call, "result": result}, set())
    start, end = _steps(queue.get_nowait(), queue.get_nowait())
    assert start["openapi"] == ROW
    assert start["tool_call_id"] == end["tool_call_id"] == "a"
    assert "hidden" not in str(start) and "omitted" not in str(start)

    await output.accept({"type": "tool_execution_start", **call, "args": ARGS}, set())
    assert "openapi" not in _steps(queue.get_nowait())[0]


def test_metadata_only_accepts_an_exact_authorized_endpoint():
    assert events.openapi_metadata(ARGS, []) is None
    assert events.openapi_metadata({**ARGS, "method": "POST"}, [ROW]) is None
    assert events.openapi_metadata({**ARGS, "path": "https://foreign/monitor/objects"}, [ROW]) is None
    assert events.openapi_metadata({"path": "monitor/objects"}, [ROW]) is None


@pytest.mark.parametrize(
    "receipt",
    [
        "offloaded",
        {"success": True, "data": {"status": 403, "body": {"result": True}}},
        {"success": True, "data": {"status": 200, "body": {"result": False}}},
        {"ask": True, "path": "monitor/objects"},
        {"success": False},
    ],
)
def test_denial_or_non_gateway_response_does_not_reveal_registered_summary(receipt):
    assert events.openapi_receipt_metadata(ARGS, receipt) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("replay", [True, False])
async def test_independent_run_can_display_verified_gateway_receipt_without_reloading_the_catalog(replay):
    metadata = events.openapi_receipt_metadata(ARGS, json.dumps(SUCCESS))
    result = {"content": "ok", "is_error": False}
    if replay:
        content = {"id": "b", "name": "openapi_http", "openapi": metadata, **result}
        event = RunEvent("custom", {"name": "host_tool_end", "value": content})
    else:
        queue = asyncio.Queue()
        output = events.Events(RunContext(RunRequest()), queue)
        output.openapi_receipts["b"] = metadata
        call = {"type": "tool_execution_end", "toolCallId": "b", "toolName": "openapi_http", "result": {"content": []}}
        await output.accept(call, set())
        event = queue.get_nowait()
        await output.accept(call, set())
        assert "openapi" not in _steps(queue.get_nowait())[0]
    end = _steps(event)[0]
    endpoint = default_registry.find("monitor", "objects", "GET")
    assert end["openapi"] == {**ROW, "summary": endpoint.summary}
    assert end["operation"] == ("host" if replay else "tool")
