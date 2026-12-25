"""部分交付后，未创建组件按原编号续接，且不扩大已应用组件的写入范围。"""

from django.test import override_settings

from apps.operation_analysis.services.analysis_ai_harness import recall_analysis_turn
from apps.operation_analysis.services.dashboard_proposal_service import brief_from_source, prepare_dashboard_proposal
from apps.operation_analysis.services.screen_proposal_service import prepare_screen_proposal
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import flush_held_analysis_delivery
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal as prepare_dashboard_tool
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_screen_proposal as prepare_screen_tool

ACTOR = {"user": "alice", "team": 7}
FIRST_GRANT = {
    "grants": [
        {
            "target": "*",
            "fields": ["name", "title", "chartType", "x", "y", "w", "h", "appearance"],
            "create": True,
            "delete": False,
        }
    ],
    "exclude": [],
    "keep": [],
    "values": {},
    "requirements": [],
}
FOLLOW_GRANT = {
    "grants": [{"target": "*", "fields": [], "create": False, "delete": False}],
    "exclude": [],
    "keep": [],
    "values": {},
    "requirements": [],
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


BRIEFS = [
    _brief(11, ["single", "pie", "table", "multiValue"], [_text("status"), _number("total"), _text("model_name"), _number("instance_count")]),
    _brief(
        18,
        ["multiValue"],
        [_text("label"), _number("value")],
        params=[{"name": "classification_id", "alias_name": "模型分类", "type": "string", "required": True, "filterType": "params"}],
    ),
    _brief(193, ["multiValue", "pie", "table"], [_text("model_name"), _number("instance_count"), _text("classification_name")]),
]


def _screen_item(ident, title, chart, source, fields, **extra):
    config = {"chartType": chart, "dataSource": source, "fields": fields}
    if chart == "single":
        config["selectedFields"] = [item["name"] if isinstance(item, dict) else item for item in fields]
    item = {"id": ident, "kind": "widget", "chartType": chart, "title": title, "valueConfig": config}
    item.update(extra)
    return item


def _applied_canvas(items, proposal_id, request_turn=2):
    return {
        "screenId": "s1",
        "mode": "edit",
        "items": items,
        "canvasRevision": 2,
        "sessionEpoch": "e1",
        "requestTurn": request_turn,
        "lastWrite": {
            "proposalId": proposal_id,
            "outcome": "applied",
            "appliedIds": [{"submittedId": item["id"], "appliedId": item["id"]} for item in items],
        },
    }


def _screen_config(message, conversation, token, items, grant, request_turn=1, extra=None):
    canvas = {
        "screenId": "s1",
        "mode": "edit",
        "items": list(items or []),
        "canvasRevision": 1 if not items else 2,
        "sessionEpoch": "e1",
        "requestTurn": request_turn,
    }
    payload = {
        "configurable": {
            "conversation_key": conversation,
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": message,
            "extra_config": {"screen_canvas": canvas, **(extra or {})},
            "analysis_write_grant": grant,
            "_analysis_request_token": token,
        }
    }
    return payload


def _patch_screen(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: prepare_screen_proposal(
            kwargs["proposal"], BRIEFS, canvas=kwargs.get("canvas"), utterance=kwargs.get("utterance") or ""
        ),
    )


def _first_round_items():
    return [
        _screen_item("draft-1", "标题旁注", "single", 11, [{"name": "total"}]),
        _screen_item("draft-3", "分类实例分布", "pie", 193, [{"name": "classification_name"}, {"name": "instance_count"}]),
        _screen_item("draft-4", "模型明细清单", "table", 193, [{"name": "model_name"}, {"name": "instance_count"}]),
        _screen_item("draft-5", "主机分布", "pie", 11, [{"name": "status"}, {"name": "total"}]),
        _screen_item("draft-6", "实例总量", "single", 11, [{"name": "total"}]),
        _screen_item("draft-2", "模型实例规模", "multiValue", 18, [{"name": "label"}, {"name": "value"}]),
        {
            "id": "draft-7",
            "kind": "pie",
            "chartType": "bar",
            "title": "模型速览",
            "dataSource": 193,
            "fields": ["model_name", "instance_count"],
        },
    ]


def _deliver_partial(monkeypatch, conversation):
    _patch_screen(monkeypatch)
    config = _screen_config("帮我做一个 CMDB 模型概览大屏", conversation, "req-1", [], FIRST_GRANT)
    first = prepare_screen_tool.func({"schemaVersion": "1.0", "items": _first_round_items()}, "current", config)
    flushed = flush_held_analysis_delivery(config)
    delivered = first if first.get("success") else flushed
    return delivered, config


def _open_items(record):
    return [item for item in (record or {}).get("openItems") or [] if isinstance(item, dict)]


def test_partial_delivery_keeps_unfinished_widget_identities(monkeypatch):
    with override_settings(CACHES=_locmem("partial-open-items")):
        delivered, _config = _deliver_partial(monkeypatch, "conv-open-items")
        record = recall_analysis_turn("conv-open-items", ACTOR)
    assert delivered and delivered.get("success") is True, delivered
    ids = {item["id"] for item in delivered["data"]["pageAction"]["value"]["proposal"]["items"]}
    assert "draft-2" not in ids and "draft-7" not in ids
    open_ids = {item.get("i"): item for item in _open_items(record)}
    assert {"draft-2", "draft-7"} <= set(open_ids)
    assert ids <= set(open_ids)
    assert all(open_ids[ident].get("awaitingApply") is True for ident in ids)
    assert open_ids["draft-2"]["name"] == "模型实例规模"
    assert open_ids["draft-2"]["created"] is False
    assert open_ids["draft-2"]["reason"] == "param-required"
    assert open_ids["draft-7"]["name"] == "模型速览"
    assert open_ids["draft-7"]["created"] is False
    assert open_ids["draft-7"]["reason"] in {"screen-item-invalid", "screen-widget-rejected", "unknown_field"}


def _continue_after_partial(monkeypatch, conversation, message, grant=None, extra=None, request_turn=2):
    delivered, _first = _deliver_partial(monkeypatch, conversation)
    proposal_id = delivered["data"]["turn"]["proposalId"]
    applied = [
        {"id": item["id"], "name": item.get("title") or item.get("name"), "kind": item.get("kind"), "chartType": item.get("chartType")}
        for item in delivered["data"]["pageAction"]["value"]["proposal"]["items"]
    ]
    canvas = _applied_canvas(applied, proposal_id, request_turn=request_turn)
    config = _screen_config(message, conversation, "req-2", canvas["items"], grant or FOLLOW_GRANT, request_turn=request_turn, extra=extra)
    config["configurable"]["extra_config"]["screen_canvas"] = canvas
    return delivered, config, canvas


def test_confirmed_continue_delivers_only_draft_2_with_chosen_source(monkeypatch):
    message = "模型实例规模改用已验证可用的数据源（id 193），按模型名称展示实例数量"
    extra = {
        "pending_question": {
            "kind": "user_choice",
            "title": "模型实例规模改用哪个数据源",
            "user_requests": ["帮我做一个 CMDB 模型概览大屏", "两个组件都保留，继续修正"],
            "options": [
                {"key": message, "label": message},
                {"key": "keep-18", "label": "继续使用数据源 18"},
            ],
        }
    }
    with override_settings(CACHES=_locmem("partial-continue-193")):
        delivered, config, canvas = _continue_after_partial(monkeypatch, "conv-continue-193", "两个组件都保留，继续修正", extra=extra)
        keep = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-2", "模型实例规模", "multiValue", 18, [{"name": "label"}, {"name": "value"}])],
            },
            "current",
            config,
        )
        follow = _screen_config(message, "conv-continue-193", "req-3", canvas["items"], FOLLOW_GRANT, request_turn=3, extra=extra)
        follow["configurable"]["extra_config"]["screen_canvas"] = {**canvas, "requestTurn": 3}
        result = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [
                    _screen_item(
                        "draft-2",
                        "模型实例规模",
                        "multiValue",
                        193,
                        [{"name": "model_name"}, {"name": "instance_count"}],
                    )
                ],
            },
            "current",
            follow,
        )
        after = recall_analysis_turn("conv-continue-193", ACTOR)
    assert keep.get("success") is False
    assert "pageAction" not in (keep.get("data") or {})
    assert result.get("success") is True, result
    items = result["data"]["pageAction"]["value"]["proposal"]["items"]
    assert [item["id"] for item in items] == ["draft-2"]
    assert items[0]["valueConfig"]["dataSource"] == 193
    original = {item["id"] for item in delivered["data"]["pageAction"]["value"]["proposal"]["items"]}
    assert original == {"draft-1", "draft-3", "draft-4", "draft-5", "draft-6"}
    open_ids = {item.get("i"): item for item in _open_items(after)}
    assert "draft-7" in open_ids
    assert "draft-2" in open_ids
    assert open_ids["draft-2"].get("awaitingApply") is True
    assert (open_ids["draft-2"].get("decisions") or {}).get("dataSource") == 193


