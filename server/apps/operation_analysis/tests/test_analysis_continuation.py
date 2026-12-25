import pytest
from django.test import override_settings

from apps.operation_analysis.services.analysis_ai_harness import (
    ToolExecutionPlan,
    ToolExecutionStep,
    begin_analysis_request,
    classify_analysis_turn,
    datasource_task_goal,
    gate_analysis_tool_plan,
    recall_analysis_turn,
    remember_analysis_turn,
    update_analysis_turn,
)
from apps.operation_analysis.services.dashboard_datasource_acquisition import resolve_dashboard_data_origin
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import _bind_saved_origin, _drop_continued_canvas_creates

NAMES = {
    "search_data_sources",
    "prepare_dashboard_proposal",
    "prepare_screen_proposal",
    "request_user_choice",
    "resolve_dashboard_data_origin",
    "describe_datasource_capability",
    "describe_dashboard_capability",
    "describe_screen_capability",
}
GRANT = {"grants": [{"target": "*", "fields": ["*"], "create": True}], "exclude": [], "values": {}, "requirements": []}
ACTOR = {"user": "alice", "team": 7}
LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "analysis-continuation"}}


@pytest.fixture
def actor(authenticated_user):
    authenticated_user.is_superuser = True
    return authenticated_user


def _plan(steps):
    return ToolExecutionPlan(goal="配置", steps=[ToolExecutionStep(objective=objective, tools=tools) for objective, tools in steps])


def _tools(plan):
    return [tool for step in plan.steps for tool in step.tools]


def test_datasource_goals_distinguish_standalone_existing_and_canvas_combo():
    assert datasource_task_goal("只新增一个 MySQL 数据源") == "standalone"
    assert classify_analysis_turn("只新增一个 MySQL 数据源", on_canvas=True) == "add_datasource"
    assert datasource_task_goal("新增一个数据源，并在当前大屏上用它添加一张柱状图") == "create_then_canvas"
    assert classify_analysis_turn("新增一个数据源，并在当前大屏上用它添加一张柱状图", on_canvas=True) != "add_datasource"
    assert datasource_task_goal("用这两条 SQL 新增数据源并生成两个图表") == "create_then_canvas"
    assert classify_analysis_turn("用这两条 SQL 新增数据源并生成两个图表") != "add_datasource"
    assert datasource_task_goal("用已有的主机数据源添加一张柱状图") == "existing"


def test_combo_plan_keeps_origin_and_canvas_prepare():
    message = "新增一个数据源，并在当前大屏上用它添加一张柱状图"
    planned = gate_analysis_tool_plan(
        _plan([("新增", ["resolve_dashboard_data_origin"])]),
        message=message,
        available_names=NAMES,
        screen_canvas=True,
        on_canvas=True,
        max_steps=4,
        canvas={"screenId": "s1", "items": []},
        surface="screen",
    )
    tools = _tools(planned)
    assert "resolve_dashboard_data_origin" in tools
    assert "prepare_screen_proposal" in tools


def test_standalone_plan_does_not_prepare_canvas_even_when_open():
    planned = gate_analysis_tool_plan(
        _plan([("新增", ["resolve_dashboard_data_origin"]), ("写盘", ["prepare_dashboard_proposal"])]),
        message="只新增一个 MySQL 数据源",
        available_names=NAMES,
        screen_canvas=False,
        on_canvas=True,
        max_steps=4,
        canvas={"dashboardId": "7", "widgets": []},
        surface="dashboard",
    )
    tools = _tools(planned)
    assert "prepare_dashboard_proposal" not in tools
    assert "resolve_dashboard_data_origin" in tools


