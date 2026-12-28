"""画布写入最小修复：续接补参、回执分支、点名修改。仪表盘和大屏共用同一套规则。"""

import json

from django.test import override_settings
from langchain_core.messages import ToolMessage

from apps.operation_analysis.services.analysis_ai_harness import recall_analysis_turn
from apps.operation_analysis.services.dashboard_proposal_service import brief_from_source, prepare_dashboard_proposal
from apps.operation_analysis.services.screen_proposal_service import prepare_screen_proposal
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal as prepare_dashboard_tool
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_screen_proposal as prepare_screen_tool
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard.canvas_closeout import canvas_delivery_notice

ACTOR = {"user": "alice", "team": 7}
FIRST_GRANT = {
    "grants": [{"target": "*", "fields": ["*"], "create": True, "delete": False}],
    "exclude": [],
    "keep": [],
    "values": {},
    "requirements": [{"text": "展示分类下模型实例数"}],
}
FOLLOW_GRANT = {
    "grants": [{"target": "*", "fields": [], "create": False, "delete": False}],
    "exclude": [],
    "keep": [],
    "values": {},
    "requirements": [],
}
TITLE_GRANT = {"grants": [{"target": "host", "fields": ["name"]}], "exclude": [], "values": {}, "requirements": []}
SCREEN_TITLE_GRANT = {"grants": [{"target": "cpu", "fields": ["title"]}], "exclude": [], "values": {}, "requirements": []}
CHOICE = "应用拓扑(business_manage)"
PENDING = {
    "kind": "user_choice",
    "title": "请选择模型分类",
    "question": "请选择 classification_id",
    "user_requests": ["帮我做一个 CMDB 模型概览仪表盘"],
    "options": [
        {"key": CHOICE, "label": CHOICE},
        {"key": "主机管理(host_set)", "label": "主机管理(host_set)"},
    ],
}