def test_unknown_id_cannot_borrow_unfinished_create_grant(monkeypatch):
    message = "两个组件都保留，继续修正"
    with override_settings(CACHES=_locmem("partial-unknown-id")):
        _delivered, config, _canvas = _continue_after_partial(monkeypatch, "conv-unknown", message)
        result = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-9", "额外组件", "multiValue", 193, [{"name": "model_name"}, {"name": "instance_count"}])],
            },
            "current",
            config,
        )
    assert result.get("success") is False
    assert "pageAction" not in (result.get("data") or {})
    pending = (result.get("data") or {}).get("pending") or []
    assert (result.get("data") or {}).get("reason") in {"write_scope", "unknown_widget_id"}
    assert (
        any(item.get("i") == "draft-9" and item.get("field") == "created" for item in pending)
        or (result.get("data") or {}).get("reason") == "unknown_widget_id"
    )


def test_applied_widget_change_without_grant_is_rejected(monkeypatch):
    message = "两个组件都保留，继续修正"
    with override_settings(CACHES=_locmem("partial-protect")):
        delivered, config, canvas = _continue_after_partial(monkeypatch, "conv-protect", message)
        target = canvas["items"][0]["id"]
        result = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [{"id": target, "kind": "widget", "title": "被改掉的标题", "chartType": "single"}],
            },
            "current",
            config,
        )
    assert result.get("success") is False
    assert "pageAction" not in (result.get("data") or {})


