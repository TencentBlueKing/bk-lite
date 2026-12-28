import json

import pytest

from apps.operation_analysis.services.analysis_write_grant import apply_write_grant
from apps.operation_analysis.services.dashboard_proposal_service import brief_from_source, dashboard_canvas_targets, prepare_dashboard_proposal
from apps.operation_analysis.services.screen_proposal_service import prepare_screen_proposal, screen_canvas_from_page_context

NAME = "CMDB 实例排行（按模型分类）"
WIDGET_ID = "rank-1"
SCREEN_TOO_LONG = "大屏编辑配置过长，本轮无法安全改这张大屏。请先减少组件后再描述调整。"
DASHBOARD_TOO_LONG = "仪表盘编辑配置过长，本轮无法安全搭盘。请先减少组件后再描述调整。"
SAVED_PARAMS = [
    {"name": "limit", "value": 10, "alias_name": "返回条数"},
    {"name": "model", "value": "model", "alias_name": "排行维度"},
]


def _ranking_brief():
    return brief_from_source(
        {
            "id": 9,
            "name": "CMDB 实例排行源",
            "chart_type": ["topN", "bar"],
            "field_schema": [
                {"key": "model", "title": "模型", "value_type": "string"},
                {"key": "count", "title": "数量", "value_type": "number"},
            ],
            "params": [
                {"name": "limit", "alias_name": "返回条数", "type": "number", "required": True, "default": 10, "filterType": "params"},
                {"name": "model", "alias_name": "排行维度", "type": "string", "required": True, "filterType": "params"},
            ],
        }
    )


def _region_brief():
    return brief_from_source(
        {
            "id": 8,
            "name": "主机区域",
            "chart_type": ["topN", "bar"],
            "field_schema": [
                {"key": "region", "title": "区域", "value_type": "string"},
                {"key": "count", "title": "数量", "value_type": "number"},
            ],
            "params": [
                {"name": "region", "alias_name": "区域", "type": "string", "required": True, "filterType": "params"},
            ],
        }
    )


def _stored_value():
    return {
        "chartType": "topN",
        "dataSource": 9,
        "dataSourceParams": [
            {
                "name": "limit",
                "alias_name": "返回条数",
                "type": "number",
                "required": True,
                "value": 10,
                "inputConfig": {"control": "number"},
            },
            {
                "name": "model",
                "alias_name": "排行维度",
                "type": "string",
                "required": True,
                "value": "model",
                "inputConfig": {"control": "select", "binding": "rank-dimension"},
            },
        ],
        "topNLabelField": "model",
        "topNValueField": "count",
        "decimalPlaces": 2,
        "appearance": {"frame": "panel"},
        "autoScroll": True,
        "scrollSeconds": 5,
    }