def _locmem(name):
    return {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": name}}


def _brief(source_id, charts, fields, params=None):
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


CLASS_PARAM = {
    "name": "classification_id",
    "alias_name": "模型分类",
    "type": "string",
    "required": True,
    "filterType": "params",
    "inputConfig": {
        "control": "select",
        "optionsSource": {
            "type": "static",
            "staticItems": [{"label": "应用拓扑", "value": "business_manage"}, {"label": "主机管理", "value": "host_set"}],
        },
    },
}

BRIEFS = [
    _brief(27, ["gauge", "single"], [_number("coverage"), _number("instance_count")]),
    _brief(24, ["topN"], [_text("host"), _number("cpu")]),
    _brief(193, ["table", "multiValue"], [_text("model_name"), _number("instance_count")]),
    _brief(18, ["multiValue"], [_text("model_name"), _number("instance_count")], params=[CLASS_PARAM]),
]


def _dash_config(message, conversation, token, widgets, grant, request_turn=1, extra=None):
    return {
        "configurable": {
            "conversation_key": conversation,
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": message,
            "extra_config": {
                "dashboard_canvas": {
                    "dashboardId": "7",
                    "mode": "edit",
                    "widgets": list(widgets or []),
                    "canvasRevision": 1 if not widgets else 2,
                    "sessionEpoch": "e1",
                    "requestTurn": request_turn,
                },
                **(extra or {}),
            },
            "analysis_write_grant": grant,
            "_analysis_request_token": token,
        }
    }


def _screen_config(message, conversation, token, items, grant, request_turn=1, extra=None):
    return {
        "configurable": {
            "conversation_key": conversation,
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": message,
            "extra_config": {
                "screen_canvas": {
                    "screenId": "s1",
                    "mode": "edit",
                    "items": list(items or []),
                    "canvasRevision": 1 if not items else 2,
                    "sessionEpoch": "e1",
                    "requestTurn": request_turn,
                },
                **(extra or {}),
            },
            "analysis_write_grant": grant,
            "_analysis_request_token": token,
        }
    }


def _first_dashboard_layout():
    return [
        {"i": "cover", "name": "覆盖率", "valueConfig": {"chartType": "gauge", "dataSource": 27, "selectedFields": ["coverage"]}},
        {"i": "inst", "name": "实例总量", "valueConfig": {"chartType": "single", "dataSource": 27, "selectedFields": ["instance_count"]}},
        {"i": "rank", "name": "CPU排行", "valueConfig": {"chartType": "topN", "dataSource": 24, "topNLabelField": "host", "topNValueField": "cpu"}},
        {
            "i": "detail",
            "name": "模型明细",
            "valueConfig": {"chartType": "table", "dataSource": 193, "tableConfig": {"columns": [{"key": "model_name"}, {"key": "instance_count"}]}},
        },
        {
            "i": "klass",
            "name": "分类下模型实例数",
            "valueConfig": {
                "chartType": "multiValue",
                "dataSource": 18,
                "multiValueLabelField": "model_name",
                "multiValueValueField": "instance_count",
            },
        },
    ]


def _fifth_widget(extra_params=None):
    config = {
        "chartType": "multiValue",
        "dataSource": 18,
        "multiValueLabelField": "model_name",
        "multiValueValueField": "instance_count",
    }
    if extra_params:
        config["dataSourceParams"] = extra_params
    return {"i": "klass", "name": "分类下模型实例数", "valueConfig": config}


def _param_value(widget, name):
    config = widget.get("valueConfig") if isinstance(widget.get("valueConfig"), dict) else widget
    for item in config.get("dataSourceParams") or []:
        if isinstance(item, dict) and item.get("name") == name:
            return item.get("value")
    return None


def _patch_dashboard(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: prepare_dashboard_proposal(
            kwargs["proposal"], BRIEFS, canvas=kwargs.get("canvas"), utterance=kwargs.get("utterance") or ""
        ),
    )


def _patch_screen(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: prepare_screen_proposal(
            kwargs["proposal"], BRIEFS, canvas=kwargs.get("canvas"), utterance=kwargs.get("utterance") or ""
        ),
    )


def test_replay_193_choice_fills_only_the_fifth_widget(monkeypatch):
    _patch_dashboard(monkeypatch)
    conversation = "conv-193-replay"
    with override_settings(CACHES=_locmem("canvas-193")):
        first = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": _first_dashboard_layout()},
            "current",
            _dash_config("帮我做一个 CMDB 模型概览仪表盘", conversation, "req-1", [], FIRST_GRANT),
        )
        assert first.get("success") is True, first
        layout = first["data"]["pageAction"]["value"]["proposal"]["layout"]
        assert [item["i"] for item in layout] == ["cover", "inst", "rank", "detail"]
        proposal_id = first["data"]["turn"]["proposalId"]
        applied = [{"i": item["i"], "name": item.get("name"), "valueConfig": item.get("valueConfig")} for item in layout]
        canvas = {
            "dashboardId": "7",
            "mode": "edit",
            "widgets": applied,
            "canvasRevision": 2,
            "sessionEpoch": "e1",
            "requestTurn": 2,
            "lastWrite": {
                "proposalId": proposal_id,
                "outcome": "applied",
                "appliedIds": [{"submittedId": item["i"], "appliedId": item["i"]} for item in applied],
            },
        }
        follow = _dash_config(CHOICE, conversation, "req-2", applied, FOLLOW_GRANT, request_turn=2, extra={"pending_question": PENDING})
        follow["configurable"]["extra_config"]["dashboard_canvas"] = canvas
        second = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    _fifth_widget([{"name": "classification_id", "value": "host_set"}, {"name": "limit", "value": 3}]),
                    {"i": "cover", "name": "被改掉的覆盖率", "valueConfig": {"chartType": "gauge", "dataSource": 27, "selectedFields": ["coverage"]}},
                    {"i": "extra", "name": "额外组件", "valueConfig": {"chartType": "single", "dataSource": 27, "selectedFields": ["coverage"]}},
                ],
            },
            "current",
            follow,
        )
        after = recall_analysis_turn(conversation, ACTOR)
    assert second.get("success") is True, second
    written = second["data"]["pageAction"]["value"]["proposal"]["layout"]
    assert [item["i"] for item in written] == ["klass"]
    assert _param_value(written[0], "classification_id") == "business_manage"
    assert second["data"]["turn"]["proposalId"] != proposal_id
    grant = second["data"]["pageAction"]["value"]["grant"]
    assert all(item.get("target") != "*" or item.get("create") is not True for item in grant.get("grants") or [])
    open_ids = {item.get("i") for item in after.get("openItems") or []}
    assert "cover" not in open_ids
    assert "klass" in open_ids


def test_first_round_missing_receipt_does_not_rebuild(monkeypatch):
    _patch_dashboard(monkeypatch)
    conversation = "conv-193-absent"
    with override_settings(CACHES=_locmem("canvas-193-absent")):
        first = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": _first_dashboard_layout()},
            "current",
            _dash_config("帮我做一个 CMDB 模型概览仪表盘", conversation, "req-1", [], FIRST_GRANT),
        )
        notice = canvas_delivery_notice(
            [ToolMessage(content=json.dumps(first, ensure_ascii=False), name="prepare_dashboard_proposal", tool_call_id="t-absent")]
        )
        after_first = recall_analysis_turn(conversation, ACTOR)
        follow = _dash_config("继续处理未完成组件", conversation, "req-2", [], FOLLOW_GRANT, request_turn=2)
        second = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": _first_dashboard_layout()[:4]},
            "current",
            follow,
        )
        after = recall_analysis_turn(conversation, ACTOR)
    assert first.get("success") is True, first
    assert "尚未确认应用" in notice
    assert "已经改上" not in notice
    assert "实际送出" not in notice
    assert second.get("success") is False
    assert "pageAction" not in (second.get("data") or {})
    first_waiting = [item for item in after_first.get("openItems") or [] if item.get("i") in {"cover", "inst", "rank", "detail"}]
    assert first_waiting and all(item.get("awaitingApply") is True for item in first_waiting)
    waiting = [item for item in after.get("openItems") or [] if item.get("i") in {"cover", "inst", "rank", "detail"}]
    assert waiting and all(item.get("awaitingApply") is True for item in waiting)


