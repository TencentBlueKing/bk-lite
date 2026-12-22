"""LLMClientFactory：协议路由、thinking 参数、隔离客户端。"""
import asyncio
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from langchain_core.messages import HumanMessage

from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest
from apps.opspilot.metis.llm.common.llm_client_factory import LLMClientFactory

pytestmark = pytest.mark.unit


def _request(**kwargs):
    data = dict(
        openai_api_base="http://llm.local",
        openai_api_key="k",
        model="gpt-4o",
        protocol_type="openai",
        temperature=0.2,
        extra_config={"show_think": True},
    )
    data.update(kwargs)
    return BasicLLMRequest(**data)


def test_create_client_openai_qwen_deepseek_and_isolated(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.common.llm_client_factory.SSRFValidator.validate_llm_endpoint",
        lambda *a, **k: None,
    )

    created = {}

    class FakeChat:
        def __init__(self, **kwargs):
            created["kwargs"] = kwargs
            self.extra_body = None
            self.callbacks = "keep"

    monkeypatch.setattr("apps.opspilot.metis.llm.common.llm_client_factory.ChatOpenAI", FakeChat)
    qwen = LLMClientFactory.create_client(_request(model="Qwen2.5-72B"), isolated=True)
    assert qwen.callbacks is None
    assert qwen.extra_body["enable_thinking"] is True
    assert created["kwargs"]["temperature"] == 0.2

    LLMClientFactory.create_client(_request(model="kimi-k2", temperature=0.7))
    assert created["kwargs"]["temperature"] is None

    deepseek = LLMClientFactory.create_client(_request(model="deepseek-chat", extra_config={"show_think": False}))
    assert deepseek.extra_body["thinking"] == {"type": "disabled"}


def test_create_client_anthropic_and_compatible(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.common.llm_client_factory.SSRFValidator.validate_llm_endpoint",
        lambda *a, **k: None,
    )
    anthro = MagicMock(name="ChatAnthropic")
    monkeypatch.setattr("apps.opspilot.metis.llm.common.llm_client_factory.ChatAnthropic", anthro)
    LLMClientFactory.create_client(_request(protocol_type="anthropic", model="claude-3", openai_api_base="https://api.openai.com"))
    anthro.assert_called_once()
    kwargs = anthro.call_args.kwargs
    assert kwargs["anthropic_api_url"] == "https://api.anthropic.com"
    assert kwargs["model"] == "claude-3"
    assert kwargs["temperature"] == 0.2

    compat = MagicMock(name="Compat")
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.common.llm_client_factory.AnthropicCompatibleChatClient",
        compat,
    )
    LLMClientFactory.create_client(_request(protocol_type="anthropic", vendor_type="deepseek", model="deepseek-v3"))
    compat.assert_called_once()
    assert compat.call_args.kwargs["vendor_type"] == "deepseek"


def test_create_isolated_clients_and_invoke(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.common.llm_client_factory.SSRFValidator.validate_llm_endpoint",
        lambda *a, **k: None,
    )
    openai_cls = MagicMock(name="OpenAI")
    anthro_cls = MagicMock(name="Anthropic")
    monkeypatch.setattr("apps.opspilot.metis.llm.common.llm_client_factory.OpenAI", openai_cls)
    monkeypatch.setattr("apps.opspilot.metis.llm.common.llm_client_factory.anthropic.Anthropic", anthro_cls)

    openai_client = LLMClientFactory.create_isolated_client(_request())
    assert openai_client is openai_cls.return_value
    openai_cls.assert_called_once()
    assert openai_cls.call_args.kwargs["base_url"] == "http://llm.local"

    anthro_client = LLMClientFactory.create_isolated_client(_request(protocol_type="anthropic", openai_api_base=""))
    assert anthro_client is anthro_cls.return_value
    assert anthro_cls.call_args.kwargs["base_url"] == "https://api.anthropic.com"

    openai_cls.return_value.chat.completions.create.return_value = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="rewritten"))]
    )
    text = LLMClientFactory.invoke_isolated(_request(), [HumanMessage(content="hi")])
    assert text == "rewritten"
    payload = openai_cls.return_value.chat.completions.create.call_args.kwargs
    assert payload["messages"][0] == {"role": "user", "content": "hi"}
    assert payload["temperature"] == 0.2


def test_create_client_passes_explicit_none_temperature_for_fixed_unit_openai(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.common.llm_client_factory.SSRFValidator.validate_llm_endpoint",
        lambda *a, **k: None,
    )
    created = {}

    class FakeChat:
        def __init__(self, **kwargs):
            created["kwargs"] = kwargs
            self.extra_body = None
            self.callbacks = "keep"

    monkeypatch.setattr("apps.opspilot.metis.llm.common.llm_client_factory.ChatOpenAI", FakeChat)
    LLMClientFactory.create_client(_request(model="kimi-k2", temperature=0.2))
    assert created["kwargs"]["temperature"] is None

    LLMClientFactory.create_client(_request(model="o1", temperature=0.7))
    assert created["kwargs"]["temperature"] is None

    LLMClientFactory.create_client(_request(model="o1-mini", temperature=0.7))
    assert created["kwargs"]["temperature"] is None


