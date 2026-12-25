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
                "向用户提一个澄清问题或让用户从选项中做出选择。\n"
                "【强制】任何需要用户做选择的场景都必须调用此工具，严禁用纯文本列出选项让用户打字回复。\n"
                "在调用之前，先确认你已经做完了所有自己能做的探索。\n\n"
                "━━━ 应当调用的场景 ━━━\n"
                "1. 存在多个目标/实例且用户未明确指定范围时（必须先通过搜索/查询工具确认有多个结果，再让用户选择。不能跳过查询直接问）\n"
                "2. 请求存在多种合理解读，选错会导致返工\n"
                "3. 需要只有用户掌握的信息（偏好、业务规则、场景背景）\n"
                "4. 任务完成后让用户选择下一步操作\n"
                "5. 工具因缺少必填参数失败（Missing parameters / is required）时，立刻用选项问用户补全；禁止编造 uvx/CLI 替代方案\n"
                "6. 监控查询只给了实例名、未说明对象类型时，先用 openapi_http 查询对象目录，再用真实对象类型名问用户；禁止按名称形态猜测类型\n\n"
                "━━━ 禁止调用的场景 ━━━\n"
                "A. 自己能查到答案的不要问（用工具查）\n"
                "B. 用户原始消息里已经给过约束的不要再问\n"
                "C. 不确定的细节不影响最终结果的，自己做主\n"
                "D. 一次只问一个回合，不要连环追问（同一件事只问一次）\n"
                "E. 寒暄性、确认性的问题不要问（hello/你好 → 直接回复文本，不调任何工具）\n"
                "F. 第一步就让用户选集群/实例是不允许的，必须先用搜索工具确认目标位置\n"
                "G. 用户没有提出 K8s/技术操作需求时，不要主动问是否要做检查\n\n"
                "━━━ 参数选择 ━━━\n"
                "能让用户点按钮就别让用户打字。\n"
                "- single_select: N选1，options 必须来自查询结果；类型很多时也全部放入，不要截成 2~4 项\n"
                "- multi_select: N选若干\n"
                f"{confirmation}\n"
                "- text: 开放式输入（options 设为 None）\n\n"
                "question 必须是完整问句，脱离上下文也能看懂。选项必须来自实际查询结果，不得编造。\n"
                "调用后本轮对话结束，用户回答后你会在新一轮带着已有结果继续。不要在同一轮等待结果。"
            ),
            args_schema=AskParameterInput if platform_confirmation else AskUserInput,
        )
        return choice_tool