def test_first_round_refused_receipt_retries_original_ids(monkeypatch):
    _patch_dashboard(monkeypatch)
    conversation = "conv-193-refused"
    with override_settings(CACHES=_locmem("canvas-193-refused")):
        first = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": _first_dashboard_layout()[:4]},
            "current",
            _dash_config("帮我做一个 CMDB 模型概览仪表盘", conversation, "req-1", [], FIRST_GRANT),
        )
        proposal_id = first["data"]["turn"]["proposalId"]
        canvas = {
            "dashboardId": "7",
            "mode": "edit",
            "widgets": [],
            "canvasRevision": 1,
            "sessionEpoch": "e1",
            "requestTurn": 2,
            "lastWrite": {"proposalId": proposal_id, "outcome": "refused", "appliedIds": []},
        }
        follow = _dash_config("继续处理未完成组件", conversation, "req-2", [], FIRST_GRANT, request_turn=2)
        follow["configurable"]["extra_config"]["dashboard_canvas"] = canvas
        second = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": _first_dashboard_layout()[:4]},
            "current",
            follow,
        )
    assert first.get("success") is True, first
    assert second.get("success") is True, second
    assert [item["i"] for item in second["data"]["pageAction"]["value"]["proposal"]["layout"]] == ["cover", "inst", "rank", "detail"]
    assert second["data"]["turn"]["proposalId"] != proposal_id


def test_first_round_partial_receipt_retries_only_unapplied_ids(monkeypatch):
    _patch_dashboard(monkeypatch)
    conversation = "conv-193-partial"
    with override_settings(CACHES=_locmem("canvas-193-partial")):
        first = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": _first_dashboard_layout()[:4]},
            "current",
            _dash_config("帮我做一个 CMDB 模型概览仪表盘", conversation, "req-1", [], FIRST_GRANT),
        )
        proposal_id = first["data"]["turn"]["proposalId"]
        applied = [{"i": "cover", "name": "覆盖率"}]
        canvas = {
            "dashboardId": "7",
            "mode": "edit",
            "widgets": applied,
            "canvasRevision": 2,
            "sessionEpoch": "e1",
            "requestTurn": 2,
            "lastWrite": {
                "proposalId": proposal_id,
                "outcome": "partial",
                "appliedIds": [{"submittedId": "cover", "appliedId": "cover"}],
            },
        }
        follow = _dash_config("继续处理未完成组件", conversation, "req-2", applied, FIRST_GRANT, request_turn=2)
        follow["configurable"]["extra_config"]["dashboard_canvas"] = canvas
        second = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": _first_dashboard_layout()[:4]},
            "current",
            follow,
        )
    assert first.get("success") is True, first
    assert second.get("success") is True, second
    assert [item["i"] for item in second["data"]["pageAction"]["value"]["proposal"]["layout"]] == ["inst", "rank", "detail"]


def test_choice_does_not_fill_when_multiple_open_items_are_unnamed(monkeypatch):
    _patch_dashboard(monkeypatch)
    conversation = "conv-193-multi-open"
    layout = _first_dashboard_layout()[:4] + [
        _fifth_widget(),
        {
            "i": "other",
            "name": "另一项分类统计",
            "valueConfig": {
                "chartType": "multiValue",
                "dataSource": 18,
                "multiValueLabelField": "model_name",
                "multiValueValueField": "instance_count",
            },
        },
    ]
    with override_settings(CACHES=_locmem("canvas-193-multi")):
        first = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": layout},
            "current",
            _dash_config("帮我做一个 CMDB 模型概览仪表盘", conversation, "req-1", [], FIRST_GRANT),
        )
        applied = [{"i": item["i"], "name": item.get("name")} for item in first["data"]["pageAction"]["value"]["proposal"]["layout"]]
        canvas = {
            "dashboardId": "7",
            "mode": "edit",
            "widgets": applied,
            "canvasRevision": 2,
            "sessionEpoch": "e1",
            "requestTurn": 2,
            "lastWrite": {"proposalId": first["data"]["turn"]["proposalId"], "outcome": "applied"},
        }
        follow = _dash_config(CHOICE, conversation, "req-2", applied, FOLLOW_GRANT, request_turn=2, extra={"pending_question": PENDING})
        follow["configurable"]["extra_config"]["dashboard_canvas"] = canvas
        second = prepare_dashboard_tool.func({"schemaVersion": "1.0", "layout": [_fifth_widget()]}, "current", follow)
        after = recall_analysis_turn(conversation, ACTOR)
    assert first.get("success") is True, first
    decisions = {item.get("i"): item.get("decisions") or {} for item in after.get("openItems") or []}
    assert decisions.get("klass", {}).get("classification_id") in (None, "")
    assert decisions.get("other", {}).get("classification_id") in (None, "")
    assert second.get("success") is False
    assert "pageAction" not in (second.get("data") or {})
    pending = (second.get("data") or {}).get("pending") or []
    assert (second.get("data") or {}).get("reason") in {"param-required", "pending"}
    assert any(
        item.get("i") == "klass" and "classification_id" in (item.get("missing") or [item.get("name")]) for item in pending if isinstance(item, dict)
    )