@pytest.mark.parametrize("model", ["o1", "o1-mini"])
def test_create_client_o1_chatopenai_does_not_inject_unit_temperature(monkeypatch, model):
    """ChatOpenAI 缺 temperature 键会给 o1 注入 1；显式 None 才能真正 omit。"""
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.common.llm_client_factory.SSRFValidator.validate_llm_endpoint",
        lambda *a, **k: None,
    )
    llm = LLMClientFactory.create_client(_request(model=model, temperature=0.7))
    assert llm.temperature is None
    assert "temperature" not in llm._default_params
    assert llm._default_params.get("temperature") != 1


def test_create_client_omits_temperature_for_anthropic_fixed_unit_models(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.common.llm_client_factory.SSRFValidator.validate_llm_endpoint",
        lambda *a, **k: None,
    )
    anthro = MagicMock(name="ChatAnthropic")
    monkeypatch.setattr("apps.opspilot.metis.llm.common.llm_client_factory.ChatAnthropic", anthro)
    LLMClientFactory.create_client(_request(protocol_type="anthropic", model="gpt-5-mini", temperature=0.2))
    assert anthro.call_args.kwargs["temperature"] is None

    compat = MagicMock(name="Compat")
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.common.llm_client_factory.AnthropicCompatibleChatClient",
        compat,
    )
    LLMClientFactory.create_client(_request(protocol_type="anthropic", vendor_type="deepseek", model="kimi-k2", temperature=0.2))
    assert compat.call_args.kwargs["temperature"] is None


def test_create_client_gemma_and_openai_without_extra_body(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.common.llm_client_factory.SSRFValidator.validate_llm_endpoint",
        lambda *a, **k: None,
    )

    class FakeChat:
        def __init__(self, **kwargs):
            self.extra_body = None
            self.callbacks = "keep"

    monkeypatch.setattr("apps.opspilot.metis.llm.common.llm_client_factory.ChatOpenAI", FakeChat)
    gemma = LLMClientFactory.create_client(_request(model="gemma-4-27b", extra_config={"show_think": False}))
    assert gemma.extra_body["chat_template_kwargs"] == {"enable_thinking": False}
    assert gemma.callbacks == "keep"


def test_create_client_anthropic_deepseek_thinking(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.common.llm_client_factory.SSRFValidator.validate_llm_endpoint",
        lambda *a, **k: None,
    )
    anthro = MagicMock(name="ChatAnthropic")
    monkeypatch.setattr("apps.opspilot.metis.llm.common.llm_client_factory.ChatAnthropic", anthro)
    LLMClientFactory.create_client(_request(protocol_type="anthropic", model="deepseek-chat", extra_config={"show_think": False}))
    kwargs = anthro.call_args.kwargs
    assert kwargs["model_kwargs"] == {"thinking": {"type": "disabled"}}
    assert kwargs["anthropic_api_url"] == "http://llm.local"


def test_invoke_isolated_openai_roles_and_model_extras(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.common.llm_client_factory.SSRFValidator.validate_llm_endpoint",
        lambda *a, **k: None,
    )
    openai_cls = MagicMock(name="OpenAI")
    openai_cls.return_value.chat.completions.create.return_value = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))])
    monkeypatch.setattr("apps.opspilot.metis.llm.common.llm_client_factory.OpenAI", openai_cls)

    other = SimpleNamespace(type="assistant", content="prev")
    text = LLMClientFactory.invoke_isolated(
        _request(model="Qwen2.5", extra_config={}),
        [HumanMessage(content="q"), {"role": "user", "content": "dict"}, other],
    )
    assert text == "ok"
    kwargs = openai_cls.return_value.chat.completions.create.call_args.kwargs
    assert kwargs["messages"] == [
        {"role": "user", "content": "q"},
        {"role": "user", "content": "dict"},
        {"role": "assistant", "content": "prev"},
    ]
    assert kwargs["extra_body"] == {
        "enable_thinking": False,
        "chat_template_kwargs": {"enable_thinking": False},
    }

    LLMClientFactory.invoke_isolated(_request(model="deepseek-v3", extra_config={}), [HumanMessage(content="x")])
    assert openai_cls.return_value.chat.completions.create.call_args.kwargs["extra_body"] == {
        "enable_thinking": False,
        "thinking": {"type": "disabled"},
    }
    LLMClientFactory.invoke_isolated(_request(model="gemma-3", extra_config={}), [HumanMessage(content="x")])
    assert openai_cls.return_value.chat.completions.create.call_args.kwargs["extra_body"]["chat_template_kwargs"] == {"enable_thinking": False}


