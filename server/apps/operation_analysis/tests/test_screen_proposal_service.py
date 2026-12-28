import json

from apps.operation_analysis.services.dashboard_proposal_service import brief_from_source, prepare_dashboard_proposal
from apps.operation_analysis.services.screen_proposal_service import prepare_screen_proposal, screen_canvas_from_page_context


def _table_brief():
    return brief_from_source(
        {
            "id": 3,
            "name": "告警列表",
            "chart_type": ["table"],
            "field_schema": [{"key": "name", "title": "名称"}],
            "params": [],
        }
    )


def _table_item(**extra):
    value = {
        "chartType": "table",
        "dataSource": 3,
        "tableConfig": {"columns": [{"key": "name"}]},
    }
    value.update(extra)
    return {
        "id": "alarm",
        "kind": "widget",
        "chartType": "table",
        "title": "告警列表",
        "valueConfig": value,
    }


def test_screen_keeps_auto_scroll_while_dashboard_still_drops_it():
    brief = _table_brief()
    screen = prepare_screen_proposal(
        {"schemaVersion": "1.0", "items": [_table_item(autoScroll=True, scrollSeconds=3)]},
        [brief],
        canvas={"screenId": "a", "mode": "view", "items": [{"id": "alarm", "name": "告警列表", "chartType": "table"}]},
    )
    config = screen["proposal"]["items"][0]["valueConfig"]
    assert screen["ok"] is True
    assert config["autoScroll"] is True
    assert config["scrollSeconds"] == 3
    assert config["dataSource"] == 3

    dashboard = prepare_dashboard_proposal(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "i": "alarm",
                    "valueConfig": {
                        "chartType": "table",
                        "dataSource": 3,
                        "tableConfig": {"columns": [{"key": "name"}]},
                        "autoScroll": True,
                        "scrollSeconds": 3,
                    },
                }
            ],
        },
        [brief],
    )
    dashboard_config = dashboard["proposal"]["layout"][0]["valueConfig"]
    assert dashboard["ok"] is True
    assert "autoScroll" not in dashboard_config
    assert "scrollSeconds" not in dashboard_config
    assert any(item.get("reason") == "dashboard-no-auto-scroll" for item in dashboard.get("skipped") or [])


def test_screen_skips_composed_line_bar_and_keeps_the_named_chart():
    brief = _table_brief()
    prepared = prepare_screen_proposal(
        {
            "schemaVersion": "1.0",
            "items": [
                _table_item(),
                {
                    "id": "mix",
                    "kind": "widget",
                    "chartType": "composedLineBar",
                    "title": "合成",
                    "valueConfig": {"chartType": "composedLineBar"},
                },
            ],
            "groups": [{"i": "g1", "name": "一组"}],
        },
        [brief],
        canvas={"screenId": "a", "mode": "edit", "items": []},
    )
    assert prepared["ok"] is True
    assert [item["id"] for item in prepared["proposal"]["items"]] == ["alarm"]
    assert "groups" not in prepared["proposal"]
    reasons = {item.get("reason") for item in prepared["skipped"]}
    assert "screen-chart-unsupported" in reasons
    assert "screen-no-groups" in reasons
    mix = next(item for item in prepared["skipped"] if item.get("name") == "合成")
    assert mix["field"] == "chartType"
    assert "pie" in mix["values"]
    assert "composedLineBar" not in mix["values"]
    assert mix["note"] == "composedLineBar 留在仪表盘。"


def test_screen_writes_room3d_and_application3d():
    prepared = prepare_screen_proposal(
        {
            "schemaVersion": "1.0",
            "items": [
                {"id": "room", "kind": "widget", "chartType": "room3D", "title": "机房", "x": 12, "y": 24, "w": 640, "h": 420},
                {"id": "app", "kind": "widget", "chartType": "application3D", "title": "应用", "x": 700},
            ],
            "viewport": {"width": 960, "background": {"type": "color", "color": "#112233"}},
        },
        [],
        canvas={"screenId": "b", "mode": "view", "items": []},
    )
    assert prepared["ok"] is True
    room, app = prepared["proposal"]["items"]
    assert room["valueConfig"]["sceneWidgetType"] == "room3D"
    assert room["x"] == 12
    assert app["valueConfig"]["sceneWidgetType"] == "application3D"
    assert prepared["proposal"]["viewport"] == {
        "width": 960,
        "background": {"type": "color", "color": "#112233"},
    }
    assert prepared["proposal"]["screenId"] == "b"


