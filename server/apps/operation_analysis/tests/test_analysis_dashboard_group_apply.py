"""分组作为完整业务结果投递：归属授权成立时保留必要分组，失败时不留下悬空引用。"""

import json

from django.test import override_settings
from langchain_core.messages import ToolMessage

from apps.operation_analysis.services.dashboard_proposal_service import brief_from_source, prepare_dashboard_proposal
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal as prepare_dashboard_tool
from apps.opspilot.metis.llm.tools.ops_analysis_dashboard.canvas_closeout import canvas_delivery_notice

BRIEFS = [
    brief_from_source(
        {
            "id": 11,
            "name": "source-11",
            "chart_type": ["single", "bar", "pie", "line", "table"],
            "field_schema": [{"key": "total", "title": "total", "value_type": "number"}],
            "params": [{"name": "limit", "type": "number", "required": False}],
        }
    )
]


def _locmem(name):
    return {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": name}}


def _widget(ident, name, chart, x, y, w, h, source=11):
    return {
        "i": ident,
        "name": name,
        "x": x,
        "y": y,
        "w": w,
        "h": h,
        "valueConfig": {
            "chartType": chart,
            "dataSource": source,
            "selectedFields": ["total"],
            "dataSourceParams": [{"name": "limit", "value": 10}],
        },
    }


WIDGETS = [
    _widget("w1", "主机总数", "single", 0, 0, 8, 4),
    _widget("w2", "实例总数", "single", 8, 0, 8, 4),
    _widget("w3", "插件总数", "single", 16, 0, 8, 4),
    _widget("w4", "告警排行", "bar", 0, 4, 12, 8),
    _widget("w5", "告警分布", "pie", 12, 4, 12, 8),
    _widget("w6", "趋势", "line", 0, 12, 12, 8),
    _widget("w7", "明细", "table", 12, 12, 12, 8),
]


def _grant(*entries):
    return {"grants": list(entries), "exclude": [], "keep": [], "values": {}, "requirements": []}


GROUP_ALL = _grant({"target": "*", "fields": ["groupId"]})
GROUP_PARTIAL = _grant({"target": "w1", "fields": ["groupId"]}, {"target": "w2", "fields": ["groupId"]})
MOVE_EXISTING = _grant({"target": "w7", "fields": ["groupId"]})
TITLE_ONLY = _grant({"target": "w1", "fields": ["name"]})


def _canvas(widgets=None, groups=None):
    return {
        "dashboardId": "7",
        "mode": "edit",
        "widgets": list(widgets or WIDGETS),
        "groups": list(groups or []),
        "canvasRevision": 1,
        "sessionEpoch": "e1",
        "requestTurn": 1,
    }


def _config(message, conversation, grant, canvas=None, token="req-group"):
    return {
        "configurable": {
            "conversation_key": conversation,
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": message,
            "extra_config": {"dashboard_canvas": canvas or _canvas()},
            "analysis_write_grant": grant,
            "_analysis_request_token": token,
        }
    }


def _patch(monkeypatch):
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: prepare_dashboard_proposal(
            kwargs["proposal"], BRIEFS, canvas=kwargs.get("canvas"), utterance=kwargs.get("utterance") or ""
        ),
    )


def _proposal():
    return {
        "schemaVersion": "1.0",
        "groups": [
            {"i": "g-kpi", "name": "核心指标"},
            {"i": "g-alert", "name": "告警分析"},
            {"i": "g-detail", "name": "明细趋势"},
        ],
        "layout": [
            {"i": "w1", "groupId": "g-kpi"},
            {"i": "w2", "groupId": "g-kpi"},
            {"i": "w3", "groupId": "g-kpi"},
            {"i": "w4", "groupId": "g-alert"},
            {"i": "w5", "groupId": "g-alert"},
            {"i": "w6", "groupId": "g-detail"},
            {"i": "w7", "groupId": "g-detail"},
        ],
    }