def test_invoke_isolated_anthropic_system_and_plain_messages(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.common.llm_client_factory.SSRFValidator.validate_llm_endpoint",
        lambda *a, **k: None,
    )
    anthro_cls = MagicMock(name="Anthropic")
    anthro_cls.return_value.messages.create.return_value = SimpleNamespace(content=[SimpleNamespace(text="ans")])
    monkeypatch.setattr("apps.opspilot.metis.llm.common.llm_client_factory.anthropic.Anthropic", anthro_cls)
    text = LLMClientFactory.invoke_isolated(
        _request(protocol_type="anthropic", openai_api_base="https://api.openai.com"),
        [
            {"role": "system", "content": "sys"},
            HumanMessage(content="hi"),
            SimpleNamespace(type="system", content="sys2"),
            SimpleNamespace(type="assistant", content="prev"),
            {"role": "user", "content": "again"},
        ],
    )
    assert text == "ans"
    kwargs = anthro_cls.return_value.messages.create.call_args.kwargs
    assert kwargs["system"] == "sys2"
    assert kwargs["max_tokens"] == 4096
    assert kwargs["messages"][0] == {"role": "user", "content": "hi"}
    assert anthro_cls.call_args.kwargs["base_url"] == "https://api.anthropic.com"


class _KeepAliveHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        body = b"ok"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        return


def test_openai_client_reconnects_after_the_event_loop_closes():
    """每轮对话关掉事件循环。下一轮还用上一轮的连接会在关闭时失败。"""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _KeepAliveHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_address[1]}/v1"
    url = base_url + "/models"

    async def fetch(client):
        response = await client.get(url)
        await response.aread()
        return response.status_code

    try:
        first = LLMClientFactory.create_client(_request(openai_api_base=base_url, openai_api_key="test-key"), timeout=180)
        assert asyncio.run(fetch(first.root_async_client._client)) == 200
        second = LLMClientFactory.create_client(_request(openai_api_base=base_url, openai_api_key="test-key"), timeout=180)
        assert asyncio.run(fetch(second.root_async_client._client)) == 200
    finally:
        server.shutdown()


@pytest.mark.parametrize("streaming", [False, True])
def test_isolated_openai_only_retries_response_format_once(monkeypatch, streaming):
    client = MagicMock()
    monkeypatch.setattr(LLMClientFactory, "_create_isolated_openai_client", lambda request: client)
    create = client.chat.completions.create
    failure = RuntimeError("unsupported response_format")
    create.side_effect = [RuntimeError("unsupported response_format"), failure]
    request = _request(model="Qwen3", extra_config={"show_think": True, "response_format": {"type": "json_object"}})

    with pytest.raises(RuntimeError) as caught:
        if streaming:
            list(LLMClientFactory.stream_isolated(request, []))
        else:
            LLMClientFactory.invoke_isolated(request, [])

    assert caught.value is failure
    first, second = [call.kwargs for call in create.call_args_list]
    assert first == {**second, "response_format": {"type": "json_object"}}
    assert ("stream" in second) is streaming
    assert second["extra_body"]["enable_thinking"] is True


@pytest.mark.parametrize("protocol", ["anthropic", "openai"])
@pytest.mark.parametrize("cancel", [False, True])
def test_isolated_stream_only_records_usage_after_completion(monkeypatch, protocol, cancel):
    client = MagicMock()
    monkeypatch.setattr(LLMClientFactory, f"_create_isolated_{protocol}_client", lambda request: client)
    request = _request(protocol_type=protocol)
    if protocol == "anthropic":
        expected = {"input_tokens": 4, "output_tokens": 2}
        manager = client.messages.stream.return_value
        stream = manager.__enter__.return_value
        stream.text_stream = ["answer", ""]
        stream.get_final_message.return_value = SimpleNamespace(stop_reason="max_tokens", usage=SimpleNamespace(**expected))
    else:
        expected = {"prompt_tokens": 4, "completion_tokens": 2}
        delta = SimpleNamespace(content="answer")
        client.chat.completions.create.return_value = [
            SimpleNamespace(choices=[SimpleNamespace(finish_reason="max_tokens", delta=delta)]),
            SimpleNamespace(choices=[], usage=SimpleNamespace(**expected)),
        ]

    output = LLMClientFactory.stream_isolated(request, [HumanMessage(content="test")])
    assert next(output) == "answer"
    assert request.extra_config == {"show_think": True}
    if cancel:
        output.close()
        assert request.extra_config == {"show_think": True}
    else:
        assert list(output) == []
        assert request.extra_config == {
            "show_think": True,
            "_isolated_finish_reason": "max_tokens",
            "_isolated_output_truncated": True,
            "_isolated_usage": expected,
        }
    if protocol == "anthropic":
        manager.__exit__.assert_called_once()
