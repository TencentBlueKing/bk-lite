"""prepare_conversation_skill_package 校验通过后结束本轮。失败时不终止，由工具返回原因。"""

from __future__ import annotations

from typing import Any

from asgiref.sync import sync_to_async
from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import hook_config
from langchain_core.messages import AIMessage

from apps.opspilot.services.conversation_skill_package import (
    PREPARE_CONVERSATION_SKILL_PACKAGE_TOOL,
    extract_turn_python,
    mark_skill_package_rewrite_pending,
    note_turn_python,
    prepare_conversation_skill_package,
    publish_conversation_skill_package_choice,
    skill_package_rewrite_pending,
    user_requested_skill_package,
)
from apps.opspilot.services.github_skill_source import find_github_url


def _configurable(runtime: Any) -> dict[str, Any]:
    config = getattr(runtime, "config", None)
    if not isinstance(config, dict):
        return {}
    configurable = config.get("configurable")
    return dict(configurable) if isinstance(configurable, dict) else {}


def _tool_call_name(call: Any) -> str:
    if isinstance(call, dict):
        return str(call.get("name") or "")
    return str(getattr(call, "name", "") or "")


def _tool_call_args(call: Any) -> dict[str, Any]:
    if isinstance(call, dict):
        args = call.get("args") or {}
    else:
        args = getattr(call, "args", None) or {}
    return dict(args) if isinstance(args, dict) else {}


def _tool_call_id(call: Any) -> str:
    if isinstance(call, dict):
        return str(call.get("id") or "")
    return str(getattr(call, "id", "") or "")


def _package_calls(message: Any) -> list[Any]:
    calls = getattr(message, "tool_calls", None) or []
    return [call for call in calls if _tool_call_name(call) == PREPARE_CONVERSATION_SKILL_PACKAGE_TOOL]


def _choice_already_issued(messages: list[Any]) -> bool:
    """选择卡或确认卡已经发出。下一轮模型调用不能再盖一张卡。"""
    for message in reversed(list(messages or [])):
        if getattr(message, "tool_calls", None):
            return False
        content = str(getattr(message, "content", "") or "")
        if "先选择一份" in content or "要写入「" in content:
            return True
        if getattr(message, "type", "") == "tool" or message.__class__.__name__ == "ToolMessage":
            return False
    return False


class ConversationSkillPackageMiddleware(AgentMiddleware):
    """成稿校验通过才结束本轮并出示确认卡。"""

    @hook_config(can_jump_to=["end"])
    def before_model(self, state: dict[str, Any], runtime: Any) -> dict[str, Any] | None:
        messages = list(state.get("messages") or [])
        if _choice_already_issued(messages):
            return {"jump_to": "end"}
        if messages and _package_calls(messages[-1]):
            return None
        return self._prepare_public_github(messages, runtime)

    @hook_config(can_jump_to=["end"])
    async def abefore_model(self, state: dict[str, Any], runtime: Any) -> dict[str, Any] | None:
        return await sync_to_async(self.before_model, thread_sensitive=True)(state, runtime)

    @hook_config(can_jump_to=["end"])
    def after_model(self, state: dict[str, Any], runtime: Any) -> dict[str, Any] | None:
        prepared = self._prepare(state, runtime)
        return self._finish(prepared, state, runtime)

    @hook_config(can_jump_to=["end"])
    async def aafter_model(self, state: dict[str, Any], runtime: Any) -> dict[str, Any] | None:
        prepared = await sync_to_async(self._prepare, thread_sensitive=True)(state, runtime)
        return self._finish(prepared, state, runtime)

    def _prepare_public_github(self, messages: list[Any], runtime: Any) -> dict[str, Any] | None:
        """公开仓库由服务端读取。模型还没开口时就出确认卡，避免它把技能正文写到输出上限。"""
        configurable = _configurable(runtime)
        graph_request = configurable.get("graph_request")
        if graph_request is None or skill_package_rewrite_pending(graph_request):
            return None
        user_message = str(getattr(graph_request, "user_message", "") or "")
        source_url = find_github_url(user_message)
        if not source_url or not user_requested_skill_package(user_message, None):
            return None
        config = getattr(runtime, "config", None)
        runtime_config = config if isinstance(config, dict) else {"configurable": configurable}
        prepared = prepare_conversation_skill_package(
            name="",
            description="",
            triggers=[],
            skill_markdown="",
            graph_request=graph_request,
            config=runtime_config,
            source_url=source_url,
        )
        mark_skill_package_rewrite_pending(graph_request, prepared)
        if prepared.get("ok"):
            _visible, tool_message = publish_conversation_skill_package_choice(
                prepared,
                graph_request=graph_request,
                config=runtime_config,
                messages=messages,
                tool_call_id="",
            )
            return {"jump_to": "end", "messages": [tool_message, AIMessage(content=str(prepared.get("text") or ""))]}
        if prepared.get("code") == "rewrite":
            return None
        text = str(prepared.get("text") or "")
        if not text:
            return None
        return {"jump_to": "end", "messages": [AIMessage(content=text)]}

    def _prepare(self, state: dict[str, Any], runtime: Any) -> dict[str, Any] | None:
        messages = list(state.get("messages") or [])
        if not messages:
            return None
        calls = _package_calls(messages[-1])
        if not calls:
            return None
        note_turn_python(extract_turn_python(messages))
        args = _tool_call_args(calls[0])
        configurable = _configurable(runtime)
        graph_request = configurable.get("graph_request")
        config = getattr(runtime, "config", None)
        return prepare_conversation_skill_package(
            name=str(args.get("name") or ""),
            description=str(args.get("description") or ""),
            triggers=args.get("triggers"),
            skill_markdown=str(args.get("skill_markdown") or ""),
            graph_request=graph_request,
            config=config if isinstance(config, dict) else {"configurable": configurable},
        )

    def _finish(self, prepared: dict[str, Any] | None, state: dict[str, Any], runtime: Any) -> dict[str, Any] | None:
        if not prepared or not prepared.get("ok"):
            return None
        messages = list(state.get("messages") or [])
        call = _package_calls(messages[-1])[0]
        configurable = _configurable(runtime)
        config = getattr(runtime, "config", None)
        visible, tool_message = publish_conversation_skill_package_choice(
            prepared,
            graph_request=configurable.get("graph_request"),
            config=config if isinstance(config, dict) else {"configurable": configurable},
            messages=messages[:-1],
            tool_call_id=_tool_call_id(call),
        )
        return {
            "jump_to": "end",
            "messages": [tool_message, AIMessage(content=visible, response_metadata=tool_message.artifact or {})],
        }
