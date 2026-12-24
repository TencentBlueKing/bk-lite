"""模型客户端的思考开关及请求参数。"""

import sys
import types
from unittest.mock import MagicMock, patch

import pytest
from langchain_core.messages import HumanMessage

# ---------------------------------------------------------------------------
# Minimal module stubs required for importing llm_client_factory without a
# full Django / LangChain environment.
# ---------------------------------------------------------------------------

for _mod_name in ("oracledb", "pyodbc"):
    sys.modules.setdefault(_mod_name, types.ModuleType(_mod_name))

_falkordb = types.ModuleType("falkordb")
setattr(_falkordb, "Graph", type("Graph", (), {}))
sys.modules.setdefault("falkordb", _falkordb)

_falkordb_asyncio = types.ModuleType("falkordb.asyncio")
setattr(_falkordb_asyncio, "FalkorDB", type("FalkorDB", (), {}))
sys.modules.setdefault("falkordb.asyncio", _falkordb_asyncio)

# ---------------------------------------------------------------------------
# Imports
# ---------------------------------------------------------------------------

from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest  # noqa: E402
from apps.opspilot.metis.llm.common import llm_client_factory as llm_client_factory_module  # noqa: E402
from apps.opspilot.metis.llm.common.llm_client_factory import LLMClientFactory  # noqa: E402

# ---------------------------------------------------------------------------
# Shared SSRF bypass fixture (avoids network validation in tests)
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def bypass_ssrf_validation():
    with patch.object(llm_client_factory_module.SSRFValidator, "validate_llm_endpoint"):
        yield


# ===========================================================================
# Part 1 – LLMClientFactory: Gemma request-side think params
# ===========================================================================


class TestGemmaOpenAIClientThinkMode:
    """_create_openai_client sets chat_template_kwargs.enable_thinking for Gemma models."""

    @patch("apps.opspilot.metis.llm.common.llm_client_factory.ChatOpenAI")
    def test_gemma_show_think_true_sets_enable_thinking_true(self, mock_cls):
        """show_think=True → extra_body.chat_template_kwargs.enable_thinking == True."""
        mock_llm = MagicMock()
        mock_llm.extra_body = None
        mock_cls.return_value = mock_llm

        request = BasicLLMRequest(
            model="google/gemma-4-31B-it",
            openai_api_key="sk-test",
            openai_api_base="http://localhost:8000/v1",
            extra_config={"show_think": True},
        )
        LLMClientFactory._create_openai_client(request, disable_stream=False)

        assert mock_llm.extra_body["chat_template_kwargs"] == {"enable_thinking": True}

    @patch("apps.opspilot.metis.llm.common.llm_client_factory.ChatOpenAI")
    def test_gemma_show_think_false_sets_enable_thinking_false(self, mock_cls):
        """show_think=False → extra_body.chat_template_kwargs.enable_thinking == False."""
        mock_llm = MagicMock()
        mock_llm.extra_body = None
        mock_cls.return_value = mock_llm

        request = BasicLLMRequest(
            model="google/gemma-4-12B-it",
            openai_api_key="sk-test",
            openai_api_base="http://localhost:8000/v1",
            extra_config={"show_think": False},
        )
        LLMClientFactory._create_openai_client(request, disable_stream=False)

        assert mock_llm.extra_body["chat_template_kwargs"] == {"enable_thinking": False}

    @patch("apps.opspilot.metis.llm.common.llm_client_factory.ChatOpenAI")
    def test_gemma_default_show_think_disables_thinking(self, mock_cls):
        """show_think defaults to False when absent → thinking disabled."""
        mock_llm = MagicMock()
        mock_llm.extra_body = None
        mock_cls.return_value = mock_llm

        request = BasicLLMRequest(
            model="gemma-4-e2b-it",
            openai_api_key="sk-test",
            extra_config={},  # no show_think key
        )
        LLMClientFactory._create_openai_client(request, disable_stream=False)

        assert mock_llm.extra_body["chat_template_kwargs"]["enable_thinking"] is False

    @patch("apps.opspilot.metis.llm.common.llm_client_factory.ChatOpenAI")
    def test_non_gemma_model_does_not_set_chat_template_kwargs(self, mock_cls):
        """Non-Gemma models must NOT receive chat_template_kwargs."""
        mock_llm = MagicMock()
        mock_llm.extra_body = None
        mock_cls.return_value = mock_llm

        request = BasicLLMRequest(
            model="gpt-4o",
            openai_api_key="sk-test",
            extra_config={"show_think": True},
        )
        LLMClientFactory._create_openai_client(request, disable_stream=False)

        assert "chat_template_kwargs" not in (mock_llm.extra_body or {})

    @patch("apps.opspilot.metis.llm.common.llm_client_factory.OpenAI")
    def test_wiki_suppress_flag_leaves_unknown_model_extra_body_empty(self, mock_openai_cls):
        """未识别模型即使 suppress_default_thinking 也不写思考字段。"""
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = "ok"
        mock_client.chat.completions.create.return_value = mock_response
        mock_openai_cls.return_value = mock_client

        request = BasicLLMRequest(
            model="custom-reasoner",
            openai_api_key="sk-test",
            openai_api_base="http://localhost:8000/v1",
            extra_config={"show_think": False, "suppress_default_thinking": True},
        )
        LLMClientFactory._invoke_isolated_openai(request, [HumanMessage(content="hi")])

        call_kwargs = mock_client.chat.completions.create.call_args[1]
        extra_body = call_kwargs.get("extra_body") or {}
        assert extra_body == {}
        assert "enable_thinking" not in extra_body
        assert "thinking" not in extra_body
        assert "chat_template_kwargs" not in extra_body

    @patch("apps.opspilot.metis.llm.common.llm_client_factory.OpenAI")
    def test_gpt4_suppress_does_not_inject_thinking_fields(self, mock_openai_cls):
        """官方 OpenAI 模型在 suppress 下 extra_body 保持为空。"""
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = "ok"
        mock_client.chat.completions.create.return_value = mock_response
        mock_openai_cls.return_value = mock_client

        request = BasicLLMRequest(
            model="gpt-4",
            openai_api_key="sk-test",
            openai_api_base="https://api.openai.com/v1",
            extra_config={"show_think": False, "suppress_default_thinking": True},
        )
        LLMClientFactory._invoke_isolated_openai(request, [HumanMessage(content="hi")])

        call_kwargs = mock_client.chat.completions.create.call_args[1]
        extra_body = call_kwargs.get("extra_body") or {}
        assert extra_body == {}
        assert "enable_thinking" not in extra_body
        assert "thinking" not in extra_body
        assert "chat_template_kwargs" not in extra_body

    @patch("apps.opspilot.metis.llm.common.llm_client_factory.ChatOpenAI")
    def test_qwen_model_dual_writes_enable_thinking_and_chat_template_kwargs(self, mock_cls):
        """Qwen 双写 DashScope 顶层字段与 vLLM chat_template_kwargs。"""
        mock_llm = MagicMock()
        mock_llm.extra_body = None
        mock_cls.return_value = mock_llm

        request = BasicLLMRequest(
            model="qwen3-235b-a22b",
            openai_api_key="sk-test",
            extra_config={"show_think": True},
        )
        LLMClientFactory._create_openai_client(request, disable_stream=False)

        assert mock_llm.extra_body.get("enable_thinking") is True
        assert mock_llm.extra_body["chat_template_kwargs"] == {"enable_thinking": True}


