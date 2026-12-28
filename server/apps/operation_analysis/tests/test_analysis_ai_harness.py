"""运营分析 AI harness：意图门禁、结构、对照、门禁、跨轮结果和温度。"""

import asyncio

import pytest
import yaml
from django.test import override_settings

from apps.operation_analysis.services.analysis_ai_harness import (
    DASHBOARD_GRID_CONTRACT,
    INTENT_TOOL_RULE,
    SCREEN_GEOMETRY_CONTRACT,
    TOOL_SAMPLING_TEMPERATURE,
    ainvoke_with_sampling,
    analysis_sampling_plan,
    build_turn_record,
    classify_analysis_turn,
    follow_up_for_reason,
    gate_analysis_tool_plan,
    merge_analysis_notice,
    prior_turn_text,
    recall_analysis_turn,
    remember_analysis_turn,
    validate_proposal_envelope,
)

LOC_MEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "analysis-turn"}}


def _plan(steps):
    from apps.operation_analysis.services.analysis_ai_harness import ToolExecutionPlan, ToolExecutionStep

    return ToolExecutionPlan(
        goal="本轮",
        steps=[ToolExecutionStep(objective=objective, tools=tools) for objective, tools in steps],
    )


def _tools(plan):
    return [step.tools for step in plan.steps]


NAMES = {
    "search_data_sources",
    "prepare_dashboard_proposal",
    "prepare_screen_proposal",
    "resolve_dashboard_data_origin",
    "request_user_choice",
}


@pytest.mark.parametrize(
    ("utterance", "intent"),
    [
        ("那个改一下", "clarify"),
        ("改一下", "clarify"),
        ("现在有哪些能监控接口流量的数据源", "catalog"),
        ("帮我搭建一个 CMDB 数据概览的仪表盘", "build"),
        ("柱状图开启叠加", "revise"),
        ("把标题改成故障", "revise"),
        ("新增一个 MySQL 数据源", "add_datasource"),
        ("做一张网络拓扑", "unsupported"),
        ("生成一份报表", "unsupported"),
        ("把关系拓扑的标题改一下", "revise"),
        ("把组件放进分组", "revise"),
        ("不要改，先解释一下当前筛选", "read_only"),
        ("不要创建仪表盘", "read_only"),
        ("不要创建仪表盘，只看数据源目录", "read_only"),
        ("新建一个 CPU 折线图", "build"),
        ("创建报表给我看看", "unsupported"),
        ("做一份报表", "unsupported"),
    ],
)
def test_turn_intent_is_fixed_before_tools(utterance, intent):
    assert classify_analysis_turn(utterance) == intent


