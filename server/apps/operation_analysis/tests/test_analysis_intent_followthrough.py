"""意图、续接、参数、检索和部分完成的行为回归。

这些断言看最终授权和画布增量，不要求固定的工具顺序或逐字相同的方案。
"""

import json
from pathlib import Path

from apps.operation_analysis.services.analysis_ai_harness import (
    ToolExecutionPlan,
    ToolExecutionStep,
    classify_analysis_turn,
    gate_analysis_tool_plan,
    resolve_analysis_turn,
    review_analysis_requirements,
)
from apps.operation_analysis.services.analysis_write_grant import apply_write_grant
from apps.operation_analysis.services.dashboard_proposal_service import brief_from_source, prepare_dashboard_proposal, search_briefs
from apps.operation_analysis.services.screen_proposal_service import prepare_screen_proposal

NAMES = {"search_data_sources", "prepare_dashboard_proposal", "prepare_screen_proposal", "request_user_choice", "resolve_dashboard_data_origin"}
CMDB = "帮我做一个 CMDB 资源概览，展示主机总数、资源类型分布、各业务资源数量和近一个月资源增长趋势"
SOURCE_API = Path(__file__).resolve().parents[1] / "support-files" / "source_api.json"


def _plan(steps):
    return ToolExecutionPlan(goal="配置", steps=[ToolExecutionStep(objective=objective, tools=tools) for objective, tools in steps])


def _tools(plan):
    return [list(step.tools) for step in plan.steps]


def _gate(message, steps, *, screen=False, prior=None, canvas=None):
    return gate_analysis_tool_plan(
        _plan(steps),
        message=message,
        available_names=NAMES,
        screen_canvas=screen,
        on_canvas=screen or canvas is not None,
        max_steps=4,
        prior=prior,
        canvas=canvas,
        surface="screen" if screen else "dashboard",
    )


def test_cmdb_overview_enters_configuration_without_handing_metrics_back():
    canvas = {"screenId": "s1", "items": []}
    assert classify_analysis_turn(CMDB, on_canvas=True) == "build"
    planned = _gate(CMDB, [("检索", ["search_data_sources"]), ("追问", ["request_user_choice"])], screen=True, canvas=canvas)
    assert _tools(planned) == [["search_data_sources"], ["prepare_screen_proposal"]]
    overview = _gate("帮我做一个 CMDB 资源概览", [("检索", ["search_data_sources"]), ("追问", ["request_user_choice"])], screen=True, canvas=canvas)
    assert "prepare_screen_proposal" in _tools(overview)[-1]
    assert "request_user_choice" not in [tool for step in _tools(overview) for tool in step]
    assert classify_analysis_turn("这种概览怎么做") == "read_only"
    assert _tools(_gate("停止", [("套用", ["prepare_screen_proposal"])], screen=True, canvas=canvas)) == []


def test_redesign_is_authorized_and_a_mixed_task_is_not_hijacked():
    redesign = _gate(
        "帮我重新设计一下这个大屏，让它更适合领导汇报",
        [("追问", ["request_user_choice"])],
        screen=True,
        canvas={"screenId": "s1", "items": [{"id": "a"}]},
    )
    assert _tools(redesign) == [["prepare_screen_proposal"]]
    logs = _gate("看看这个 pod 为什么重启", [("查日志", ["search_logs"])])
    assert _tools(logs) == [["search_logs"]]


def test_choice_continuation_keeps_the_original_task_and_a_correction_wins():
    prior = {"intent": "build", "instruction": "给我加一个展示告警数量的组件", "awaiting": True, "surface": "dashboard", "targetId": "7"}
    canvas = {"dashboardId": "7", "widgets": []}
    resolved = resolve_analysis_turn("当前未恢复的", prior=prior, canvas=canvas, surface="dashboard")
    assert resolved["continued"] is True
    assert resolved["intent"] == "build"
    assert "告警数量" in resolved["instruction"]
    assert resolved["instruction"].endswith("当前未恢复的")
    corrected = resolve_analysis_turn("改成已恢复的", prior={**prior, "instruction": resolved["instruction"]}, canvas=canvas, surface="dashboard")
    assert corrected["instruction"].endswith("已恢复的")
    switched = resolve_analysis_turn("当前未恢复的", prior=prior, canvas={"dashboardId": "8", "widgets": []}, surface="dashboard")
    assert switched["continued"] is False
    long_reply = "把刚才那个组件的统计口径改成当前未恢复，并且范围限定为生产环境主机，时间范围继续沿用原来的最近一天，分组也保持现在这样"
    assert len(long_reply) > 48
    continued = resolve_analysis_turn(long_reply, prior=prior, canvas=canvas, surface="dashboard")
    assert continued["continued"] is True
    assert continued["instruction"].endswith(long_reply)
    unrelated = "监控中心最近有没有新的告警策略上线，我想了解一下平台本身的功能变化，顺便把值班安排和发布窗口也发我一份"
    assert len(unrelated) > 48
    aside = resolve_analysis_turn(unrelated, prior=prior, canvas=canvas, surface="dashboard")
    assert aside["continued"] is False
    assert aside["instruction"] == unrelated
    assert classify_analysis_turn("停止") == "read_only"


def test_awaiting_none_continues_only_when_the_reply_answers_the_open_task():
    prior = {"intent": "build", "instruction": "给我加一个展示告警数量的组件", "awaiting": True, "surface": "dashboard", "targetId": "7"}
    canvas = {"dashboardId": "7", "widgets": []}
    unrelated = (
        "平台最近上线了新的告警策略，值班表也更新了，把整理好的清单留在监控中心首页即可",
        "下周值班由谁负责，把完整名单整理出来放到共享目录",
        "帮我看看下周谁值班",
    )
    for message in unrelated:
        assert classify_analysis_turn(message, on_canvas=True) == "none"
        aside = resolve_analysis_turn(message, prior=prior, canvas=canvas, surface="dashboard", on_canvas=True)
        assert aside["continued"] is False, message
        assert aside["instruction"] == message
    polite = "请问统计口径用当前未恢复的，范围还是生产环境主机"
    assert classify_analysis_turn(polite, on_canvas=True) == "none"
    answered = resolve_analysis_turn(polite, prior=prior, canvas=canvas, surface="dashboard", on_canvas=True, reply="none")
    assert answered["continued"] is True
    assert answered["instruction"].endswith(polite)
    long_none = "统计口径用当前未恢复的，范围还是生产环境主机，时间还是最近一天，字段还是告警数量"
    assert len(long_none) > 24
    assert classify_analysis_turn(long_none, on_canvas=True) == "none"
    supplemented = resolve_analysis_turn(long_none, prior=prior, canvas=canvas, surface="dashboard", on_canvas=True)
    assert supplemented["continued"] is True
    assert supplemented["instruction"].endswith(long_none)


