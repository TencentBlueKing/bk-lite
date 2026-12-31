"""普通对话和意图分类统一使用模型默认温度。"""

import json
from types import SimpleNamespace

import pytest

from apps.opspilot.enum import SkillTypeChoices
from apps.opspilot.metis.llm.common.llm_client_factory import LLMClientFactory
from apps.opspilot.models import LLMModel
from apps.opspilot.services.chat_service import ChatService
from apps.opspilot.utils.chat_flow_utils.nodes.intent.intent_classifier import IntentClassifierNode

pytestmark = pytest.mark.unit


def _llm_model(model_name="gpt-4"):
    return SimpleNamespace(
        openai_api_base="http://llm.example/v1",
        openai_api_key="key",
        model_name=model_name,
        protocol_type="openai",
        vendor_id=None,
        pk=1,
        context_window_tokens=8_000,
    )


def _chat_kwargs(**overrides):
    data = {
        "user_message": "current-question",
        "chat_history": [],
        "conversation_window_size": 10,
        "skill_prompt": "system prompt",
        "skill_params": [],
        "temperature": 0.2,
        "user_id": 1,
        "skill_type": SkillTypeChoices.KNOWLEDGE_TOOL,
        "enable_suggest": False,
        "enable_query_rewrite": False,
    }
    data.update(overrides)
    return data


def _classify(mocker, model, question="上海呢？", history=()):
    mocker.patch.object(LLMModel.objects, "get", return_value=model)
    mocker.patch("apps.opspilot.utils.chat_flow_utils.conversation_history.load_session_history", return_value=list(history))
    store = {"original_user_message": question, "region": "上海"}
    node = IntentClassifierNode(SimpleNamespace(get_variable=store.get, set_variable=store.__setitem__, get_all_variables=lambda: store))
    config = {
        "llmModel": 1,
        "intents": [{"name": "weather"}, {"name": "其他"}],
        "classificationRules": "查询 {{ region }} 天气时用 weather",
        "inputParams": "question",
        "outputParams": "route",
    }
    result = node.execute("intent-1", {"data": {"config": config}}, {"question": question})
    assert store["intent_previous_output"] == question
    return result


def _openai(mocker, content='{"intent":"weather"}', finish="stop"):
    create = mocker.patch.object(LLMClientFactory, "_create_isolated_openai_client").return_value.chat.completions.create
    create.return_value = SimpleNamespace(choices=[SimpleNamespace(finish_reason=finish, message=SimpleNamespace(content=content))])
    return create


@pytest.mark.parametrize("model_name", ["haro-1m", "kimi-k2"])
def test_intent_classifier_uses_model_default_and_only_configured_intents(mocker, model_name):
    create = _openai(mocker)
    result = _classify(mocker, _llm_model(model_name))
    assert result == {"intent_result": "weather", "route": "weather", "previous_output": "上海呢？"}
    create.assert_called_once()
    params = create.call_args.kwargs
    assert params["model"] == model_name
    assert "temperature" not in params and "tools" not in params
    schema = params["response_format"]["json_schema"]
    assert schema["strict"] and schema["schema"]["additionalProperties"] is False
    assert schema["schema"]["properties"]["intent"]["enum"] == ["weather", "其他"]
    system, user = params["messages"]
    assert "查询 上海 天气时用 weather" in system["content"]
    assert all(t not in system["content"] for t in ["知识问答", "工单问题", "请用简体中文回复", "Reply in English"])
    assert json.loads(user["content"]) == {"history": [], "input": "上海呢？"}


def test_intent_window_keeps_a_real_repeated_question(mocker):
    create = _openai(mocker)
    history = [{"event": "user", "message": q} for q in ["旧", "一", "二", "三", "上海呢？"]]
    _classify(mocker, _llm_model(), history=history)
    data = json.loads(create.call_args.kwargs["messages"][-1]["content"])
    assert data == {"history": history[-4:], "input": "上海呢？"}


