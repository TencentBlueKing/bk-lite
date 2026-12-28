"""第三批审查反例：数据源任务目标、保存后画布动作。"""

from apps.operation_analysis.services.analysis_ai_harness import ToolExecutionPlan, ToolExecutionStep, gate_analysis_tool_plan
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import origin_turn_plan_tools, prepare_dashboard_proposal

GRANT = {"grants": [{"target": "*", "fields": ["*"], "create": True}], "exclude": [], "values": {}, "requirements": []}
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


def _plan(tools):
    return ToolExecutionPlan(goal="配置", steps=[ToolExecutionStep(objective="配置", tools=tools)])


def _tools(plan):
    return [tool for step in plan.steps for tool in step.tools]


def test_standalone_saved_origin_does_not_plan_or_apply_a_canvas_write(monkeypatch):
    captured = {}

    def fake(method, **kwargs):
        captured["proposal"] = kwargs.get("proposal")
        return {"ok": True, "proposal": kwargs.get("proposal")}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake)
    planned = gate_analysis_tool_plan(
        _plan(["resolve_dashboard_data_origin"]),
        message="只新增一个 MySQL 数据源",
        available_names=NAMES,
        screen_canvas=False,
        on_canvas=True,
        max_steps=4,
        canvas={"dashboardId": "7", "widgets": []},
        surface="dashboard",
    )
    saved_plan = origin_turn_plan_tools(
        [["resolve_dashboard_data_origin"]],
        "saved",
        prepare_tool="prepare_dashboard_proposal",
        goal="standalone",
    )
    config = {
        "configurable": {
            "conversation_key": "conv-standalone",
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": "确认",
            "extra_config": {
                "dashboard_canvas": {"dashboardId": "7", "mode": "edit", "widgets": [], "canvasRevision": 1, "sessionEpoch": "e1", "requestTurn": 1}
            },
            "analysis_write_grant": GRANT,
            "_dashboard_origin_turn_result": {
                "action": "saved",
                "goal": "standalone",
                "canvasId": "7",
                "widgets": [{"widget_key": "cpu", "widget_key_explicit": True, "dataSource": 11, "chartType": "single"}],
            },
        }
    }
    result = prepare_dashboard_proposal.func(
        {"schemaVersion": "1.0", "layout": [{"i": "cpu", "name": "CPU", "valueConfig": {"chartType": "single", "dataSource": 11}}]},
        "current",
        config,
    )
    assert "prepare_dashboard_proposal" not in _tools(planned)
    assert all("prepare_dashboard_proposal" not in step for step in saved_plan)
    assert "pageAction" not in (result.get("data") or {})
    assert captured.get("proposal") is None


def test_screen_combo_saved_origin_keeps_the_screen_prepare_tool():
    planned = origin_turn_plan_tools(
        [["resolve_dashboard_data_origin"]],
        "saved",
        prepare_tool="prepare_screen_proposal",
    )
    tools = [tool for step in planned for tool in step]
    assert "prepare_screen_proposal" in tools
    assert "prepare_dashboard_proposal" not in tools


def test_saved_origin_on_another_canvas_does_not_write(monkeypatch):
    captured = {}

    def fake(method, **kwargs):
        captured["called"] = True
        return {"ok": True, "proposal": kwargs.get("proposal")}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake)
    config = {
        "configurable": {
            "conversation_key": "conv-canvas-switch",
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": "确认",
            "extra_config": {
                "dashboard_canvas": {"dashboardId": "7", "mode": "edit", "widgets": [], "canvasRevision": 1, "sessionEpoch": "e1", "requestTurn": 1}
            },
            "analysis_write_grant": GRANT,
            "_dashboard_origin_turn_result": {
                "action": "saved",
                "goal": "create_then_canvas",
                "canvasId": "9",
                "widgets": [{"widget_key": "cpu", "widget_key_explicit": True, "dataSource": 11, "chartType": "single"}],
            },
        }
    }
    result = prepare_dashboard_proposal.func(
        {"schemaVersion": "1.0", "layout": [{"i": "cpu", "name": "CPU", "valueConfig": {"chartType": "single"}}]},
        "current",
        config,
    )
    layout = ((result.get("data") or {}).get("pageAction") or {}).get("value", {}).get("proposal", {}).get("layout") or []
    bound = [item.get("valueConfig", {}).get("dataSource") for item in layout]
    assert 11 not in bound