def test_position_growth_background_and_explicit_coordinates():
    screen = {"screenId": "s1", "items": [{"id": "pie", "name": "资源类型分布", "chartType": "pie", "h": 200, "w": 300}]}
    grant = {"grants": [{"target": "pie", "fields": ["chartType", "x", "h"]}], "exclude": [], "values": {}, "requirements": []}
    both = apply_write_grant(
        {"schemaVersion": "1.0", "items": [{"id": "pie", "chartType": "bar", "x": 1400}]},
        grant,
        surface="screen",
        canvas=screen,
        utterance="把资源类型分布改成柱状图，再把它放到右边",
    )
    assert both["items"] == [{"id": "pie", "chartType": "bar", "x": 1400}]
    grown = apply_write_grant(
        {"schemaVersion": "1.0", "items": [{"id": "pie", "h": 280}]},
        {"grants": [{"target": "pie", "fields": ["h"]}], "exclude": [], "values": {"pie": {"h": {"compare": "gt"}}}, "requirements": []},
        surface="screen",
        canvas={**screen, "selectedId": "pie"},
        utterance="再大一点",
    )
    assert grown["items"] == [{"id": "pie", "h": 280}]
    same_size = apply_write_grant(
        {"schemaVersion": "1.0", "items": [{"id": "pie", "h": 200}]},
        {"grants": [{"target": "pie", "fields": ["h"]}], "exclude": [], "values": {"pie": {"h": {"compare": "gt"}}}, "requirements": []},
        surface="screen",
        canvas={**screen, "selectedId": "pie"},
        utterance="再大一点",
    )
    assert same_size["items"] == []
    background = apply_write_grant(
        {"schemaVersion": "1.0", "items": [{"id": "new", "chartType": "line"}], "viewport": {"background": {"type": "preset"}}},
        {"grants": [{"target": "*", "fields": ["viewport"]}], "exclude": [], "values": {}, "requirements": []},
        surface="screen",
        canvas={"screenId": "s1", "items": []},
        utterance="只改背景",
    )
    assert background.get("viewport") == {"background": {"type": "preset"}}
    assert background["items"] == []
    pinned = apply_write_grant(
        {"schemaVersion": "1.0", "items": [{"id": "pie", "x": 1200}]},
        {"grants": [{"target": "pie", "fields": ["x"]}], "exclude": [], "values": {"pie": {"x": 1200}}, "requirements": []},
        surface="screen",
        canvas=screen,
        utterance="横坐标为 1200",
    )
    assert pinned["items"] == [{"id": "pie", "x": 1200}]
    replaced = apply_write_grant(
        {"schemaVersion": "1.0", "items": [{"id": "pie", "x": 48}]},
        {"grants": [{"target": "pie", "fields": ["x"]}], "exclude": [], "values": {"pie": {"x": 1200}}, "requirements": []},
        surface="screen",
        canvas=screen,
        utterance="横坐标为 1200",
    )
    assert replaced["items"] == []


def test_two_same_names_ask_only_for_the_target():
    canvas = {"widgets": [{"i": "a", "name": "CPU"}, {"i": "b", "name": "CPU"}]}
    missed = apply_write_grant(
        {"schemaVersion": "1.0", "layout": [{"i": "a", "valueConfig": {"chartType": "bar"}}]},
        {"grants": [{"target": "CPU", "fields": ["chartType"]}], "exclude": [], "values": {}, "requirements": []},
        surface="dashboard",
        canvas=canvas,
        utterance="改成柱状图",
    )
    assert missed["layout"] == []
    selected = apply_write_grant(
        {"schemaVersion": "1.0", "layout": [{"i": "b", "valueConfig": {"chartType": "bar"}}]},
        {"grants": [{"target": "b", "fields": ["chartType"]}], "exclude": [], "values": {}, "requirements": []},
        surface="dashboard",
        canvas={**canvas, "selectedId": "b"},
        utterance="改成柱状图",
    )
    assert selected["layout"][0]["valueConfig"]["chartType"] == "bar"


def _status_brief(*, default="active"):
    param = {
        "name": "status",
        "alias_name": "状态",
        "required": True,
        "filterType": "params",
        "inputConfig": {
            "control": "select",
            "optionsSource": {
                "type": "static",
                "staticItems": [{"label": "启用", "value": "active"}, {"label": "停用", "value": "inactive"}],
            },
        },
    }
    if default is not None:
        param["default"] = default
    return brief_from_source(
        {
            "id": 11,
            "name": "告警分布",
            "chart_type": ["single", "bar", "pie"],
            "field_schema": [
                {"key": "status", "title": "状态", "value_type": "string"},
                {"key": "total", "title": "数量", "value_type": "number"},
            ],
            "params": [param],
        }
    )


def _screen_status(utterance):
    return prepare_screen_proposal(
        {
            "schemaVersion": "1.0",
            "items": [
                {
                    "id": "alert",
                    "title": "告警分布",
                    "chartType": "bar",
                    "valueConfig": {"chartType": "bar", "dataSource": 11, "dimensionField": "status", "valueField": "total"},
                }
            ],
        },
        [_status_brief()],
        canvas={"screenId": "s1", "mode": "edit", "items": []},
        utterance=utterance,
    )


def _param_map(config):
    return {item["name"]: item.get("value") for item in config.get("dataSourceParams") or [] if isinstance(item, dict)}


def test_screen_and_dashboard_keep_named_param_values():
    for surface in ("screen", "dashboard"):
        if surface == "screen":
            prepared = _screen_status("看停用的")
            config = prepared["proposal"]["items"][0]["valueConfig"]
        else:
            prepared = prepare_dashboard_proposal(
                {
                    "schemaVersion": "1.0",
                    "layout": [
                        {
                            "i": "alert",
                            "name": "告警分布",
                            "valueConfig": {
                                "chartType": "bar",
                                "dataSource": 11,
                                "dimensionField": "status",
                                "valueField": "total",
                                "dataSourceParams": [{"name": "status", "value": "active"}],
                            },
                        }
                    ],
                },
                [_status_brief()],
                utterance="看停用的",
            )
            config = prepared["proposal"]["layout"][0]["valueConfig"]
        assert prepared["ok"] is True
        assert _param_map(config)["status"] == "inactive"


def _alarm_brief():
    def static_param(name, alias, items):
        return {
            "name": name,
            "alias_name": alias,
            "required": True,
            "filterType": "params",
            "inputConfig": {"control": "select", "optionsSource": {"type": "static", "staticItems": items}},
        }

    return brief_from_source(
        {
            "id": 178,
            "name": "告警中心分布",
            "chart_type": ["bar"],
            "field_schema": [{"key": "name", "title": "名称"}, {"key": "count", "title": "数量", "value_type": "number"}],
            "params": [
                static_param("group_by", "分组", [{"label": "状态", "value": "status"}, {"label": "级别", "value": "level"}]),
                static_param("time_field", "时间字段", [{"label": "创建时间", "value": "created_at"}, {"label": "更新时间", "value": "updated_at"}]),
                {"name": "time_range", "alias_name": "时间范围", "type": "timeRange", "required": True, "filterType": "params"},
            ],
        }
    )


