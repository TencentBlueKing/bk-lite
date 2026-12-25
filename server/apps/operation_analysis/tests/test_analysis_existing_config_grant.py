"""已有组件的普通配置和查询参数按真实字段协议核对目标值。"""

from django.test import override_settings

from apps.operation_analysis.services.dashboard_proposal_service import brief_from_source, prepare_dashboard_proposal
from apps.operation_analysis.services.screen_proposal_service import prepare_screen_proposal
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal as prepare_dashboard_tool
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_screen_proposal as prepare_screen_tool

WIDGET = "rank-topn"
OTHER = "rank-other"
MESSAGE = "各模型实例数 TopN 这个组件返回条数改成 10，然后开启自动滚动。"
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
            {"name": "classification_id", "alias_name": "模型分类", "type": "string", "required": False, "filterType": "params"},
            {"name": "displayLimit", "alias_name": "展示上限", "type": "number", "required": False, "filterType": "params"},
        ],
    }
)


def _locmem(name):
    return {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": name}}


def _params():
    return [
        {"name": "limit", "value": 5},
        {"name": "classification_id", "value": "all"},
    ]


def _screen_widget(ident=WIDGET, title="各模型实例数 TopN"):
    return {
        "id": ident,
        "kind": "widget",
        "chartType": "topN",
        "title": title,
        "valueConfig": {
            "chartType": "topN",
            "dataSource": 24,
            "dataSourceParams": _params(),
            "topNLabelField": "model_name",
            "topNValueField": "instance_count",
            "filterBindings": {"classification_id": "f1"},
            "autoScroll": False,
            "displayLimit": 8,
            "decimalPlaces": 0,
        },
    }


def _dashboard_widget(ident=WIDGET, name="各模型实例数 TopN"):
    item = _screen_widget(ident, name)
    return {
        "i": ident,
        "name": name,
        "valueConfig": {key: value for key, value in item["valueConfig"].items() if key not in {"autoScroll"}},
    }


def _grant(fields, values, target=WIDGET):
    return {
        "grants": [{"target": target, "fields": fields, "create": False, "delete": False}],
        "exclude": [],
        "keep": [],
        "values": {target: values} if values else {},
        "requirements": [],
    }


def _screen_canvas():
    return {
        "screenId": "s-config",
        "mode": "edit",
        "items": [_screen_widget(), _screen_widget(OTHER, "其他排行")],
        "canvasRevision": 2,
        "sessionEpoch": "e1",
        "requestTurn": 1,
    }


def _dashboard_canvas():
    return {
        "dashboardId": "7",
        "mode": "edit",
        "widgets": [_dashboard_widget(), _dashboard_widget(OTHER, "其他排行")],
        "canvasRevision": 2,
        "sessionEpoch": "e1",
        "requestTurn": 1,
    }


def _screen_config(grant, conversation, token="req-config"):
    return {
        "configurable": {
            "conversation_key": conversation,
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": MESSAGE,
            "extra_config": {"screen_canvas": _screen_canvas()},
            "analysis_write_grant": grant,
            "_analysis_request_token": token,
        }
    }


def _dashboard_config(grant, conversation, message, token="dash-config"):
    return {
        "configurable": {
            "conversation_key": conversation,
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": message,
            "extra_config": {"dashboard_canvas": _dashboard_canvas()},
            "analysis_write_grant": grant,
            "_analysis_request_token": token,
        }
    }


def _patch_screen(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: prepare_screen_proposal(
            kwargs["proposal"], [BRIEF], canvas=kwargs.get("canvas"), utterance=kwargs.get("utterance") or ""
        ),
    )


def _patch_dashboard(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: prepare_dashboard_proposal(
            kwargs["proposal"], [BRIEF], canvas=kwargs.get("canvas"), utterance=kwargs.get("utterance") or ""
        ),
    )


def _param_map(config):
    return {item["name"]: item.get("value") for item in (config or {}).get("dataSourceParams") or []}


def _screen_items(result):
    return (((result.get("data") or {}).get("pageAction") or {}).get("value") or {}).get("proposal", {}).get("items") or []


def _dashboard_layout(result):
    return (((result.get("data") or {}).get("pageAction") or {}).get("value") or {}).get("proposal", {}).get("layout") or []


def _pending_fields(result):
    pending = (result.get("data") or {}).get("pending") or []
    return [item.get("field") for item in pending if isinstance(item, dict)]


SESSION_180_PROPOSAL = {
    "schemaVersion": "1.0",
    "items": [
        {
            "id": WIDGET,
            "kind": "widget",
            "chartType": "topN",
            "valueConfig": {"autoScroll": True, "dataSourceParams": [{"name": "limit", "value": 10}]},
        }
    ],
}


def test_session_180_limit_and_autoscroll_deliver_once(monkeypatch):
    _patch_screen(monkeypatch)
    grant = _grant(["autoScroll", "dataSourceParams", "limit"], {"limit": 10, "autoScroll": True})
    with override_settings(CACHES=_locmem("config-180")):
        result = prepare_screen_tool.func(SESSION_180_PROPOSAL, "current", _screen_config(grant, "conv-180"))
        again = prepare_screen_tool.func(SESSION_180_PROPOSAL, "current", _screen_config(grant, "conv-180"))
    assert result.get("success") is True, result
    items = _screen_items(result)
    assert [item["id"] for item in items] == [WIDGET]
    config = items[0]["valueConfig"]
    assert config.get("autoScroll") is True
    assert _param_map(config)["limit"] == 10
    assert _param_map(config)["classification_id"] == "all"
    assert "filterBindings" not in config or config.get("filterBindings") == {"classification_id": "f1"}
    assert (again.get("data") or {}).get("reason") == "already_delivered"


def test_screen_limit_only_and_autoscroll_only_succeed(monkeypatch):
    _patch_screen(monkeypatch)
    with override_settings(CACHES=_locmem("config-split")):
        limit = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [
                    {
                        "id": WIDGET,
                        "kind": "widget",
                        "chartType": "topN",
                        "valueConfig": {"dataSourceParams": [{"name": "limit", "value": 10}]},
                    }
                ],
            },
            "current",
            _screen_config(_grant(["dataSourceParams"], {"limit": 10}), "conv-limit", "req-limit"),
        )
        scroll = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [{"id": WIDGET, "kind": "widget", "chartType": "topN", "valueConfig": {"autoScroll": True}}],
            },
            "current",
            _screen_config(_grant(["autoScroll"], {"autoScroll": True}), "conv-scroll", "req-scroll"),
        )
    assert limit.get("success") is True, limit
    assert _param_map(_screen_items(limit)[0]["valueConfig"])["limit"] == 10
    assert scroll.get("success") is True, scroll
    assert _screen_items(scroll)[0]["valueConfig"].get("autoScroll") is True