def _screen_pages():
    item = {
        "id": WIDGET_ID,
        "title": NAME,
        "type": "widget",
        "chartType": "topN",
        "h": 420,
        "valueConfig": _stored_value(),
    }
    snapshot = {
        "sections": [
            {
                "id": "screen-edit-state",
                "content": json.dumps({"screenId": 46, "mode": "edit", "items": [item]}, ensure_ascii=False),
            }
        ]
    }
    short = {
        "sections": [
            {"id": "screen-edit-state", "content": SCREEN_TOO_LONG},
            {
                "id": "screen-canvas-targets",
                "content": json.dumps(
                    {
                        "screenId": 46,
                        "mode": "edit",
                        "items": [
                            {
                                "id": WIDGET_ID,
                                "kind": "widget",
                                "name": NAME,
                                "chartType": "topN",
                                "dataSource": 9,
                                "params": SAVED_PARAMS,
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
            },
        ]
    }
    return {"snapshot": snapshot, "short": short}


def _dashboard_pages():
    layout = [{"i": WIDGET_ID, "name": NAME, "x": 0, "y": 0, "w": 8, "h": 10, "valueConfig": _stored_value()}]
    snapshot = {
        "sections": [
            {
                "id": "dashboard-edit-state",
                "content": json.dumps(
                    {"snapshotVersion": "1.0", "dashboardId": 7, "mode": "edit", "layout": layout},
                    ensure_ascii=False,
                ),
            }
        ]
    }
    short = {
        "sections": [
            {"id": "dashboard-edit-state", "content": DASHBOARD_TOO_LONG},
            {
                "id": "dashboard-canvas-targets",
                "content": json.dumps(
                    {
                        "widgets": [
                            {
                                "i": WIDGET_ID,
                                "name": NAME,
                                "chartType": "topN",
                                "dataSource": 9,
                                "params": SAVED_PARAMS,
                            }
                        ],
                        "groups": [],
                    },
                    ensure_ascii=False,
                ),
            },
        ]
    }
    return {"snapshot": snapshot, "short": short}


def _binding(item):
    return {
        "chartType": item.get("chartType"),
        "dataSource": item.get("dataSource"),
        "params": item.get("params"),
    }


def _param_values(config):
    return {item["name"]: item.get("value") for item in config.get("dataSourceParams") or []}


def _screen_proposal(value_config, **extra):
    item = {"id": WIDGET_ID, "kind": "widget", "chartType": "topN", "valueConfig": value_config}
    item.update(extra)
    return {"schemaVersion": "1.0", "items": [item]}


def _dashboard_proposal(value_config, **extra):
    item = {"i": WIDGET_ID, "valueConfig": value_config}
    item.update(extra)
    return {"schemaVersion": "1.0", "layout": [item]}


@pytest.mark.parametrize("path", ["snapshot", "short"])
def test_screen_context_keeps_the_binding_on_both_paths(path):
    canvas = screen_canvas_from_page_context(_screen_pages()[path])
    assert _binding(canvas["items"][0]) == {"chartType": "topN", "dataSource": 9, "params": SAVED_PARAMS}


@pytest.mark.parametrize("path", ["snapshot", "short"])
def test_dashboard_context_keeps_chart_type_and_binding_on_both_paths(path):
    canvas = dashboard_canvas_targets(_dashboard_pages()[path])
    assert _binding(canvas["widgets"][0]) == {"chartType": "topN", "dataSource": 9, "params": SAVED_PARAMS}


@pytest.mark.parametrize("path", ["snapshot", "short"])
def test_screen_limit_change_inherits_the_source_and_writes_only_that_param(path):
    canvas = screen_canvas_from_page_context(_screen_pages()[path])
    utterance = f"把{NAME}的返回条数改为20。"
    prepared = prepare_screen_proposal(
        _screen_proposal({"dataSourceParams": [{"name": "limit", "value": 20}]}),
        [_ranking_brief()],
        canvas=canvas,
        utterance=utterance,
    )
    assert prepared["ok"] is True, prepared
    assert prepared.get("skipped") in (None, [])
    item = prepared["proposal"]["items"][0]
    config = item["valueConfig"]
    assert item["id"] == WIDGET_ID
    assert "title" not in item
    assert "h" not in item
    assert "dataSource" not in config
    assert _param_values(config) == {"limit": 20}
    assert "topNLabelField" not in config
    assert "topNValueField" not in config
    assert "decimalPlaces" not in config
    assert "appearance" not in config
    assert "autoScroll" not in config
    assert "scrollSeconds" not in config
    granted = apply_write_grant(
        prepared["proposal"],
        {"grants": [{"target": WIDGET_ID, "fields": ["dataSourceParams"]}], "exclude": [], "values": {}, "requirements": []},
        surface="screen",
        canvas=canvas,
        utterance=utterance,
    )
    assert granted["items"][0]["valueConfig"]["dataSourceParams"]


@pytest.mark.parametrize("path", ["snapshot", "short"])
def test_dashboard_limit_change_inherits_the_source_and_stays_inside_write_scope(path):
    canvas = dashboard_canvas_targets(_dashboard_pages()[path])
    utterance = f"把{NAME}的返回条数改为20。"
    prepared = prepare_dashboard_proposal(
        _dashboard_proposal({"chartType": "topN", "dataSourceParams": [{"name": "limit", "value": 20}]}),
        [_ranking_brief()],
        canvas=canvas,
        utterance=utterance,
    )
    assert prepared["ok"] is True, prepared
    config = prepared["proposal"]["layout"][0]["valueConfig"]
    assert "dataSource" not in config
    assert _param_values(config) == {"limit": 20}
    assert "topNLabelField" not in config
    assert "decimalPlaces" not in config
    assert "appearance" not in config
    grant = {"grants": [{"target": WIDGET_ID, "fields": ["dataSourceParams"]}], "exclude": [], "values": {}, "requirements": []}
    granted = apply_write_grant(prepared["proposal"], grant, surface="dashboard", canvas=canvas, utterance=utterance)
    assert granted["layout"][0]["valueConfig"]["dataSourceParams"]
    rewritten = json.loads(json.dumps(prepared["proposal"]))
    rewritten["layout"][0]["valueConfig"]["chartType"] = "bar"
    stripped = apply_write_grant(rewritten, grant, surface="dashboard", canvas=canvas, utterance=utterance)
    assert "chartType" not in (stripped["layout"][0].get("valueConfig") or {})


def _limit_params():
    return [{"name": "limit", "value": 20}, {"name": "unexpected", "value": "nope"}]


@pytest.mark.parametrize("surface", ["screen", "dashboard"])
def test_explicit_original_source_matches_omitted_source_for_a_param_edit(surface):
    utterance = f"把{NAME}的返回条数改为20。"
    briefs = [_ranking_brief()]
    if surface == "screen":
        canvas = screen_canvas_from_page_context(_screen_pages()["short"])
        omitted = prepare_screen_proposal(
            _screen_proposal({"dataSourceParams": _limit_params()}),
            briefs,
            canvas=canvas,
            utterance=utterance,
        )
        explicit = prepare_screen_proposal(
            _screen_proposal({"dataSource": 9, "dataSourceParams": _limit_params()}),
            briefs,
            canvas=canvas,
            utterance=utterance,
        )
        assert omitted["ok"] is True, omitted
        assert explicit["ok"] is True, explicit
        omitted_config = omitted["proposal"]["items"][0]["valueConfig"]
        explicit_config = explicit["proposal"]["items"][0]["valueConfig"]
        written = explicit["proposal"]
    else:
        canvas = dashboard_canvas_targets(_dashboard_pages()["short"])
        omitted = prepare_dashboard_proposal(
            _dashboard_proposal({"chartType": "topN", "dataSourceParams": _limit_params()}),
            briefs,
            canvas=canvas,
            utterance=utterance,
        )
        explicit = prepare_dashboard_proposal(
            _dashboard_proposal({"chartType": "topN", "dataSource": 9, "dataSourceParams": _limit_params()}),
            briefs,
            canvas=canvas,
            utterance=utterance,
        )
        assert omitted["ok"] is True, omitted
        assert explicit["ok"] is True, explicit
        omitted_config = omitted["proposal"]["layout"][0]["valueConfig"]
        explicit_config = explicit["proposal"]["layout"][0]["valueConfig"]
        written = explicit["proposal"]
        granted = apply_write_grant(
            written,
            {"grants": [{"target": WIDGET_ID, "fields": ["dataSourceParams"]}], "exclude": [], "values": {}, "requirements": []},
            surface="dashboard",
            canvas=canvas,
            utterance=utterance,
        )
        assert granted["layout"][0]["valueConfig"]["dataSourceParams"]
    assert omitted_config == explicit_config
    assert "dataSource" not in explicit_config
    assert _param_values(explicit_config) == {"limit": 20}
    assert "topNLabelField" not in explicit_config
    assert "decimalPlaces" not in explicit_config
    granted = apply_write_grant(
        written,
        {"grants": [{"target": WIDGET_ID, "fields": ["dataSourceParams"]}], "exclude": [], "values": {}, "requirements": []},
        surface=surface,
        canvas=canvas,
        utterance=utterance,
    )
    key = "items" if surface == "screen" else "layout"
    assert granted[key][0]["valueConfig"]["dataSourceParams"]


def test_dashboard_partial_edit_drops_scroll_removed_by_validation():
    canvas = dashboard_canvas_targets(_dashboard_pages()["short"])
    utterance = f"把{NAME}的返回条数改为20。"
    prepared = prepare_dashboard_proposal(
        _dashboard_proposal(
            {
                "chartType": "topN",
                "dataSource": 9,
                "autoScroll": True,
                "scrollSeconds": 5,
                "dataSourceParams": [{"name": "limit", "value": 20}],
            }
        ),
        [_ranking_brief()],
        canvas=canvas,
        utterance=utterance,
    )
    assert prepared["ok"] is True, prepared
    config = prepared["proposal"]["layout"][0]["valueConfig"]
    assert "autoScroll" not in config
    assert "scrollSeconds" not in config
    assert _param_values(config) == {"limit": 20}
    assert any(item.get("reason") == "dashboard-no-auto-scroll" for item in prepared.get("skipped") or [])


def test_chart_type_change_still_uses_the_full_prepare_result():
    canvas = dashboard_canvas_targets(_dashboard_pages()["short"])
    prepared = prepare_dashboard_proposal(
        _dashboard_proposal(
            {
                "chartType": "bar",
                "dataSource": 9,
                "dataSourceParams": [{"name": "limit", "value": 20}],
            }
        ),
        [_ranking_brief()],
        canvas=canvas,
        utterance=f"把{NAME}改成柱状图。",
    )
    assert prepared["ok"] is True, prepared
    config = prepared["proposal"]["layout"][0]["valueConfig"]
    assert config["chartType"] == "bar"
    assert config["dataSource"] == 9
    assert "model" in _param_values(config)


@pytest.mark.parametrize("surface", ["screen", "dashboard"])
def test_another_saved_param_can_change_without_inheriting_the_rest(surface):
    utterance = f"把{NAME}的排行维度改为 host。"
    proposal_config = {"dataSourceParams": [{"name": "model", "value": "host"}]}
    if surface == "screen":
        canvas = screen_canvas_from_page_context(_screen_pages()["short"])
        prepared = prepare_screen_proposal(
            _screen_proposal(proposal_config),
            [_ranking_brief()],
            canvas=canvas,
            utterance=utterance,
        )
        assert prepared["ok"] is True, prepared
        config = prepared["proposal"]["items"][0]["valueConfig"]
        written = prepared["proposal"]
    else:
        canvas = dashboard_canvas_targets(_dashboard_pages()["short"])
        prepared = prepare_dashboard_proposal(
            _dashboard_proposal({"chartType": "topN", **proposal_config}),
            [_ranking_brief()],
            canvas=canvas,
            utterance=utterance,
        )
        assert prepared["ok"] is True, prepared
        config = prepared["proposal"]["layout"][0]["valueConfig"]
        written = prepared["proposal"]
    assert "dataSource" not in config
    assert _param_values(config) == {"model": "host"}
    granted = apply_write_grant(
        written,
        {"grants": [{"target": WIDGET_ID, "fields": ["dataSourceParams"]}], "exclude": [], "values": {}, "requirements": []},
        surface=surface,
        canvas=canvas,
        utterance=utterance,
    )
    key = "items" if surface == "screen" else "layout"
    assert granted[key][0]["valueConfig"]["dataSourceParams"]


@pytest.mark.parametrize("surface", ["screen", "dashboard"])
@pytest.mark.parametrize("source", ["missing-source", 8])
def test_explicit_invalid_or_invisible_source_is_not_replaced_by_the_saved_one(surface, source):
    config = {"dataSource": source, "dataSourceParams": [{"name": "limit", "value": 20}]}
    if surface == "screen":
        canvas = screen_canvas_from_page_context(_screen_pages()["snapshot"])
        prepared = prepare_screen_proposal(
            _screen_proposal(config),
            [_ranking_brief()],
            canvas=canvas,
            utterance=f"把{NAME}的返回条数改为20。",
        )
        assert prepared["ok"] is True
        assert prepared["proposal"]["items"] == []
        pending = prepared["skipped"][0]["pending"][0]
    else:
        canvas = dashboard_canvas_targets(_dashboard_pages()["snapshot"])
        prepared = prepare_dashboard_proposal(
            _dashboard_proposal({"chartType": "topN", **config}),
            [_ranking_brief()],
            canvas=canvas,
            utterance=f"把{NAME}的返回条数改为20。",
        )
        assert prepared["ok"] is False
        pending = prepared["pending"][0]
    assert pending["reason"] == "datasource_not_found"
    assert pending["dataSource"] == source


@pytest.mark.parametrize("surface", ["screen", "dashboard"])
def test_legal_source_change_does_not_keep_the_old_params(surface):
    config = {"dataSource": 8, "dataSourceParams": [{"name": "region", "value": "east"}]}
    briefs = [_ranking_brief(), _region_brief()]
    utterance = f"把{NAME}的数据源换成主机区域。"
    if surface == "screen":
        canvas = screen_canvas_from_page_context(_screen_pages()["short"])
        prepared = prepare_screen_proposal(_screen_proposal(config), briefs, canvas=canvas, utterance=utterance)
        assert prepared["ok"] is True, prepared
        written = prepared["proposal"]["items"][0]["valueConfig"]
    else:
        canvas = dashboard_canvas_targets(_dashboard_pages()["short"])
        prepared = prepare_dashboard_proposal(
            _dashboard_proposal({"chartType": "topN", **config}),
            briefs,
            canvas=canvas,
            utterance=utterance,
        )
        assert prepared["ok"] is True, prepared
        written = prepared["proposal"]["layout"][0]["valueConfig"]
    assert written["dataSource"] == 8
    assert _param_values(written) == {"region": "east"}
    assert "model" not in _param_values(written)
    assert "limit" not in _param_values(written)


@pytest.mark.parametrize("surface", ["screen", "dashboard"])
def test_new_widget_without_a_source_does_not_inherit_another_widget(surface):
    if surface == "screen":
        canvas = screen_canvas_from_page_context(_screen_pages()["snapshot"])
        prepared = prepare_screen_proposal(
            {
                "schemaVersion": "1.0",
                "items": [
                    {
                        "id": "fresh",
                        "kind": "widget",
                        "chartType": "topN",
                        "title": "新排行",
                        "valueConfig": {"dataSourceParams": [{"name": "limit", "value": 20}]},
                    }
                ],
            },
            [_ranking_brief()],
            canvas=canvas,
            utterance="加一个排行",
        )
        assert prepared["proposal"]["items"] == []
        pending = prepared["skipped"][0]["pending"][0]
    else:
        canvas = dashboard_canvas_targets(_dashboard_pages()["snapshot"])
        prepared = prepare_dashboard_proposal(
            {
                "schemaVersion": "1.0",
                "layout": [
                    {
                        "i": "fresh",
                        "name": "新排行",
                        "valueConfig": {"chartType": "topN", "dataSourceParams": [{"name": "limit", "value": 20}]},
                    }
                ],
            },
            [_ranking_brief()],
            canvas=canvas,
            utterance="加一个排行",
        )
        assert prepared["ok"] is False
        pending = prepared["pending"][0]
    assert pending["reason"] == "datasource_not_found"
    assert pending["dataSource"] is None


def test_screen_height_style_and_scroll_edits_still_apply():
    canvas = screen_canvas_from_page_context(_screen_pages()["snapshot"])
    briefs = [_ranking_brief()]
    height = prepare_screen_proposal(
        {"schemaVersion": "1.0", "items": [{"id": WIDGET_ID, "h": 500}]},
        briefs,
        canvas=canvas,
        utterance=f"把{NAME}的高度改为500。",
    )
    assert height["ok"] is True, height
    assert height["proposal"]["items"][0]["h"] == 500
    assert "dataSourceParams" not in (height["proposal"]["items"][0].get("valueConfig") or {})

    style = prepare_screen_proposal(
        _screen_proposal({"appearance": {"frame": "bare"}}),
        briefs,
        canvas=canvas,
        utterance=f"把{NAME}的边框改成裸框。",
    )
    assert style["ok"] is True, style
    assert style["proposal"]["items"][0]["valueConfig"]["appearance"] == {"frame": "bare"}
    assert "dataSource" not in style["proposal"]["items"][0]["valueConfig"]

    scroll = prepare_screen_proposal(
        _screen_proposal({"autoScroll": True, "scrollSeconds": 8}),
        briefs,
        canvas=canvas,
        utterance=f"把{NAME}的自动滚动改为8秒。",
    )
    assert scroll["ok"] is True, scroll
    written = scroll["proposal"]["items"][0]["valueConfig"]
    assert written["autoScroll"] is True
    assert written["scrollSeconds"] == 8
    assert "dataSourceParams" not in written


def _optional_brief():
    return brief_from_source(
        {
            "id": 9,
            "name": "CMDB 实例排行源",
            "chart_type": ["topN", "bar"],
            "field_schema": [
                {"key": "model", "title": "模型", "value_type": "string"},
                {"key": "count", "title": "数量", "value_type": "number"},
            ],
            "params": [
                {"name": "limit", "alias_name": "返回条数", "type": "number", "required": True, "default": 10, "filterType": "params"},
                {"name": "model", "alias_name": "排行维度", "type": "string", "required": True, "filterType": "params"},
                {"name": "offset", "alias_name": "偏移", "type": "number", "required": False, "filterType": "params"},
                {"name": "enabled", "alias_name": "启用", "type": "boolean", "required": False, "filterType": "params"},
            ],
        }
    )


def test_same_source_chart_switch_keeps_optional_saved_params():
    canvas = {
        "widgets": [
            {
                "i": WIDGET_ID,
                "name": NAME,
                "chartType": "topN",
                "dataSource": 9,
                "params": SAVED_PARAMS + [{"name": "offset", "value": 0}, {"name": "enabled", "value": False}],
            }
        ],
        "groups": [],
        "dashboardId": 7,
    }
    prepared = prepare_dashboard_proposal(
        _dashboard_proposal({"chartType": "bar", "dimensionField": "model", "valueField": "count"}),
        [_optional_brief()],
        canvas=canvas,
        utterance=f"把{NAME}改成柱状图。",
    )
    assert prepared["ok"] is True, prepared
    values = _param_values(prepared["proposal"]["layout"][0]["valueConfig"])
    assert values["limit"] == 10
    assert values["model"] == "model"
    assert values["offset"] == 0
    assert values["enabled"] is False


def test_explicit_empty_param_is_not_restored_from_saved_or_default():
    canvas = dashboard_canvas_targets(_dashboard_pages()["short"])
    prepared = prepare_dashboard_proposal(
        _dashboard_proposal({"chartType": "topN", "dataSourceParams": [{"name": "model", "value": ""}]}),
        [_ranking_brief()],
        canvas=canvas,
        utterance=f"清空{NAME}的排行维度。",
    )
    config = ((prepared.get("proposal") or {}).get("layout") or [{}])[0].get("valueConfig") or {}
    values = _param_values(config)
    assert values.get("model") in (None, "")
    assert "model" not in values or values.get("model") == ""
    pending_names = {item.get("name") for item in prepared.get("pending") or []}
    assert prepared.get("ok") is True or "model" in pending_names
    if prepared.get("ok") is True:
        assert values.get("limit") == 10


def test_canvas_identity_is_copied_from_the_short_list():
    page = {
        "sections": [
            {
                "id": "dashboard-canvas-targets",
                "content": json.dumps(
                    {
                        "dashboardId": 7,
                        "widgets": [],
                        "groups": [],
                        "canvasRevision": 4,
                        "sessionEpoch": "e1",
                    }
                ),
            }
        ]
    }
    canvas = dashboard_canvas_targets(page)
    assert canvas["canvasRevision"] == 4
    assert canvas["sessionEpoch"] == "e1"


def test_dashboard_height_edit_still_applies():
    canvas = dashboard_canvas_targets(_dashboard_pages()["short"])
    utterance = f"把{NAME}的高度改为12。"
    prepared = prepare_dashboard_proposal(
        {"schemaVersion": "1.0", "layout": [{"i": WIDGET_ID, "h": 12}]},
        [_ranking_brief()],
        canvas=canvas,
        utterance=utterance,
    )
    assert prepared["ok"] is True, prepared
    assert prepared["proposal"]["layout"] == [{"i": WIDGET_ID, "h": 12}]
    granted = apply_write_grant(
        prepared["proposal"],
        {"grants": [{"target": WIDGET_ID, "fields": ["h"]}], "exclude": [], "values": {WIDGET_ID: {"h": 12}}, "requirements": []},
        surface="dashboard",
        canvas=canvas,
        utterance=utterance,
    )
    assert granted["layout"] == [{"i": WIDGET_ID, "h": 12}]