def _alarm_config(params=None):
    config = {"chartType": "bar", "dataSource": 178, "dimensionField": "name", "valueField": "count"}
    if params is not None:
        config["dataSourceParams"] = params
    return config


def test_named_thirty_days_wins_when_the_model_omits_or_misstates_it():
    utterance = "按状态分组，用创建时间，最近30天"
    variants = (
        None,
        [{"name": "time_range", "value": 10080}],
        [{"name": "group_by", "value": "status"}, {"name": "time_field", "value": "created_at"}, {"name": "time_range", "value": 43200}],
    )
    for params in variants:
        screen = prepare_screen_proposal(
            {"schemaVersion": "1.0", "items": [{"id": "alarm", "title": "告警分布", "chartType": "bar", "valueConfig": _alarm_config(params)}]},
            [_alarm_brief()],
            canvas={"screenId": "s1", "mode": "edit", "items": []},
            utterance=utterance,
        )
        dashboard = prepare_dashboard_proposal(
            {"schemaVersion": "1.0", "layout": [{"i": "alarm", "name": "告警分布", "valueConfig": _alarm_config(params)}]},
            [_alarm_brief()],
            utterance=utterance,
        )
        assert screen["ok"] is True and dashboard["ok"] is True
        for config in (
            screen["proposal"]["items"][0]["valueConfig"],
            dashboard["proposal"]["layout"][0]["valueConfig"],
        ):
            written = _param_map(config)
            assert written["group_by"] == "status"
            assert written["time_field"] == "created_at"
            assert written["time_range"] == 43200


def _cmdb_count_brief():
    raw = next(item for item in json.loads(SOURCE_API.read_text(encoding="utf-8")) if item.get("name") == "CMDB 实例数值")
    brief = brief_from_source({**raw, "id": 501, "tags": list(raw.get("tag") or [])})
    assert brief is not None
    model = next(item for item in brief["params"] if item["name"] == "model_id")
    assert model["required"] is True
    assert model["inputConfig"]["optionsSource"]["queryParams"]["classification_id"]["ref"] == "classification_id"
    return brief


def _cmdb_rows(calls):
    def option_rows(_source_id, source_ref, query):
        calls.append((source_ref, dict(query)))
        value = source_ref.get("value") if isinstance(source_ref, dict) else ""
        if "classification" in str(value):
            return [
                {"classification_id": "biz", "classification_name": "业务"},
                {"classification_id": "host_set", "classification_name": "主机管理"},
            ]
        return [
            {"model_id": "bk_host", "model_name": "主机"},
            {"model_id": "bk_switch", "model_name": "交换机"},
        ]

    return option_rows


def _cmdb_widget(surface, params):
    config = {"chartType": "single", "dataSource": 501, "selectedFields": ["value"], "dataSourceParams": params}
    if surface == "screen":
        return {"id": "hosts", "title": "主机总数", "chartType": "single", "valueConfig": config}
    return {"i": "hosts", "name": "主机总数", "valueConfig": config}


def _prepare_cmdb(surface, params, utterance, option_rows):
    widget = _cmdb_widget(surface, params)
    if surface == "screen":
        return prepare_screen_proposal(
            {"schemaVersion": "1.0", "items": [widget]},
            [_cmdb_count_brief()],
            canvas={"screenId": "s1", "mode": "edit", "items": []},
            utterance=utterance,
            option_rows=option_rows,
        )
    return prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [widget]},
        [_cmdb_count_brief()],
        utterance=utterance,
        option_rows=option_rows,
    )


def _written_model(surface, prepared):
    if surface == "screen":
        config = prepared["proposal"]["items"][0]["valueConfig"]
    else:
        config = prepared["proposal"]["layout"][0]["valueConfig"]
    return _param_map(config)


def test_cmdb_instance_count_resolves_host_and_refuses_unknown_values():
    utterance = "模型分类用主机管理，模型是主机"
    for surface in ("screen", "dashboard"):
        calls = []
        prepared = _prepare_cmdb(surface, [{"name": "model_id", "value": "主机"}], utterance, _cmdb_rows(calls))
        assert prepared["ok"] is True
        written = _written_model(surface, prepared)
        assert written["classification_id"] == "host_set"
        assert written["model_id"] == "bk_host"
        assert any("classification" in str(ref) for ref, _query in calls)
        assert any(query.get("classification_id") == "host_set" for _ref, query in calls)

        calls.clear()
        missing = _prepare_cmdb(surface, [{"name": "model_id", "value": "主机"}], "看一下主机数量", _cmdb_rows(calls))
        pending = missing["pending"] if surface == "dashboard" else missing["skipped"][0]["pending"]
        if surface == "screen":
            assert missing["proposal"]["items"] == []
        else:
            assert missing["ok"] is False
        assert pending[0]["missingUpstream"] == "classification_id"
        assert all(query.get("classification_id") in (None, "") for _ref, query in calls)

        foreign = _prepare_cmdb(
            surface,
            [{"name": "classification_id", "value": "host_set"}, {"name": "model_id", "value": "飞船"}],
            "模型是飞船",
            _cmdb_rows([]),
        )
        foreign_pending = foreign["pending"] if surface == "dashboard" else foreign["skipped"][0]["pending"]
        if surface == "screen":
            assert foreign["proposal"]["items"] == []
        else:
            assert foreign["ok"] is False
            assert "proposal" not in foreign
        assert foreign_pending[0]["choices"] == [{"label": "主机", "value": "bk_host"}, {"label": "交换机", "value": "bk_switch"}]


def _five_widgets(surface, *, fill_last=False):
    names = ("主机总数", "证书到期数", "链路清单", "机柜数量", "资源类型分布")
    charts = ("single", "single", "single", "single", "pie")
    widgets = []
    for index, (name, chart) in enumerate(zip(names, charts)):
        config = {"chartType": chart, "dataSource": 11}
        if chart == "pie":
            config["dimensionField"] = "status"
            config["valueField"] = "total"
        else:
            config["selectedFields"] = ["total"]
            config["dataSourceParams"] = [{"name": "status", "value": "active"}]
        if fill_last and index == 4:
            config["dataSourceParams"] = [{"name": "status", "value": "inactive"}]
        if surface == "screen":
            widgets.append({"id": f"again-{index}" if fill_last else f"w-{index}", "title": name, "chartType": chart, "valueConfig": config})
        else:
            widgets.append({"i": f"again-{index}" if fill_last else f"w-{index}", "name": name, "valueConfig": config})
    return widgets


