"""局部修改按组件 kind 的真实字段契约核对授权和应用。"""

from django.test import override_settings

from apps.operation_analysis.services.analysis_write_grant import grant_prompt
from apps.operation_analysis.services.screen_proposal_service import prepare_screen_proposal
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_screen_proposal as prepare_screen_tool

HERO = "hero-title"
OLD = "CMDB 模型概览"
NEW = "CMDB 模型概览大屏"
MESSAGE = "将大屏主标题修改为「CMDB 模型概览大屏」。"


def _locmem(name):
    return {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": name}}


def _grant(fields, values, target=HERO):
    return {
        "grants": [{"target": target, "fields": fields, "create": False, "delete": False}],
        "exclude": [],
        "keep": [],
        "values": {target: values} if values else {},
        "requirements": [],
    }


def _full_title_frame():
    return {
        "id": HERO,
        "kind": "titleFrame",
        "preset": "hero-1",
        "content": OLD,
        "textStyle": {"fontSize": 28, "fontWeight": 600, "color": "canvas", "align": "center"},
        "x": 40,
        "y": 16,
        "w": 750,
        "h": 70,
        "zIndex": 1,
    }


def _compact_title_frame():
    return {"id": HERO, "kind": "titleFrame", "name": OLD}


def _widget():
    return {
        "id": "rank-chart",
        "kind": "widget",
        "chartType": "bar",
        "title": "模型实例数分布",
        "x": 40,
        "y": 120,
        "w": 480,
        "h": 280,
        "zIndex": 2,
        "valueConfig": {"chartType": "bar", "dataSource": 9, "dataSourceParams": [{"name": "limit", "value": 5}]},
    }


def _text():
    return {
        "id": "caption",
        "kind": "text",
        "content": "旧说明",
        "textStyle": {"fontSize": 20, "fontWeight": 600, "color": "canvas", "align": "left"},
        "x": 40,
        "y": 420,
        "w": 360,
        "h": 72,
        "zIndex": 3,
    }


def _clock():
    return {
        "id": "clock-main",
        "kind": "clock",
        "format": "YYYY-MM-DD HH:mm:ss",
        "textStyle": {"fontSize": 20, "fontWeight": 600, "color": "canvas"},
        "x": 800,
        "y": 16,
        "w": 360,
        "h": 56,
        "zIndex": 4,
    }


def _decoration():
    return {
        "id": "deco-line",
        "kind": "decoration",
        "decorationType": "divider",
        "preset": "line-1",
        "x": 40,
        "y": 90,
        "w": 480,
        "h": 16,
        "zIndex": 5,
    }


def _shape():
    return {
        "id": "shape-box",
        "kind": "shape",
        "shape": "rect",
        "shapeStyle": {
            "backgroundColor": "rgba(4, 165, 180, 0.10)",
            "hideBackground": False,
            "borderColor": "rgba(4, 165, 180, 1)",
            "borderWidth": 1,
            "hideBorder": False,
            "shadow": 10,
            "gradient": False,
            "gradientDirection": "vertical",
            "gradientStart": "rgba(4, 165, 180, 0.40)",
            "gradientEnd": "rgba(4, 165, 180, 0.05)",
        },
        "x": 560,
        "y": 120,
        "w": 200,
        "h": 120,
        "zIndex": 6,
    }


def _canvas(*items):
    rows = list(items) if items else [_full_title_frame()]
    return {
        "screenId": "s-kind",
        "mode": "edit",
        "items": rows,
        "canvasRevision": 2,
        "sessionEpoch": "e1",
        "requestTurn": 1,
    }


def _config(grant, conversation, canvas, token="req-kind"):
    return {
        "configurable": {
            "conversation_key": conversation,
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": MESSAGE,
            "extra_config": {"screen_canvas": canvas},
            "analysis_write_grant": grant,
            "_analysis_request_token": token,
        }
    }


def _patch_screen(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: prepare_screen_proposal(
            kwargs["proposal"], [], canvas=kwargs.get("canvas"), utterance=kwargs.get("utterance") or ""
        ),
    )


def _screen_items(result):
    return (((result.get("data") or {}).get("pageAction") or {}).get("value") or {}).get("proposal", {}).get("items") or []


def test_title_frame_content_change_delivers_on_full_and_compact_canvas(monkeypatch):
    _patch_screen(monkeypatch)
    grant = _grant(["content"], {"content": NEW})
    proposal = {"schemaVersion": "1.0", "items": [{"id": HERO, "kind": "titleFrame", "content": NEW}]}
    with override_settings(CACHES=_locmem("kind-content")):
        full = prepare_screen_tool.func(proposal, "current", _config(grant, "conv-content-full", _canvas(_full_title_frame())))
        compact = prepare_screen_tool.func(
            proposal,
            "current",
            _config(grant, "conv-content-compact", _canvas(_compact_title_frame()), "req-kind-compact"),
        )
    assert full.get("success") is True, full
    assert compact.get("success") is True, compact
    assert _screen_items(full)[0].get("content") == NEW
    assert "title" not in _screen_items(full)[0]
    assert _screen_items(compact)[0].get("content") == NEW
    assert (full.get("data") or {}).get("delivered") is True
    assert (compact.get("data") or {}).get("delivered") is True


def test_title_frame_title_is_not_delivered_as_a_success(monkeypatch):
    _patch_screen(monkeypatch)
    grant = _grant(["title"], {"title": NEW})
    proposal = {"schemaVersion": "1.0", "items": [{"id": HERO, "kind": "titleFrame", "title": NEW}]}
    with override_settings(CACHES=_locmem("kind-title")):
        result = prepare_screen_tool.func(proposal, "current", _config(grant, "conv-title", _canvas(_full_title_frame())))
        again = prepare_screen_tool.func(proposal, "current", _config(grant, "conv-title", _canvas(_full_title_frame())))
    data = result.get("data") or {}
    assert result.get("success") is False, result
    assert "pageAction" not in data
    assert data.get("delivered") is not True
    pending = data.get("pending") or []
    blob = str(pending) + str(data.get("reason")) + str(result.get("error"))
    assert "title" in blob
    assert "content" in blob
    assert HERO in blob
    assert (again.get("data") or {}).get("reason") != "already_delivered"


def test_widget_title_text_content_and_chrome_fields_still_apply(monkeypatch):
    _patch_screen(monkeypatch)
    canvas = _canvas(_full_title_frame(), _widget(), _text(), _clock(), _decoration(), _shape())
    with override_settings(CACHES=_locmem("kind-fields")):
        widget = prepare_screen_tool.func(
            {"schemaVersion": "1.0", "items": [{"id": "rank-chart", "kind": "widget", "title": "实例分布"}]},
            "current",
            _config(_grant(["title"], {"title": "实例分布"}, "rank-chart"), "conv-widget-title", canvas, "req-widget"),
        )
        text = prepare_screen_tool.func(
            {"schemaVersion": "1.0", "items": [{"id": "caption", "kind": "text", "content": "新说明"}]},
            "current",
            _config(_grant(["content"], {"content": "新说明"}, "caption"), "conv-text", canvas, "req-text"),
        )
        preset = prepare_screen_tool.func(
            {"schemaVersion": "1.0", "items": [{"id": HERO, "kind": "titleFrame", "preset": "hero-2"}]},
            "current",
            _config(_grant(["preset"], {"preset": "hero-2"}), "conv-preset", canvas, "req-preset"),
        )
        style = prepare_screen_tool.func(
            {"schemaVersion": "1.0", "items": [{"id": HERO, "kind": "titleFrame", "textStyle": {"align": "left"}}]},
            "current",
            _config(_grant(["textStyle.align"], {"textStyle.align": "left"}), "conv-style", canvas, "req-style"),
        )
        clock = prepare_screen_tool.func(
            {"schemaVersion": "1.0", "items": [{"id": "clock-main", "kind": "clock", "format": "HH:mm:ss"}]},
            "current",
            _config(_grant(["format"], {"format": "HH:mm:ss"}, "clock-main"), "conv-clock", canvas, "req-clock"),
        )
        deco = prepare_screen_tool.func(
            {"schemaVersion": "1.0", "items": [{"id": "deco-line", "kind": "decoration", "preset": "line-2"}]},
            "current",
            _config(_grant(["preset"], {"preset": "line-2"}, "deco-line"), "conv-deco", canvas, "req-deco"),
        )
        shape = prepare_screen_tool.func(
            {"schemaVersion": "1.0", "items": [{"id": "shape-box", "kind": "shape", "shape": "circle"}]},
            "current",
            _config(_grant(["shape"], {"shape": "circle"}, "shape-box"), "conv-shape", canvas, "req-shape"),
        )
    assert widget.get("success") is True, widget
    assert _screen_items(widget)[0].get("title") == "实例分布"
    assert text.get("success") is True, text
    assert _screen_items(text)[0].get("content") == "新说明"
    assert preset.get("success") is True, preset
    assert _screen_items(preset)[0].get("preset") == "hero-2"
    assert style.get("success") is True, style
    written_style = _screen_items(style)[0].get("textStyle") or {}
    assert written_style.get("align") == "left"
    assert written_style.get("color") == "canvas"
    assert written_style.get("fontSize") == 28
    assert written_style.get("fontWeight") == 600
    assert clock.get("success") is True, clock
    assert _screen_items(clock)[0].get("format") == "HH:mm:ss"
    assert deco.get("success") is True, deco
    assert _screen_items(deco)[0].get("preset") == "line-2"
    assert shape.get("success") is True, shape
    assert _screen_items(shape)[0].get("shape") == "circle"


def test_unauthorized_and_wrong_values_are_not_written(monkeypatch):
    _patch_screen(monkeypatch)
    canvas = _canvas(_full_title_frame(), _widget(), _text())
    with override_settings(CACHES=_locmem("kind-deny")):
        mixed = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [
                    {"id": HERO, "kind": "titleFrame", "content": NEW, "textStyle": {"align": "left", "color": "accent"}, "x": 80},
                    {"id": "rank-chart", "kind": "widget", "title": "不该改"},
                    {"id": "caption", "kind": "text", "content": "不该改"},
                ],
            },
            "current",
            _config(_grant(["content"], {"content": NEW}), "conv-mixed", canvas, "req-mixed"),
        )
        wrong = prepare_screen_tool.func(
            {"schemaVersion": "1.0", "items": [{"id": HERO, "kind": "titleFrame", "content": "错误标题"}]},
            "current",
            _config(_grant(["content"], {"content": NEW}), "conv-wrong", canvas, "req-wrong"),
        )
        widget_content = prepare_screen_tool.func(
            {"schemaVersion": "1.0", "items": [{"id": "rank-chart", "kind": "widget", "content": NEW}]},
            "current",
            _config(_grant(["content"], {"content": NEW}, "rank-chart"), "conv-widget-content", canvas, "req-widget-content"),
        )
        bad_preset = prepare_screen_tool.func(
            {"schemaVersion": "1.0", "items": [{"id": "deco-line", "kind": "decoration", "decorationType": "divider", "preset": "hero-1"}]},
            "current",
            _config(
                _grant(["preset"], {"preset": "hero-1"}, "deco-line"),
                "conv-bad-preset",
                _canvas(_decoration()),
                "req-bad-preset",
            ),
        )
    items = _screen_items(mixed)
    assert mixed.get("success") is True, mixed
    assert [item["id"] for item in items] == [HERO]
    assert items[0].get("content") == NEW
    assert "textStyle" not in items[0]
    assert "x" not in items[0]
    assert wrong.get("success") is False
    assert "pageAction" not in (wrong.get("data") or {})
    assert widget_content.get("success") is False
    assert "pageAction" not in (widget_content.get("data") or {})
    assert bad_preset.get("success") is False
    assert "pageAction" not in (bad_preset.get("data") or {})


