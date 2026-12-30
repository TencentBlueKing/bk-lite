"""Chat 请求注入派生的 compaction / 单条上限；条数窗口仍先生效。"""

import pytest

from apps.opspilot.enum import SkillTypeChoices
from apps.opspilot.models.model_provider_mgmt import LLMModel, ModelVendor
from apps.opspilot.services.chat_attachment_service import attachment_token_budget, render_document
from apps.opspilot.services.chat_service import ChatService

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("deterministic_tokenizer")]


def _vendor():
    return ModelVendor.objects.create(
        name="chat-vendor",
        vendor_type="openai",
        protocol_type="openai",
        api_base="https://api.example.com/v1",
        api_key="sk-test",
        enabled=True,
        team=[1],
    )


def _kwargs(history):
    return {
        "user_message": "current-question",
        "chat_history": history,
        "conversation_window_size": 10,
        "skill_prompt": "system prompt",
        "skill_params": [],
        "temperature": 0.2,
        "user_id": 1,
        "skill_type": SkillTypeChoices.KNOWLEDGE_TOOL,
        "enable_suggest": False,
        "enable_query_rewrite": False,
    }


def test_format_chat_server_kwargs_keeps_the_editing_dashboard_id():
    model = LLMModel.objects.create(name="chat-edit-id", vendor=_vendor(), model="gpt-4", context_window_tokens=200_000)
    kwargs = _kwargs([])
    kwargs["skill_type"] = SkillTypeChoices.BASIC_TOOL
    kwargs["editing_dashboard_id"] = 7
    kwargs["dashboard_canvas"] = {"widgets": [], "groups": []}

    chat_kwargs, _, _ = ChatService.format_chat_server_kwargs(kwargs, model)

    assert chat_kwargs["extra_config"]["editing_dashboard_id"] == 7
    assert chat_kwargs["extra_config"]["dashboard_canvas"] == {"widgets": [], "groups": []}


def test_format_chat_server_kwargs_keeps_the_open_screen_canvas():
    model = LLMModel.objects.create(name="chat-screen-canvas", vendor=_vendor(), model="gpt-4", context_window_tokens=200_000)
    kwargs = _kwargs([])
    kwargs["skill_type"] = SkillTypeChoices.BASIC_TOOL
    kwargs["screen_canvas"] = {"screenId": "a", "mode": "view", "items": [{"id": "alarm", "name": "告警"}]}

    chat_kwargs, _, _ = ChatService.format_chat_server_kwargs(kwargs, model)

    assert chat_kwargs["extra_config"]["screen_canvas"]["screenId"] == "a"
    assert "dashboard_canvas" not in chat_kwargs["extra_config"]


def test_format_chat_server_kwargs_injects_derived_budget_and_keeps_count_window():
    model = LLMModel.objects.create(name="chat-200k", vendor=_vendor(), model="gpt-4", context_window_tokens=200_000)
    history = [{"event": "user", "message": f"turn-{index}"} for index in range(11)]

    chat_kwargs, _, _ = ChatService.format_chat_server_kwargs(_kwargs(history), model)

    assert len(chat_kwargs["chat_history"]) == 10
    assert chat_kwargs["chat_history"][0]["message"] == "turn-1"
    assert chat_kwargs["compaction_max_token_threshold"] == 139_500
    assert chat_kwargs["message_trim_config"]["max_single_message_tokens"] == 37_200
    assert chat_kwargs["max_output_tokens"] == 4_000
    assert chat_kwargs["extra_config"]["input_working_tokens"] == 186_000


def test_format_chat_server_kwargs_8k_window_uses_capped_output_and_smaller_trim():
    model = LLMModel.objects.create(name="chat-8k", vendor=_vendor(), model="gpt-4", context_window_tokens=8_000)
    chat_kwargs, _, _ = ChatService.format_chat_server_kwargs(_kwargs([]), model)

    assert chat_kwargs["compaction_max_token_threshold"] == 5_100
    assert chat_kwargs["message_trim_config"]["max_single_message_tokens"] == 1_360
    assert chat_kwargs["max_output_tokens"] == 800
    assert chat_kwargs["extra_config"]["input_working_tokens"] == 6_800


def test_format_chat_server_kwargs_ignores_legacy_suggest_rewrite_and_think_flags():
    model = LLMModel.objects.create(name="chat-flags", vendor=_vendor(), model="gpt-4", context_window_tokens=8_000)
    kwargs = _kwargs([])
    kwargs["enable_suggest"] = True
    kwargs["enable_query_rewrite"] = True
    kwargs["show_think"] = True
    kwargs["temperature"] = 0.2

    chat_kwargs, _, _ = ChatService.format_chat_server_kwargs(kwargs, model)

    assert chat_kwargs["enable_suggest"] is False
    assert chat_kwargs["enable_query_rewrite"] is False
    assert chat_kwargs["extra_config"]["show_think"] is False
    assert chat_kwargs["temperature"] is None