def test_dashboard_named_title_edit_drops_smuggled_fields(monkeypatch):
    _patch_dashboard(monkeypatch)
    canvas = [{"i": "host", "name": "主机总数", "h": 8, "valueConfig": {"chartType": "single", "dataSource": 27, "selectedFields": ["coverage"]}}]
    with override_settings(CACHES=_locmem("canvas-dash-title")):
        result = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    {
                        "i": "host",
                        "name": "服务器总数",
                        "h": 20,
                        "valueConfig": {"chartType": "single", "dataSource": 27, "selectedFields": ["instance_count"]},
                    }
                ],
            },
            "current",
            _dash_config("只把主机总数的标题改成服务器总数", "conv-dash-title", "req-1", canvas, TITLE_GRANT),
        )
    assert result.get("success") is True, result
    written = result["data"]["pageAction"]["value"]["proposal"]["layout"][0]
    stripped = {(item.get("i"), item.get("field")) for item in result["data"]["pageAction"]["value"].get("stripped") or []}
    assert written["name"] == "服务器总数"
    assert written.get("h") in (None, 8)
    assert ("host", "h") in stripped
    config = written.get("valueConfig") or {}
    assert config.get("dataSource") in (None, 27)
    assert config.get("selectedFields") in (None, ["coverage"])


def test_screen_named_title_edit_drops_smuggled_fields(monkeypatch):
    _patch_screen(monkeypatch)
    canvas = [
        {
            "id": "cpu",
            "kind": "widget",
            "chartType": "single",
            "title": "CPU",
            "h": 80,
            "valueConfig": {"chartType": "single", "dataSource": 27, "selectedFields": ["coverage"]},
        }
    ]
    with override_settings(CACHES=_locmem("canvas-screen-title")):
        result = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [
                    {
                        "id": "cpu",
                        "kind": "widget",
                        "chartType": "single",
                        "title": "负载",
                        "h": 200,
                        "valueConfig": {"chartType": "single", "dataSource": 27, "selectedFields": ["instance_count"]},
                    }
                ],
            },
            "current",
            _screen_config("只把 CPU 的标题改成负载", "conv-screen-title", "req-1", canvas, SCREEN_TITLE_GRANT),
        )
    assert result.get("success") is True, result
    written = result["data"]["pageAction"]["value"]["proposal"]["items"][0]
    stripped = {(item.get("i"), item.get("field")) for item in result["data"]["pageAction"]["value"].get("stripped") or []}
    assert written["title"] == "负载"
    assert written.get("h") in (None, 80)
    assert ("cpu", "h") in stripped
    config = written.get("valueConfig") or {}
    assert config.get("dataSource") in (None, 27)
    assert config.get("selectedFields") in (None, ["coverage"])


def test_real_missing_field_stays_repairable(monkeypatch):
    _patch_dashboard(monkeypatch)
    with override_settings(CACHES=_locmem("canvas-missing-field")):
        result = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    {
                        "i": "rank",
                        "name": "CPU排行",
                        "valueConfig": {"chartType": "topN", "dataSource": 24, "topNLabelField": "missing_field", "topNValueField": "cpu"},
                    }
                ],
            },
            "current",
            _dash_config("展示 CPU 排行", "conv-missing-field", "req-1", [], FIRST_GRANT),
        )
    assert result.get("success") is False
    assert "pageAction" not in (result.get("data") or {})
    assert (result.get("data") or {}).get("failureClass") == "repairable" or (result.get("data") or {}).get("reason") in {
        "incomplete_widget",
        "unknown_field",
    }


