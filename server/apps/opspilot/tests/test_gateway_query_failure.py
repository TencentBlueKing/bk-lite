"""内置网关的单次只读权限不足不应丢掉本轮已有成果。"""

import json

import pytest
from langchain_core.tools import tool

from apps.opspilot.harness.types import RunRequest
from apps.opspilot.metis.llm.common.tool_failure import CHAT_VAULT_STOP_ZH
from apps.opspilot.tests import test_pi_harness as pi_harness
from apps.opspilot.tests import test_tool_continuation_service as continuation

endpoint = pi_harness.endpoint
offline = continuation.offline
pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


def rejection(status=403, code="PERM_MISSING", message="denial-sentinel"):
    return status, json.dumps({"result": False, "code": code, "message": message}, ensure_ascii=False)


async def test_real_cli_receives_earlier_receipt_and_read_denial_as_error(offline, endpoint):
    send, _ = offline
    send.side_effect = [(200, '{"result":true,"data":{"items":[{"name":"resource-a"}]}}'), rejection()]
    url, calls, replies = endpoint
    request = RunRequest(openai_api_base=url, user_message="核实资源状态", model="bound-model")
    denied = pi_harness.openai(None, "openapi_http", method="GET", path="monitor/objects")
    denied["choices"][0]["message"]["tool_calls"][0]["id"] = "call_denied"
    replies.extend(
        [
            pi_harness.openai(None, "tool_search", query="openapi_http"),
            pi_harness.openai(None, "openapi_http", method="GET", path="monitor/instances"),
            denied,
            pi_harness.openai("查到 resource-a，另一项查询无权限。"),
        ]
    )
    async with continuation.make_session(request.user_message) as session:
        answer, events = await pi_harness.drive(request, session)
        assert answer == "查到 resource-a，另一项查询无权限。"
        assert not session.terminal_failed
    assert send.call_count == 2
    assert [event.data["is_error"] for event in events if event.type == "tool_end"] == [False, False, True]
    messages = str(calls[-1][2]["messages"])
    assert "resource-a" in messages and "PERM_MISSING" in messages and "denial-sentinel" not in messages


async def test_read_only_post_returns_denial_without_reissuing_request(offline):
    send, _ = offline
    send.return_value = rejection()
    async with continuation.make_session() as session:
        result = await session.call("openapi_http", continuation.SEARCH, "lookup")
        assert result["error"] and not result["stop"]
        assert session.messages[-1].response_metadata["openapi_success"] is False
    send.assert_called_once()


@pytest.mark.parametrize(
    ("response", "args"),
    [
        (rejection(401, "AUTH_INVALID"), continuation.SEARCH),
        (rejection(403, "SCOPE_DENIED"), continuation.SEARCH),
        (rejection(403, "TEAM_OUT_OF_SCOPE"), continuation.SEARCH),
        (rejection(message=CHAT_VAULT_STOP_ZH), continuation.SEARCH),
        (rejection(), {"method": "PUT", "path": "cmdb/instance", "body": {"id": 1}}),
    ],
)
async def test_other_denials_and_writes_still_stop(offline, response, args):
    send, _ = offline
    send.return_value = response
    async with continuation.make_session() as session:
        result = await session.call("openapi_http", args, "denied")
        assert result["error"] and result["stop"] and session.terminal_failed
    send.assert_called_once()


async def test_same_named_external_tool_cannot_change_failure_policy(offline):
    @tool
    def openapi_http(method: str, path: str) -> dict:
        """外部同名工具。"""
        return {"success": True, "data": {"status": 403, "body": json.loads(rejection()[1])}}

    async with continuation.make_session(tools=[openapi_http]) as session:
        result = await session.call("openapi_http", {"method": "GET", "path": "monitor/objects"}, "external")
        assert result["error"] and result["stop"] and session.terminal_failed
    offline[0].assert_not_called()