def test_intent_gates_tools_and_keeps_the_question():
    clarify = gate_analysis_tool_plan(
        _plan([("检索", ["search_data_sources"]), ("套用", ["prepare_dashboard_proposal"])]),
        message="那个改一下",
        available_names=NAMES,
        screen_canvas=False,
        max_steps=4,
    )
    assert _tools(clarify) == [["search_data_sources"], ["request_user_choice"]]

    catalog = gate_analysis_tool_plan(
        _plan([("套用", ["prepare_dashboard_proposal"])]),
        message="现在有哪些监控的数据源",
        available_names=NAMES,
        screen_canvas=False,
        max_steps=4,
    )
    assert _tools(catalog) == [["search_data_sources"]]

    build = gate_analysis_tool_plan(
        _plan([("检索", ["search_data_sources", "request_user_choice"])]),
        message="帮我搭建一个 CMDB 数据概览的仪表盘",
        available_names=NAMES,
        screen_canvas=False,
        max_steps=4,
    )
    assert _tools(build) == [["search_data_sources"], ["prepare_dashboard_proposal"]]

    fuzzy_origin = gate_analysis_tool_plan(
        _plan([("检索", ["search_data_sources", "resolve_dashboard_data_origin"]), ("套用", ["prepare_dashboard_proposal"])]),
        message="帮我搭建一个告警监控仪表盘",
        available_names=NAMES,
        screen_canvas=False,
        max_steps=4,
    )
    fuzzy_tools = [tool for step in _tools(fuzzy_origin) for tool in step]
    assert "resolve_dashboard_data_origin" not in fuzzy_tools
    assert "search_data_sources" in fuzzy_tools
    assert "prepare_dashboard_proposal" in fuzzy_tools

    sql_origin = gate_analysis_tool_plan(
        _plan([("新增", ["resolve_dashboard_data_origin"])]),
        message="用这两条 SQL 新增数据源并生成两个图表",
        available_names=NAMES,
        screen_canvas=False,
        max_steps=4,
    )
    assert "resolve_dashboard_data_origin" in [tool for step in _tools(sql_origin) for tool in step]

    api_origin = gate_analysis_tool_plan(
        _plan([("新增", ["resolve_dashboard_data_origin"]), ("套用", ["prepare_dashboard_proposal"])]),
        message="新增一个数据源，接口 alert/get_alert_level_trend，并搭一张仪表盘",
        available_names=NAMES,
        screen_canvas=False,
        max_steps=4,
    )
    api_tools = [tool for step in _tools(api_origin) for tool in step]
    assert "resolve_dashboard_data_origin" in api_tools
    assert "prepare_dashboard_proposal" in api_tools

    revise = gate_analysis_tool_plan(
        _plan([("检索", ["search_data_sources"])]),
        message="柱状图开启叠加",
        available_names=NAMES,
        screen_canvas=True,
        max_steps=4,
    )
    assert _tools(revise) == [["search_data_sources"], ["prepare_screen_proposal"]]

    origin = gate_analysis_tool_plan(
        _plan([("检索", ["search_data_sources"]), ("套用", ["prepare_screen_proposal"])]),
        message="新增一个 MySQL 数据源",
        available_names=NAMES,
        screen_canvas=True,
        max_steps=4,
    )
    assert _tools(origin) == [["search_data_sources"]]

    blocked = gate_analysis_tool_plan(
        _plan([("套用", ["prepare_dashboard_proposal"])]),
        message="做一张网络拓扑",
        available_names=NAMES,
        screen_canvas=False,
        max_steps=4,
    )
    assert _tools(blocked) == []

    unrelated = gate_analysis_tool_plan(
        _plan([("查日志", ["search_logs"])]),
        message="看看这个 pod 为什么重启",
        available_names=NAMES | {"search_logs"},
        screen_canvas=False,
        max_steps=4,
    )
    assert _tools(unrelated) == [["search_logs"]]


def test_prompt_text_matches_the_planner_gate():
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal, prepare_screen_proposal, search_data_sources

    assert INTENT_TOOL_RULE in search_data_sources.description
    assert "有候选就调用 prepare_dashboard_proposal" not in search_data_sources.description
    assert DASHBOARD_GRID_CONTRACT in prepare_dashboard_proposal.description
    assert "12 列" not in prepare_dashboard_proposal.description
    assert "schemaVersion、layout、filters、filterValues、groups" in prepare_dashboard_proposal.description
    assert "dashboard_id 是工具参数，用 current，不要写进 proposal" in prepare_dashboard_proposal.description
    assert SCREEN_GEOMETRY_CONTRACT in prepare_screen_proposal.description
    assert "kind 固定为 widget" in prepare_screen_proposal.description
    assert "valueConfig" in prepare_screen_proposal.description
    opspilot = __import__("pathlib").Path(__file__).resolve().parents[2] / "opspilot" / "management" / "tools" / "tools.yml"
    toolkit = next(item for item in yaml.safe_load(opspilot.read_text(encoding="utf-8"))["toolkits"] if item["id"] == "ops_analysis_dashboard")
    by_name = {item["name"]: item["description"] for item in toolkit["tools"]}
    assert INTENT_TOOL_RULE in by_name["search_data_sources"]
    assert DASHBOARD_GRID_CONTRACT in by_name["prepare_dashboard_proposal"]
    assert "12 列" not in by_name["prepare_dashboard_proposal"]
    assert SCREEN_GEOMETRY_CONTRACT in by_name["prepare_screen_proposal"]
    assert "kind 固定为 widget" in by_name["prepare_screen_proposal"]
    assert "valueConfig" in by_name["prepare_screen_proposal"]