def _applied_canvas(first, widgets, request_turn=2, revision=2):
    layout = first["data"]["pageAction"]["value"]["proposal"]["layout"]
    applied = (
        widgets if widgets is not None else [{"i": item["i"], "name": item.get("name"), "valueConfig": item.get("valueConfig")} for item in layout]
    )
    return {
        "dashboardId": "7",
        "mode": "edit",
        "widgets": applied,
        "canvasRevision": revision,
        "sessionEpoch": "e1",
        "requestTurn": request_turn,
        "lastWrite": {
            "proposalId": first["data"]["turn"]["proposalId"],
            "outcome": "applied",
            "appliedIds": [{"submittedId": item["i"], "appliedId": item["i"]} for item in layout],
        },
    }


def _page_layout(result):
    return ((result.get("data") or {}).get("pageAction") or {}).get("value", {}).get("proposal", {}).get("layout") or []


def _two_pending_layout():
    return _first_dashboard_layout()[:4] + [
        _fifth_widget(),
        {
            "i": "other",
            "name": "另一项分类统计",
            "valueConfig": {
                "chartType": "multiValue",
                "dataSource": 18,
                "multiValueLabelField": "model_name",
                "multiValueValueField": "instance_count",
            },
        },
    ]


def test_choice_card_writes_only_the_named_widget(monkeypatch):
    _patch_dashboard(monkeypatch)
    conversation = "conv-choice-named"
    pending = {
        **PENDING,
        "title": "请为分类下模型实例数选择模型分类",
        "question": "请选择 klass 的 classification_id",
    }
    with override_settings(CACHES=_locmem("canvas-choice-named")):
        first = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": _two_pending_layout()},
            "current",
            _dash_config("帮我做一个 CMDB 模型概览仪表盘", conversation, "req-1", [], FIRST_GRANT),
        )
        canvas = _applied_canvas(first, None)
        follow = _dash_config(CHOICE, conversation, "req-2", canvas["widgets"], FOLLOW_GRANT, request_turn=2, extra={"pending_question": pending})
        follow["configurable"]["extra_config"]["dashboard_canvas"] = canvas
        second = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    _fifth_widget([{"name": "classification_id", "value": "host_set"}]),
                    {
                        "i": "other",
                        "name": "另一项分类统计",
                        "valueConfig": {
                            "chartType": "multiValue",
                            "dataSource": 18,
                            "multiValueLabelField": "model_name",
                            "multiValueValueField": "instance_count",
                            "dataSourceParams": [{"name": "classification_id", "value": "business_manage"}],
                        },
                    },
                    {"i": "cover", "name": "被改掉的覆盖率", "valueConfig": {"chartType": "gauge", "dataSource": 27, "selectedFields": ["coverage"]}},
                ],
            },
            "current",
            follow,
        )
        after = recall_analysis_turn(conversation, ACTOR)
    written = _page_layout(second)
    assert [item["i"] for item in written] == ["klass"]
    assert _param_value(written[0], "classification_id") == "business_manage"
    open_ids = {item.get("i") for item in after.get("openItems") or []}
    assert "other" in open_ids
    assert "cover" not in {item["i"] for item in written}


def test_duplicate_choice_labels_write_the_clicked_option(monkeypatch):
    _patch_dashboard(monkeypatch)
    pending = {
        **PENDING,
        "options": [
            {"key": "opt-a", "label": "应用拓扑", "value": "business_manage"},
            {"key": "opt-b", "label": "应用拓扑", "value": "host_set"},
        ],
    }
    conversation = "conv-choice-dup"
    with override_settings(CACHES=_locmem("canvas-choice-dup")):
        first = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": _first_dashboard_layout()},
            "current",
            _dash_config("帮我做一个 CMDB 模型概览仪表盘", conversation, "req-1", [], FIRST_GRANT),
        )
        canvas = _applied_canvas(first, None)
        follow = _dash_config(
            "应用拓扑",
            conversation,
            "req-2",
            canvas["widgets"],
            FOLLOW_GRANT,
            request_turn=2,
            extra={"pending_question": pending, "choice_option": "opt-b"},
        )
        follow["configurable"]["extra_config"]["dashboard_canvas"] = canvas
        second = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": [_fifth_widget([{"name": "classification_id", "value": "business_manage"}])]},
            "current",
            follow,
        )
    written = _page_layout(second)
    assert [item["i"] for item in written] == ["klass"]
    assert _param_value(written[0], "classification_id") == "host_set"