def test_chosen_source_rejects_other_source_even_with_params(monkeypatch):
    message = "模型实例规模改用数据源（id 193）"
    with override_settings(CACHES=_locmem("partial-source-lock")):
        _delivered, config, _canvas = _continue_after_partial(monkeypatch, "conv-source-lock", message)
        result = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [
                    {
                        "id": "draft-2",
                        "kind": "widget",
                        "chartType": "multiValue",
                        "title": "模型实例规模",
                        "valueConfig": {
                            "chartType": "multiValue",
                            "dataSource": 18,
                            "fields": [{"name": "label"}, {"name": "value"}],
                            "dataSourceParams": [{"name": "classification_id", "value": "aliyun"}],
                        },
                    }
                ],
            },
            "current",
            config,
        )
    data = result.get("data") or {}
    assert result.get("success") is False
    assert "pageAction" not in data
    pending = data.get("pending") or []
    assert data.get("reason") == "source_mismatch"
    assert any(item.get("field") == "dataSource" or item.get("reason") == "source_mismatch" for item in pending)


def test_missing_required_param_keeps_param_required_reason(monkeypatch):
    message = "两个组件都保留，继续修正"
    with override_settings(CACHES=_locmem("partial-param")):
        _delivered, config, _canvas = _continue_after_partial(monkeypatch, "conv-param", message)
        result = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-2", "模型实例规模", "multiValue", 18, [{"name": "label"}, {"name": "value"}])],
            },
            "current",
            config,
        )
    data = result.get("data") or {}
    assert result.get("success") is False
    assert data.get("reason") == "param-required"
    assert any(item.get("i") == "draft-2" for item in data.get("pending") or data.get("skipped") or [])


def test_unconfirmed_continue_does_not_open_create(monkeypatch):
    with override_settings(CACHES=_locmem("partial-unconfirmed")):
        delivered, _config = _deliver_partial(monkeypatch, "conv-unconfirmed")
        proposal_id = delivered["data"]["turn"]["proposalId"]
        applied = [
            {"id": item["id"], "name": item.get("title"), "kind": "widget"} for item in delivered["data"]["pageAction"]["value"]["proposal"]["items"]
        ]
        canvas = _applied_canvas(applied, proposal_id)
        config = _screen_config("先不要继续补组件", "conv-unconfirmed", "req-2", canvas["items"], FOLLOW_GRANT, request_turn=2)
        config["configurable"]["extra_config"]["screen_canvas"] = canvas
        result = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-2", "模型实例规模", "multiValue", 193, [{"name": "model_name"}, {"name": "instance_count"}])],
            },
            "current",
            config,
        )
    assert result.get("success") is False
    assert "pageAction" not in (result.get("data") or {})