def test_share_and_playback_refuse_the_whole_screen_write():
    proposal = {"schemaVersion": "1.0", "items": [_table_item()]}
    canvas = {"screenId": "a", "items": []}
    assert prepare_screen_proposal(proposal, [], canvas={**canvas, "mode": "share"})["reason"] == "screen_locked"
    assert prepare_screen_proposal(proposal, [], canvas={**canvas, "mode": "playback"})["reason"] == "screen_locked"
    assert prepare_screen_proposal(proposal, [], canvas=None)["reason"] == "screen_missing"


def test_remember_screen_canvas_leaves_the_dashboard_canvas_alone():
    from apps.opspilot.services.skill_channel_chat_service import _remember_dashboard_canvas, _remember_screen_canvas

    params = {}
    page = {
        "sections": [
            {
                "id": "screen-edit-state",
                "content": json.dumps({"screenId": "a", "mode": "view", "items": []}, ensure_ascii=False),
            }
        ]
    }
    _remember_screen_canvas(params, page)
    _remember_dashboard_canvas(params, page)
    assert params["screen_canvas"]["screenId"] == "a"
    assert "dashboard_canvas" not in params
    assert "edit_state_too_long" not in params


def test_screen_context_follows_the_open_screen():
    page_a = {
        "sections": [
            {
                "id": "screen-edit-state",
                "content": json.dumps(
                    {
                        "screenId": "a",
                        "mode": "view",
                        "items": [{"id": "alarm", "title": "告警列表", "type": "widget", "chartType": "table"}],
                    }
                ),
            }
        ]
    }
    page_b = {
        "sections": [
            {
                "id": "screen-canvas-targets",
                "content": json.dumps(
                    {
                        "screenId": "b",
                        "mode": "edit",
                        "items": [{"id": "cpu", "name": "CPU", "kind": "widget", "chartType": "line"}],
                    }
                ),
            },
            {
                "id": "screen-edit-state",
                "content": "大屏编辑配置过长，本轮无法安全改这张大屏。请先减少组件后再描述调整。",
            },
        ]
    }
    first = screen_canvas_from_page_context(page_a)
    second = screen_canvas_from_page_context(page_b)
    assert first["screenId"] == "a"
    assert first["items"][0]["id"] == "alarm"
    assert first["items"][0]["name"] == "告警列表"
    assert second["screenId"] == "b"
    assert second["items"][0]["id"] == "cpu"
    assert "alarm" not in json.dumps(second)


def test_screen_canvas_keeps_item_geometry_baseline():
    page = {
        "sections": [
            {
                "id": "screen-canvas-targets",
                "content": json.dumps(
                    {
                        "screenId": "a",
                        "mode": "edit",
                        "items": [{"id": "cpu", "name": "CPU", "kind": "widget", "chartType": "line", "x": 40, "y": 80, "w": 560, "h": 360}],
                    }
                ),
            }
        ]
    }
    canvas = screen_canvas_from_page_context(page)
    assert canvas["items"][0]["h"] == 360
    assert canvas["items"][0]["w"] == 560


def _typed_brief(source_id, charts, fields, params=None):
    return brief_from_source(
        {
            "id": source_id,
            "name": f"source-{source_id}",
            "chart_type": charts,
            "field_schema": fields,
            "params": params or [],
        }
    )


def _number(name):
    return {"key": name, "title": name, "value_type": "number"}


def _text(name):
    return {"key": name, "title": name, "value_type": "string"}