class TestDeepSeekV4FlashThinkMode:
    """deepseek-v4-flash：官方 thinking.type + 网关 enable_thinking 双写。"""

    @patch("apps.opspilot.metis.llm.common.llm_client_factory.ChatOpenAI")
    def test_v4_flash_show_think_false_disables_both_toggles(self, mock_cls):
        mock_llm = MagicMock()
        mock_llm.extra_body = None
        mock_cls.return_value = mock_llm

        request = BasicLLMRequest(
            model="deepseek-v4-flash",
            openai_api_key="sk-test",
            openai_api_base="https://dashscope.aliyuncs.com/compatible-mode/v1",
            extra_config={"show_think": False},
        )
        LLMClientFactory._create_openai_client(request, disable_stream=False)

        assert mock_llm.extra_body["thinking"] == {"type": "disabled"}
        assert mock_llm.extra_body["enable_thinking"] is False

    @patch("apps.opspilot.metis.llm.common.llm_client_factory.ChatOpenAI")
    def test_v4_flash_show_think_true_enables_both_toggles(self, mock_cls):
        mock_llm = MagicMock()
        mock_llm.extra_body = None
        mock_cls.return_value = mock_llm

        request = BasicLLMRequest(
            model="deepseek-v4-flash",
            openai_api_key="sk-test",
            extra_config={"show_think": True},
        )
        LLMClientFactory._create_openai_client(request, disable_stream=False)

        assert mock_llm.extra_body["thinking"] == {"type": "enabled"}
        assert mock_llm.extra_body["enable_thinking"] is True

    @patch("apps.opspilot.metis.llm.common.llm_client_factory.OpenAI")
    def test_v4_flash_isolated_call_disables_both_toggles(self, mock_openai_cls):
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = "ok"
        mock_client.chat.completions.create.return_value = mock_response
        mock_openai_cls.return_value = mock_client

        request = BasicLLMRequest(
            model="deepseek-v4-flash",
            openai_api_key="sk-test",
            openai_api_base="https://api.deepseek.com",
        )
        LLMClientFactory._invoke_isolated_openai(request, [HumanMessage(content="hi")])

        call_kwargs = mock_client.chat.completions.create.call_args[1]
        assert call_kwargs["extra_body"] == {
            "thinking": {"type": "disabled"},
            "enable_thinking": False,
        }