def test_cancel_switch_and_stale_request_drop_open_create(monkeypatch):
    message = "两个组件都保留，继续修正"
    with override_settings(CACHES=_locmem("partial-drop")):
        _delivered, config, canvas = _continue_after_partial(monkeypatch, "conv-drop", message)
        cancel = _screen_config("取消", "conv-drop", "req-cancel", canvas["items"], FOLLOW_GRANT, request_turn=3)
        cancel["configurable"]["extra_config"]["screen_canvas"] = canvas
        cancelled = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-2", "模型实例规模", "multiValue", 193, [{"name": "model_name"}, {"name": "instance_count"}])],
            },
            "current",
            cancel,
        )
        switched_canvas = {**canvas, "screenId": "s9"}
        switched = _screen_config(message, "conv-drop", "req-switch", switched_canvas["items"], FOLLOW_GRANT, request_turn=4)
        switched["configurable"]["extra_config"]["screen_canvas"] = switched_canvas
        moved = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-2", "模型实例规模", "multiValue", 193, [{"name": "model_name"}, {"name": "instance_count"}])],
            },
            "current",
            switched,
        )
        late = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-2", "模型实例规模", "multiValue", 193, [{"name": "model_name"}, {"name": "instance_count"}])],
            },
            "current",
            config,
        )
        fresh = _screen_config("帮我再做一个主机概览大屏", "conv-drop", "req-new", canvas["items"], FOLLOW_GRANT, request_turn=5)
        fresh["configurable"]["extra_config"]["screen_canvas"] = {**canvas, "requestTurn": 5}
        restarted = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-2", "模型实例规模", "multiValue", 193, [{"name": "model_name"}, {"name": "instance_count"}])],
            },
            "current",
            fresh,
        )
    assert cancelled.get("success") is False
    assert "pageAction" not in (cancelled.get("data") or {})
    assert moved.get("success") is False
    assert "pageAction" not in (moved.get("data") or {})
    assert late.get("success") is False
    assert "pageAction" not in (late.get("data") or {})
    assert restarted.get("success") is False
    assert "pageAction" not in (restarted.get("data") or {})


def test_second_submit_after_delivery_is_already_delivered(monkeypatch):
    message = "模型实例规模改用数据源（id 193）"
    with override_settings(CACHES=_locmem("partial-once")):
        _delivered, config, _canvas = _continue_after_partial(monkeypatch, "conv-once", message)
        proposal = {
            "schemaVersion": "1.0",
            "items": [_screen_item("draft-2", "模型实例规模", "multiValue", 193, [{"name": "model_name"}, {"name": "instance_count"}])],
        }
        first = prepare_screen_tool.func(proposal, "current", config)
        second = prepare_screen_tool.func(proposal, "current", config)
    assert first.get("success") is True, first
    assert (second.get("data") or {}).get("reason") == "already_delivered"


def test_dashboard_partial_continuation_uses_the_same_open_items(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: prepare_dashboard_proposal(
            kwargs["proposal"], BRIEFS, canvas=kwargs.get("canvas"), utterance=kwargs.get("utterance") or ""
        ),
    )
    first_config = {
        "configurable": {
            "conversation_key": "conv-dash-open",
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": "搭一个模型概览",
            "extra_config": {
                "dashboard_canvas": {
                    "dashboardId": "7",
                    "mode": "edit",
                    "widgets": [],
                    "canvasRevision": 1,
                    "sessionEpoch": "e1",
                    "requestTurn": 1,
                }
            },
            "analysis_write_grant": FIRST_GRANT,
            "_analysis_request_token": "dash-1",
        }
    }
    with override_settings(CACHES=_locmem("partial-dash")):
        first = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    {"i": "draft-1", "name": "实例总量", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]}},
                    {
                        "i": "draft-2",
                        "name": "模型实例规模",
                        "valueConfig": {"chartType": "multiValue", "dataSource": 18, "fields": [{"name": "label"}, {"name": "value"}]},
                    },
                ],
            },
            "current",
            first_config,
        )
        flushed = flush_held_analysis_delivery(first_config)
        delivered = first if first.get("success") else flushed
        record = recall_analysis_turn("conv-dash-open", ACTOR)
        canvas = {
            "dashboardId": "7",
            "mode": "edit",
            "widgets": [{"i": "draft-1", "name": "实例总量"}],
            "canvasRevision": 2,
            "sessionEpoch": "e1",
            "requestTurn": 2,
            "lastWrite": {"proposalId": (delivered or {}).get("data", {}).get("turn", {}).get("proposalId"), "outcome": "applied"},
        }
        follow = {
            "configurable": {
                "conversation_key": "conv-dash-open",
                "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
                "user_message": "模型实例规模改用数据源（id 193）",
                "extra_config": {"dashboard_canvas": canvas},
                "analysis_write_grant": FOLLOW_GRANT,
                "_analysis_request_token": "dash-2",
            }
        }
        second = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    {
                        "i": "draft-2",
                        "name": "模型实例规模",
                        "valueConfig": {
                            "chartType": "multiValue",
                            "dataSource": 193,
                            "fields": [{"name": "model_name"}, {"name": "instance_count"}],
                        },
                    }
                ],
            },
            "current",
            follow,
        )
    assert delivered and delivered.get("success") is True, delivered
    assert any(item.get("i") == "draft-2" and item.get("created") is False for item in _open_items(record))
    assert second.get("success") is True, second
    layout = second["data"]["pageAction"]["value"]["proposal"]["layout"]
    assert [item["i"] for item in layout] == ["draft-2"]