def _misplaced_overview():
    return {
        "schemaVersion": "1.0",
        "items": [
            {"kind": "single", "title": "主机总数", "dataSource": 189, "fields": ["instance_count"], "x": 40, "y": 40, "w": 440, "h": 180},
            {"kind": "single", "title": "实例总数", "dataSource": 27, "fields": ["instance_count"], "x": 520, "y": 40, "w": 440, "h": 180},
            {
                "kind": "pie",
                "title": "资源类型分布（按模型实例分布）",
                "dataSource": 189,
                "fields": ["instance_count"],
                "x": 40,
                "y": 260,
                "w": 920,
                "h": 560,
            },
            {
                "kind": "bar",
                "title": "各业务资源数量（按模型分类合计）",
                "dataSource": 125,
                "fields": ["classification_name", "value"],
                "x": 1000,
                "y": 260,
                "w": 880,
                "h": 560,
            },
        ],
        "decorations": {"showTitle": True, "title": "CMDB 资源概览"},
    }


def _overview_briefs():
    return [
        _typed_brief(189, ["single", "pie", "bar"], [_number("instance_count"), _text("model_name")]),
        _typed_brief(27, ["single", "gauge"], [_number("instance_count")]),
        _typed_brief(125, ["bar", "pie"], [_text("classification_name"), _number("value")]),
    ]


def _edit_canvas(screen_id=46):
    return {"screenId": screen_id, "mode": "edit", "items": []}


def test_chart_kind_and_root_fields_are_not_reported_as_a_missing_screen_target():
    from apps.operation_analysis.services.analysis_ai_harness import build_turn_record

    prepared = prepare_screen_proposal(
        _misplaced_overview(),
        _overview_briefs(),
        canvas=_edit_canvas(),
        utterance="帮我做一个 CMDB 资源概览，展示主机总数、资源类型分布、各业务资源数量和近一个月资源增长趋势",
    )
    assert prepared["ok"] is True
    assert prepared["proposal"]["screenId"] == 46
    assert "decorations" not in prepared["proposal"]
    title_switch = next(item for item in prepared["skipped"] if item.get("detail") == "titleFrame")
    assert title_switch["field"] == "kind"
    assert title_switch["values"] == ["titleFrame"]
    by_title = {item["title"]: item for item in prepared["proposal"]["items"]}
    assert set(by_title) == {"主机总数", "实例总数", "各业务资源数量（按模型分类合计）"}
    host = by_title["主机总数"]
    assert host["kind"] == "widget"
    assert host["chartType"] == "single"
    assert host["valueConfig"]["dataSource"] == 189
    assert host["valueConfig"]["selectedFields"] == ["instance_count"]
    assert "dimensionField" not in host["valueConfig"]
    assert host["x"] == 40 and host["w"] == 440
    other = by_title["实例总数"]
    assert other["valueConfig"]["dataSource"] == 27
    assert other["valueConfig"]["selectedFields"] == ["instance_count"]
    bars = by_title["各业务资源数量（按模型分类合计）"]
    assert bars["chartType"] == "bar"
    assert bars["valueConfig"]["dataSource"] == 125
    assert bars["valueConfig"]["dimensionField"] == "classification_name"
    assert bars["valueConfig"]["valueField"] == "value"
    assert "selectedFields" not in bars["valueConfig"]
    reasons = {item.get("reason") for item in prepared["skipped"]}
    assert "screen-target-unknown" not in reasons
    pie = next(item for item in prepared["skipped"] if item.get("name") == "资源类型分布（按模型实例分布）")
    assert pie["reason"] == "screen-item-invalid"
    assert pie["detail"] == "fields"
    record = build_turn_record(intent="build", surface="screen", outcome="prepared", skips=prepared["skipped"])
    assert "对不上当前大屏" not in record["notice"]
    assert "编辑" not in record["notice"]
    assert "组件结构不合法" in record["notice"]


