from apps.operation_analysis.services.analysis_write_grant import (
    apply_write_grant,
    bind_grant_targets,
    grant_prompt,
    independent_keep_ids,
    obtain_write_grant,
    property_only_removal,
)

DASHBOARD = {
    "widgets": [
        {
            "i": "cpu",
            "name": "CPU",
            "h": 8,
            "x": 0,
            "valueConfig": {"chartType": "line", "dataSource": 1, "dataSourceParams": [{"name": "limit", "value": 10}]},
        },
        {"i": "mem", "name": "内存", "h": 8, "valueConfig": {"chartType": "bar", "dataSource": 1}},
        {"i": "host", "name": "主机总数", "valueConfig": {"chartType": "single", "dataSource": 1}},
    ]
}


def grant(**extra):
    payload = {"grants": [], "exclude": [], "values": {}, "requirements": []}
    payload.update(extra)
    return payload


def apply(proposal, snapshot, utterance, canvas=DASHBOARD, surface="dashboard"):
    return apply_write_grant(proposal, snapshot, surface=surface, canvas=canvas, utterance=utterance)


def test_title_only_grant_strips_height_and_keeps_the_title():
    written = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "host", "name": "服务器总数", "h": 20}]},
        grant(grants=[{"target": "host", "fields": ["name"]}]),
        "只把主机总数的标题改成服务器总数",
    )
    assert written["layout"] == [{"i": "host", "name": "服务器总数"}]


def test_open_layout_grant_keeps_position_and_drops_query_changes():
    written = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "cpu", "x": 8, "h": 12, "valueConfig": {"dataSource": 9}}]},
        grant(grants=[{"target": "cpu", "fields": ["x", "y", "w", "h"]}, {"target": "mem", "fields": ["x", "y", "w", "h"]}]),
        "这个页面太拥挤了，帮我整理一下",
    )
    assert written["layout"] == [{"i": "cpu", "x": 8, "h": 12}]


def test_relative_growth_rejects_a_smaller_height():
    written = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "cpu", "h": 4}]},
        grant(grants=[{"target": "cpu", "fields": ["h"]}], values={"cpu": {"h": {"compare": "gt"}}}),
        "把这个组件再大一点",
    )
    assert written["layout"] == []


def test_unmet_param_value_does_not_keep_an_unrelated_rename():
    written = apply(
        {
            "schemaVersion": "1.0",
            "layout": [{"i": "cpu", "name": "新名字", "valueConfig": {"dataSourceParams": [{"name": "limit", "value": 10}]}}],
        },
        grant(grants=[{"target": "cpu", "fields": ["dataSourceParams", "name"]}], values={"cpu": {"limit": 20}}),
        "将 CPU 的返回条数改为 20",
    )
    assert written["layout"] == []


def test_exact_height_must_match_the_granted_value():
    refused = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "cpu", "h": 10}]},
        grant(grants=[{"target": "cpu", "fields": ["h"]}], values={"cpu": {"h": 20}}),
        "高度改成 20",
    )
    accepted = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "cpu", "h": 20}]},
        grant(grants=[{"target": "cpu", "fields": ["h"]}], values={"cpu": {"h": 20}}),
        "高度改成 20",
    )
    assert refused["layout"] == []
    assert accepted["layout"] == [{"i": "cpu", "h": 20}]


def test_keep_does_not_block_a_granted_color_change():
    written = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "cpu", "valueConfig": {"color": "blue"}}]},
        grant(grants=[{"target": "cpu", "fields": ["color"]}]),
        "把 CPU 的颜色改蓝，不要删除 CPU",
    )
    assert written["layout"] == [{"i": "cpu", "valueConfig": {"color": "blue"}}]
    assert all(item.get("removed") is not True for item in written["layout"])


def test_switching_datasource_does_not_restore_old_params():
    written = apply(
        {
            "schemaVersion": "1.0",
            "layout": [{"i": "cpu", "valueConfig": {"dataSource": 8, "dataSourceParams": [{"name": "region", "value": "cn"}]}}],
        },
        grant(grants=[{"target": "cpu", "fields": ["dataSource"]}], values={"cpu": {"limit": 10}}),
        "把 CPU 换成内存数据源",
    )
    params = {item["name"]: item["value"] for item in written["layout"][0]["valueConfig"]["dataSourceParams"]}
    assert written["layout"][0]["valueConfig"]["dataSource"] == 8
    assert params == {"region": "cn"}
    assert "limit" not in params