STAR_FOLLOW = {
    "grants": [{"target": "*", "fields": ["*"], "create": False, "delete": False}],
    "exclude": [],
    "keep": [],
    "values": {},
    "requirements": [],
}
STAR_CREATE = {
    "grants": [{"target": "*", "fields": ["*"], "create": True, "delete": False}],
    "exclude": [],
    "keep": [],
    "values": {},
    "requirements": [],
}
NAME_GRANT = {
    "grants": [{"target": "模型实例规模", "fields": ["*"], "create": True, "delete": False}],
    "exclude": [],
    "keep": [],
    "values": {},
    "requirements": [],
}


def _draft_7_item():
    return {
        "id": "draft-7",
        "kind": "widget",
        "chartType": "table",
        "title": "模型速览",
        "valueConfig": {"chartType": "table", "dataSource": 193, "fields": [{"name": "model_name"}, {"name": "instance_count"}]},
    }


def test_star_fields_without_create_cannot_create_unknown_id(monkeypatch):
    with override_settings(CACHES=_locmem("partial-star-fields")):
        _delivered, config, _canvas = _continue_after_partial(monkeypatch, "conv-star-fields", "两个组件都保留，继续修正", grant=STAR_FOLLOW)
        result = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-9", "额外组件", "multiValue", 193, [{"name": "model_name"}, {"name": "instance_count"}])],
            },
            "current",
            config,
        )
    assert result.get("success") is False
    assert "pageAction" not in (result.get("data") or {})


def test_same_name_unknown_id_cannot_borrow_create(monkeypatch):
    with override_settings(CACHES=_locmem("partial-same-name")):
        _delivered, config, _canvas = _continue_after_partial(monkeypatch, "conv-same-name", "两个组件都保留，继续修正", grant=NAME_GRANT)
        result = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-9", "模型实例规模", "multiValue", 193, [{"name": "model_name"}, {"name": "instance_count"}])],
            },
            "current",
            config,
        )
    assert result.get("success") is False
    assert "pageAction" not in (result.get("data") or {})


def test_only_confirmed_open_item_can_be_created(monkeypatch):
    with override_settings(CACHES=_locmem("partial-only-draft-2")):
        _delivered, config, _canvas = _continue_after_partial(monkeypatch, "conv-only-draft-2", "只继续模型实例规模")
        blocked = prepare_screen_tool.func({"schemaVersion": "1.0", "items": [_draft_7_item()]}, "current", config)
    assert blocked.get("success") is False
    assert "pageAction" not in (blocked.get("data") or {})


def test_abandoned_open_item_is_not_created(monkeypatch):
    message = "放弃模型速览，继续模型实例规模"
    with override_settings(CACHES=_locmem("partial-abandon")):
        _delivered, config, canvas = _continue_after_partial(monkeypatch, "conv-abandon", message)
        blocked = prepare_screen_tool.func({"schemaVersion": "1.0", "items": [_draft_7_item()]}, "current", config)
        after_block = recall_analysis_turn("conv-abandon", ACTOR)
        created = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-2", "模型实例规模", "multiValue", 193, [{"name": "model_name"}, {"name": "instance_count"}])],
            },
            "current",
            config,
        )
        after = recall_analysis_turn("conv-abandon", ACTOR)
    assert blocked.get("success") is False
    assert "pageAction" not in (blocked.get("data") or {})
    assert "draft-7" not in {item.get("i") for item in _open_items(after_block)}
    assert "draft-2" in {item.get("i") for item in _open_items(after_block)}
    assert created.get("success") is True, created
    assert [item["id"] for item in created["data"]["pageAction"]["value"]["proposal"]["items"]] == ["draft-2"]
    assert "draft-7" not in {item.get("i") for item in _open_items(after)}
    assert any(item.get("i") == "draft-2" and item.get("awaitingApply") is True for item in _open_items(after))