def test_non_knowledge_chat_always_includes_attachment_tool():
    model = LLMModel.objects.create(name="chat-attachment", vendor=_vendor(), model="gpt-4", context_window_tokens=8_000)
    kwargs = _kwargs([])
    kwargs["skill_type"] = SkillTypeChoices.BASIC_TOOL
    kwargs["tools"] = []

    chat_kwargs, _, _ = ChatService.format_chat_server_kwargs(kwargs, model)

    names = [item.get("name") for item in chat_kwargs["tools_servers"]]
    assert names.count("attachment_file") == 1
    assert names.count("current_time") == 1
    assert "【附件生成】" in chat_kwargs["system_message_prompt"]
    assert "附件生成强制规则" not in chat_kwargs["system_message_prompt"]


def test_knowledge_chat_does_not_include_attachment_tool():
    model = LLMModel.objects.create(name="chat-knowledge", vendor=_vendor(), model="gpt-4", context_window_tokens=8_000)

    chat_kwargs, _, _ = ChatService.format_chat_server_kwargs(_kwargs([]), model)

    names = [item.get("name") for item in chat_kwargs.get("tools_servers") or []]
    assert names == ["current_time"]
    assert "【当前时间】" in chat_kwargs["system_message_prompt"]
    assert "【附件生成】" not in chat_kwargs["system_message_prompt"]


def test_format_chat_server_kwargs_ignores_legacy_run_model_call_limit():
    model = LLMModel.objects.create(name="chat-call-limit", vendor=_vendor(), model="gpt-4", context_window_tokens=8_000)
    kwargs = _kwargs([])
    kwargs["run_model_call_limit"] = 6

    chat_kwargs, _, _ = ChatService.format_chat_server_kwargs(kwargs, model)

    assert "run_model_call_limit" not in chat_kwargs


def test_file_injection_truncates_inside_knowledge_budget_and_keeps_derived_budget():
    model = LLMModel.objects.create(name="chat-file-budget", vendor=_vendor(), model="gpt-4", context_window_tokens=200_000)
    budget = attachment_token_budget(model)
    assert budget == 27_900

    block, used = render_document("report.pdf", "测" * 80, 40)
    assert "文件已截断" in block
    assert used <= 40
    placeholder, placeholder_tokens = render_document("old.pdf", "字" * 100, 0)
    assert placeholder == "[文件: old.pdf]"
    assert placeholder_tokens == 0

    kwargs = _kwargs([])
    kwargs["user_message"] = block
    chat_kwargs, _, _ = ChatService.format_chat_server_kwargs(kwargs, model)
    assert "文件已截断" in chat_kwargs["user_message"]
    assert chat_kwargs["extra_config"]["input_working_tokens"] == 186_000


@pytest.mark.parametrize("skill_type", [SkillTypeChoices.BASIC_TOOL, SkillTypeChoices.KNOWLEDGE_TOOL])
def test_chat_context_keeps_runtime_fields_and_excludes_raw_content_from_logs(skill_type, mocker, caplog):
    import logging

    sentinel = "CHAT_PRIVATE_SENTINEL"
    model = LLMModel.objects.create(name="chat-private", vendor=_vendor(), model="gpt-4", context_window_tokens=200_000)
    kwargs = _kwargs([])
    kwargs.update(
        user_message=sentinel,
        skill_type=skill_type,
        wiki_kb_ids=[1],
        thread_id=11,
        execution_id=31,
        flow_id=7,
        node_id="node",
        entry_type="workflow",
        trigger_type="timer",
        matched_skill_packages=[{"key": sentinel}],
        skill_package_capabilities=[sentinel],
        enabled_skill_packages=["other"],
    )
    mocker.patch("apps.opspilot.services.chat_service.should_skip_wiki_retrieval", return_value=True)
    retrieve = mocker.patch("apps.opspilot.services.chat_service.augment_prompt_with_trace")
    with caplog.at_level(logging.DEBUG, logger="opspilot"):
        chat, _, _ = ChatService.format_chat_server_kwargs(kwargs, model)

    retrieve.assert_not_called()
    extra = chat["extra_config"]
    assert chat["thread_id"] == "11"
    assert chat["user_message"] == sentinel
    assert extra["execution_id"] == 31
    assert extra["wiki_budget"]["overview_status"] == "skipped_chitchat"
    assert extra["matched_skill_packages"] == [{"key": sentinel}]
    assert extra["skill_package_capabilities"] == [sentinel]
    assert extra["enabled_skill_packages"] == ["other"]
    assert (extra["node_id"], extra["entry_type"], extra["trigger_type"]) == ("node", "workflow", "timer")
    if skill_type == SkillTypeChoices.BASIC_TOOL:
        assert extra["flow_id"] == 7
    else:
        assert "flow_id" not in extra

    records = [r for r in caplog.records if str(r.msg).startswith(("wiki_chat_retrieval_skipped", "chat_skill_packages"))]
    assert [(r.msg, r.args) for r in records] == [
        ("wiki_chat_retrieval_skipped reason=chitchat", ()),
        ("chat_skill_packages matched_count=%s", (1,)),
    ]
    assert "chat_skill_packages matched_count=1" in caplog.text
    assert sentinel not in caplog.text
    assert not any(r.exc_info for r in records)