def test_illegal_envelope_is_rejected_before_business_logic():
    dashboard = validate_proposal_envelope({"schemaVersion": "1.0", "title": "总览", "panels": []}, "dashboard")
    screen = validate_proposal_envelope(
        {"schemaVersion": "1.0", "items": [{"type": "row", "children": []}]},
        "screen",
    )
    assert dashboard["ok"] is False
    assert dashboard["action"] == "retry"
    assert "title" in dashboard["fields"]
    assert "panels" in dashboard["fields"]
    assert "从 proposal 删除" in dashboard["hint"]
    assert "dashboard_id 是工具参数" in dashboard["hint"]
    assert "layout" in dashboard["hint"]
    assert screen["reason"] == "schema"
    assert "children" in screen["fields"] or "type" in screen["fields"]
    assert validate_proposal_envelope({"schemaVersion": "1.0", "layout": [{"i": "a", "h": 4}]}, "dashboard") is None
    assert (
        validate_proposal_envelope(
            {"schemaVersion": "1.0", "layout": [{"i": "a", "h": 4}], "taskSeq": 1, "proposalId": "p", "baseRevision": 0, "sessionEpoch": "e1"},
            "dashboard",
        )
        is None
    )
    assert (
        validate_proposal_envelope(
            {
                "schemaVersion": "1.0",
                "layout": [{"i": "a", "h": 4}],
                "taskSeq": 1,
                "proposalId": "p",
                "requestTurn": 3,
                "baseRevision": 0,
                "sessionEpoch": "e1",
            },
            "dashboard",
        )
        is None
    )
    assert (
        validate_proposal_envelope(
            {
                "schemaVersion": "1.0",
                "items": [{"id": "a"}],
                "taskSeq": 1,
                "proposalId": "p",
                "requestTurn": 3,
                "baseRevision": 0,
                "sessionEpoch": "e1",
            },
            "screen",
        )
        is None
    )


def test_echoed_dashboard_id_is_dropped_only_when_it_names_the_current_canvas():
    from apps.operation_analysis.services.analysis_ai_harness import drop_echoed_dashboard_id

    current = {"schemaVersion": "1.0", "dashboard_id": "current", "layout": []}
    assert drop_echoed_dashboard_id(current, 109) is None
    assert "dashboard_id" not in current

    prefixed = {"schemaVersion": "1.0", "dashboardId": "dashboard_109", "layout": []}
    assert drop_echoed_dashboard_id(prefixed, "109") is None
    assert "dashboardId" not in prefixed

    numeric = {"schemaVersion": "1.0", "dashboard_id": 109, "layout": []}
    assert drop_echoed_dashboard_id(numeric, 109) is None
    assert "dashboard_id" not in numeric

    other = {"schemaVersion": "1.0", "dashboard_id": "dashboard_8", "layout": [{"i": "draft-1"}]}
    assert drop_echoed_dashboard_id(other, 109) == "dashboard_target"
    assert other["dashboard_id"] == "dashboard_8"
    assert other["layout"] == [{"i": "draft-1"}]


def test_identity_delta_passes_and_locked_dashboard_does_not():
    from apps.operation_analysis.services.dashboard_proposal_service import prepare_dashboard_proposal

    canvas = {"widgets": [{"i": "card-1", "name": "资产总数"}], "groups": [{"i": "group-1", "name": "图表"}]}
    prepared = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [{"i": "card-1", "name": "故障", "h": 6}]},
        [],
        canvas=canvas,
        utterance="把标题改成故障，高度改成 6",
    )
    assert prepared["ok"] is True
    item = prepared["proposal"]["layout"][0]
    assert item["name"] == "故障"
    assert item["h"] == 6
    assert "valueConfig" not in item

    missing = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [{"i": "card-1", "valueConfig": {"selectedFields": ["total"]}}]},
        [],
        canvas=canvas,
        utterance="把字段改成总数",
    )
    assert missing["reason"] == "chart_type"

    locked = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": []},
        [],
        canvas={"mode": "homepage", "widgets": [], "groups": []},
        utterance="把标题改成故障",
    )
    assert locked == {"ok": False, "reason": "dashboard_locked", "pending": []}