def test_choice_card_title_does_not_bind_datasource(monkeypatch):
    extra = {
        "pending_question": {
            "kind": "user_choice",
            "title": "模型实例规模改用数据源（id 193）吗",
            "user_requests": ["帮我做一个 CMDB 模型概览大屏", "两个组件都保留，继续修正"],
            "options": [{"key": "继续用原来的", "label": "继续用原来的"}, {"key": "换一个", "label": "换一个"}],
        }
    }
    with override_settings(CACHES=_locmem("partial-card-title")):
        _delivered, config, _canvas = _continue_after_partial(monkeypatch, "conv-card-title", "继续用原来的", extra=extra)
        prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-2", "模型实例规模", "multiValue", 18, [{"name": "label"}, {"name": "value"}])],
            },
            "current",
            config,
        )
        after = recall_analysis_turn("conv-card-title", ACTOR)
    decisions = next(item.get("decisions") or {} for item in _open_items(after) if item.get("i") == "draft-2")
    assert decisions.get("dataSource") != 193


def test_delivered_open_item_waits_for_page_receipt(monkeypatch):
    message = "模型实例规模改用数据源（id 193）"
    with override_settings(CACHES=_locmem("partial-await-receipt")):
        _delivered, config, canvas = _continue_after_partial(monkeypatch, "conv-await-receipt", message)
        result = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-2", "模型实例规模", "multiValue", 193, [{"name": "model_name"}, {"name": "instance_count"}])],
            },
            "current",
            config,
        )
        after = recall_analysis_turn("conv-await-receipt", ACTOR)
        pending_canvas = {**canvas, "requestTurn": 3}
        retry = _screen_config("继续修正模型实例规模", "conv-await-receipt", "req-3", pending_canvas["items"], FOLLOW_GRANT, request_turn=3)
        retry["configurable"]["extra_config"]["screen_canvas"] = pending_canvas
        again = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-2", "模型实例规模", "multiValue", 193, [{"name": "model_name"}, {"name": "instance_count"}])],
            },
            "current",
            retry,
        )
    assert result.get("success") is True, result
    draft2 = next(item for item in _open_items(after) if item.get("i") == "draft-2")
    assert draft2.get("created") is False
    assert draft2.get("awaitingApply") is True
    assert (draft2.get("decisions") or {}).get("dataSource") == 193
    assert again.get("success") is False
    assert "pageAction" not in (again.get("data") or {})


def test_refused_receipt_allows_retry_of_same_open_item(monkeypatch):
    message = "模型实例规模改用数据源（id 193）"
    with override_settings(CACHES=_locmem("partial-refused")):
        _delivered, config, canvas = _continue_after_partial(monkeypatch, "conv-refused", message)
        first = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-2", "模型实例规模", "multiValue", 193, [{"name": "model_name"}, {"name": "instance_count"}])],
            },
            "current",
            config,
        )
        proposal_id = first["data"]["turn"]["proposalId"]
        refused_canvas = {
            **canvas,
            "requestTurn": 3,
            "lastWrite": {"proposalId": proposal_id, "outcome": "refused", "appliedIds": []},
        }
        retry = _screen_config(message, "conv-refused", "req-3", refused_canvas["items"], FOLLOW_GRANT, request_turn=3)
        retry["configurable"]["extra_config"]["screen_canvas"] = refused_canvas
        second = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-2", "模型实例规模", "multiValue", 193, [{"name": "model_name"}, {"name": "instance_count"}])],
            },
            "current",
            retry,
        )
        after = recall_analysis_turn("conv-refused", ACTOR)
    assert first.get("success") is True, first
    assert second.get("success") is True, second
    assert [item["id"] for item in second["data"]["pageAction"]["value"]["proposal"]["items"]] == ["draft-2"]
    assert any(item.get("i") == "draft-2" for item in _open_items(after))


def test_applied_receipt_closes_open_item_without_recreate(monkeypatch):
    message = "模型实例规模改用数据源（id 193）"
    with override_settings(CACHES=_locmem("partial-applied")):
        delivered, config, canvas = _continue_after_partial(monkeypatch, "conv-applied", message)
        first = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-2", "模型实例规模", "multiValue", 193, [{"name": "model_name"}, {"name": "instance_count"}])],
            },
            "current",
            config,
        )
        proposal_id = first["data"]["turn"]["proposalId"]
        applied_items = list(canvas["items"]) + [{"id": "draft-2", "name": "模型实例规模", "kind": "widget", "chartType": "multiValue"}]
        applied_canvas = {
            **canvas,
            "items": applied_items,
            "requestTurn": 3,
            "canvasRevision": 3,
            "lastWrite": {
                "proposalId": proposal_id,
                "outcome": "applied",
                "appliedIds": [{"submittedId": "draft-2", "appliedId": "draft-2"}],
            },
        }
        follow = _screen_config("继续修正模型实例规模", "conv-applied", "req-3", applied_items, FOLLOW_GRANT, request_turn=3)
        follow["configurable"]["extra_config"]["screen_canvas"] = applied_canvas
        again = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-2", "模型实例规模", "multiValue", 193, [{"name": "model_name"}, {"name": "instance_count"}])],
            },
            "current",
            follow,
        )
        after = recall_analysis_turn("conv-applied", ACTOR)
    assert first.get("success") is True, first
    assert "draft-2" not in {item.get("i") for item in _open_items(after)}
    assert again.get("success") is False
    assert "pageAction" not in (again.get("data") or {})