def test_follow_up_completes_only_the_missing_widget():
    first_utterance = "展示主机总数、证书到期数、链路清单、机柜数量和资源类型分布"
    follow = f"{first_utterance}\n状态用停用"
    for surface in ("screen", "dashboard"):
        if surface == "screen":
            first = prepare_screen_proposal(
                {"schemaVersion": "1.0", "items": _five_widgets("screen")},
                [_status_brief(default=None)],
                canvas={"screenId": "s1", "mode": "edit", "items": []},
                utterance=first_utterance,
            )
            titles = [item.get("title") for item in first["proposal"]["items"]]
            gap = first["skipped"][0]
        else:
            first = prepare_dashboard_proposal(
                {"schemaVersion": "1.0", "layout": _five_widgets("dashboard")},
                [_status_brief(default=None)],
                utterance=first_utterance,
            )
            titles = [item.get("name") for item in first["proposal"]["layout"]]
            gap = first["skipped"][0]
        assert first["ok"] is True
        assert titles == ["主机总数", "证书到期数", "链路清单", "机柜数量"]
        assert gap["reason"] == "param-required"
        assert "status" in gap["missing"]
        assert {"label": "停用", "value": "inactive"} in gap["choices"]
        if surface == "screen":
            canvas_items = [{"id": item["id"], "title": item["title"], "kind": "widget"} for item in first["proposal"]["items"]]
            second = prepare_screen_proposal(
                {"schemaVersion": "1.0", "items": _five_widgets("screen", fill_last=True)},
                [_status_brief(default=None)],
                canvas={"screenId": "s1", "mode": "edit", "items": canvas_items},
                utterance=follow,
            )
            assert second["ok"] is True
            assert [item.get("title") for item in second["proposal"]["items"]] == ["资源类型分布"]
            assert _param_map(second["proposal"]["items"][0]["valueConfig"])["status"] == "inactive"
            assert sorted(item["reason"] for item in second["skipped"]) == ["duplicate-widget"] * 4
            continue
        stored = {item["i"] for item in first["proposal"]["layout"]}
        canvas = {"dashboardId": "7", "widgets": [{"i": item["i"], "name": item["name"]} for item in first["proposal"]["layout"]]}
        second = prepare_dashboard_proposal(
            {"schemaVersion": "1.0", "layout": _five_widgets("dashboard", fill_last=True)},
            [_status_brief(default=None)],
            canvas=canvas,
            utterance=follow,
        )
        assert second["ok"] is True
        layout = second["proposal"]["layout"]
        fresh = [item for item in layout if item.get("i") not in stored]
        assert [item.get("name") for item in fresh] == ["资源类型分布"]
        assert _param_map(fresh[0]["valueConfig"])["status"] == "inactive"
        assert {item.get("i") for item in layout if item.get("name") != "资源类型分布"} == stored


def test_offline_replay_keeps_meaning_outside_the_sample_domain():
    canvas = {"screenId": "s1", "items": []}
    paraphrases = (
        CMDB,
        "请帮我在这张空白大屏上配置 CMDB 资源概览，要主机总数、资源类型分布、各业务资源数量和近一个月资源增长趋势",
        "做一份资源概览大屏：主机总数、按类型的分布、每个业务的资源数量、最近一个月的增长趋势",
    )
    for text in paraphrases:
        planned = _gate(text, [("检索", ["search_data_sources"]), ("追问", ["request_user_choice"])], screen=True, canvas=canvas)
        tools = [tool for step in _tools(planned) for tool in step]
        assert tools[0] == "search_data_sources"
        assert "prepare_screen_proposal" in tools
        assert "request_user_choice" not in tools
    certificate = "帮我做一个证书到期概览，展示即将到期的证书数量和按颁发机构的分布"
    planned = _gate(certificate, [("检索", ["search_data_sources"]), ("追问", ["request_user_choice"])], screen=True, canvas=canvas)
    assert "prepare_screen_proposal" in [tool for step in _tools(planned) for tool in step]
    assert classify_analysis_turn("这种证书概览怎么做") == "read_only"
    count = _brief(40, "证书库存计数", "留空时是证书计数", ["single"], ["certificate"])
    cost = _brief(2, "证书费用分布", "按费用统计证书成本金额分布", ["pie"], ["certificate"])
    ranked = search_briefs([{"text": "即将到期的证书数量", "domain": "certificate"}], [cost, count])
    assert ranked[0]["name"] == "证书库存计数"
    assert search_briefs([{"text": "交换机端口光功率", "domain": "network"}], [cost, count]) == []


def test_partial_success_keeps_the_valid_widgets_and_names_the_gap():
    ready = {
        "i": "ready",
        "name": "主机总数",
        "valueConfig": {
            "chartType": "single",
            "dataSource": 11,
            "selectedFields": ["total"],
            "dataSourceParams": [{"name": "status", "value": "inactive"}],
        },
    }
    missing = {
        "i": "later",
        "name": "资源类型分布",
        "valueConfig": {"chartType": "pie", "dataSource": 11, "dimensionField": "status", "valueField": "total"},
    }
    prepared = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [ready, missing]},
        [_status_brief(default=None)],
        utterance="展示主机总数和资源类型分布",
    )
    assert prepared["ok"] is True
    names = [item.get("name") for item in prepared["proposal"]["layout"]]
    assert names == ["主机总数"]
    skipped = prepared["skipped"]
    assert skipped[0]["reason"] == "param-required"
    assert "status" in skipped[0]["missing"]
    review = review_analysis_requirements("展示主机总数、资源类型分布、各业务资源数量和近一个月资源增长趋势", candidate=prepared["proposal"]["layout"])
    gaps = review["missing"] + review["unknown"]
    assert any("分布" in item or "数量" in item or "趋势" in item for item in gaps)
    assert all(item["verdict"] != "met" for item in review["requirements"])
    assert review["complete"] is False


def _brief(source_id, name, desc, charts, tags):
    loaded = brief_from_source(
        {
            "id": source_id,
            "name": name,
            "desc": desc,
            "tags": tags,
            "chart_type": charts,
            "field_schema": [{"key": "value", "title": "数值", "value_type": "number"}],
        }
    )
    assert loaded is not None
    return loaded


def test_builtin_catalog_separates_the_four_cmdb_demands_without_file_order():
    raw = json.loads(SOURCE_API.read_text(encoding="utf-8"))
    briefs = []
    for index, item in enumerate(reversed(raw), start=1):
        loaded = brief_from_source({**item, "id": index, "tags": list(item.get("tag") or [])})
        if loaded:
            briefs.append(loaded)
    hosts = search_briefs([{"text": "主机总数", "domain": "cmdb"}], briefs)
    assert hosts[0]["name"] == "CMDB 实例数值"
    assert "费用" not in hosts[0]["name"] and "成本" not in hosts[0]["name"]
    distribution = search_briefs([{"text": "资源类型分布", "domain": "cmdb"}], briefs)
    assert distribution
    assert "费用" not in distribution[0]["name"] and "成本" not in distribution[0]["name"]
    assert set(distribution[0]["chart_type"]) & {"pie", "bar", "multiValue"}
    business = search_briefs([{"text": "各业务资源数量", "domain": "cmdb"}], briefs)
    assert business == []
    growth = search_briefs([{"text": "近一个月资源增长趋势", "domain": "cmdb"}], briefs)
    assert growth == []
    from apps.operation_analysis.services.dashboard_proposal_service import requirement_gap

    gap = requirement_gap("展示主机总数、资源类型分布、各业务资源数量和近一个月资源增长趋势", growth)
    assert "业务" in gap and "净增" in gap