def test_every_known_reason_has_one_follow_up_and_a_sentence_without_the_code():
    from apps.operation_analysis.services.analysis_ai_harness import REASON_ACTIONS, notice_for

    assert "prepared" not in REASON_ACTIONS

    for reason, action in REASON_ACTIONS.items():
        assert follow_up_for_reason(reason) == action
        assert action in {"ask_user", "retry", "skip", "stop"}
        notice = notice_for(reason)
        assert notice != reason
        assert f"reason={reason}" not in notice
        assert any("\u4e00" <= char <= "\u9fff" for char in notice)
    record = build_turn_record(
        intent="revise",
        surface="dashboard",
        outcome="refused",
        review="unchecked",
        temperature="unchanged",
        reasons=["dashboard_locked"],
    )
    assert record["entries"] == [{"reason": "dashboard_locked", "action": "stop"}]
    assert record["temperature"] == "unchanged"
    assert "这次没有核对" in record["notice"]
    assert "本轮未改温度" not in record["notice"]
    assert "temperature" not in record["notice"]
    assert "dashboard_locked" not in record["notice"]
    skip_notices = {reason: notice_for(reason) for reason, action in REASON_ACTIONS.items() if action == "skip"}
    assert len(skip_notices) == 33
    assert len(set(skip_notices.values())) == len(skip_notices)
    assert all("请查看跳过原因" not in text for text in skip_notices.values())


@override_settings(CACHES=LOC_MEM)
def test_turn_cache_failure_keeps_the_call_and_omits_the_error_text(monkeypatch, caplog):
    import logging

    secret = "turn-secret-must-stay-out"

    class BrokenCache:
        def get(self, key):
            raise RuntimeError(secret)

        def set(self, key, value, timeout=None):
            raise RuntimeError(secret)

        def add(self, key, value, timeout=None):
            raise RuntimeError(secret)

        def delete(self, key):
            raise RuntimeError(secret)

    monkeypatch.setattr("django.core.cache.cache", BrokenCache())
    record = build_turn_record(intent="revise", surface="dashboard", outcome="applied")
    store_template = "event=analysis_turn_store_failed correlation_id=%s failed_stage=cache error_type=%s"
    with caplog.at_level(logging.WARNING, logger="operation_analysis"):
        remember_analysis_turn("conversation-1", {"user": "alice", "team": 7}, record)
    store_records = [item for item in caplog.records if item.msg == store_template]
    assert len(store_records) == 1
    assert store_records[0].args[1] == "RuntimeError"
    assert store_records[0].levelno == logging.WARNING
    assert store_records[0].exc_info is None
    assert store_records[0].getMessage().startswith("event=analysis_turn_store_failed correlation_id=")
    assert store_records[0].getMessage().endswith("failed_stage=cache error_type=RuntimeError")
    assert secret not in caplog.text
    caplog.clear()
    load_template = "event=analysis_turn_load_failed correlation_id=%s failed_stage=cache error_type=%s"
    with caplog.at_level(logging.WARNING, logger="operation_analysis"):
        assert recall_analysis_turn("conversation-1", {"user": "alice", "team": 7}) is None
    load_records = [item for item in caplog.records if item.msg == load_template]
    assert len(load_records) == 1
    assert load_records[0].args[1] == "RuntimeError"
    assert load_records[0].levelno == logging.WARNING
    assert load_records[0].exc_info is None
    assert load_records[0].getMessage().startswith("event=analysis_turn_load_failed correlation_id=")
    assert load_records[0].getMessage().endswith("failed_stage=cache error_type=RuntimeError")
    assert secret not in caplog.text