def test_late_receipt_does_not_close_current_open_item(monkeypatch):
    message = "模型实例规模改用数据源（id 193）"
    with override_settings(CACHES=_locmem("partial-late-receipt")):
        delivered, config, canvas = _continue_after_partial(monkeypatch, "conv-late-receipt", message)
        first = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-2", "模型实例规模", "multiValue", 193, [{"name": "model_name"}, {"name": "instance_count"}])],
            },
            "current",
            config,
        )
        stale_canvas = {
            **canvas,
            "requestTurn": 3,
            "lastWrite": {
                "proposalId": delivered["data"]["turn"]["proposalId"],
                "outcome": "applied",
                "appliedIds": [{"submittedId": "draft-2", "appliedId": "draft-2"}],
            },
        }
        follow = _screen_config("继续修正模型实例规模", "conv-late-receipt", "req-3", stale_canvas["items"], FOLLOW_GRANT, request_turn=3)
        follow["configurable"]["extra_config"]["screen_canvas"] = stale_canvas
        prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-2", "模型实例规模", "multiValue", 193, [{"name": "model_name"}, {"name": "instance_count"}])],
            },
            "current",
            follow,
        )
        after = recall_analysis_turn("conv-late-receipt", ACTOR)
    assert first.get("success") is True, first
    draft2 = next(item for item in _open_items(after) if item.get("i") == "draft-2")
    assert draft2.get("awaitingApply") is True
    assert draft2.get("created") is False


def test_continuation_star_create_grant_does_not_expand_existing_edits(monkeypatch):
    message = "两个组件都保留，继续修正"
    with override_settings(CACHES=_locmem("partial-star-create-edit")):
        _delivered, config, canvas = _continue_after_partial(monkeypatch, "conv-star-create-edit", message, grant=STAR_CREATE)
        draft3 = next(item for item in canvas["items"] if item["id"] == "draft-3")
        result = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [
                    _screen_item("draft-2", "模型实例规模", "multiValue", 193, [{"name": "model_name"}, {"name": "instance_count"}]),
                    {"id": "draft-3", "kind": "widget", "title": "被夹带改掉的标题", "chartType": draft3.get("chartType") or "pie"},
                ],
            },
            "current",
            config,
        )
    data = result.get("data") or {}
    items = ((data.get("pageAction") or {}).get("value") or {}).get("proposal", {}).get("items") or []
    assert not any(item.get("id") == "draft-3" and item.get("title") == "被夹带改掉的标题" for item in items)
    if result.get("success") is True:
        assert [item.get("id") for item in items] == ["draft-2"]
    else:
        assert "pageAction" not in data


def test_dashboard_continuation_star_create_grant_does_not_expand_existing_edits(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: prepare_dashboard_proposal(
            kwargs["proposal"], BRIEFS, canvas=kwargs.get("canvas"), utterance=kwargs.get("utterance") or ""
        ),
    )
    first_config = {
        "configurable": {
            "conversation_key": "conv-dash-star-edit",
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": "搭一个模型概览",
            "extra_config": {
                "dashboard_canvas": {
                    "dashboardId": "7",
                    "mode": "edit",
                    "widgets": [],
                    "canvasRevision": 1,
                    "sessionEpoch": "e1",
                    "requestTurn": 1,
                }
            },
            "analysis_write_grant": STAR_CREATE,
            "_analysis_request_token": "dash-1",
        }
    }
    with override_settings(CACHES=_locmem("partial-dash-star-edit")):
        first = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    {"i": "draft-1", "name": "实例总量", "valueConfig": {"chartType": "single", "dataSource": 11, "selectedFields": ["total"]}},
                    {
                        "i": "draft-2",
                        "name": "模型实例规模",
                        "valueConfig": {"chartType": "multiValue", "dataSource": 18, "fields": [{"name": "label"}, {"name": "value"}]},
                    },
                ],
            },
            "current",
            first_config,
        )
        flushed = flush_held_analysis_delivery(first_config)
        delivered = first if first.get("success") else flushed
        canvas = {
            "dashboardId": "7",
            "mode": "edit",
            "widgets": [{"i": "draft-1", "name": "实例总量"}],
            "canvasRevision": 2,
            "sessionEpoch": "e1",
            "requestTurn": 2,
            "lastWrite": {"proposalId": (delivered or {}).get("data", {}).get("turn", {}).get("proposalId"), "outcome": "applied"},
        }
        follow = {
            "configurable": {
                "conversation_key": "conv-dash-star-edit",
                "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
                "user_message": "模型实例规模改用数据源（id 193）",
                "extra_config": {"dashboard_canvas": canvas},
                "analysis_write_grant": STAR_CREATE,
                "_analysis_request_token": "dash-2",
            }
        }
        result = prepare_dashboard_tool.func(
            {
                "schemaVersion": "1.0",
                "layout": [
                    {
                        "i": "draft-2",
                        "name": "模型实例规模",
                        "valueConfig": {
                            "chartType": "multiValue",
                            "dataSource": 193,
                            "fields": [{"name": "model_name"}, {"name": "instance_count"}],
                        },
                    },
                    {"i": "draft-1", "name": "被夹带改掉的标题"},
                ],
            },
            "current",
            follow,
        )
    data = result.get("data") or {}
    layout = ((data.get("pageAction") or {}).get("value") or {}).get("proposal", {}).get("layout") or []
    assert delivered and delivered.get("success") is True, delivered
    assert not any(item.get("i") == "draft-1" and item.get("name") == "被夹带改掉的标题" for item in layout)
    if result.get("success") is True:
        assert [item.get("i") for item in layout] == ["draft-2"]
    else:
        assert "pageAction" not in data


