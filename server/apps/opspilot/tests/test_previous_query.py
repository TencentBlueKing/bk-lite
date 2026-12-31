import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from asgiref.sync import async_to_sync
from django.http import StreamingHttpResponse
from django.utils import timezone
from rest_framework.test import APIRequestFactory

from apps.opspilot.harness.context import Context
from apps.opspilot.harness.tools import ToolRegistry
from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest
from apps.opspilot.metis.llm.tools.openapi_http import openapi_http
from apps.opspilot.models import LLMModel
from apps.opspilot.services.chat_service import ChatService
from apps.opspilot.services.pi_tools import ToolSession
from apps.opspilot.services.previous_query import PreviousQueries
from apps.opspilot.services.skill_channel_chat_service import stream_skill_channel_chat
from apps.opspilot.tests.test_chat_service_context_budget import _kwargs, _vendor
from apps.opspilot.tests.test_skill_channel_memory import _channel, _skill, _superuser

ENDPOINT = {"method": "GET", "path": "alerts/list", "summary": "查询告警"}


def events():
    args = {**ENDPOINT, "body": {"page_size": 5, "start": 10000, "query": "private-filter"}}
    data = {"count": 16, "items": ["private-row"]}
    step = {"phase": "end", "operation": "tool", "objective": "openapi_http", "status": "done", "tool_call_id": "lookup", "openapi": ENDPOINT}
    return [
        {"type": "TOOL_CALL_ARGS", "toolCallId": "lookup", "delta": json.dumps(args)},
        {"type": "TOOL_CALL_RESULT", "toolCallId": "lookup", "content": json.dumps({"data": {"body": {"data": data}}})},
        {"type": "CUSTOM", "name": "planned_execution_step", "value": step},
        {"type": "TEXT_MESSAGE_CONTENT", "delta": "还有下一页。"},
        {"type": "RUN_FINISHED"},
    ]


@pytest.mark.django_db(transaction=True)
@pytest.mark.usefixtures("deterministic_tokenizer")
def test_real_history_only_hands_over_the_last_answer_in_the_same_scope():
    skill = _skill(enable_conversation_history=True)
    channel, user = _channel(skill), _superuser()
    model = LLMModel.objects.create(name="query", vendor=_vendor(), model="gpt-4", context_window_tokens=200_000)

    async def consume(result):
        async for _ in result.streaming_content:
            pass

    def turn(team, frames):
        request = APIRequestFactory().post("/", {}, format="json")
        request.user = user
        request.COOKIES["current_team"] = str(team)
        response = StreamingHttpResponse([f"data: {json.dumps(item)}\n\n" for item in frames], content_type="text/event-stream")
        with (
            patch("apps.opspilot.services.skill_channel_chat_service.build_skill_chat_params", return_value=_kwargs([])),
            patch("apps.opspilot.services.skill_channel_chat_service.stream_agui_chat", return_value=response) as stream,
        ):
            result = stream_skill_channel_chat(channel=channel, user_message="接下来呢", request=request, external_user_id="alice", session_id="previous")
            async_to_sync(consume)(result)
        return stream.call_args.args[0]

    assert "previous_queries" not in turn(1, events())
    params = turn(1, events())
    chat, _, _ = ChatService.format_chat_server_kwargs(params, model)
    (query,) = chat["extra_config"]["previous_queries"]
    assert query["coverage"] == {"returned": 1, "count": 16}
    assert query["parameters"] == {"page_size": 5, "start": 10000}
    assert query["message_id"] and query["recorded_at"]
    assert "private-" not in str(chat)
    params["previous_queries"] = [query]
    assert "previous_queries" not in ChatService.format_chat_server_kwargs(params, model)[0]["extra_config"]
    assert "previous_queries" not in turn(2, events())
    skill.enable_conversation_history = False
    assert "previous_queries" not in turn(2, events())
    skill.enable_conversation_history = True
    assert "previous_queries" not in turn(2, events())


