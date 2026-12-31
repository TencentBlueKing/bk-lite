"""澄清提问工具声明。"""

from __future__ import annotations

import uuid

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import StructuredTool

from apps.core.logger import opspilot_logger as logger
from apps.opspilot.metis.llm.tools.common.user_choice_guard import AskParameterInput, AskUserInput
from apps.opspilot.services.tool_policies.terminal_user_choice import finalize_user_choice, guard_rejection


class ApprovalToolsMixin:
    def _build_choice_tool(self, *, platform_confirmation=False):
        """构建 request_user_choice 工具，供 LLM 需要向用户提问时调用"""

        async def _ask_user(
            question: str,
            question_type: str,
            options: list[str] | None = None,
            detail: str = "",
            config: RunnableConfig = None,
        ) -> tuple[str, dict | None]:
            configurable = {}
            if isinstance(config, dict):
                configurable = dict(config.get("configurable") or {})
            if not configurable:
                configurable = dict(getattr(_ask_user, "_configurable", {}) or {})
            rejection = guard_rejection(
                {"name": "request_user_choice", "args": {"question": question, "question_type": question_type, "options": options}},
                configurable,
                configurable.get("_choice_guard_messages"),
            )
            if rejection:
                logger.warning("[choice_tool] 已阻止不可信的用户选择请求: %s", rejection)
                return rejection, None

            question_text, tool_message = finalize_user_choice(
                question=question,
                question_type=question_type,
                options=options,
                detail=detail,
                config=config if isinstance(config, dict) else {"configurable": configurable},
                messages=[],
                tool_call_id=str(uuid.uuid4()),
            )
            return question_text, tool_message.artifact

        confirmation = "需要执行时直接提交草稿，平台会展示确认卡。不要用提问或选项向用户索取执行授权。" if platform_confirmation else "- confirm: 是/否（options 设为 None）"
        choice_tool = StructuredTool.from_function(
            coroutine=_ask_user,
            name="request_user_choice",
            response_format="content_and_artifact",
            description=(
                "用户明确要求选择，或关键偏好、业务规则、目标范围仍需本人决定时，用此工具提问。"
                "先用已知信息和授权查询补齐参数、核实候选。用户要建议或比较时直接给出判断和依据，无需例行追问下一步。"
                "一次问清当前决定，选项来自真实候选，开放问题用 text。用户需要先看结果再选择时，把结论和依据放在 detail。"
                f"{confirmation}提问后本轮对话结束，收到答复后继续。"
            ),
            args_schema=AskParameterInput if platform_confirmation else AskUserInput,
        )
        return choice_tool