def test_search_ranks_by_capability_not_file_order_or_sample_id():
    count = _brief(90, "CMDB 实例数值", "聚合属性和聚合方式都留空时是实例数", ["single"], ["cmdb"])
    cost = _brief(1, "费用分布", "按费用科目统计成本金额分布", ["pie"], ["cmdb"])
    changes = _brief(2, "CMDB 变更趋势", "统计实例新增、修改和删除趋势", ["line", "bar"], ["cmdb"])
    typed = _brief(80, "CMDB 实例分布", "按模型类型分组统计实例分布", ["pie", "bar"], ["cmdb"])
    growth = _brief(70, "资源新增趋势", "按天统计新增实例", ["line"], ["cmdb"])
    briefs = [cost, changes, typed, growth, count]
    found = search_briefs([{"text": "主机总数", "domain": "cmdb"}], briefs)
    assert found[0]["name"] == "CMDB 实例数值"
    distribution = search_briefs([{"text": "资源类型分布", "domain": "cmdb"}], briefs)
    assert distribution[0]["name"] == "CMDB 实例分布"
    assert "费用分布" not in [item["name"] for item in distribution[:1]]
    trend = search_briefs([{"text": "近一个月资源增长趋势", "domain": "cmdb"}], briefs)
    assert trend[0]["name"] == "资源新增趋势"
    assert "CMDB 变更趋势" not in [item["name"] for item in trend]
    real = next(item for item in json.loads(SOURCE_API.read_text(encoding="utf-8")) if item.get("name") == "CMDB 变更趋势")
    real = {**real, "id": 3, "tags": real.get("tag") or []}
    public_source = brief_from_source(real)
    assert public_source is not None
    assert public_source["chart_type"] == ["line", "bar"]
    assert public_source["fields"] == []


def test_redesign_keeps_bindings_and_allows_presentation():
    canvas = {
        "screenId": "s1",
        "items": [
            {
                "id": "a",
                "name": "主机总数",
                "chartType": "single",
                "valueConfig": {"dataSource": 4, "dataSourceParams": [{"name": "model_id", "value": "host"}]},
            }
        ],
    }
    grant = {"grants": [{"target": "*", "fields": ["chartType", "x", "y", "viewport"]}], "exclude": [], "values": {}, "requirements": []}
    moved = apply_write_grant(
        {"schemaVersion": "1.0", "items": [{"id": "a", "chartType": "gauge", "x": 80, "y": 80}], "viewport": {"background": {"type": "preset"}}},
        grant,
        surface="screen",
        canvas=canvas,
        utterance="帮我重新设计一下这个大屏，让它更适合领导汇报",
    )
    assert moved["items"][0]["chartType"] == "gauge"
    rebound = apply_write_grant(
        {"schemaVersion": "1.0", "items": [{"id": "a", "valueConfig": {"dataSource": 9}}]},
        grant,
        surface="screen",
        canvas=canvas,
        utterance="帮我重新设计一下这个大屏，让它更适合领导汇报",
    )
    assert rebound["items"] == []


ORIGINAL = "帮我配置一张告警大屏，展示最新告警列表"
SCROLL = "开启自动滚动，滚动间隔为 5 秒"
PENDING = {
    "kind": "user_choice",
    "choice_id": "write-1",
    "question": "是否写入大屏？",
    "options": [{"key": "yes", "label": "是"}],
    "user_requests": [ORIGINAL],
}


def _open_task(surface):
    return {"intent": "build", "instruction": ORIGINAL, "awaiting": True, "surface": surface, "targetId": "7"}


def _canvas(surface, *, occupied=False):
    key = "screenId" if surface == "screen" else "dashboardId"
    body = {"id": "pie", "i": "pie", "name": "告警列表"} if occupied else None
    canvas = {key: "7", "mode": "edit", "items": [], "widgets": []}
    if body:
        canvas["items"] = [body]
        canvas["widgets"] = [body]
    return canvas


def _resolution(message, surface, *, prior=None, reply="none", occupied=False, restored=""):
    return resolve_analysis_turn(
        message,
        on_canvas=True,
        prior=prior if prior is not None else _open_task(surface),
        canvas=_canvas(surface, occupied=occupied),
        surface=surface,
        reply=reply,
        restored_instruction=restored,
    )


def _gated(message, surface, *, steps=(), prior=None, reply="none", occupied=False, restored=""):
    resolved = _resolution(message, surface, prior=prior, reply=reply, occupied=occupied, restored=restored)
    plan = gate_analysis_tool_plan(
        _plan(steps),
        message=message,
        available_names=NAMES,
        screen_canvas=surface == "screen",
        on_canvas=True,
        max_steps=4,
        prior=prior if prior is not None else _open_task(surface),
        canvas=_canvas(surface, occupied=occupied),
        surface=surface,
        resolved=resolved,
    )
    return resolved, plan


def test_config_supplements_continue_on_both_surfaces_and_keep_the_proposal_tool():
    from apps.operation_analysis.services.analysis_ai_harness import scope_utterance

    for surface in ("screen", "dashboard"):
        tool = "prepare_screen_proposal" if surface == "screen" else "prepare_dashboard_proposal"
        for message in (SCROLL, "修改滚动间隔为 5 秒", "返回条数设置为 10"):
            missing, missing_plan = _gated(message, surface, occupied=False)
            present, present_plan = _gated(message, surface, occupied=True, prior={**_open_task(surface), "focusIds": ["pie"]})
            assert missing["continued"] is True, (surface, message)
            assert present["continued"] is True, (surface, message)
            assert ORIGINAL in missing["instruction"] and message in missing["instruction"]
            assert missing["instruction"] == present["instruction"]
            assert _tools(missing_plan) == [[tool]]
            assert _tools(present_plan) == [[tool]]
            assert scope_utterance(missing, _canvas(surface)) == missing["instruction"]
            assert scope_utterance(present, _canvas(surface, occupied=True)) == message


def test_valid_confirmation_continues_and_a_bare_or_stale_one_does_not_write():
    for surface in ("screen", "dashboard"):
        tool = "prepare_screen_proposal" if surface == "screen" else "prepare_dashboard_proposal"
        confirmed, confirmed_plan = _gated("是", surface, reply="valid")
        assert confirmed["continued"] is True
        assert ORIGINAL in confirmed["instruction"]
        assert _tools(confirmed_plan) == [[tool]]
        bare, bare_plan = _gated("好的", surface, reply="none", restored=ORIGINAL)
        assert bare["continued"] is False
        assert bare["intent"] == "none"
        assert _tools(bare_plan) == []
        stale, stale_plan = _gated("是", surface, reply="invalid")
        assert stale["continued"] is False
        assert _tools(stale_plan) == []
        finished, finished_plan = _gated("好的", surface, prior={"intent": "build", "instruction": ORIGINAL, "awaiting": False, "surface": surface})
        assert finished["continued"] is False
        assert tool not in [name for step in _tools(finished_plan) for name in step]