def test_unresolvable_choice_card_does_not_write_complete_model_submissions(monkeypatch):
    _patch_dashboard(monkeypatch)
    conversation = "conv-choice-ambiguous"
    with override_settings(CACHES=_locmem("canvas-choice-ambiguous")):
        first = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": _two_pending_layout()},
            "current",
            _dash_config("帮我做一个 CMDB 模型概览仪表盘", conversation, "req-1", [], FIRST_GRANT),
        )
        canvas = _applied_canvas(first, None)
        follow = _dash_config(CHOICE, conversation, "req-2", canvas["widgets"], FOLLOW_GRANT, request_turn=2, extra={"pending_question": PENDING})
        follow["configurable"]["extra_config"]["dashboard_canvas"] = canvas
        second = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    _fifth_widget([{"name": "classification_id", "value": "business_manage"}]),
                    {
                        "i": "other",
                        "name": "另一项分类统计",
                        "valueConfig": {
                            "chartType": "multiValue",
                            "dataSource": 18,
                            "multiValueLabelField": "model_name",
                            "multiValueValueField": "instance_count",
                            "dataSourceParams": [{"name": "classification_id", "value": "business_manage"}],
                        },
                    },
                ],
            },
            "current",
            follow,
        )
    assert "pageAction" not in (second.get("data") or {})
    assert _page_layout(second) == []


def test_continue_after_all_applied_does_not_create_cover_copy(monkeypatch):
    _patch_dashboard(monkeypatch)
    conversation = "conv-continue-applied"
    with override_settings(CACHES=_locmem("canvas-continue-applied")):
        first = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": _first_dashboard_layout()[:4]},
            "current",
            _dash_config("帮我做一个 CMDB 模型概览仪表盘", conversation, "req-1", [], FIRST_GRANT),
        )
        canvas = _applied_canvas(first, None)
        follow = _dash_config("继续处理未完成组件", conversation, "req-2", canvas["widgets"], FIRST_GRANT, request_turn=2)
        follow["configurable"]["extra_config"]["dashboard_canvas"] = canvas
        second = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    {"i": "cover-copy", "name": "覆盖率副本", "valueConfig": {"chartType": "gauge", "dataSource": 27, "selectedFields": ["coverage"]}}
                ],
            },
            "current",
            follow,
        )
    assert first.get("success") is True, first
    assert "pageAction" not in (second.get("data") or {})
    assert [item.get("i") for item in _page_layout(second)] == []


def test_deleted_cover_is_not_rebuilt_on_continue(monkeypatch):
    _patch_dashboard(monkeypatch)
    conversation = "conv-deleted-cover"
    with override_settings(CACHES=_locmem("canvas-deleted-cover")):
        first = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": _first_dashboard_layout()[:4]},
            "current",
            _dash_config("帮我做一个 CMDB 模型概览仪表盘", conversation, "req-1", [], FIRST_GRANT),
        )
        remaining = [item for item in _applied_canvas(first, None)["widgets"] if item["i"] != "cover"]
        canvas = _applied_canvas(first, remaining, revision=3)
        follow = _dash_config("继续处理未完成组件", conversation, "req-2", remaining, FIRST_GRANT, request_turn=2)
        follow["configurable"]["extra_config"]["dashboard_canvas"] = canvas
        second = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    {"i": "cover", "name": "覆盖率", "valueConfig": {"chartType": "gauge", "dataSource": 27, "selectedFields": ["coverage"]}},
                    {"i": "cover-new", "name": "覆盖率新卡", "valueConfig": {"chartType": "gauge", "dataSource": 27, "selectedFields": ["coverage"]}},
                ],
            },
            "current",
            follow,
        )
        added = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    {"i": "cover-again", "name": "覆盖率", "valueConfig": {"chartType": "gauge", "dataSource": 27, "selectedFields": ["coverage"]}}
                ],
            },
            "current",
            _dash_config("帮我新建一个覆盖率图表", conversation, "req-3", remaining, FIRST_GRANT, request_turn=3),
        )
    assert "pageAction" not in (second.get("data") or {})
    written = _page_layout(added)
    assert [item["i"] for item in written] == ["cover-again"]
    assert written[0]["valueConfig"]["dataSource"] == 27


def test_stale_canvas_refuse_does_not_redeliver_first_four(monkeypatch):
    _patch_dashboard(monkeypatch)
    conversation = "conv-stale-refuse"
    with override_settings(CACHES=_locmem("canvas-stale-refuse")):
        first = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": _first_dashboard_layout()},
            "current",
            _dash_config("帮我做一个 CMDB 模型概览仪表盘", conversation, "req-1", [], FIRST_GRANT),
        )
        canvas = {
            "dashboardId": "7",
            "mode": "edit",
            "widgets": [{"i": "manual", "name": "手工组件", "valueConfig": {"chartType": "single", "dataSource": 27, "selectedFields": ["coverage"]}}],
            "canvasRevision": 2,
            "sessionEpoch": "e1",
            "requestTurn": 2,
            "lastWrite": {"proposalId": first["data"]["turn"]["proposalId"], "outcome": "refused", "appliedIds": []},
        }
        follow = _dash_config(CHOICE, conversation, "req-2", canvas["widgets"], FOLLOW_GRANT, request_turn=2, extra={"pending_question": PENDING})
        follow["configurable"]["extra_config"]["dashboard_canvas"] = canvas
        second = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": _first_dashboard_layout()},
            "current",
            follow,
        )
        after = recall_analysis_turn(conversation, ACTOR)
    written = _page_layout(second)
    assert [item["i"] for item in written] == ["klass"]
    assert _param_value(written[0], "classification_id") == "business_manage"
    waiting = {item.get("i"): item for item in after.get("openItems") or []}
    assert waiting["cover"]["awaitingApply"] is True
    assert waiting["inst"]["awaitingApply"] is True