def _delivered(result):
    value = ((result.get("data") or {}).get("pageAction") or {}).get("value") or {}
    return value.get("proposal") or {}, value.get("grant") or {}


def test_group_all_seven_widgets_delivers_groups_with_membership_grant(monkeypatch):
    _patch(monkeypatch)
    with override_settings(CACHES=_locmem("group-all")):
        result = prepare_dashboard_tool.func(_proposal(), "current", _config("给当前全部组件分组", "conv-group-all", GROUP_ALL))
    assert result.get("success") is True, result
    proposal, _grant_snapshot = _delivered(result)
    groups = {item["i"]: item["name"] for item in proposal.get("groups") or []}
    membership = {item["i"]: item.get("groupId") for item in proposal.get("layout") or []}
    assert groups == {"g-kpi": "核心指标", "g-alert": "告警分析", "g-detail": "明细趋势"}
    assert membership == {
        "w1": "g-kpi",
        "w2": "g-kpi",
        "w3": "g-kpi",
        "w4": "g-alert",
        "w5": "g-alert",
        "w6": "g-detail",
        "w7": "g-detail",
    }
    notice = canvas_delivery_notice(
        [ToolMessage(content=json.dumps(result, ensure_ascii=False), name="prepare_dashboard_proposal", tool_call_id="group-all")]
    )
    assert "已经分组" not in notice
    assert all(item["name"] in notice and item["i"] not in notice for item in WIDGETS)
    assert all("name" not in item for item in proposal["layout"])
    assert (result.get("data") or {}).get("delivered") is True


def test_delta_notice_names_changes_and_removals_without_extending_the_write(monkeypatch):
    _patch(monkeypatch)
    widgets = [{**item, "i": f"draft-{item['i']}"} for item in WIDGETS]
    changes = [
        {"i": "draft-w1", "w": 6},
        {"i": "draft-w2", "removed": True},
        {"i": "draft-w3", "name": "已安装插件"},
    ]
    grant = _grant(
        {"target": "draft-w1", "fields": ["w"]},
        {"target": "draft-w2", "fields": ["removed"], "delete": True},
        {"target": "draft-w3", "fields": ["name"]},
    )
    with override_settings(CACHES=_locmem("delta-notice")):
        config = _config("缩窄主机总数，去掉实例总数，插件总数改名为已安装插件", "conv-delta", grant, _canvas(widgets))
        result = prepare_dashboard_tool.func({"schemaVersion": "1.0", "layout": changes}, "current", config)
    assert result.get("success") is True, result
    proposal, _ = _delivered(result)
    assert {item["i"]: item for item in proposal["layout"]} == {item["i"]: item for item in changes}
    notice = canvas_delivery_notice(
        [ToolMessage(content=json.dumps(result, ensure_ascii=False), name="prepare_dashboard_proposal", tool_call_id="delta")]
    )
    assert "主机总数" in notice and "已安装插件" in notice
    assert "拟移除的组件：实例总数" in notice
    assert all(word not in notice for word in ("draft-", "插件总数", "告警排行", "已移除"))


def test_partial_grouping_only_changes_granted_widgets(monkeypatch):
    _patch(monkeypatch)
    proposal = {
        "schemaVersion": "1.0",
        "groups": [{"i": "g-kpi", "name": "核心指标"}],
        "layout": [
            {"i": "w1", "groupId": "g-kpi"},
            {"i": "w2", "groupId": "g-kpi"},
            {"i": "w3", "groupId": "g-kpi"},
        ],
    }
    with override_settings(CACHES=_locmem("group-partial")):
        result = prepare_dashboard_tool.func(proposal, "current", _config("只把主机总数和实例总数分组", "conv-group-partial", GROUP_PARTIAL))
    assert result.get("success") is True, result
    delivered, _grant_snapshot = _delivered(result)
    membership = {item["i"]: item.get("groupId") for item in delivered.get("layout") or []}
    assert membership.get("w1") == "g-kpi"
    assert membership.get("w2") == "g-kpi"
    assert "w3" not in membership
    assert [item["i"] for item in delivered.get("groups") or []] == ["g-kpi"]


