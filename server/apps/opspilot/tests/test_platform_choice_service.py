"""平台持有执行确认时，模型只补充业务参数。"""

import pytest

from apps.opspilot.tests import test_tool_continuation_service as host
from apps.opspilot.utils.pending_question import peek_pending_question

offline = host.offline
pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


@pytest.mark.parametrize(
    "question, kind, options",
    [
        ("是否授权在已选定且已完成权限复核的资源范围内，按照原计划执行一次检查？", "confirm", None),
        ("May I proceed?", "confirm", None),
        ("可以开始了吗？", "single_select", ["否", "是"]),
        ("Proceed?", "single_select", ["Yes", "No"]),
        ("请作出决定", "single_select", ["确认执行", "取消"]),
    ],
)
async def test_model_cannot_issue_approval_before_the_platform_draft(offline, question, kind, options):
    async with host.make_session() as session:
        denied = await session.call("request_user_choice", {"question": question, "question_type": kind, "options": options}, "redundant")
        assert denied["error"] and not denied["stop"]
        assert "草稿" in denied["content"]
        assert peek_pending_question("skill:test-session") is None
        draft = await session.call("openapi_http", host.CALL, "draft")
        assert draft["stop"] and not draft["error"]
        assert peek_pending_question("skill:test-session")["job_confirmation"]["owner"]["team_id"] == 7
    offline[0].assert_not_called()


async def test_platform_exposes_only_clarification_inputs_and_allows_parameter_choice(offline):
    async with host.make_session() as session:
        spec = next(item for item in session.tools if item["name"] == "request_user_choice")
        assert "confirm" not in spec["parameters"]["properties"]["question_type"]["enum"]
        args = {"question": "确认要使用哪个执行窗口？", "question_type": "single_select", "options": ["工作日", "节假日"]}
        asked = await session.call("request_user_choice", args, "parameter")
        assert asked["stop"] and not asked["error"]
        card = peek_pending_question("skill:test-session")
        assert [item["label"] for item in card["options"]] == args["options"]
        assert not card.get("job_confirmation")
    offline[0].assert_not_called()


async def test_without_platform_confirmation_binary_choice_is_available(offline):
    from langchain_core.tools import tool

    @tool
    def preview():
        """预览。"""
        return "preview"

    async with host.make_session(tools=[preview]) as session:
        spec = next(item for item in session.tools if item["name"] == "request_user_choice")
        assert "confirm" in spec["parameters"]["properties"]["question_type"]["enum"]
        asked = await session.call("request_user_choice", {"question": "需要带上摘要吗？", "question_type": "confirm"}, "preference")
        assert asked["stop"] and not asked["error"]
        assert [item["key"] for item in peek_pending_question("skill:test-session")["options"]] == ["yes", "no"]