def test_full_field_paths_and_display_config_apply(monkeypatch):
    _patch_screen(monkeypatch)
    grant = _grant(
        ["valueConfig.autoScroll", "dataSourceParams.limit", "displayLimit", "decimalPlaces"],
        {"valueConfig.autoScroll": True, "dataSourceParams.limit": 10, "displayLimit": 10, "decimalPlaces": 2},
    )
    proposal = {
        "schemaVersion": "1.0",
        "items": [
            {
                "id": WIDGET,
                "kind": "widget",
                "chartType": "topN",
                "valueConfig": {
                    "autoScroll": True,
                    "displayLimit": 10,
                    "decimalPlaces": 2,
                    "dataSourceParams": [{"name": "limit", "value": 10}],
                },
            }
        ],
    }
    with override_settings(CACHES=_locmem("config-paths")):
        result = prepare_screen_tool.func(proposal, "current", _screen_config(grant, "conv-paths"))
    assert result.get("success") is True, result
    config = _screen_items(result)[0]["valueConfig"]
    assert config.get("autoScroll") is True
    assert config.get("displayLimit") == 10
    assert config.get("decimalPlaces") == 2
    assert _param_map(config)["limit"] == 10
    assert _param_map(config)["classification_id"] == "all"


def test_wrong_limit_or_autoscroll_is_not_applied(monkeypatch):
    _patch_screen(monkeypatch)
    with override_settings(CACHES=_locmem("config-wrong")):
        limit = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [
                    {
                        "id": WIDGET,
                        "kind": "widget",
                        "chartType": "topN",
                        "valueConfig": {"dataSourceParams": [{"name": "limit", "value": 20}]},
                    }
                ],
            },
            "current",
            _screen_config(_grant(["dataSourceParams"], {"limit": 10}), "conv-wrong-limit", "req-wrong-limit"),
        )
        scroll_config = _screen_config(_grant(["autoScroll"], {"autoScroll": True}), "conv-wrong-scroll", "req-wrong-scroll")
        scroll = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [{"id": WIDGET, "kind": "widget", "chartType": "topN", "valueConfig": {"autoScroll": False}}],
            },
            "current",
            scroll_config,
        )
    assert limit.get("success") is False
    assert "pageAction" not in (limit.get("data") or {})
    assert scroll.get("success") is False
    assert "pageAction" not in (scroll.get("data") or {})
    assert any("limit" in str(field) for field in _pending_fields(limit) + [((limit.get("data") or {}).get("reason"))])
    assert any("autoScroll" in str(field) for field in _pending_fields(scroll))