def test_clearing_a_granted_param_keeps_the_empty_value():
    written = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "cpu", "valueConfig": {"dataSourceParams": [{"name": "limit", "value": ""}]}}]},
        grant(grants=[{"target": "cpu", "fields": ["dataSourceParams"]}]),
        "清空 CPU 的返回条数",
    )
    params = {item["name"]: item["value"] for item in written["layout"][0]["valueConfig"]["dataSourceParams"]}
    assert params["limit"] == ""


def test_relative_growth_accepts_a_larger_numeric_height():
    written = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "cpu", "h": "12"}]},
        grant(grants=[{"target": "cpu", "fields": ["h"]}], values={"cpu": {"h": {"compare": "gt"}}}),
        "把这个组件再大一点",
    )
    assert written["layout"] == [{"i": "cpu", "h": "12"}]


def test_relative_growth_needs_the_current_height_baseline():
    relative = grant(grants=[{"target": "cpu", "fields": ["h"]}], values={"cpu": {"h": {"compare": "gt"}}})
    proposal = {"schemaVersion": "1.0", "layout": [{"i": "cpu", "h": 12}]}
    missing = apply(proposal, relative, "把这个组件再大一点", canvas={"widgets": [{"i": "cpu", "name": "CPU"}]})
    kept = apply(proposal, relative, "把这个组件再大一点", canvas={"widgets": [{"i": "cpu", "name": "CPU", "h": 8}]})
    smaller = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "cpu", "h": 4}]},
        relative,
        "把这个组件再大一点",
        canvas={"widgets": [{"i": "cpu", "name": "CPU", "h": 8}]},
    )
    assert missing["layout"] == []
    assert kept["layout"] == [{"i": "cpu", "h": 12}]
    assert smaller["layout"] == []


def test_explicit_keep_blocks_delete_even_when_grant_and_proposal_both_delete():
    written = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "cpu", "removed": True}, {"i": "mem", "valueConfig": {"color": "blue"}}]},
        grant(grants=[{"target": "cpu", "fields": ["removed"], "delete": True}, {"target": "mem", "fields": ["color"]}]),
        "把内存的颜色改蓝，不要删除 CPU",
    )
    assert written["layout"] == [{"i": "mem", "valueConfig": {"color": "blue"}}]
    assert "cpu" in independent_keep_ids("把内存的颜色改蓝，不要删除 CPU", DASHBOARD, "dashboard")


def test_keep_host_total_survives_a_full_redesign_delete():
    written = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "host", "removed": True}, {"i": "cpu", "x": 4}]},
        grant(grants=[{"target": "*", "fields": ["*"], "delete": True}]),
        "重新设计整个页面，但保留主机总数",
    )
    assert {"i": "cpu", "x": 4} in written["layout"]
    assert all(item.get("i") != "host" or item.get("removed") is not True for item in written["layout"])


def test_removing_a_border_is_not_a_widget_delete():
    assert property_only_removal("去掉 CPU 组件的边框") is True
    written = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "cpu", "removed": True}]},
        grant(grants=[{"target": "cpu", "fields": ["removed"], "delete": True}]),
        "去掉 CPU 组件的边框",
    )
    assert written["layout"] == []


def test_legend_only_delete_does_not_remove_the_widget():
    written = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "cpu", "removed": True}]},
        grant(grants=[{"target": "cpu", "delete": True, "fields": ["removed"]}]),
        "只删除 CPU 的图例",
    )
    assert written["layout"] == []


def test_proposal_scope_fields_are_ignored():
    written = apply(
        {
            "schemaVersion": "1.0",
            "grants": [{"target": "cpu", "fields": ["*"]}],
            "layout": [{"i": "cpu", "name": "负载", "h": 20}],
        },
        grant(grants=[{"target": "cpu", "fields": ["name"]}]),
        "只把 CPU 的标题改成负载",
    )
    assert written["layout"] == [{"i": "cpu", "name": "负载"}]
    assert "grants" not in written


def test_grant_prompt_does_not_include_a_proposal():
    prompt = grant_prompt("只把主机总数的标题改成服务器总数", DASHBOARD, "dashboard")
    assert "服务器总数" in prompt
    assert "layout" not in prompt
    assert "proposal" not in prompt
    assert '新建组件时 target 写 "*"' in prompt


EMPTY = {"dashboardId": "7", "widgets": []}


def test_empty_canvas_create_grant_accepts_a_new_widget_id():
    written = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "alert_dist_card", "name": "告警分布"}]},
        grant(grants=[{"target": "*", "fields": ["*"], "create": True}]),
        "搭建一个告警监控仪表盘",
        canvas=EMPTY,
    )
    assert written["layout"] == [{"i": "alert_dist_card", "name": "告警分布"}]