def test_refused_first_delivery_choice_retries_original_ids(monkeypatch):
    _patch_dashboard(monkeypatch)
    conversation = "conv-195-refused-choice"
    pending = {
        **PENDING,
        "title": "请为分类下模型实例数选择模型分类",
        "question": "请选择 klass 的 classification_id",
    }
    with override_settings(CACHES=_locmem("canvas-195-refused-choice")):
        first = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": _first_dashboard_layout()},
            "current",
            _dash_config("帮我做一个 CMDB 模型概览仪表盘", conversation, "req-1", [], FIRST_GRANT),
        )
        proposal_id = first["data"]["turn"]["proposalId"]
        canvas = {
            "dashboardId": "7",
            "mode": "edit",
            "widgets": [],
            "canvasRevision": 1,
            "sessionEpoch": "e1",
            "requestTurn": 2,
            "lastWrite": {"proposalId": proposal_id, "outcome": "refused", "appliedIds": []},
        }
        follow = _dash_config(CHOICE, conversation, "req-2", [], FOLLOW_GRANT, request_turn=2, extra={"pending_question": pending})
        follow["configurable"]["extra_config"]["dashboard_canvas"] = canvas
        second = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": [_fifth_widget()]},
            "current",
            follow,
        )
    first_layout = _page_layout(first)
    assert [item["i"] for item in first_layout] == ["cover", "inst", "rank", "detail"]
    written = {item["i"]: item for item in _page_layout(second)}
    assert set(written) == {"cover", "inst", "rank", "detail", "klass"}
    assert written["cover"]["valueConfig"]["dataSource"] == 27
    assert written["inst"]["valueConfig"]["dataSource"] == 27
    assert written["rank"]["valueConfig"]["dataSource"] == 24
    assert written["detail"]["valueConfig"]["dataSource"] == 193
    assert written["klass"]["valueConfig"]["dataSource"] == 18
    assert _param_value(written["klass"], "classification_id") == "business_manage"


def test_refused_first_delivery_unresolvable_choice_writes_nothing(monkeypatch):
    _patch_dashboard(monkeypatch)
    conversation = "conv-195-refused-ambiguous"
    with override_settings(CACHES=_locmem("canvas-195-refused-ambiguous")):
        first = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": _two_pending_layout()},
            "current",
            _dash_config("帮我做一个 CMDB 模型概览仪表盘", conversation, "req-1", [], FIRST_GRANT),
        )
        canvas = {
            "dashboardId": "7",
            "mode": "edit",
            "widgets": [],
            "canvasRevision": 1,
            "sessionEpoch": "e1",
            "requestTurn": 2,
            "lastWrite": {"proposalId": first["data"]["turn"]["proposalId"], "outcome": "refused", "appliedIds": []},
        }
        follow = _dash_config(CHOICE, conversation, "req-2", [], FOLLOW_GRANT, request_turn=2, extra={"pending_question": PENDING})
        follow["configurable"]["extra_config"]["dashboard_canvas"] = canvas
        second = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    _fifth_widget([{"name": "classification_id", "value": "business_manage"}]),
                    {
                        "i": "other",
                        "name": "另一项分类统计",
                        "valueConfig": {
                            "chartType": "multiValue",
                            "dataSource": 18,
                            "multiValueLabelField": "model_name",
                            "multiValueValueField": "instance_count",
                            "dataSourceParams": [{"name": "classification_id", "value": "business_manage"}],
                        },
                    },
                    *_first_dashboard_layout()[:4],
                ],
            },
            "current",
            follow,
        )
    assert first.get("success") is True, first
    assert "pageAction" not in (second.get("data") or {})
    assert _page_layout(second) == []