def test_bind_saved_origin_uses_explicit_keys_and_ignores_auto_widget_n():
    saved = {
        "widgets": [
            {"widget_key": "cpu", "widget_key_explicit": True, "dataSource": 11, "chartType": "single"},
            {"widget_key": "mem", "widget_key_explicit": True, "dataSource": 12, "chartType": "single"},
        ]
    }
    proposal = {
        "layout": [
            {"i": "cpu", "valueConfig": {"chartType": "single"}},
            {"i": "mem", "valueConfig": {"chartType": "single"}},
        ]
    }
    bound = _bind_saved_origin(proposal, saved)
    assert [item["valueConfig"]["dataSource"] for item in bound["layout"]] == [11, 12]

    auto = {
        "widgets": [
            {"widget_key": "widget-1", "widget_key_explicit": False, "dataSource": 11, "chartType": "single"},
            {"widget_key": "widget-2", "widget_key_explicit": False, "dataSource": 12, "chartType": "single"},
        ]
    }
    guessed = _bind_saved_origin(
        {"layout": [{"i": "a", "valueConfig": {"chartType": "single"}}, {"i": "b", "valueConfig": {"chartType": "single"}}]},
        auto,
    )
    assert all(item["valueConfig"].get("dataSource") in (None, "") for item in guessed["layout"])

    duplicate = {
        "widgets": [
            {"widget_key": "cpu", "widget_key_explicit": True, "dataSource": 11, "chartType": "single"},
            {"widget_key": "cpu", "widget_key_explicit": True, "dataSource": 12, "chartType": "single"},
        ]
    }
    ambiguous = _bind_saved_origin({"layout": [{"i": "cpu", "valueConfig": {"chartType": "single"}}]}, duplicate)
    assert ambiguous["layout"][0]["valueConfig"].get("dataSource") in (None, "")


def test_reuse_same_explicit_key_can_bind_two_widgets():
    saved = {"widgets": [{"widget_key": "hosts", "widget_key_explicit": True, "dataSource": 21, "chartType": "single"}]}
    bound = _bind_saved_origin(
        {
            "layout": [
                {"i": "hosts", "valueConfig": {"chartType": "single"}},
                {"i": "hosts-copy", "widget_key": "hosts", "valueConfig": {"chartType": "single"}},
            ]
        },
        saved,
    )
    assert [item["valueConfig"]["dataSource"] for item in bound["layout"]] == [21, 21]


def test_continuation_drops_widgets_already_on_the_canvas():
    kept = _drop_continued_canvas_creates(
        {"layout": [{"i": "a", "name": "A"}, {"i": "e", "name": "E"}]},
        {"widgets": [{"i": "a"}, {"i": "b"}, {"i": "c"}, {"i": "d"}]},
        "dashboard",
    )
    assert [item["i"] for item in kept["layout"]] == ["e"]


def test_continuation_keeps_an_authorized_edit_of_an_applied_widget():
    kept = _drop_continued_canvas_creates(
        {"layout": [{"i": "a", "name": "服务器总数"}, {"i": "e", "name": "E"}]},
        {"widgets": [{"i": "a", "name": "主机总数"}]},
        "dashboard",
        {"grants": [{"target": "a", "fields": ["name"]}], "exclude": [], "values": {}, "requirements": []},
    )
    assert [item["i"] for item in kept["layout"]] == ["a", "e"]


def test_continued_request_gets_a_new_proposal_and_keeps_task_seq():
    with override_settings(CACHES=LOCMEM):
        first = begin_analysis_request("conv-continue", ACTOR, token="req-1", continued=False)
        remember_analysis_turn(
            "conv-continue",
            ACTOR,
            {**first, "intent": "build", "awaiting": True, "surface": "dashboard", "targetId": "7", "instruction": "创建五个组件"},
        )
        second = begin_analysis_request("conv-continue", ACTOR, token="req-2", continued=True)
        assert second["taskSeq"] == first["taskSeq"]
        assert second["proposalId"] != first["proposalId"]
        assert second["requestSeq"] == first["requestSeq"] + 1


def test_late_task_cannot_overwrite_the_next_task_cache():
    with override_settings(CACHES={**LOCMEM, "default": {**LOCMEM["default"], "LOCATION": "analysis-continuation-late"}}):
        begin_analysis_request("conv-late", ACTOR, token="a", continued=False)
        remember_analysis_turn("conv-late", ACTOR, {"taskSeq": 1, "requestSeq": 1, "proposalId": "p1", "intent": "build"})
        begin_analysis_request("conv-late", ACTOR, token="b", continued=False)
        current = recall_analysis_turn("conv-late", ACTOR)
        update_analysis_turn("conv-late", ACTOR, lambda _current: {"taskSeq": 1, "requestSeq": 1, "proposalId": "p1", "marker": "late-a"})
        kept = recall_analysis_turn("conv-late", ACTOR)
        assert kept["taskSeq"] == current["taskSeq"]
        assert kept.get("marker") != "late-a"
        assert kept["proposalId"] == current["proposalId"]