def test_partial_receipt_matches_object_applied_ids():
    from apps.operation_analysis.services.analysis_ai_harness import _confirmed_candidate

    candidate = [{"i": "cpu", "name": "CPU"}, {"i": "mem", "name": "内存"}]
    receipt = {
        "proposalId": "p1",
        "outcome": "partial",
        "appliedIds": [{"submittedId": "cpu", "appliedId": "generated-1"}],
    }
    kept = _confirmed_candidate(candidate, receipt, True)
    assert [item["i"] for item in kept] == ["cpu"]


def test_two_sql_queries_bind_to_their_widget_keys():
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import _bind_saved_origin

    saved = {
        "widgets": [
            {"widget_key": "cpu", "widget_key_explicit": True, "dataSource": 11, "chartType": "bar"},
            {"widget_key": "mem", "widget_key_explicit": True, "dataSource": 12, "chartType": "bar"},
        ]
    }
    bound = _bind_saved_origin(
        {"layout": [{"i": "cpu", "valueConfig": {"chartType": "bar"}}, {"i": "mem", "valueConfig": {"chartType": "bar"}}]},
        saved,
    )
    assert [item["valueConfig"]["dataSource"] for item in bound["layout"]] == [11, 12]
    guessed = _bind_saved_origin(
        {"layout": [{"i": "cpu", "valueConfig": {"chartType": "bar", "dataSource": 99}}]},
        {"widgets": [{"widget_key": "", "widget_key_explicit": False, "dataSource": 11}]},
    )
    assert guessed["layout"][0]["valueConfig"].get("dataSource") in (None, "")
    duplicate = _bind_saved_origin(
        {"layout": [{"i": "cpu", "valueConfig": {"chartType": "bar", "dataSource": 99}}]},
        {
            "widgets": [
                {"widget_key": "cpu", "widget_key_explicit": True, "dataSource": 11},
                {"widget_key": "cpu", "widget_key_explicit": True, "dataSource": 12},
            ]
        },
    )
    assert duplicate["layout"][0]["valueConfig"].get("dataSource") in (None, "")
    overwritten = _bind_saved_origin(
        {"layout": [{"i": "cpu", "valueConfig": {"chartType": "bar", "dataSource": 99}}]},
        {"widgets": [{"widget_key": "cpu", "widget_key_explicit": True, "dataSource": 11}]},
    )
    assert overwritten["layout"][0]["valueConfig"].get("dataSource") == 11


def test_next_turn_reads_only_the_matching_page_receipt():
    from apps.operation_analysis.services.analysis_ai_harness import prior_turn_text

    record = {"intent": "build", "surface": "dashboard", "outcome": "prepared", "proposalId": "p2", "targetId": "7", "instruction": "搭建"}
    matched = prior_turn_text(
        record,
        canvas={
            "dashboardId": "7",
            "lastWrite": {"proposalId": "p2", "outcome": "partial", "appliedIds": [{"submittedId": "cpu", "appliedId": "generated-1"}]},
        },
        surface="dashboard",
    )
    mismatched = prior_turn_text(
        record,
        canvas={"dashboardId": "7", "lastWrite": {"proposalId": "p1", "outcome": "applied"}},
        surface="dashboard",
    )
    absent = prior_turn_text(record, canvas={"dashboardId": "7"}, surface="dashboard")
    assert '"pageReceipt": "partial"' in matched
    assert '"pageReceipt": "absent"' in mismatched
    assert '"pageReceipt": "absent"' in absent
    assert '"outcome": "applied"' not in mismatched