def test_move_into_existing_group_does_not_create_another_group(monkeypatch):
    _patch(monkeypatch)
    canvas = _canvas(groups=[{"i": "g-alert", "name": "告警分析"}])
    canvas["widgets"] = [
        {**WIDGETS[3], "groupId": "g-alert"},
        {**WIDGETS[4], "groupId": "g-alert"},
        WIDGETS[6],
    ]
    proposal = {"schemaVersion": "1.0", "layout": [{"i": "w7", "groupId": "g-alert"}]}
    with override_settings(CACHES=_locmem("group-move")):
        result = prepare_dashboard_tool.func(proposal, "current", _config("把明细移到告警分析", "conv-group-move", MOVE_EXISTING, canvas))
    assert result.get("success") is True, result
    delivered, _grant_snapshot = _delivered(result)
    assert delivered.get("groups") in (None, [])
    assert delivered["layout"] == [{"i": "w7", "groupId": "g-alert"}]


def test_grouping_cannot_create_unrelated_chart(monkeypatch):
    _patch(monkeypatch)
    proposal = _proposal()
    proposal["layout"].append({"i": "extra", "name": "额外图表", "valueConfig": {"chartType": "bar", "dataSource": 11, "selectedFields": ["total"]}})
    with override_settings(CACHES=_locmem("group-extra")):
        result = prepare_dashboard_tool.func(proposal, "current", _config("给当前全部组件分组", "conv-group-extra", GROUP_ALL))
    assert result.get("success") is True, result
    delivered, _grant_snapshot = _delivered(result)
    assert all(item.get("i") != "extra" for item in delivered.get("layout") or [])
    assert {item["i"] for item in delivered.get("groups") or []} == {"g-kpi", "g-alert", "g-detail"}


def test_grouping_cannot_change_source_params_or_title(monkeypatch):
    _patch(monkeypatch)
    proposal = _proposal()
    proposal["layout"][0] = {
        "i": "w1",
        "groupId": "g-kpi",
        "name": "新标题",
        "valueConfig": {
            "chartType": "bar",
            "dataSource": 11,
            "selectedFields": ["total"],
            "dataSourceParams": [{"name": "limit", "value": 3}],
        },
    }
    with override_settings(CACHES=_locmem("group-config")):
        result = prepare_dashboard_tool.func(proposal, "current", _config("给当前全部组件分组", "conv-group-config", GROUP_ALL))
    assert result.get("success") is True, result
    delivered, _grant_snapshot = _delivered(result)
    first = next(item for item in delivered["layout"] if item["i"] == "w1")
    assert first.get("groupId") == "g-kpi"
    assert "name" not in first
    assert "valueConfig" not in first


def test_out_of_scope_membership_is_stripped(monkeypatch):
    _patch(monkeypatch)
    proposal = {
        "schemaVersion": "1.0",
        "groups": [{"i": "g-kpi", "name": "核心指标"}],
        "layout": [{"i": "w1", "groupId": "g-kpi"}, {"i": "w7", "groupId": "g-kpi"}],
    }
    with override_settings(CACHES=_locmem("group-scope")):
        result = prepare_dashboard_tool.func(proposal, "current", _config("只把主机总数分组", "conv-group-scope", GROUP_PARTIAL))
    delivered, _grant_snapshot = _delivered(result)
    membership = {item["i"]: item.get("groupId") for item in delivered.get("layout") or []}
    assert membership.get("w1") == "g-kpi"
    assert "w7" not in membership


def test_unauthorized_layout_fields_are_stripped(monkeypatch):
    _patch(monkeypatch)
    proposal = _proposal()
    proposal["layout"][0] = {"i": "w1", "groupId": "g-kpi", "x": 12, "y": 20, "w": 24, "h": 16}
    with override_settings(CACHES=_locmem("group-layout")):
        result = prepare_dashboard_tool.func(proposal, "current", _config("给当前全部组件分组", "conv-group-layout", GROUP_ALL))
    delivered, _grant_snapshot = _delivered(result)
    first = next(item for item in delivered["layout"] if item["i"] == "w1")
    assert first == {"i": "w1", "groupId": "g-kpi"}