def test_new_task_cancel_and_canvas_switch_drop_the_old_write():
    prior = _open_task("screen")
    fresh = resolve_analysis_turn("帮我新建一个饼图", prior=prior, canvas=_canvas("screen"), surface="screen")
    assert fresh["continued"] is False
    assert fresh["instruction"] == "帮我新建一个饼图"
    assert _tools(_gate("帮我新建一个饼图", [("套用", ["prepare_screen_proposal"])], screen=True, prior=prior, canvas=_canvas("screen")))[-1] == [
        "prepare_screen_proposal"
    ]
    cancelled = resolve_analysis_turn("取消", prior=prior, canvas=_canvas("screen"), surface="screen")
    assert cancelled["intent"] == "read_only"
    assert _tools(_gate("取消", [("套用", ["prepare_screen_proposal"])], screen=True, prior=prior, canvas=_canvas("screen"))) == []
    switched = resolve_analysis_turn(SCROLL, prior=prior, canvas=_canvas("dashboard"), surface="dashboard")
    assert switched["continued"] is False
    catalog = resolve_analysis_turn("现在有哪些监控的数据源", prior=prior, canvas=_canvas("screen"), surface="screen")
    assert catalog["continued"] is False
    assert catalog["intent"] == "catalog"


def test_screen_and_dashboard_share_the_continuation_decision():
    from apps.operation_analysis.services.analysis_ai_harness import is_analysis_task

    pairs = []
    for message, reply in ((SCROLL, "none"), ("是", "valid"), ("是", "none"), ("好的", "invalid"), ("返回条数设置为 10", "none")):
        screen = _resolution(message, "screen", reply=reply)
        dashboard = _resolution(message, "dashboard", reply=reply)
        pairs.append(
            (screen["continued"], dashboard["continued"], screen["intent"], dashboard["intent"], screen["instruction"], dashboard["instruction"])
        )
    assert all(left == right for item in pairs for left, right in (item[0:2], item[2:4], item[4:6]))
    continued = _resolution("是", "screen", reply="valid")
    assert is_analysis_task("是", NAMES, {"pending_question": PENDING}, resolved=continued) is True
    assert is_analysis_task("是", NAMES, {}) is False
    assert is_analysis_task("是", NAMES, {"pending_question": {**PENDING, "job_confirmation": {"id": "job"}}}) is False


def test_search_and_proposal_keep_one_resolution(monkeypatch):
    from django.test import override_settings

    from apps.operation_analysis.services.analysis_ai_harness import recall_analysis_turn, remember_analysis_turn
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import _annotate_search, prepare_screen_proposal, resolve_live_analysis_turn

    locmem = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "analysis-continuation"}}
    actor = {"user": "alice", "team": 7}
    key = "conv-resume"

    class Request:
        def __init__(self, message, extra, history=()):
            self.user_message = message
            self.graph_user_message = message
            self.extra_config = extra
            self.chat_history = list(history)

    def config_for(message, extra, history=()):
        return {
            "configurable": {
                "conversation_key": key,
                "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
                "user_message": message,
                "extra_config": extra,
                "graph_request": Request(message, extra, history),
                "analysis_write_grant": {
                    "grants": [{"target": "*", "fields": ["*"], "create": True}],
                    "exclude": [],
                    "values": {},
                    "requirements": [],
                },
            }
        }

    canvas = {"screenId": "7", "mode": "edit", "items": []}
    extra = {"screen_canvas": canvas}
    with override_settings(CACHES=locmem):
        remember_analysis_turn(key, actor, _open_task("screen"))
        supplement = "返回条数设置为 10"
        live = resolve_live_analysis_turn(
            config_for(supplement, extra), supplement, prior=_open_task("screen"), canvas=canvas, surface="screen", on_canvas=True
        )
        _annotate_search({"success": True, "data": {"candidates": []}}, config_for(supplement, extra), actor, supplement, False)
        stored = recall_analysis_turn(key, actor)
        assert stored["awaiting"] is True
        assert ORIGINAL in stored["instruction"] and supplement in stored["instruction"]
        assert live["instruction"] == stored["instruction"]
        _annotate_search({"success": True, "data": {"candidates": []}}, config_for("现在有哪些监控的数据源", extra), actor, "现在有哪些监控的数据源", True)
        catalogued = recall_analysis_turn(key, actor)
        assert catalogued["intent"] == "catalog"
        assert catalogued.get("awaiting") is not True
        consulted = resolve_live_analysis_turn(config_for("好的", extra), "好的", prior=catalogued, canvas=canvas, surface="screen", on_canvas=True)
        consulted_plan = gate_analysis_tool_plan(
            _plan([("套用", ["prepare_screen_proposal"])]),
            message="好的",
            available_names=NAMES,
            screen_canvas=True,
            on_canvas=True,
            max_steps=4,
            prior=catalogued,
            canvas=canvas,
            surface="screen",
            resolved=consulted,
        )
        assert consulted["continued"] is False
        assert _tools(consulted_plan) == []

        remember_analysis_turn(key, actor, {**_open_task("screen"), "gaps": ["返回条数", "滚动间隔"]})
        _annotate_search({"success": True, "data": {"candidates": []}}, config_for("好的", extra), actor, "好的", False)
        assert ORIGINAL in recall_analysis_turn(key, actor)["instruction"]
        assert recall_analysis_turn(key, {"user": "alice", "team": 8}) is None

        seen = {}

        def fake_run(method, **kwargs):
            seen["method"] = method
            seen["utterance"] = kwargs.get("utterance")
            return {"ok": False, "reason": "schema"}

        monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
        pending_extra = {**extra, "pending_question": PENDING}
        agreed = resolve_live_analysis_turn(
            config_for("是", pending_extra), "是", prior=recall_analysis_turn(key, actor), canvas=canvas, surface="screen", on_canvas=True
        )
        prepare_screen_proposal.func({"schemaVersion": "1.0", "items": []}, "current", config_for("是", pending_extra))
        assert seen["method"] == "prepare_screen_proposal"
        assert seen["utterance"] == agreed["instruction"]
        assert ORIGINAL in seen["utterance"]
        seen.clear()
        prepare_screen_proposal.func({"schemaVersion": "1.0", "items": []}, "current", config_for("是", extra))
        assert seen == {}
        kept = recall_analysis_turn(key, actor)
        assert kept["awaiting"] is True
        assert ORIGINAL in kept["instruction"]


