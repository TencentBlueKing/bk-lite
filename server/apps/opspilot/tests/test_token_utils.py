from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from apps.opspilot.metis.llm.chain.token_utils import count_message_tokens, count_text_tokens, count_tool_schema_tokens


class TestCountMessageTokens:
    """Tests for count_message_tokens function."""

    def test_empty_messages_returns_zero(self):
        assert count_message_tokens([]) == 0

    def test_plain_text_messages(self):
        msgs = [HumanMessage(content="Hello world")]
        tokens = count_message_tokens(msgs)
        assert tokens > 0
        # "Hello world" is 2 tokens
        assert tokens == 2

    def test_includes_tool_calls_tokens(self):
        msg_without_tools = AIMessage(content="I'll help you.")
        msg_with_tools = AIMessage(
            content="I'll help you.",
            tool_calls=[{"name": "search", "args": {"query": "test"}, "id": "1"}],
        )
        tokens_without = count_message_tokens([msg_without_tools])
        tokens_with = count_message_tokens([msg_with_tools])
        assert tokens_with > tokens_without

    def test_multimodal_content_list(self):
        msg = HumanMessage(
            content=[
                {"type": "text", "text": "Describe this image"},
                {"type": "image_url", "image_url": {"url": "http://example.com/img.png"}},
            ]
        )
        tokens = count_message_tokens([msg])
        # Should count "Describe this image" tokens, ignore image_url
        assert tokens > 0

    def test_unknown_model_falls_back(self):
        msgs = [HumanMessage(content="test message")]
        # Should not raise, falls back to cl100k_base
        tokens = count_message_tokens(msgs, model="nonexistent-model-xyz")
        assert tokens > 0


class _HugeLookupArgs(BaseModel):
    query: str = Field(description="HUGE_SCHEMA_PAD " + ("z" * 4000))


def _huge_lookup_tool():
    def _run(query: str) -> str:
        return query

    return StructuredTool.from_function(
        func=_run,
        name="huge_lookup",
        description="lookup",
        args_schema=_HugeLookupArgs,
    )


def test_tool_schema_tokens_count_parameters_not_just_name():
    tool = _huge_lookup_tool()
    schema_tokens = count_tool_schema_tokens([tool], "gpt-4o")
    name_only = count_text_tokens("huge_lookup\nlookup", "gpt-4o")
    assert schema_tokens > name_only
    assert schema_tokens > 800
