import pytest

from apps.opspilot.enum import SkillTypeChoices
from apps.opspilot.metis.llm.tools.resident_builtins import (
    forced_resident_steps,
    install_resident_tools,
    lightweight_invoke_names,
    picker_hidden_catalog_names,
    resident_catalog_hints,
    resident_planner_rules,
)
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


def _clock_steps(text: str, *, history: list | None = None):
    return forced_resident_steps(text, _LOADED, conversation_messages=history)


@pytest.mark.parametrize("text", _CLOCK_TRUE)
def test_clock_question_forces_get_current_time(text):
    steps = _clock_steps(text, history=[{"role": "user", "content": "查一下这台主机的 CPU"}])

    assert "get_current_time" in [step.invoke_name for step in steps]


@pytest.mark.parametrize("text", _CLOCK_FALSE)
def test_other_questions_do_not_force_get_current_time(text):
    steps = _clock_steps(text, history=[{"role": "user", "content": "现在几点"}])

    assert "get_current_time" not in [step.invoke_name for step in steps]


def test_file_request_and_clock_request_keep_spec_order():
    steps = _clock_steps("现在几点了，请生成一个 excel 文件")

    assert [step.invoke_name for step in steps] == ["get_current_time", "generate_attachment_file"]


def test_ppt_master_omits_attachment_and_keeps_clock():
    steps = forced_resident_steps(
        "现在几点了，请生成一个 excel 文件",
        _LOADED,
        ppt_master=True,
    )

    assert [step.invoke_name for step in steps] == ["get_current_time"]


def test_unloaded_resident_tool_is_not_forced():
    steps = forced_resident_steps("现在几点了，请生成一个 excel 文件", {"shell"})

    assert steps == ()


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
    assert CURRENT_TIME_USAGE_PROMPT in resident_planner_rules()
    assert CURRENT_TIME_USAGE_PROMPT in resident_catalog_hints(_LOADED)[0]
    assert "禁止编造当前时间" in resident_planner_rules()


def test_lightweight_names_and_planner_text_follow_spec_order():
    assert lightweight_invoke_names() == frozenset({"get_current_time", "generate_attachment_file"})
    rules = resident_planner_rules()
    assert rules.index("get_current_time") < rules.index("generate_attachment_file")
    assert "禁止编造当前时间" in rules
    assert "询问已有或上传文件的内容时不要规划 generate_attachment_file" in rules
    hints = resident_catalog_hints(_LOADED)
    assert "get_current_time" in hints[0]
    assert "generate_attachment_file" in hints[1]
    assert resident_catalog_hints({"shell"}) == ()


def test_full_plan_keeps_clock_and_file_when_a_non_forced_step_can_be_removed():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep, _ensure_forced_steps

    forced = forced_resident_steps("现在几点了，请生成一个 excel 文件", _LOADED)
    plan = ToolExecutionPlan(
        goal="",
        steps=[
            ToolExecutionStep(objective="查 CPU", tools=["monitor_query"]),
            ToolExecutionStep(objective="查内存", tools=["monitor_memory"]),
            ToolExecutionStep(objective="查告警", tools=["alerts_list"]),
        ],
        target_operation=True,
    )

    once = _ensure_forced_steps(plan, forced, max_steps=3)

    assert [step.tools for step in once.steps] == [
        ["monitor_query"],
        ["get_current_time"],
        ["generate_attachment_file"],
    ]
    assert once.goal == "回答用户时区下的当前时间"
    assert once.target_operation is True
    assert _ensure_forced_steps(once, forced, max_steps=3) is once


def test_file_only_request_still_fills_the_attachment_goal():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, _ensure_forced_steps

    forced = forced_resident_steps("生成一个excel文件", {"generate_attachment_file"})
    plan = _ensure_forced_steps(ToolExecutionPlan(goal="", steps=[]), forced, max_steps=4)

    assert [step.tools for step in plan.steps] == [["generate_attachment_file"]]
    assert plan.goal == "生成报告附件"
    assert _ensure_forced_steps(plan, forced, max_steps=4) is plan