def test_widget_kind_still_accepts_chart_type_and_value_config():
    brief = _typed_brief(11, ["single"], [_number("total")])
    prepared = prepare_screen_proposal(
        {
            "schemaVersion": "1.0",
            "items": [
                {
                    "id": "total",
                    "kind": "widget",
                    "chartType": "single",
                    "title": "总数",
                    "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]},
                }
            ],
        },
        [brief],
        canvas=_edit_canvas("screen-a"),
    )
    assert prepared["ok"] is True
    assert "skipped" not in prepared
    item = prepared["proposal"]["items"][0]
    assert item["kind"] == "widget"
    assert item["chartType"] == "single"
    assert item["valueConfig"]["dataSource"] == 11
    assert item["valueConfig"]["selectedFields"] == ["total"]


def test_root_fields_follow_the_chart_role_contract():
    brief = _typed_brief(11, ["single", "bar", "pie"], [_text("status"), _number("total")])
    canvas = _edit_canvas("screen-b")
    single = prepare_screen_proposal(
        {
            "schemaVersion": "1.0",
            "items": [{"kind": "widget", "chartType": "single", "title": "总数", "dataSource": 11, "fields": ["total"]}],
        },
        [brief],
        canvas=canvas,
    )
    single_config = single["proposal"]["items"][0]["valueConfig"]
    assert single_config["dataSource"] == 11
    assert single_config["selectedFields"] == ["total"]

    pie = prepare_screen_proposal(
        {
            "schemaVersion": "1.0",
            "items": [{"kind": "pie", "title": "分布", "dataSource": 11, "fields": ["status", "total"], "x": 12, "y": 16}],
        },
        [brief],
        canvas=canvas,
    )
    pie_config = pie["proposal"]["items"][0]["valueConfig"]
    assert pie["proposal"]["items"][0]["kind"] == "widget"
    assert pie_config["chartType"] == "pie"
    assert pie_config["dimensionField"] == "status"
    assert pie_config["valueField"] == "total"
    assert pie["proposal"]["items"][0]["x"] == 12

    untyped = _typed_brief(12, ["bar"], [{"key": "label", "title": "名称"}, {"key": "amount", "title": "数量"}])
    refused = prepare_screen_proposal(
        {
            "schemaVersion": "1.0",
            "items": [{"kind": "bar", "title": "未分类型", "dataSource": 12, "fields": ["label", "amount"]}],
        },
        [untyped],
        canvas=canvas,
    )
    assert refused["proposal"]["items"] == []
    assert refused["skipped"][0]["reason"] == "screen-item-invalid"
    assert refused["skipped"][0]["detail"] == "fields"


def test_unknown_shape_is_not_a_new_chart_and_a_missing_delete_stays_unknown():
    brief = _typed_brief(11, ["single"], [_number("total")])
    canvas = {"screenId": 46, "mode": "edit", "items": [{"id": "kept", "name": "总数", "kind": "widget", "chartType": "single"}]}
    prepared = prepare_screen_proposal(
        {
            "schemaVersion": "1.0",
            "items": [
                {"kind": "heatmap", "title": "热力", "dataSource": 11, "fields": ["total"]},
                {"kind": "pie", "chartType": "bar", "title": "矛盾", "dataSource": 11, "fields": ["status", "total"]},
                {"id": "missing", "removed": True},
                {"id": "kept", "removed": True},
            ],
        },
        [brief],
        canvas=canvas,
    )
    assert prepared["proposal"]["items"] == [{"id": "kept", "removed": True}]
    reasons = {(item.get("name") or item.get("i")): item.get("reason") for item in prepared["skipped"]}
    assert reasons["热力"] == "screen-item-invalid"
    assert reasons["矛盾"] == "screen-item-invalid"
    assert reasons["missing"] == "screen-target-unknown"
    assert prepared["skipped"][0]["detail"] == "kind"