def test_unauthorized_widget_and_field_stay_out(monkeypatch):
    _patch_screen(monkeypatch)
    grant = _grant(["autoScroll", "dataSourceParams"], {"limit": 10, "autoScroll": True})
    proposal = {
        "schemaVersion": "1.0",
        "items": [
            {
                "id": WIDGET,
                "kind": "widget",
                "chartType": "topN",
                "title": "被改掉的标题",
                "valueConfig": {"autoScroll": True, "dataSourceParams": [{"name": "limit", "value": 10}]},
            },
            {
                "id": OTHER,
                "kind": "widget",
                "chartType": "topN",
                "title": "其他组件被改",
                "valueConfig": {"autoScroll": True},
            },
        ],
    }
    with override_settings(CACHES=_locmem("config-scope")):
        result = prepare_screen_tool.func(proposal, "current", _screen_config(grant, "conv-scope"))
    data = result.get("data") or {}
    items = _screen_items(result)
    if result.get("success") is True:
        assert [item["id"] for item in items] == [WIDGET]
        assert items[0].get("title") != "被改掉的标题"
        assert items[0]["valueConfig"].get("autoScroll") is True
    else:
        assert "pageAction" not in data


def test_ambiguous_display_limit_does_not_guess(monkeypatch):
    _patch_screen(monkeypatch)
    grant = _grant(["displayLimit", "dataSourceParams"], {"displayLimit": 10})
    proposal = {
        "schemaVersion": "1.0",
        "items": [
            {
                "id": WIDGET,
                "kind": "widget",
                "chartType": "topN",
                "valueConfig": {"displayLimit": 10, "dataSourceParams": [{"name": "displayLimit", "value": 10}]},
            }
        ],
    }
    canvas = _screen_canvas()
    canvas["items"][0]["valueConfig"]["dataSourceParams"].append({"name": "displayLimit", "value": 3})
    config = _screen_config(grant, "conv-ambiguous")
    config["configurable"]["extra_config"]["screen_canvas"] = canvas
    with override_settings(CACHES=_locmem("config-ambiguous")):
        result = prepare_screen_tool.func(proposal, "current", config)
    data = result.get("data") or {}
    items = _screen_items(result)
    if result.get("success") is True:
        written = items[0].get("valueConfig") or {}
        assert written.get("displayLimit") != 10 or _param_map(written).get("displayLimit") != 10
    else:
        assert "pageAction" not in data


def test_dashboard_display_config_applies_and_autoscroll_stays_forbidden(monkeypatch):
    _patch_dashboard(monkeypatch)
    grant = _grant(["displayLimit", "decimalPlaces", "dataSourceParams"], {"displayLimit": 10, "decimalPlaces": 2, "limit": 10})
    proposal = {
        "schemaVersion": "1.0",
        "layout": [
            {
                "i": WIDGET,
                "valueConfig": {
                    "chartType": "topN",
                    "displayLimit": 10,
                    "decimalPlaces": 2,
                    "autoScroll": True,
                    "dataSourceParams": [{"name": "limit", "value": 10}],
                },
            }
        ],
    }
    with override_settings(CACHES=_locmem("config-dash")):
        result = prepare_dashboard_tool.func(proposal, "current", _dashboard_config(grant, "conv-dash", "把返回条数改成 10，并调整展示条数和小数位"))
    assert result.get("success") is True, result
    config = _dashboard_layout(result)[0]["valueConfig"]
    assert config.get("displayLimit") == 10
    assert config.get("decimalPlaces") == 2
    assert _param_map(config)["limit"] == 10
    assert "autoScroll" not in config