def test_closed_tasks_are_not_revived_by_history_or_a_foreign_card(monkeypatch):
    from django.test import override_settings

    from apps.operation_analysis.services.analysis_ai_harness import (
        begin_analysis_request,
        ensure_dashboard_prepare_follows_search,
        recall_analysis_turn,
        remember_analysis_turn,
    )
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal, prepare_screen_proposal

    locmem = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "analysis-closed-task"}}
    actor = {"user": "alice", "team": 7}
    calls = []

    class Request:
        def __init__(self, message, extra, history=()):
            self.user_message = message
            self.graph_user_message = message
            self.extra_config = extra
            self.chat_history = list(history)

    def config_for(message, surface, canvas_id, extra=None, history=()):
        canvas = {"mode": "edit", "items": [], "widgets": []}
        canvas["screenId" if surface == "screen" else "dashboardId"] = canvas_id
        merged = {f"{surface}_canvas": canvas}
        if extra:
            merged.update(extra)
        return {
            "configurable": {
                "conversation_key": f"conv-{surface}",
                "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
                "user_message": message,
                "extra_config": merged,
                "graph_request": Request(message, merged, history),
                "analysis_write_grant": {
                    "grants": [{"target": "*", "fields": ["*"], "create": True}],
                    "exclude": [],
                    "values": {},
                    "requirements": [],
                },
            }
        }

    def tools_of(message, surface, canvas_id, **kwargs):
        plan = ensure_dashboard_prepare_follows_search(
            _plan([]),
            NAMES,
            max_steps=4,
            user_message=message,
            screen_canvas=surface == "screen",
            on_canvas=True,
            config=config_for(message, surface, canvas_id, **kwargs),
        )
        return [name for step in _tools(plan) for name in step]

    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: calls.append((method, kwargs.get("utterance"))) or {"ok": False, "reason": "schema"},
    )
    with override_settings(CACHES=locmem):
        for surface in ("screen", "dashboard"):
            calls.clear()
            key = f"conv-{surface}"
            tool = "prepare_screen_proposal" if surface == "screen" else "prepare_dashboard_proposal"
            prepare = prepare_screen_proposal if surface == "screen" else prepare_dashboard_proposal
            history = ({"event": "user", "message": ORIGINAL},)
            remember_analysis_turn(key, actor, {**_open_task(surface), "awaiting": False, "outcome": "prepared"})
            assert tool not in tools_of("1", surface, "7", history=history)
            assert calls == []

            remember_analysis_turn(key, actor, _open_task(surface))
            assert tools_of("取消", surface, "7") == []
            assert recall_analysis_turn(key, actor).get("awaiting") is not True
            assert tool not in tools_of("返回条数设置为 10", surface, "7", history=history)
            assert tool not in tools_of("是", surface, "7", extra={"pending_question": PENDING}, history=history)

            begin_analysis_request(key, actor, token=f"{surface}-after-cancel", continued=False)
            remember_analysis_turn(key, actor, _open_task(surface))
            assert tool not in tools_of("1", surface, "8", history=history)
            closed = recall_analysis_turn(key, actor)
            assert closed.get("awaiting") is not True
            assert ORIGINAL in closed["instruction"]
            assert tool not in tools_of("是", surface, "7", extra={"pending_question": PENDING}, history=history)

            begin_analysis_request(key, actor, token=f"{surface}-after-switch", continued=False)
            remember_analysis_turn(key, actor, _open_task(surface))
            tools_of("帮我新建一个饼图", surface, "7")
            replaced = recall_analysis_turn(key, actor)
            assert replaced["awaiting"] is True
            assert "饼图" in replaced["instruction"]
            assert ORIGINAL not in replaced["instruction"]
            foreign = {
                "kind": "user_choice",
                "choice_id": "host-1",
                "question": "要继续检查同名主机吗？",
                "user_requests": ["检查这台主机为什么重启"],
            }
            old_card = {**PENDING, "user_requests": [ORIGINAL]}
            assert tool not in tools_of("是", surface, "7", extra={"pending_question": foreign})
            assert tool not in tools_of("是", surface, "7", extra={"pending_question": old_card})
            assert "饼图" in recall_analysis_turn(key, actor)["instruction"]
            matched_new = {**PENDING, "user_requests": [replaced["instruction"]]}
            assert tool in tools_of("是", surface, "7", extra={"pending_question": matched_new})

            remember_analysis_turn(key, actor, {**_open_task(surface), "gaps": ["返回条数", "滚动间隔"]})
            assert tool in tools_of("返回条数设置为 10", surface, "7")
            assert tool in tools_of(SCROLL, surface, "7")
            matched = {**PENDING, "user_requests": [recall_analysis_turn(key, actor)["instruction"]]}
            assert tool in tools_of("是", surface, "7", extra={"pending_question": matched})
            calls.clear()
            envelope = {"schemaVersion": "1.0", "items": []} if surface == "screen" else {"schemaVersion": "1.0", "layout": []}
            prepare.func(envelope, "current", config_for("是", surface, "7", extra={"pending_question": matched}))
            assert calls and calls[0][0] == tool
            assert ORIGINAL in calls[0][1]
            calls.clear()
            prepare.func(envelope, "current", config_for("是", surface, "7", extra={"pending_question": foreign}))
            assert calls == []

            ensure_dashboard_prepare_follows_search(
                _plan([("询问", ["request_user_choice"])]),
                NAMES,
                max_steps=4,
                user_message=ORIGINAL,
                screen_canvas=surface == "screen",
                on_canvas=True,
                config=config_for(ORIGINAL, surface, "9"),
            )
            started = recall_analysis_turn(key, actor)
            assert started["awaiting"] is True
            assert started["instruction"] == ORIGINAL
            assert tool in tools_of("是", surface, "9", extra={"pending_question": PENDING})


