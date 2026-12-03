"""把对话内容或公开 GitHub 仓库做成可执行的技能包。"""

from apps.opspilot.metis.llm.tools.conversation_skill_package_tool import build_prepare_conversation_skill_package_tool

prepare_conversation_skill_package = build_prepare_conversation_skill_package_tool()

__all__ = ["prepare_conversation_skill_package"]