def test_wrong_task_receipt_keeps_original_ids_unconfirmed(monkeypatch):
    _patch_dashboard(monkeypatch)
    conversation = "conv-wrong-receipt"
    with override_settings(CACHES=_locmem("canvas-wrong-receipt")):
        first = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": _first_dashboard_layout()[:4]},
            "current",
            _dash_config("帮我做一个 CMDB 模型概览仪表盘", conversation, "req-1", [], FIRST_GRANT),
        )
        canvas = {
            "dashboardId": "7",
            "mode": "edit",
            "widgets": [],
            "canvasRevision": 1,
            "sessionEpoch": "e1",
            "requestTurn": 2,
            "lastWrite": {"proposalId": "other-proposal", "outcome": "applied", "appliedIds": [{"submittedId": "cover", "appliedId": "cover"}]},
        }
        follow = _dash_config("继续处理未完成组件", conversation, "req-2", [], FOLLOW_GRANT, request_turn=2)
        follow["configurable"]["extra_config"]["dashboard_canvas"] = canvas
        second = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": _first_dashboard_layout()[:4]},
            "current",
            follow,
        )
        after = recall_analysis_turn(conversation, ACTOR)
    assert first.get("success") is True, first
    assert "pageAction" not in (second.get("data") or {})
    waiting = [item for item in after.get("openItems") or [] if item.get("i") in {"cover", "inst", "rank", "detail"}]
    assert waiting and all(item.get("awaitingApply") is True for item in waiting)


def test_explicit_screen_title_and_background_edits_still_deliver(monkeypatch):
    _patch_screen(monkeypatch)
    canvas = [
        {
            "id": "cpu",
            "kind": "widget",
            "chartType": "single",
            "title": "CPU",
            "valueConfig": {"chartType": "single", "dataSource": 27, "selectedFields": ["coverage"]},
        }
    ]
    title_grant = {
        "grants": [{"target": "*", "fields": ["*"], "create": True, "delete": False}],
        "exclude": [],
        "keep": [],
        "values": {},
        "requirements": [],
    }
    background_grant = {
        "grants": [{"target": "*", "fields": ["viewport", "background"], "create": False, "delete": False}],
        "exclude": [],
        "keep": [],
        "values": {},
        "requirements": [],
    }
    with override_settings(CACHES=_locmem("canvas-chrome-edit")):
        titled = prepare_screen_tool.func(
            {"schemaVersion": "1.0", "items": [{"id": "hero", "kind": "titleFrame", "content": "CPU 使用率趋势", "preset": "hero-1"}]},
            "current",
            _screen_config("给这个大屏加个标题叫 CPU 使用率趋势", "conv-screen-add-title", "req-1", canvas, title_grant),
        )
        backed = prepare_screen_tool.func(
            {"schemaVersion": "1.0", "items": [], "viewport": {"background": {"type": "color", "color": "blue"}}},
            "current",
            _screen_config("只把背景改成蓝色，图表保持原样", "conv-screen-bg", "req-1", canvas, background_grant),
        )
        overview = prepare_screen_tool.func(
            {"schemaVersion": "1.0", "items": [{"id": "hero", "kind": "titleFrame", "content": "数据概览", "preset": "hero-1"}]},
            "current",
            _screen_config("帮我搭一个数据概览", "conv-screen-overview-title", "req-1", [], title_grant),
        )
    titled_items = ((titled.get("data") or {}).get("pageAction") or {}).get("value", {}).get("proposal", {}).get("items") or []
    assert titled.get("success") is True, titled
    assert [item.get("id") for item in titled_items] == ["hero"]
    assert titled_items[0].get("content") == "CPU 使用率趋势"
    assert all(item.get("kind") != "widget" or item.get("id") == "cpu" for item in titled_items)
    backed_proposal = ((backed.get("data") or {}).get("pageAction") or {}).get("value", {}).get("proposal") or {}
    assert backed.get("success") is True, backed
    assert backed_proposal.get("viewport", {}).get("background") == {"type": "color", "color": "blue"}
    assert not (backed_proposal.get("items") or [])
    assert overview.get("success") is False
    assert "pageAction" not in (overview.get("data") or {})


def test_dashboard_background_edit_still_delivers(monkeypatch):
    _patch_dashboard(monkeypatch)
    canvas = [{"i": "cpu", "name": "CPU", "valueConfig": {"chartType": "single", "dataSource": 27, "selectedFields": ["coverage"]}}]
    grant = {
        "grants": [{"target": "*", "fields": ["otherConfig", "background"], "create": False, "delete": False}],
        "exclude": [],
        "keep": [],
        "values": {},
        "requirements": [],
    }
    with override_settings(CACHES=_locmem("canvas-dash-bg")):
        result = prepare_dashboard_tool.func(
            {"schemaVersion": "1.0", "layout": [], "otherConfig": {"background": "blue"}},
            "current",
            _dash_config("只把背景改成蓝色，图表保持原样", "conv-dash-bg", "req-1", canvas, grant),
        )
    proposal = ((result.get("data") or {}).get("pageAction") or {}).get("value", {}).get("proposal") or {}
    assert result.get("success") is True, result
    assert proposal.get("otherConfig", {}).get("background") == "blue"
    assert not (proposal.get("layout") or [])