def test_title_only_request_cannot_create_groups_or_leave_dangling_ids(monkeypatch):
    _patch(monkeypatch)
    proposal = {
        "schemaVersion": "1.0",
        "groups": [{"i": "g-new", "name": "新分组"}],
        "layout": [{"i": "w1", "name": "服务器总数", "groupId": "g-new"}],
    }
    with override_settings(CACHES=_locmem("group-title")):
        result = prepare_dashboard_tool.func(proposal, "current", _config("修改主机总数的标题", "conv-group-title", TITLE_ONLY))
    assert result.get("success") is True, result
    delivered, _grant_snapshot = _delivered(result)
    assert delivered.get("groups") in (None, [])
    assert delivered["layout"] == [{"i": "w1", "name": "服务器总数"}]


def test_title_only_request_strips_existing_group_position(monkeypatch):
    _patch(monkeypatch)
    canvas = _canvas(
        widgets=[
            WIDGETS[0],
            {**WIDGETS[3], "y": 12, "groupId": "g-alert"},
        ],
        groups=[{"i": "g-alert", "itemType": "group", "name": "告警分析", "x": 0, "y": 10, "w": 24, "h": 2}],
    )
    proposal = {
        "schemaVersion": "1.0",
        "groups": [{"i": "g-alert", "y": 1}],
        "layout": [{"i": "w1", "name": "服务器总数"}],
    }
    with override_settings(CACHES=_locmem("group-title-y")):
        result = prepare_dashboard_tool.func(proposal, "current", _config("修改主机总数的标题", "conv-group-title-y", TITLE_ONLY, canvas))
    assert result.get("success") is True, result
    delivered, _grant_snapshot = _delivered(result)
    assert delivered.get("groups") in (None, [])
    assert delivered["layout"] == [{"i": "w1", "name": "服务器总数"}]


def test_grouping_strips_unauthorized_existing_group_layout(monkeypatch):
    _patch(monkeypatch)
    canvas = _canvas(
        widgets=[{**WIDGETS[3], "groupId": "g-alert"}, WIDGETS[6]],
        groups=[{"i": "g-alert", "itemType": "group", "name": "告警分析", "x": 0, "y": 10, "w": 24, "h": 2}],
    )
    proposal = {
        "schemaVersion": "1.0",
        "groups": [{"i": "g-alert", "y": 1, "name": "新名字"}],
        "layout": [
            {
                "i": "w7",
                "groupId": "g-alert",
                "valueConfig": {
                    "chartType": "bar",
                    "dataSource": 11,
                    "selectedFields": ["total"],
                    "dataSourceParams": [{"name": "limit", "value": 3}],
                },
            }
        ],
    }
    with override_settings(CACHES=_locmem("group-move-strip")):
        result = prepare_dashboard_tool.func(proposal, "current", _config("把明细移到告警分析", "conv-group-move-strip", MOVE_EXISTING, canvas))
    assert result.get("success") is True, result
    delivered, _grant_snapshot = _delivered(result)
    assert delivered.get("groups") in (None, [])
    assert delivered["layout"] == [{"i": "w7", "groupId": "g-alert"}]


def test_repeat_delivery_keeps_once_only_guard(monkeypatch):
    _patch(monkeypatch)
    config = _config("给当前全部组件分组", "conv-group-once", GROUP_ALL)
    with override_settings(CACHES=_locmem("group-once")):
        first = prepare_dashboard_tool.func(_proposal(), "current", config)
        second = prepare_dashboard_tool.func(_proposal(), "current", config)
    assert first.get("success") is True, first
    assert (second.get("data") or {}).get("reason") == "already_delivered"
    assert "pageAction" not in (second.get("data") or {})