def test_named_create_grant_does_not_authorize_a_different_new_id():
    written = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "draft-9", "name": "额外组件"}]},
        grant(grants=[{"target": "draft-2", "fields": ["*"], "create": True}]),
        "继续创建模型实例规模",
        canvas={"widgets": [{"i": "draft-1", "name": "实例总量"}]},
    )
    assert written["layout"] == []
    allowed = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "draft-2", "name": "模型实例规模"}]},
        grant(grants=[{"target": "draft-2", "fields": ["*"], "create": True}]),
        "继续创建模型实例规模",
        canvas={"widgets": [{"i": "draft-1", "name": "实例总量"}]},
    )
    assert allowed["layout"] == [{"i": "draft-2", "name": "模型实例规模"}]


def test_create_false_or_existing_target_still_blocks_a_new_widget():
    denied = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "alert_dist_card", "name": "告警分布"}]},
        grant(grants=[{"target": "new_card", "fields": ["*"], "create": False}]),
        "搭建一个告警监控仪表盘",
        canvas=EMPTY,
    )
    assert denied["layout"] == []
    existing = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "alert_dist_card", "name": "告警分布"}]},
        grant(grants=[{"target": "cpu", "fields": ["*"], "create": True}]),
        "再加一张告警分布",
        canvas={"widgets": [{"i": "cpu", "name": "CPU"}]},
    )
    assert existing["layout"] == []


def test_same_request_token_reuses_the_grant_without_calling_the_model(monkeypatch):
    calls = []

    def fake_invoke(request, prompt):
        calls.append(prompt)
        return '{"grants":[{"target":"*","fields":["*"],"create":true}],"exclude":[],"keep":[],"values":{},"requirements":[]}'

    monkeypatch.setattr("apps.operation_analysis.services.analysis_write_grant._invoke_grant", fake_invoke)
    request = type("Request", (), {"model": "grant-model"})()
    config = {"configurable": {"graph_request": request, "_analysis_request_token": "turn-1"}}
    first = obtain_write_grant("搭建一个告警监控仪表盘", EMPTY, surface="dashboard", config=config)
    second = obtain_write_grant("搭建一个告警监控仪表盘", EMPTY, surface="dashboard", config=config)
    assert first["grants"][0]["create"] is True
    assert second == first
    assert len(calls) == 1


def test_injected_grant_is_used_without_a_model():
    snapshot = grant(grants=[{"target": "host", "fields": ["name"]}])
    found = obtain_write_grant(
        "只把主机总数的标题改成服务器总数",
        DASHBOARD,
        surface="dashboard",
        config={"configurable": {"analysis_write_grant": snapshot}},
    )
    assert found["grants"][0]["fields"] == ["name"]


def test_missing_model_does_not_invent_a_grant():
    assert obtain_write_grant("搭建一个 CMDB 资源概览", DASHBOARD, surface="dashboard", config={"configurable": {}}) is None


def test_compatible_chart_switch_stays_when_granted():
    written = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "cpu", "valueConfig": {"chartType": "pie"}}]},
        grant(grants=[{"target": "cpu", "fields": ["chartType"]}]),
        "把这个图换一种更适合展示占比的形式",
    )
    assert written["layout"][0]["valueConfig"]["chartType"] == "pie"


def test_redesign_keeps_business_bindings_when_only_presentation_is_granted():
    written = apply(
        {
            "schemaVersion": "1.0",
            "layout": [{"i": "cpu", "x": 6, "valueConfig": {"chartType": "bar", "dataSource": 8, "filterBindings": {"a": True}}}],
        },
        grant(grants=[{"target": "cpu", "fields": ["x", "y", "w", "h", "chartType", "name"]}]),
        "重新设计整个页面，已有业务数据不要动",
    )
    assert written["layout"] == [{"i": "cpu", "x": 6, "valueConfig": {"chartType": "bar"}}]


def test_named_grant_targets_bind_to_canvas_ids():
    bound = bind_grant_targets(
        grant(grants=[{"target": "主机总数", "fields": ["name"]}], exclude=["CPU"], values={"内存": {"color": "blue"}}),
        DASHBOARD,
        "dashboard",
    )
    assert bound["grants"][0]["target"] == "host"
    assert bound["exclude"] == ["cpu"]
    assert bound["values"]["mem"]["color"] == "blue"


def test_place_right_keeps_the_granted_position_and_drops_a_query_change():
    written = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "cpu", "x": 16, "valueConfig": {"dataSource": 9}}]},
        grant(grants=[{"target": "cpu", "fields": ["x", "y"]}]),
        "放到右边",
    )
    assert written["layout"] == [{"i": "cpu", "x": 16}]