@pytest.mark.parametrize(
    "change", [{"operation": "host"}, {"status": "failed"}, {"openapi": None}, {"openapi": {"method": "POST", "path": "cmdb/instance-create"}}]
)
def test_unverified_or_mutating_operations_do_not_create_evidence(change):
    frames = events()
    frames[-1]["query_scope"] = "scope"
    frames[2]["value"].update(change)
    previous = PreviousQueries()
    previous.collect(frames, SimpleNamespace(pk=1, created_at=timezone.now()))
    assert not previous.items


@pytest.mark.asyncio
@pytest.mark.parametrize("authorized", [True, False])
async def test_restore_only_activates_authorized_queries_and_never_replays(authorized):
    frames = events()
    frames[-1]["query_scope"] = "scope"
    frames[1]["content"] = "结果已转存至 /large_tool_results/private-file"
    previous = PreviousQueries()
    previous.collect(frames, SimpleNamespace(pk=1, created_at=timezone.now()))
    request = BasicLLMRequest(
        user_message="再展开一点",
        chat_history=[{"event": "bot", "message": "还有下一页。"}],
        extra_config={"previous_queries": previous.items},
    )
    session = ToolSession(request, AsyncMock())
    session.business.tools = [openapi_http]
    with (
        patch("apps.opspilot.services.openapi_discovery.authorized_endpoints", new=AsyncMock(return_value=[ENDPOINT] if authorized else [])),
        patch("apps.opspilot.metis.llm.tools.openapi_http.invoke_openapi_http") as invoke,
    ):
        async with session:
            registry = ToolRegistry(session)
            history = str(Context(request, session.evidence).history)
            assert ("alerts/list" in history) == authorized
            assert ("openapi_http" in registry.restricted) == authorized
            assert "private-" not in history
            invoke.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("terminal", ["user_choice_request", "RUN_ERROR", "interrupted"])
async def test_no_catalog_fetch_during_a_choice_or_incomplete_answer(terminal):
    frames = events()
    if terminal == "interrupted":
        frames.pop()
    else:
        frames[-1]["query_scope"] = "scope"
        frames.insert(-1, {"type": "CUSTOM", "name": terminal} if terminal == "user_choice_request" else {"type": terminal})
    previous = PreviousQueries()
    previous.collect(frames, SimpleNamespace(pk=1, created_at=timezone.now()))
    assert not previous.items
    request = BasicLLMRequest(user_message="后面呢", chat_history=[{"event": "bot", "message": "等待输入"}])
    session = ToolSession(request, AsyncMock())
    session.business.tools = [openapi_http]
    with patch("apps.opspilot.services.openapi_discovery.authorized_endpoints", new=AsyncMock()) as discover:
        async with session:
            assert not session.evidence
            discover.assert_not_called()


def test_aggregate_keeps_numeric_result_and_distinguishes_filters_without_replaying_them():
    frames = []
    for i, query in enumerate(["*", "private-filter", "private-filter"]):
        row = events()[:3]
        for item in row:
            item["toolCallId"] = str(i)
        step = row[2]["value"]
        step.update(tool_call_id=str(i), openapi={"method": "GET", "path": "log/search"})
        params = {"start": 10000, "end": 20000, "query": query, "log_group_id": "private-group", "distinct_by": "sku"}
        row[0]["delta"] = json.dumps({"params": json.dumps(params)})
        aggregate = {"field": "sku", "rows": 10, "unique": 5, "missing": 1, "complete": True}
        row[1]["content"] = json.dumps({"data": {"body": {"data": {"aggregation": aggregate, "items": []}}}})
        frames.extend(row)
    frames.append({"type": "RUN_FINISHED", "query_scope": "scope"})
    previous = PreviousQueries()
    previous.collect(frames, SimpleNamespace(pk=1, created_at=timezone.now()))
    first, second, third = previous.items
    assert first["parameters"] == {"start": 10000, "end": 20000}
    assert first["coverage"]["aggregation"] == aggregate
    assert first["selection"] != second["selection"] == third["selection"]
    assert "private-" not in str(previous.items)
