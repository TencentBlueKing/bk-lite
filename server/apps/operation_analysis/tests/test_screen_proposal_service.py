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