def test_foreign_card_replies_do_not_continue_and_numeric_parameters_stay(monkeypatch):
    from django.test import override_settings

    from apps.operation_analysis.services.analysis_ai_harness import (
        ensure_dashboard_prepare_follows_search,
        recall_analysis_turn,
        remember_analysis_turn,
    )
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal, prepare_screen_proposal

    locmem = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "analysis-foreign-card"}}
    actor = {"user": "alice", "team": 7}
    calls = []

    class Request:
        def __init__(self, message, extra):
            self.user_message = message
            self.graph_user_message = message
            self.extra_config = extra
            self.chat_history = []

    def config_for(message, surface, extra=None):
        canvas = {"mode": "edit", "items": [], "widgets": []}
        canvas["screenId" if surface == "screen" else "dashboardId"] = "7"
        merged = {f"{surface}_canvas": canvas}
        if extra:
            merged.update(extra)
        return {
            "configurable": {
                "conversation_key": f"conv-{surface}",
                "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
                "user_message": message,
                "extra_config": merged,
                "graph_request": Request(message, merged),
                "analysis_write_grant": {
                    "grants": [{"target": "*", "fields": ["*"], "create": True}],
                    "exclude": [],
                    "values": {},
                    "requirements": [],
                },
            }
        }

    def tools_of(message, surface, extra=None):
        plan = ensure_dashboard_prepare_follows_search(
            _plan([]),
            NAMES,
            max_steps=4,
            user_message=message,
            screen_canvas=surface == "screen",
            on_canvas=True,
            config=config_for(message, surface, extra),
        )
        return [name for step in _tools(plan) for name in step]

    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: calls.append((method, kwargs.get("utterance"))) or {"ok": False, "reason": "schema"},
    )
    foreign = {
        "kind": "user_choice",
        "choice_id": "host-1",
        "question": "要继续检查同名主机吗？",
        "options": [{"key": "prod", "label": "生产环境"}, {"key": "test", "label": "测试环境"}],
        "user_requests": ["检查这台主机为什么重启"],
    }
    matched = {
        "kind": "user_choice",
        "choice_id": "limit-1",
        "question": "返回条数用哪一个？",
        "options": [{"key": "10", "label": "10条"}, {"key": "20", "label": "20条"}],
        "user_requests": [ORIGINAL],
    }
    with override_settings(CACHES=locmem):
        for surface in ("screen", "dashboard"):
            calls.clear()
            key = f"conv-{surface}"
            tool = "prepare_screen_proposal" if surface == "screen" else "prepare_dashboard_proposal"
            prepare = prepare_screen_proposal if surface == "screen" else prepare_dashboard_proposal
            envelope = {"schemaVersion": "1.0", "items": []} if surface == "screen" else {"schemaVersion": "1.0", "layout": []}
            remember_analysis_turn(key, actor, _open_task(surface))
            for reply in ("是", "1", "生产环境"):
                assert tool not in tools_of(reply, surface, {"pending_question": foreign})
                prepare.func(envelope, "current", config_for(reply, surface, {"pending_question": foreign}))
                assert calls == []
            kept = recall_analysis_turn(key, actor)
            assert kept["awaiting"] is True
            assert kept["instruction"] == ORIGINAL

            assert tool in tools_of("1", surface, {"pending_question": matched})
            prepare.func(envelope, "current", config_for("1", surface, {"pending_question": matched}))
            assert calls and calls[-1][0] == tool
            assert ORIGINAL in calls[-1][1]
            assert "10条" in calls[-1][1]
            calls.clear()

            remember_analysis_turn(key, actor, _open_task(surface))
            for number in ("10", "5"):
                assert tool in tools_of(number, surface)
                prepare.func(envelope, "current", config_for(number, surface))
                assert calls and calls[-1][0] == tool
                assert ORIGINAL in calls[-1][1]
                assert number in calls[-1][1]
                calls.clear()
                remember_analysis_turn(key, actor, _open_task(surface))


def test_consecutive_clarification_cards_stay_on_the_same_task(monkeypatch):
    from django.test import override_settings

    from apps.operation_analysis.services.analysis_ai_harness import (
        analysis_turn_update,
        begin_analysis_request,
        recall_analysis_turn,
        remember_analysis_turn,
    )
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import _card_matches_open_task, prepare_dashboard_proposal, resolve_live_analysis_turn

    locmem = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "analysis-clarify-chain"}}
    actor = {"user": "alice", "team": 7}
    key = "conv-clarify-chain"
    original = "帮我做一个告警监控仪表盘"
    canvas = {"dashboardId": "7", "mode": "edit", "widgets": []}
    calls = []

    class Request:
        def __init__(self, message, extra):
            self.user_message = message
            self.graph_user_message = message
            self.extra_config = extra
            self.chat_history = []

    def config_for(message, extra):
        return {
            "configurable": {
                "conversation_key": key,
                "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
                "user_message": message,
                "extra_config": extra,
                "graph_request": Request(message, extra),
                "analysis_write_grant": {
                    "grants": [{"target": "*", "fields": ["*"], "create": True}],
                    "exclude": [],
                    "values": {},
                    "requirements": [],
                },
            }
        }

    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: calls.append((method, kwargs.get("utterance"))) or {"ok": False, "reason": "schema"},
    )
    card1 = {
        "kind": "user_choice",
        "choice_id": "group-by",
        "question": "按什么分组？",
        "options": [],
        "user_requests": [original],
    }
    card2 = {
        "kind": "user_choice",
        "choice_id": "range",
        "question": "时间范围用哪一个？",
        "options": [],
        "user_requests": ["按状态"],
    }
    foreign = {
        "kind": "user_choice",
        "choice_id": "host-1",
        "question": "要继续检查同名主机吗？",
        "options": [{"key": "prod", "label": "生产环境"}],
        "user_requests": ["检查这台主机为什么重启"],
        "job_confirmation": {"id": "job"},
    }
    with override_settings(CACHES=locmem):
        prior = {
            "intent": "build",
            "instruction": original,
            "awaiting": True,
            "surface": "dashboard",
            "targetId": "7",
            "taskSeq": 1,
        }
        begin_analysis_request(key, actor, token="clarify-r1", continued=False)
        remember_analysis_turn(key, actor, prior)
        extra_r2 = {"dashboard_canvas": canvas, "pending_question": card1, "selected_choice": True}
        resolved_r2 = resolve_live_analysis_turn(
            config_for("按状态", extra_r2),
            "按状态",
            prior=recall_analysis_turn(key, actor),
            canvas=canvas,
            surface="dashboard",
            on_canvas=True,
        )
        assert resolved_r2["continued"] is True
        begin_analysis_request(key, actor, token="clarify-r2", continued=True)
        update = analysis_turn_update(resolved_r2, recall_analysis_turn(key, actor), surface="dashboard")
        remember_analysis_turn(key, actor, update)
        opened = recall_analysis_turn(key, actor)
        assert original in opened["instruction"]
        assert "按状态" in opened["instruction"]
        assert _card_matches_open_task(card2, opened) is True

        extra_r3 = {"dashboard_canvas": canvas, "pending_question": card2, "selected_choice": True}
        resolved_r3 = resolve_live_analysis_turn(
            config_for("最近7天", extra_r3),
            "最近7天",
            prior=opened,
            canvas=canvas,
            surface="dashboard",
            on_canvas=True,
        )
        assert resolved_r3["continued"] is True
        assert original in resolved_r3["instruction"]
        prepare_dashboard_proposal.func(
            {"schemaVersion": "1.0", "layout": []},
            "current",
            config_for("最近7天", extra_r3),
        )
        assert calls and calls[0][0] == "prepare_dashboard_proposal"
        assert original in calls[0][1]

        calls.clear()
        extra_foreign = {"dashboard_canvas": canvas, "pending_question": foreign, "selected_choice": True}
        assert _card_matches_open_task(foreign, opened) is False
        prepare_dashboard_proposal.func(
            {"schemaVersion": "1.0", "layout": []},
            "current",
            config_for("是", extra_foreign),
        )
        assert calls == []
