"""授权对象摘要带真实 kind，already_met 只在本轮目标全部核对后成立。"""

import json

from django.test import override_settings

from apps.operation_analysis.services.analysis_write_grant import grant_prompt
from apps.operation_analysis.services.dashboard_proposal_service import brief_from_source, prepare_dashboard_proposal
from apps.operation_analysis.services.screen_proposal_service import prepare_screen_proposal
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal as prepare_dashboard_tool
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_screen_proposal as prepare_screen_tool

HERO = "hero-title"
CHART = "rank-chart"
WIDGET = "rank-topn"
OLD = "CMDB 模型概览"
NEW = "CMDB 模型概览大屏"
KEEP_TITLE = "主标题保持原文，字号改为 30。"
BRIEF = brief_from_source(
    {
        "id": 24,
        "name": "CMDB 实例排行（按模型/分类）",
        "chart_type": ["topN", "bar", "table"],
        "field_schema": [
            {"key": "model_name", "title": "模型", "value_type": "string"},
            {"key": "instance_count", "title": "数量", "value_type": "number"},
        ],
        "params": [
            {"name": "limit", "alias_name": "返回条数", "type": "number", "required": False, "filterType": "params"},
        ],
    }
)


def _locmem(name):
    return {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": name}}


def _title_frame(**extra):
    item = {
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
    item.update(extra)
    return item


def _chart():
    return {
        "id": CHART,
        "kind": "widget",
        "chartType": "bar",
        "title": "模型实例数分布",
        "valueConfig": {"chartType": "bar", "dataSource": 9, "dataSourceParams": [{"name": "limit", "value": 5}]},
    }


def _screen_canvas(*items):
    return {
        "screenId": "s-brief",
        "mode": "edit",
        "items": list(items) if items else [_title_frame(), _chart()],
        "canvasRevision": 2,
        "sessionEpoch": "e1",
        "requestTurn": 1,
    }


def _dashboard_widget(name="各模型实例数 TopN", display_limit=8):
    return {
        "i": WIDGET,
        "name": name,
        "valueConfig": {
            "chartType": "topN",
            "dataSource": 24,
            "dataSourceParams": [{"name": "limit", "value": 5}],
            "displayLimit": display_limit,
            "decimalPlaces": 0,
        },
    }


def _dashboard_canvas(widget=None):
    return {
        "dashboardId": "7",
        "mode": "edit",
        "widgets": [widget or _dashboard_widget()],
        "canvasRevision": 2,
        "sessionEpoch": "e1",
        "requestTurn": 1,
    }


def _grant(target, fields, values=None, create=False, delete=False):
    return {
        "grants": [{"target": target, "fields": fields, "create": create, "delete": delete}],
        "exclude": [],
        "keep": [],
        "values": {target: values} if values else {},
        "requirements": [],
    }


def _screen_config(grant, conversation, canvas, message, token="req-brief"):
    return {
        "configurable": {
            "conversation_key": conversation,
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": message,
            "extra_config": {"screen_canvas": canvas},
            "analysis_write_grant": grant,
            "_analysis_request_token": token,
        }
    }


def _dashboard_config(grant, conversation, canvas, message, token="dash-brief"):
    return {
        "configurable": {
            "conversation_key": conversation,
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": message,
            "extra_config": {"dashboard_canvas": canvas},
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


def _patch_dashboard(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: prepare_dashboard_proposal(
            kwargs["proposal"], [BRIEF], canvas=kwargs.get("canvas"), utterance=kwargs.get("utterance") or ""
        ),
    )


def _brief_rows(prompt):
    marker = "画布对象："
    start = prompt.index(marker) + len(marker)
    end = prompt.index("\n待补字段：")
    return json.loads(prompt[start:end])


def _by_id(rows):
    return {row["id"]: row for row in rows}


def test_grant_prompt_maps_each_screen_id_to_real_kind_and_chart_type():
    prompt = grant_prompt("把主标题改成新文案", _screen_canvas(), "screen")
    rows = _by_id(_brief_rows(prompt))
    assert rows[HERO]["kind"] == "titleFrame"
    assert rows[HERO].get("chartType") in (None, "")
    assert rows[CHART]["kind"] == "widget"
    assert rows[CHART]["chartType"] == "bar"
    assert rows[HERO]["kind"] != rows[CHART]["kind"]


def test_grant_prompt_keeps_kind_on_compact_screen_canvas():
    compact = _screen_canvas(
        {"id": HERO, "kind": "titleFrame", "name": OLD},
        {"id": CHART, "kind": "widget", "name": "模型实例数分布", "chartType": "bar"},
    )
    rows = _by_id(_brief_rows(grant_prompt("把主标题改成新文案", compact, "screen")))
    assert rows[HERO]["kind"] == "titleFrame"
    assert rows[CHART]["kind"] == "widget"
    assert rows[CHART]["chartType"] == "bar"


def test_grant_prompt_maps_dashboard_widget_id_to_kind_and_chart_type():
    canvas = {
        "widgets": [
            {"i": "cpu", "name": "CPU", "valueConfig": {"chartType": "line", "dataSource": 1}},
            {"i": "host", "name": "主机总数", "chartType": "single"},
        ]
    }
    rows = _by_id(_brief_rows(grant_prompt("只把主机总数的标题改成服务器总数", canvas, "dashboard")))
    assert rows["cpu"]["kind"] == "widget"
    assert rows["cpu"]["chartType"] == "line"
    assert rows["host"]["kind"] == "widget"
    assert rows["host"]["chartType"] == "single"


def test_partial_title_values_do_not_stop_unfinished_font_size(monkeypatch):
    _patch_screen(monkeypatch)
    grant = _grant(HERO, ["content", "textStyle.fontSize"], {"content": OLD})
    proposal = {"schemaVersion": "1.0", "items": [{"id": HERO, "kind": "titleFrame", "content": OLD}]}
    with override_settings(CACHES=_locmem("brief-partial-screen")):
        result = prepare_screen_tool.func(
            proposal,
            "current",
            _screen_config(grant, "conv-partial-screen", _screen_canvas(_title_frame()), KEEP_TITLE),
        )
    data = result.get("data") or {}
    assert result.get("success") is False
    assert data.get("reason") != "already_met"
    assert data.get("action") != "stop"
    assert "pageAction" not in data
    pending = json.dumps(data.get("pending") or [], ensure_ascii=False)
    assert "fontSize" in pending or "textStyle" in pending


def test_dashboard_partial_name_values_do_not_stop_unfinished_display_limit(monkeypatch):
    _patch_dashboard(monkeypatch)
    grant = _grant(WIDGET, ["name", "displayLimit"], {"name": "各模型实例数 TopN"})
    proposal = {"schemaVersion": "1.0", "layout": [{"i": WIDGET, "name": "各模型实例数 TopN"}]}
    message = "标题保持原文，展示条数改成 10。"
    with override_settings(CACHES=_locmem("brief-partial-dash")):
        result = prepare_dashboard_tool.func(
            proposal,
            "current",
            _dashboard_config(grant, "conv-partial-dash", _dashboard_canvas(), message),
        )
    data = result.get("data") or {}
    assert result.get("success") is False
    assert data.get("reason") != "already_met"
    assert data.get("action") != "stop"
    assert "pageAction" not in data
    pending = json.dumps(data.get("pending") or [], ensure_ascii=False)
    assert "displayLimit" in pending


def test_single_already_satisfied_title_still_returns_already_met(monkeypatch):
    _patch_screen(monkeypatch)
    grant = _grant(HERO, ["content"], {"content": NEW})
    canvas = _screen_canvas(_title_frame(content=NEW))
    proposal = {"schemaVersion": "1.0", "items": [{"id": HERO, "kind": "titleFrame", "content": NEW}]}
    with override_settings(CACHES=_locmem("brief-met-screen")):
        result = prepare_screen_tool.func(
            proposal,
            "current",
            _screen_config(grant, "conv-met-screen", canvas, "将大屏主标题修改为「CMDB 模型概览大屏」。"),
        )
    data = result.get("data") or {}
    assert result.get("success") is False
    assert data.get("reason") == "already_met"
    assert data.get("action") == "stop"
    assert "pageAction" not in data


def test_single_already_satisfied_dashboard_name_still_returns_already_met(monkeypatch):
    _patch_dashboard(monkeypatch)
    grant = _grant(WIDGET, ["name"], {"name": "服务器总数"})
    canvas = _dashboard_canvas(_dashboard_widget(name="服务器总数"))
    proposal = {"schemaVersion": "1.0", "layout": [{"i": WIDGET, "name": "服务器总数"}]}
    with override_settings(CACHES=_locmem("brief-met-dash")):
        result = prepare_dashboard_tool.func(
            proposal,
            "current",
            _dashboard_config(grant, "conv-met-dash", canvas, "把标题改成服务器总数"),
        )
    data = result.get("data") or {}
    assert result.get("success") is False
    assert data.get("reason") == "already_met"
    assert data.get("action") == "stop"
    assert "pageAction" not in data


def test_create_delete_other_target_compare_and_missing_baseline_are_not_already_met(monkeypatch):
    _patch_screen(monkeypatch)
    canvas = _screen_canvas(_title_frame(), _chart())
    create_grant = _grant("*", ["content"], {"content": OLD}, create=True)
    delete_grant = _grant(CHART, ["title"], {"title": "模型实例数分布"}, delete=True)
    other_grant = {
        "grants": [
            {"target": HERO, "fields": ["content"], "create": False, "delete": False},
            {"target": CHART, "fields": ["title"], "create": False, "delete": False},
        ],
        "exclude": [],
        "keep": [],
        "values": {HERO: {"content": OLD}},
        "requirements": [],
    }
    compare_grant = _grant(HERO, ["h"], {"h": {"compare": "gt"}})
    compact = _screen_canvas({"id": HERO, "kind": "titleFrame", "name": OLD})
    missing_grant = _grant(HERO, ["textStyle.fontSize"], {"textStyle.fontSize": 30})
    unchanged = {"schemaVersion": "1.0", "items": [{"id": HERO, "kind": "titleFrame", "content": OLD}]}
    with override_settings(CACHES=_locmem("brief-guards")):
        created = prepare_screen_tool.func(unchanged, "current", _screen_config(create_grant, "conv-create", canvas, "再加一个标题框", "req-create"))
        deleted = prepare_screen_tool.func(
            {"schemaVersion": "1.0", "items": [{"id": CHART, "kind": "widget", "title": "模型实例数分布"}]},
            "current",
            _screen_config(delete_grant, "conv-delete", canvas, "删掉排行图", "req-delete"),
        )
        other = prepare_screen_tool.func(unchanged, "current", _screen_config(other_grant, "conv-other", canvas, "主标题保持原文，排行图标题改掉", "req-other"))
        compared = prepare_screen_tool.func(
            {"schemaVersion": "1.0", "items": [{"id": HERO, "kind": "titleFrame", "h": 70}]},
            "current",
            _screen_config(compare_grant, "conv-compare", canvas, "把标题框加高", "req-compare"),
        )
        missing = prepare_screen_tool.func(
            unchanged,
            "current",
            _screen_config(missing_grant, "conv-missing", compact, KEEP_TITLE, "req-missing"),
        )
    for result in (created, deleted, other, compared, missing):
        data = result.get("data") or {}
        assert result.get("success") is False, result
        assert data.get("reason") != "already_met", result
        assert data.get("action") != "stop", result
        assert "pageAction" not in data