def test_locked_screen_and_illegal_binding_still_fail():
    proposal = _misplaced_overview()
    briefs = _overview_briefs()
    canvas = {"screenId": 46, "items": []}
    assert prepare_screen_proposal(proposal, briefs, canvas={**canvas, "mode": "share"})["reason"] == "screen_locked"
    assert prepare_screen_proposal(proposal, briefs, canvas={**canvas, "mode": "playback"})["reason"] == "screen_locked"

    missing_source = prepare_screen_proposal(
        {"schemaVersion": "1.0", "items": [{"kind": "single", "title": "不存在", "dataSource": 999, "fields": ["total"]}]},
        briefs,
        canvas=_edit_canvas(),
    )
    assert missing_source["proposal"]["items"] == []
    assert missing_source["skipped"][0]["reason"] == "screen-widget-rejected"
    assert missing_source["skipped"][0]["detail"] == "pending"

    single_only = _typed_brief(11, ["single"], [_text("status"), _number("total")])
    mismatched = prepare_screen_proposal(
        {"schemaVersion": "1.0", "items": [{"kind": "bar", "title": "错类型", "dataSource": 11, "fields": ["status", "total"]}]},
        [single_only],
        canvas=_edit_canvas(),
    )
    assert mismatched["proposal"]["items"] == []
    assert mismatched["skipped"][0]["reason"] == "screen-widget-rejected"
    assert mismatched["skipped"][0]["detail"] == "chart_type_mismatch"

    required = _typed_brief(11, ["single"], [_number("total")], params=[{"name": "biz_id", "type": "string", "required": True}])
    asked = prepare_screen_proposal(
        {"schemaVersion": "1.0", "items": [{"kind": "single", "title": "缺参数", "dataSource": 11, "fields": ["total"]}]},
        [required],
        canvas=_edit_canvas(),
    )
    assert asked["proposal"]["items"] == []
    assert asked["skipped"][0]["reason"] == "param-required"


def test_dashboard_proposal_does_not_read_screen_kind_or_a_bare_fields_list():
    brief = _typed_brief(217, ["single"], [_number("amount")])
    canvas = {"widgets": [{"i": "old", "name": "原有趋势", "dataSource": 3}], "groups": []}
    blocked = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [{"i": "card", "kind": "single", "dataSource": 217, "fields": ["amount"]}]},
        [brief],
        utterance="加一个指标卡",
        canvas=canvas,
    )
    assert blocked["ok"] is False
    assert blocked["reason"] == "canvas_target"
    assert "selectedFields" not in json.dumps(blocked)

    accepted = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [{"i": "card", "type": "single", "dataSource": 217, "selectedFields": ["amount"]}]},
        [brief],
        utterance="加一个指标卡",
        canvas=canvas,
    )
    assert accepted["ok"] is True
    widget = accepted["proposal"]["layout"][0]
    assert widget["valueConfig"]["chartType"] == "single"
    assert widget["valueConfig"]["selectedFields"] == ["amount"]


def test_short_catalog_names_title_frame_and_frame_without_preset_details():
    from apps.operation_analysis.services.screen_editor_catalog import capability_detail, capability_index
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import describe_screen_capability, prepare_screen_proposal

    index = capability_index()
    assert "titleFrame" in index
    assert "valueConfig.appearance.frame" in index
    assert "hero-1" not in index
    assert "border-21" not in index
    assert "fontSize" not in index
    assert len(index) < 550
    description = prepare_screen_proposal.description
    assert index in description
    assert "hero-1" not in description
    assert "border-21" not in description
    assert len(description) < 1100

    frame = describe_screen_capability.invoke({"category": "appearance"})
    assert frame["values"]["frame"] == ["panel", "bare"]
    assert "hero-1" not in json.dumps(frame, ensure_ascii=False)
    title = capability_detail("titleFrame")
    assert "hero-1" in title["values"]["preset"]
    assert title["kind"] == "titleFrame"
    unknown = describe_screen_capability.invoke({"category": "增加一个大标题，把这些组件都改成无边框"})
    assert unknown["ok"] is False
    assert "titleFrame" in unknown["categories"]
    assert "appearance" in unknown["categories"]
    assert "values" not in unknown