def test_partial_receipt_restores_unapplied_open_item(monkeypatch):
    message = "模型实例规模改用数据源（id 193）"
    with override_settings(CACHES=_locmem("partial-unapplied")):
        _delivered, config, canvas = _continue_after_partial(monkeypatch, "conv-partial-unapplied", message)
        first = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-2", "模型实例规模", "multiValue", 193, [{"name": "model_name"}, {"name": "instance_count"}])],
            },
            "current",
            config,
        )
        proposal_id = first["data"]["turn"]["proposalId"]
        partial_canvas = {
            **canvas,
            "requestTurn": 3,
            "lastWrite": {
                "proposalId": proposal_id,
                "outcome": "partial",
                "appliedIds": [{"submittedId": "draft-1", "appliedId": "draft-1"}],
            },
        }
        retry = _screen_config(message, "conv-partial-unapplied", "req-3", partial_canvas["items"], FOLLOW_GRANT, request_turn=3)
        retry["configurable"]["extra_config"]["screen_canvas"] = partial_canvas
        second = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-2", "模型实例规模", "multiValue", 193, [{"name": "model_name"}, {"name": "instance_count"}])],
            },
            "current",
            retry,
        )
        after = recall_analysis_turn("conv-partial-unapplied", ACTOR)
    assert first.get("success") is True, first
    assert second.get("success") is True, second
    assert [item["id"] for item in second["data"]["pageAction"]["value"]["proposal"]["items"]] == ["draft-2"]
    draft2 = next(item for item in _open_items(after) if item.get("i") == "draft-2")
    assert draft2.get("awaitingApply") is True


def test_partial_receipt_without_applied_ids_keeps_awaiting(monkeypatch):
    message = "模型实例规模改用数据源（id 193）"
    with override_settings(CACHES=_locmem("partial-unclear")):
        _delivered, config, canvas = _continue_after_partial(monkeypatch, "conv-partial-unclear", message)
        first = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-2", "模型实例规模", "multiValue", 193, [{"name": "model_name"}, {"name": "instance_count"}])],
            },
            "current",
            config,
        )
        proposal_id = first["data"]["turn"]["proposalId"]
        unclear_canvas = {
            **canvas,
            "requestTurn": 3,
            "lastWrite": {"proposalId": proposal_id, "outcome": "partial", "appliedIds": []},
        }
        retry = _screen_config("继续修正模型实例规模", "conv-partial-unclear", "req-3", unclear_canvas["items"], FOLLOW_GRANT, request_turn=3)
        retry["configurable"]["extra_config"]["screen_canvas"] = unclear_canvas
        second = prepare_screen_tool.func(
            {
                "schemaVersion": "1.0",
                "items": [_screen_item("draft-2", "模型实例规模", "multiValue", 193, [{"name": "model_name"}, {"name": "instance_count"}])],
            },
            "current",
            retry,
        )
        after = recall_analysis_turn("conv-partial-unclear", ACTOR)
    assert first.get("success") is True, first
    draft2 = next(item for item in _open_items(after) if item.get("i") == "draft-2")
    assert draft2.get("awaitingApply") is True
    assert second.get("success") is False
    assert "pageAction" not in (second.get("data") or {})