class TestQwenThinkModeDualWrite:
    """Qwen：DashScope enable_thinking + vLLM chat_template_kwargs 双写。"""

    @patch("apps.opspilot.metis.llm.common.llm_client_factory.OpenAI")
    def test_qwen_isolated_call_dual_writes_thinking_toggles(self, mock_openai_cls):
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = "ok"
        mock_client.chat.completions.create.return_value = mock_response
        mock_openai_cls.return_value = mock_client

        request = BasicLLMRequest(
            model="qwen3.8-27b",
            openai_api_key="sk-test",
            openai_api_base="http://localhost:8000/v1",
        )
        LLMClientFactory._invoke_isolated_openai(request, [HumanMessage(content="hi")])

        call_kwargs = mock_client.chat.completions.create.call_args[1]
        assert call_kwargs["extra_body"] == {
            "enable_thinking": False,
            "chat_template_kwargs": {"enable_thinking": False},
        }

    @patch("apps.opspilot.metis.llm.common.llm_client_factory.OpenAI")
    def test_auto_model_id_uses_qwen_thinking_toggles(self, mock_openai_cls):
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = "ok"
        mock_client.chat.completions.create.return_value = mock_response
        mock_openai_cls.return_value = mock_client

        request = BasicLLMRequest(
            model="auto",
            openai_api_key="sk-test",
            openai_api_base="http://localhost:8000/v1",
            extra_config={"show_think": False, "suppress_default_thinking": True},
        )
        LLMClientFactory._invoke_isolated_openai(request, [HumanMessage(content="hi")])

        call_kwargs = mock_client.chat.completions.create.call_args[1]
        assert call_kwargs["extra_body"] == {
            "enable_thinking": False,
            "chat_template_kwargs": {"enable_thinking": False},
        }

    @patch("apps.opspilot.metis.llm.common.llm_client_factory.OpenAI")
    def test_qwen_suppress_overrides_show_think(self, mock_openai_cls):
        """已知默认开思考的厂商族在 suppress 下仍写关闭字段。"""
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = "ok"
        mock_client.chat.completions.create.return_value = mock_response
        mock_openai_cls.return_value = mock_client

        request = BasicLLMRequest(
            model="qwen3-235b-a22b",
            openai_api_key="sk-test",
            openai_api_base="http://localhost:8000/v1",
            extra_config={"show_think": True, "suppress_default_thinking": True},
        )
        LLMClientFactory._invoke_isolated_openai(request, [HumanMessage(content="hi")])

        call_kwargs = mock_client.chat.completions.create.call_args[1]
        assert call_kwargs["extra_body"] == {
            "enable_thinking": False,
            "chat_template_kwargs": {"enable_thinking": False},
        }


class TestGemmaIsolatedCallDisablesThinking:
    """_invoke_isolated_openai passes chat_template_kwargs.enable_thinking=False for Gemma."""

    @patch("apps.opspilot.metis.llm.common.llm_client_factory.OpenAI")
    def test_gemma_isolated_call_disables_thinking(self, mock_openai_cls):
        """Internal (isolated) calls must disable Gemma thinking to avoid extra tokens."""
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = "response"
        mock_client.chat.completions.create.return_value = mock_response
        mock_openai_cls.return_value = mock_client

        request = BasicLLMRequest(
            model="google/gemma-4-31B-it",
            openai_api_key="sk-test",
            openai_api_base="http://localhost:8000/v1",
        )
        LLMClientFactory._invoke_isolated_openai(request, [HumanMessage(content="hi")])

        call_kwargs = mock_client.chat.completions.create.call_args[1]
        assert call_kwargs["extra_body"] == {"chat_template_kwargs": {"enable_thinking": False}}

    @patch("apps.opspilot.metis.llm.common.llm_client_factory.OpenAI")
    def test_non_gemma_isolated_call_does_not_set_chat_template_kwargs(self, mock_openai_cls):
        """Non-Gemma isolated calls must not receive chat_template_kwargs."""
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = "ok"
        mock_client.chat.completions.create.return_value = mock_response
        mock_openai_cls.return_value = mock_client

        request = BasicLLMRequest(
            model="gpt-4o",
            openai_api_key="sk-test",
            openai_api_base="https://api.openai.com",
        )
        LLMClientFactory._invoke_isolated_openai(request, [HumanMessage(content="hi")])

        call_kwargs = mock_client.chat.completions.create.call_args[1]
        assert "extra_body" not in call_kwargs or "chat_template_kwargs" not in (call_kwargs.get("extra_body") or {})