def test_frame_none_is_rejected_with_panel_or_bare():
    from apps.operation_analysis.services.analysis_ai_harness import build_turn_record

    canvas = {"screenId": 46, "mode": "edit", "items": [{"id": "host", "name": "主机总数", "kind": "widget", "chartType": "single"}]}
    prepared = prepare_screen_proposal(
        {
            "schemaVersion": "1.0",
            "items": [{"id": "host", "kind": "widget", "chartType": "single", "valueConfig": {"appearance": {"frame": "none"}}}],
        },
        [],
        canvas=canvas,
        utterance="修改一下这个大屏，增加一个大标题，然后把这些组件都改成无边框，用标题来展示它们的名称",
    )
    assert prepared["ok"] is True
    assert prepared["proposal"]["items"] == []
    skip = prepared["skipped"][0]
    assert skip["reason"] == "screen-item-invalid"
    assert skip["reason"] != "screen-target-unknown"
    assert skip["field"] == "valueConfig.appearance.frame"
    assert skip["values"] == ["panel", "bare"]
    record = build_turn_record(intent="revise", surface="screen", outcome="prepared", skips=prepared["skipped"])
    assert "panel" in record["notice"] and "bare" in record["notice"]
    assert record["entries"][0]["values"] == ["panel", "bare"]


def test_bare_frame_survives_preparation_when_data_is_unchanged():
    canvas = {
        "screenId": 46,
        "mode": "edit",
        "items": [
            {"id": "host", "name": "主机总数", "kind": "widget", "chartType": "single", "title": "主机总数"},
            {"id": "pie", "name": "资源类型分布", "kind": "widget", "chartType": "pie", "title": "资源类型分布"},
        ],
    }
    prepared = prepare_screen_proposal(
        {
            "schemaVersion": "1.0",
            "items": [{"id": "host", "kind": "widget", "chartType": "single", "valueConfig": {"appearance": {"frame": "bare"}}}],
        },
        [],
        canvas=canvas,
    )
    assert prepared["ok"] is True
    assert [item["id"] for item in prepared["proposal"]["items"]] == ["host"]
    assert prepared["proposal"]["items"][0]["valueConfig"]["appearance"] == {"frame": "bare"}
    assert "pie" not in json.dumps(prepared["proposal"]["items"])


def test_new_title_frame_is_not_a_decoration_title_or_a_phrase_grant():
    from apps.operation_analysis.services.analysis_write_grant import apply_write_grant

    utterance = "修改一下这个大屏，增加一个大标题，然后把这些组件都改成无边框，用标题来展示它们的名称"
    canvas = {"screenId": 46, "mode": "edit", "items": [{"id": "host", "name": "主机总数", "kind": "widget", "chartType": "single"}]}
    proposal = {
        "schemaVersion": "1.0",
        "items": [
            {"kind": "titleFrame", "preset": "hero-1", "content": "CMDB 资源概览", "x": 40, "y": 8, "w": 800, "h": 70},
            {"id": "host", "valueConfig": {"appearance": {"frame": "bare"}}},
        ],
    }
    granted = apply_write_grant(
        proposal,
        {"grants": [{"target": "*", "fields": ["*"], "create": True}], "exclude": [], "values": {}, "requirements": []},
        surface="screen",
        canvas=canvas,
        utterance=utterance,
    )
    assert any(item.get("kind") == "titleFrame" for item in granted["items"])
    prepared = prepare_screen_proposal(proposal, [], canvas=canvas, utterance=utterance)
    assert prepared["ok"] is True
    title = next(item for item in prepared["proposal"]["items"] if item["kind"] == "titleFrame")
    assert title["preset"] == "hero-1"
    assert title["content"] == "CMDB 资源概览"
    host = next(item for item in prepared["proposal"]["items"] if item["id"] == "host")
    assert host["valueConfig"]["appearance"]["frame"] == "bare"
    assert "decorations" not in prepared["proposal"]

    rejected = prepare_screen_proposal(
        {"schemaVersion": "1.0", "decorations": {"showTitle": True, "title": "CMDB 资源概览"}},
        [],
        canvas=canvas,
        utterance=utterance,
    )
    assert rejected["proposal"].get("items", []) == []
    assert "decorations" not in rejected["proposal"]
    switch = rejected["skipped"][0]
    assert switch["values"] == ["titleFrame"]
    assert "hero-1" in switch["preset"]