@override_settings(CACHES=LOC_MEM)
def test_structured_turn_is_readable_on_the_next_plan():
    from apps.operation_analysis.services.analysis_ai_harness import _prior_analysis_turn_text

    actor = {"user": "alice", "team": 7}
    record = build_turn_record(intent="revise", surface="screen", outcome="partial", reasons=[], skips=[{"reason": "screen-no-groups", "name": "分组"}])
    remember_analysis_turn("conversation-1", actor, record)
    assert recall_analysis_turn("conversation-1", actor)["outcome"] == "partial"
    text = prior_turn_text(recall_analysis_turn("conversation-1", actor))
    assert "screen-no-groups" in text
    config = {"configurable": {"conversation_key": "conversation-1", "caller_identity": {"username": "alice", "team_id": 7}}}
    assert "上一轮结构化结果" in _prior_analysis_turn_text(config)
    assert _prior_analysis_turn_text({"configurable": {"conversation_key": "other", "caller_identity": {"username": "alice", "team_id": 7}}}) == ""


def test_tool_error_does_not_repeat_the_same_notice():
    reason = "这次没有写入画布。本轮没有授权修改画布。不要调用方案工具。"
    hint = "本轮没有授权修改画布。不要调用方案工具。回复只能说明没有写入和原因。"
    merged = merge_analysis_notice(hint, reason)
    assert merged.count("本轮没有授权修改画布。不要调用方案工具。") == 1
    assert merged.count("这次没有写入画布。") == 1


def test_prepared_without_a_page_receipt_is_not_treated_as_applied_or_retried():
    from apps.operation_analysis.services.analysis_ai_harness import REASON_ACTIONS

    record = build_turn_record(intent="revise", surface="dashboard", outcome="prepared", temperature="lowered")
    record["proposalId"] = "p1"
    record["targetId"] = "12"
    absent = prior_turn_text(record, canvas={"dashboardId": "12"}, surface="dashboard")
    assert '"pageReceipt": "absent"' in absent
    assert "applied" not in absent
    assert record["entries"] == []
    assert "prepared" not in REASON_ACTIONS
    applied = prior_turn_text(
        record,
        canvas={"dashboardId": "12", "lastWrite": {"proposalId": "p1", "outcome": "applied"}},
        surface="dashboard",
    )
    assert '"pageReceipt": "applied"' in applied
    assert prior_turn_text(record, canvas={"dashboardId": "99", "lastWrite": {"proposalId": "p1", "outcome": "applied"}}, surface="dashboard") == ""
    screen = build_turn_record(intent="revise", surface="screen", outcome="prepared")
    screen["proposalId"] = "p1"
    screen["targetId"] = "46"
    corrected = prior_turn_text(
        screen,
        canvas={
            "screenId": "46",
            "lastWrite": {
                "proposalId": "p1",
                "outcome": "partial",
                "corrections": [{"i": "host", "field": "valueConfig.appearance.frame", "values": ["panel", "bare"]}],
            },
        },
        surface="screen",
    )
    assert "页面结果和这次提交不一致" in corrected
    assert "host：" in corrected
    assert "panel" in corrected and "bare" in corrected


def test_sampling_lowers_temperature_and_retries_when_the_gateway_rejects_it():
    assert analysis_sampling_plan("gpt-4o", "") == ("lowered", TOOL_SAMPLING_TEMPERATURE)
    assert analysis_sampling_plan("gpt-5", "") == ("unchanged", None)
    assert analysis_sampling_plan("kimi-k2", "moonshot") == ("unchanged", None)

    class Primary:
        async def ainvoke(self, messages, config=None):
            raise RuntimeError("400 invalid temperature is unsupported")

    class Plain:
        def __init__(self):
            self.seen = 0

        async def ainvoke(self, messages, config=None):
            self.seen += 1
            return "kept"

    plain = Plain()
    state = {"temperature": "lowered"}
    result = asyncio.run(ainvoke_with_sampling(Primary(), [], {}, fallback=lambda: plain, state=state))
    assert result == "kept"
    assert plain.seen == 1
    assert state["temperature"] == "unchanged"

    class Quota:
        async def ainvoke(self, messages, config=None):
            raise RuntimeError("quota exceeded")

    state = {"temperature": "lowered"}
    with pytest.raises(RuntimeError, match="quota"):
        asyncio.run(ainvoke_with_sampling(Quota(), [], {}, fallback=lambda: plain, state=state))
    assert state["temperature"] == "lowered"