def test_already_met_is_distinct_from_invalid_or_failed_write(monkeypatch):
    _patch_screen(monkeypatch)
    met_canvas = _canvas({**_full_title_frame(), "content": NEW})
    with override_settings(CACHES=_locmem("kind-met")):
        met = prepare_screen_tool.func(
            {"schemaVersion": "1.0", "items": [{"id": HERO, "kind": "titleFrame", "content": NEW}]},
            "current",
            _config(_grant(["content"], {"content": NEW}), "conv-met", met_canvas, "req-met"),
        )
        invalid = prepare_screen_tool.func(
            {"schemaVersion": "1.0", "items": [{"id": HERO, "kind": "titleFrame", "title": NEW}]},
            "current",
            _config(_grant(["content"], {"content": NEW}), "conv-invalid", _canvas(_full_title_frame()), "req-invalid"),
        )
    assert met.get("success") is False
    assert (met.get("data") or {}).get("reason") == "already_met"
    assert "pageAction" not in (met.get("data") or {})
    assert (met.get("data") or {}).get("delivered") is not True
    assert invalid.get("success") is False
    assert (invalid.get("data") or {}).get("reason") != "already_met"
    assert "pageAction" not in (invalid.get("data") or {})


def test_grant_prompt_lists_kind_fields():
    prompt = grant_prompt(MESSAGE, _canvas(_full_title_frame(), _widget()), "screen")
    assert "titleFrame" in prompt
    assert "content" in prompt
    assert "widget" in prompt
    assert "title" in prompt
    assert "clock" in prompt
    assert "format" in prompt
    assert "decoration" in prompt
    assert "shapeStyle" in prompt