def test_new_title_frame_without_preset_uses_the_editor_default():
    canvas = {"screenId": 46, "mode": "edit", "items": []}
    prepared = prepare_screen_proposal(
        {"schemaVersion": "1.0", "items": [{"kind": "titleFrame", "content": "总览"}]},
        [],
        canvas=canvas,
    )
    assert prepared["ok"] is True
    assert prepared["proposal"]["items"][0]["preset"] == "hero-1"
    blank = prepare_screen_proposal(
        {"schemaVersion": "1.0", "items": [{"kind": "titleFrame", "content": "总览", "preset": ""}]},
        [],
        canvas=canvas,
    )
    assert blank["proposal"]["items"][0]["preset"] == "hero-1"
    missing = prepare_screen_proposal(
        {"schemaVersion": "1.0", "items": [{"kind": "titleFrame", "content": "总览", "preset": None}]},
        [],
        canvas=canvas,
    )
    assert missing["proposal"]["items"][0]["preset"] == "hero-1"
    rejected = prepare_screen_proposal(
        {"schemaVersion": "1.0", "items": [{"kind": "titleFrame", "content": "总览", "preset": "banner"}]},
        [],
        canvas=canvas,
    )
    assert rejected["proposal"]["items"] == []
    skip = rejected["skipped"][0]
    assert skip["field"] == "preset"
    assert "hero-1" in skip["values"]
    assert "banner" not in skip["values"]


def test_delete_of_a_missing_screen_item_stays_unknown():
    prepared = prepare_screen_proposal(
        {"schemaVersion": "1.0", "items": [{"id": "missing", "removed": True}, {"id": "host", "title": "主机"}]},
        [],
        canvas={"screenId": 1, "mode": "edit", "items": [{"id": "host", "kind": "widget", "chartType": "single", "title": "主机"}]},
        utterance="删除不存在的图",
    )
    assert [item.get("id") for item in prepared["proposal"]["items"]] == ["host"]
    assert prepared["skipped"][0]["reason"] == "screen-target-unknown"


def test_unsupported_scroll_keeps_a_legal_frame():
    canvas = {"screenId": 1, "mode": "edit", "items": [{"id": "trend", "kind": "widget", "chartType": "line", "title": "趋势"}]}
    prepared = prepare_screen_proposal(
        {
            "schemaVersion": "1.0",
            "items": [
                {
                    "id": "trend",
                    "kind": "widget",
                    "chartType": "line",
                    "valueConfig": {"autoScroll": True, "appearance": {"frame": "bare"}},
                }
            ],
        },
        [],
        canvas=canvas,
    )
    assert any(item.get("reason") == "screen-scroll-unsupported" for item in prepared["skipped"])
    written = prepared["proposal"]["items"][0]
    assert written["valueConfig"]["appearance"] == {"frame": "bare"}
    assert "autoScroll" not in written["valueConfig"]


def test_rejected_data_change_keeps_a_legal_frame():
    canvas = {
        "screenId": 46,
        "mode": "edit",
        "items": [{"id": "host", "kind": "widget", "chartType": "single", "title": "主机", "h": 180}],
    }
    prepared = prepare_screen_proposal(
        {
            "schemaVersion": "1.0",
            "items": [
                {
                    "id": "host",
                    "kind": "widget",
                    "chartType": "single",
                    "h": 200,
                    "valueConfig": {"dataSource": 999, "appearance": {"frame": "bare"}},
                }
            ],
        },
        _overview_briefs(),
        canvas=canvas,
    )
    assert prepared["skipped"][0]["reason"] == "screen-widget-rejected"
    written = prepared["proposal"]["items"][0]
    assert written["h"] == 200
    assert written["valueConfig"]["appearance"] == {"frame": "bare"}
    assert "dataSource" not in written["valueConfig"]