@pytest.mark.django_db
def test_origin_ledger_keeps_canvas_goal_across_confirm(actor):
    intent = {
        "source_type": "mysql",
        "address": {"host": "10.8.8.8", "port": 3306, "database": "ops"},
        "username": "reader",
        "password": "plain-secret-9f3a",
        "queries": [
            {"widget_key": "cpu", "sql": "SELECT cpu FROM host", "chart_type": "single", "fields": ["cpu"]},
            {"widget_key": "mem", "sql": "SELECT mem FROM host", "chart_type": "single", "fields": ["mem"]},
        ],
    }
    utterance = "用这两条 SQL 新增数据源并生成两个图表"
    offered = resolve_dashboard_data_origin(utterance=utterance, intent=intent, ledger="", actor=actor, team_id=1, group_ids=[1])
    assert offered.get("goal") == "create_then_canvas"
    agreed = offered
    if offered["action"] == "offer":
        agreed = resolve_dashboard_data_origin(utterance="新增", intent=intent, ledger=offered["ledger"], actor=actor, team_id=1, group_ids=[1])
    if agreed["action"] == "ask":
        agreed = resolve_dashboard_data_origin(utterance=utterance, intent=intent, ledger=agreed["ledger"], actor=actor, team_id=1, group_ids=[1])
    assert agreed["action"] == "confirm", agreed
    assert agreed.get("goal") == "create_then_canvas"
    saved = resolve_dashboard_data_origin(utterance="确认", intent=intent, ledger=agreed["ledger"], actor=actor, team_id=1, group_ids=[1])
    assert saved["action"] == "saved", saved
    assert saved.get("goal") == "create_then_canvas"
    assert {item["widget_key"] for item in saved["widgets"]} == {"cpu", "mem"}
    assert saved["widgets"][0]["dataSource"] != saved["widgets"][1]["dataSource"]
    assert "画布草稿尚未保存" in saved["message"]
    again = resolve_dashboard_data_origin(utterance="确认", intent=intent, ledger=saved["ledger"], actor=actor, team_id=1, group_ids=[1])
    assert again["action"] != "saved" or again.get("sources") == saved.get("sources")


@pytest.mark.django_db
def test_standalone_origin_records_goal_without_canvas_write(actor):
    intent = {
        "source_type": "mysql",
        "address": {"host": "10.8.8.9", "port": 3306, "database": "ops"},
        "username": "reader",
        "password": "plain-secret-9f3a",
        "queries": [{"widget_key": "cpu", "sql": "SELECT cpu FROM host", "chart_type": "single", "fields": ["cpu"]}],
    }
    offered = resolve_dashboard_data_origin(
        utterance="只新增一个 MySQL 数据源",
        intent=intent,
        ledger="",
        actor=actor,
        team_id=1,
        group_ids=[1],
        canvas_id="7",
        surface="dashboard",
    )
    assert offered.get("goal") == "standalone"
    planned = gate_analysis_tool_plan(
        _plan([("新增", ["resolve_dashboard_data_origin"]), ("写盘", ["prepare_dashboard_proposal"])]),
        message="只新增一个 MySQL 数据源",
        available_names=NAMES,
        screen_canvas=False,
        on_canvas=True,
        max_steps=4,
        canvas={"dashboardId": "7", "widgets": []},
        surface="dashboard",
    )
    assert "prepare_dashboard_proposal" not in _tools(planned)


def test_saved_origin_does_not_bind_after_canvas_switch(monkeypatch):
    captured = {}

    def fake(method, **kwargs):
        captured["proposal"] = kwargs["proposal"]
        return {"ok": True, "proposal": kwargs["proposal"]}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake)
    canvas = {
        "dashboardId": "8",
        "mode": "edit",
        "widgets": [],
        "canvasRevision": 1,
        "sessionEpoch": "e1",
        "requestTurn": 1,
    }
    config = {
        "configurable": {
            "conversation_key": "conv-switch",
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": "用这个数据源加一张图",
            "extra_config": {"dashboard_canvas": canvas},
            "analysis_write_grant": GRANT,
            "_dashboard_origin_turn_result": {
                "action": "saved",
                "canvasId": "7",
                "widgets": [{"widget_key": "cpu", "widget_key_explicit": True, "dataSource": 11, "chartType": "single"}],
            },
        }
    }
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    prepare_dashboard_proposal.func(
        {"schemaVersion": "1.0", "layout": [{"i": "cpu", "name": "CPU", "valueConfig": {"chartType": "single"}}]},
        "current",
        config,
    )
    layout = (captured.get("proposal") or {}).get("layout") or []
    assert not layout or layout[0].get("valueConfig", {}).get("dataSource") != 11
