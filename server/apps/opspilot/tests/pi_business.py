"""Drive authorized tool calls with scripted model replies, without provider traffic."""

import asyncio
from unittest.mock import AsyncMock

from langchain_core.messages import AIMessage

from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest
from apps.opspilot.services.pi_tools import BusinessTools, ToolSession


def _request(**options):
    return BasicLLMRequest(**{"thread_id": "thread-ut-1", "user_id": "u1", **options})


async def run_tools(business, state, config):
    scope = config["configurable"]
    request = scope["graph_request"]
    extra = scope | (request.extra_config or {})
    request.extra_config = {k: v for k, v in extra.items() if k not in ("graph_request", "pi_emit", "pi_emit_sync")}
    model = None
    session = ToolSession(request, scope.get("pi_emit") or AsyncMock())
    session.business = business
    business.emit = session.emit
    business.replay = getattr(business, "fixture_replay", None)
    original = business.tools
    try:
        async with session:
            for _ in range(10):
                if session.terminal is not None:
                    break
                model = model or business.get_llm_client(request)
                try:
                    result = await model.bind_tools(list(session._handlers.values())).ainvoke(session.messages)
                except TimeoutError:
                    session.terminal = session.analysis_failed()
                    if not session.terminal:
                        raise
                    break
                if not result.tool_calls:
                    session.terminal = session.finalize_answer(result.text)
                    break
                for call in result.tool_calls:
                    await session.call(call["name"], call["args"], call["id"])
                    if session.terminal is not None:
                        break
            if session.terminal is None:
                session.terminal = session.finalize_answer("")
            return {
                "terminal": session.terminal,
                "messages": [*session.messages, getattr(session, "answer", None) or AIMessage(content=session.terminal or "")],
            }
    finally:
        business.tools = original


class ScriptedTools:
    def __init__(self, model, tools, middleware):
        self.business = BusinessTools()
        self.business.tools = tools
        self.business.get_llm_client = lambda *a, **kw: model
        self.business.fixture_replay = next((m for m in middleware if hasattr(m, "tool_name")), None)

    async def ainvoke(self, state, config=None):
        config = config or {"configurable": {}}
        scope = config.setdefault("configurable", {})
        scope.setdefault("graph_request", _request(user_message=state["messages"][-1].text))
        return await run_tools(self.business, state, config)

    def invoke(self, state, config=None):
        return asyncio.run(self.ainvoke(state, config))
