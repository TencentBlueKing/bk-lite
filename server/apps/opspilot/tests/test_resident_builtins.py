import pytest

from apps.opspilot.enum import SkillTypeChoices
from apps.opspilot.metis.llm.tools.resident_builtins import initial_resident_tools, install_resident_tools, picker_hidden_catalog_names
from apps.opspilot.metis.llm.tools.tools_loader import ToolsLoader

pytestmark = pytest.mark.unit

_LOADED = {"get_current_time", "generate_attachment_file"}
_CLOCK_TRUE = (
    "现在几点",
    "现在几点了",
    "当前时间是多少",
    "今天几号",
    "今天星期几",
    "今天周几",
    "what time is it",
    "what's today's date",
    "what day is it",
    "你好，现在几点了",
    "写一份包含当前时间的巡检报告",
    "当前时间",
    "current time",
)
_CLOCK_FALSE = (
    "",
    "你好",
    "hello",
    "查一下这台主机的 CPU",
    "最近一小时的告警",
    "按重启时间列出 Pod",
    "按重启时间排序",
    "超时时间是多少",
    "当前时间段的请求量",
    "当前时间范围内有没有告警",
    "当前时间窗口的流量",
    "时间范围从昨天到今天",
    "会议几点开始",
    "这个告警是什么时候",
    "current time range",
    "current time window",
    "current time period",
)


def _clock_tools(text: str, *, history: list | None = None):
    return initial_resident_tools(text, _LOADED, conversation_messages=history)


@pytest.mark.parametrize("text", _CLOCK_TRUE)
def test_clock_question_activates_get_current_time(text):
    tools = _clock_tools(text, history=[{"role": "user", "content": "查一下这台主机的 CPU"}])

    assert "get_current_time" in tools


@pytest.mark.parametrize("text", _CLOCK_FALSE)
def test_other_questions_do_not_activate_get_current_time(text):
    tools = _clock_tools(text, history=[{"role": "user", "content": "现在几点"}])

    assert "get_current_time" not in tools


def test_file_request_and_clock_request_are_both_available():
    tools = _clock_tools("现在几点了，请生成一个 excel 文件")

    assert tools == _LOADED


def test_ppt_master_omits_attachment_and_keeps_clock():
    tools = initial_resident_tools(
        "现在几点了，请生成一个 excel 文件",
        _LOADED,
        ppt_master=True,
    )

    assert tools == {"get_current_time"}


def test_unloaded_resident_tool_is_not_activated():
    tools = initial_resident_tools("现在几点了，请生成一个 excel 文件", {"shell"})

    assert not tools


def test_install_follows_skill_type_and_a_second_call_does_not_duplicate():
    from apps.opspilot.services.builtin_tools import build_builtin_attachment_file_runtime_tool

    knowledge = {"system_message_prompt": "你是助手", "extra_config": {"keep": 1}}
    install_resident_tools(knowledge, SkillTypeChoices.KNOWLEDGE_TOOL)
    install_resident_tools(knowledge, SkillTypeChoices.KNOWLEDGE_TOOL)

    assert [item["name"] for item in knowledge["tools_servers"]] == ["current_time"]
    assert knowledge["tools_servers"][0]["url"] == "langchain:current_time"
    assert knowledge["system_message_prompt"].count("【当前时间】") == 1
    assert "【附件生成】" not in knowledge["system_message_prompt"]
    assert knowledge["extra_config"] == {"keep": 1}

    operational = {"system_message_prompt": "你是助手", "tools_servers": [{"name": "shell", "url": "langchain:shell"}]}
    install_resident_tools(operational, SkillTypeChoices.BASIC_TOOL)
    install_resident_tools(operational, SkillTypeChoices.PLAN_EXECUTE)

    assert [item["name"] for item in operational["tools_servers"]] == ["shell", "current_time", "attachment_file"]
    assert operational["tools_servers"][2] == build_builtin_attachment_file_runtime_tool({})
    assert operational["system_message_prompt"].count("【当前时间】") == 1
    assert operational["system_message_prompt"].count("【附件生成】") == 1


def test_picker_hides_current_time_but_saved_skill_json_keeps_it():
    assert "current_time" in picker_hidden_catalog_names()
    assert "attachment_file" not in picker_hidden_catalog_names()
    assert "current_time" not in ToolsLoader.CATALOG_HIDDEN_TOOL_NAMES
    assert ToolsLoader.CATALOG_HIDDEN_TOOL_NAMES == frozenset({"wiki_material"})
    saved = [
        {"id": 7, "name": "current_time"},
        {"id": 8, "name": "wiki_material"},
        {"id": 9, "name": "shell"},
    ]

    assert ToolsLoader.omit_catalog_hidden_skill_tools(saved) == [
        {"id": 7, "name": "current_time"},
        {"id": 9, "name": "shell"},
    ]


def test_current_time_usage_prompt_travels_with_the_tool():
    from apps.opspilot.metis.llm.tools.date.current_time import CURRENT_TIME_USAGE_PROMPT, get_current_time

    knowledge = {"system_message_prompt": "你是助手"}
    install_resident_tools(knowledge, SkillTypeChoices.KNOWLEDGE_TOOL)

    assert CURRENT_TIME_USAGE_PROMPT in get_current_time.description
    assert CURRENT_TIME_USAGE_PROMPT in knowledge["system_message_prompt"]