def test_image_only_input_sent_as_one_image_block(mocker):
    create = _openai(mocker)
    question = [{"type": "image_url", "image_url": {"url": "https://example.org/screenshot.png"}}]
    result = _classify(mocker, _llm_model(), question=question)
    assert result["previous_output"] == question
    text, image = create.call_args.kwargs["messages"][-1]["content"]
    assert json.loads(text["text"])["input"] == ""
    assert image == question[0]


def test_missing_configuration_does_not_invoke_model(mocker):
    create = _openai(mocker)
    store = {}
    node = IntentClassifierNode(SimpleNamespace(get_variable=store.get, set_variable=store.__setitem__))
    result = node.execute("intent-1", {"data": {"config": {"intents": []}}}, {"last_message": "hello"})
    assert result["error_type"] == "ValueError" and result["intent_result"] == "error"
    create.assert_not_called()


def test_intent_without_schema_still_parses_json(mocker):
    create = _openai(mocker)
    create.side_effect = [ValueError("unsupported response_format"), create.return_value]
    assert _classify(mocker, _llm_model())["route"] == "weather"
    assert create.call_count == 2
    assert "response_format" not in create.call_args.kwargs
    assert "temperature" not in create.call_args.kwargs


@pytest.mark.parametrize(
    "content,finish",
    [
        ("weather", "stop"),
        ("", "stop"),
        ('{"intent":"weather","extra":1}', "stop"),
        ('{"intent":"weather"}', "length"),
        ('{"intent":"weather"}', "tool_calls"),
        ('{"intent":"其他","intent":"weather"}', "stop"),
        ('["weather"]', "stop"),
    ],
)
def test_malformed_or_incomplete_decision_never_routes(mocker, content, finish):
    _openai(mocker, content, finish)
    result = _classify(mocker, _llm_model())
    assert result["success"] is False and result["intent_result"] == "error"
    assert result["error_type"] == "IntentNotFoundError"


def test_anthropic_classification(mocker):
    model = _llm_model()
    model.protocol_type = "anthropic"
    create = mocker.patch.object(LLMClientFactory, "_create_isolated_anthropic_client").return_value.messages.create
    create.return_value = SimpleNamespace(stop_reason="end_turn", content=[{"type": "text", "text": '{"intent":"其他"}'}])
    assert _classify(mocker, model)["route"] == "其他"
    assert "response_format" not in create.call_args.kwargs and "temperature" not in create.call_args.kwargs


@pytest.mark.parametrize("model_name", ["haro-1m", "kimi-k2"])
def test_chat_ignores_legacy_temperature_overrides(model_name):
    params = _chat_kwargs(temperature=0.2, internal_sampling_temperature=0.1)
    chat_kwargs, _, _ = ChatService.format_chat_server_kwargs(params, _llm_model(model_name))
    assert chat_kwargs["temperature"] is None
    assert "internal_sampling_temperature" not in chat_kwargs


def test_reply_language_follows_page_locale():
    en_kwargs, _, _ = ChatService.format_chat_server_kwargs(_chat_kwargs(locale="en"), _llm_model())
    zh_kwargs, _, _ = ChatService.format_chat_server_kwargs(_chat_kwargs(locale="zh-Hans"), _llm_model())

    assert en_kwargs["system_message_prompt"].startswith("system prompt")
    assert "Reply in English" in en_kwargs["system_message_prompt"]
    assert zh_kwargs["system_message_prompt"].startswith("system prompt")
    assert "请用简体中文回复" in zh_kwargs["system_message_prompt"]


def test_wecom_reply_language_follows_the_user_message():
    kwargs, _, _ = ChatService.format_chat_server_kwargs(
        _chat_kwargs(locale="en", reply_language="match_user"),
        _llm_model(),
    )

    prompt = kwargs["system_message_prompt"]
    assert "消息中有中文就用简体中文" in prompt
    assert "Reply in English" not in prompt