def test_local_cpu_redesign_does_not_rewrite_memory():
    written = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "cpu", "x": 4, "valueConfig": {"chartType": "bar"}}, {"i": "mem", "name": "内存占用"}]},
        grant(grants=[{"target": "cpu", "fields": ["x", "y", "w", "h", "chartType", "name"]}]),
        "只重新设计 CPU 组件",
    )
    assert written["layout"] == [{"i": "cpu", "x": 4, "valueConfig": {"chartType": "bar"}}]


def test_swapped_component_fields_are_stripped():
    written = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "cpu", "h": 20}, {"i": "host", "name": "服务器总数"}]},
        grant(grants=[{"target": "host", "fields": ["name"]}, {"target": "cpu", "fields": ["h"]}], values={"cpu": {"h": 20}}),
        "把主机总数的标题改成服务器总数，CPU 高度改为 20",
    )
    assert written["layout"] == [{"i": "cpu", "h": 20}, {"i": "host", "name": "服务器总数"}]
    swapped = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "cpu", "name": "服务器总数"}, {"i": "host", "h": 20}]},
        grant(grants=[{"target": "host", "fields": ["name"]}, {"target": "cpu", "fields": ["h"]}], values={"cpu": {"h": 20}}),
        "把主机总数的标题改成服务器总数，CPU 高度改为 20",
    )
    assert swapped["layout"] == []


def test_ambiguous_same_name_grant_does_not_write_either_widget():
    canvas = {"widgets": [{"i": "a", "name": "CPU"}, {"i": "b", "name": "CPU"}]}
    written = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "a", "valueConfig": {"chartType": "bar"}}]},
        grant(grants=[{"target": "CPU", "fields": ["chartType"]}]),
        "改成柱状图",
        canvas=canvas,
    )
    assert written["layout"] == []


def test_incomplete_grant_keeps_the_legal_title_and_drops_the_rest():
    written = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "host", "name": "服务器总数", "h": 20, "valueConfig": {"dataSource": 8}}]},
        grant(grants=[{"target": "host", "fields": ["name"]}]),
        "只把主机总数的标题改成服务器总数",
    )
    assert written["layout"] == [{"i": "host", "name": "服务器总数"}]


def test_wrong_grant_still_cannot_delete_an_explicitly_kept_widget():
    written = apply(
        {"schemaVersion": "1.0", "layout": [{"i": "cpu", "removed": True}, {"i": "mem", "removed": True}]},
        grant(grants=[{"target": "*", "fields": ["removed"], "delete": True}]),
        "删除内存组件，不要动 CPU",
    )
    assert written["layout"] == [{"i": "mem", "removed": True}]


def test_widget_star_fields_do_not_allow_canvas_background_or_refresh():
    canvas = {
        **DASHBOARD,
        "otherConfig": {"background": "white"},
        "refreshInterval": 0,
    }
    written = apply(
        {
            "schemaVersion": "1.0",
            "layout": [{"i": "host", "name": "主机总数"}],
            "otherConfig": {"background": "navy"},
            "refreshInterval": 60,
        },
        grant(grants=[{"target": "host", "fields": ["*"]}]),
        "改主机总数",
        canvas=canvas,
    )
    assert "otherConfig" not in written
    assert "refreshInterval" not in written
    allowed = apply(
        {
            "schemaVersion": "1.0",
            "layout": [{"i": "host", "name": "主机总数"}],
            "otherConfig": {"background": "navy"},
        },
        grant(grants=[{"target": "*", "fields": ["otherConfig"]}]),
        "把背景改成深蓝",
        canvas=canvas,
    )
    assert allowed["otherConfig"] == {"background": "navy"}


def test_screen_and_dashboard_grants_do_not_share_foreign_fields():
    screen = apply(
        {"schemaVersion": "1.0", "items": [{"id": "cpu", "title": "负载"}]},
        grant(grants=[{"target": "cpu", "fields": ["title"]}]),
        "只把 CPU 的标题改成负载",
        canvas={"screenId": "s1", "items": [{"id": "cpu", "title": "CPU"}]},
        surface="screen",
    )
    assert screen["items"] == [{"id": "cpu", "title": "负载"}]


def test_empty_canvas_needs_creation_but_absent_canvas_lacks_a_baseline():
    from apps.operation_analysis.services.analysis_write_grant import grant_unmet_pending

    create = grant(grants=[{"target": "*", "fields": ["*"], "create": True}])
    for surface, key in (("dashboard", "widgets"), ("screen", "items")):
        assert grant_unmet_pending(create, {key: []}, surface) == [{"i": "*", "field": "create"}]
        for canvas in (None, {}, {key: [{}]}):
            assert grant_unmet_pending(create, canvas, surface) == [{"field": "baseline"}]
