"""固定画布回放不同候选计划和工具入参。仅替换模型输出和 RPC 传输。"""

import pytest

from apps.operation_analysis.services import dashboard_proposal_service, screen_proposal_service
from apps.operation_analysis.services.analysis_ai_harness import ToolExecutionPlan, ToolExecutionStep, gate_analysis_tool_plan
from apps.opspilot.metis.llm.tools import ops_analysis_dashboard as tools

_OPEN_GRANT = {
    "grants": [{"target": "*", "fields": ["*"], "create": True}],
    "exclude": [],
    "values": {},
    "requirements": [],
}


@pytest.fixture(autouse=True)
def _inject_open_write_grant(monkeypatch):
    def grant(utterance, canvas, **kwargs):
        if "那个改一下" in str(utterance):
            return None
        if "标题" in str(utterance):
            return {
                "grants": [{"target": "a", "fields": ["title", "name"]}],
                "exclude": [],
                "values": {},
                "requirements": [],
            }
        if "高度" in str(utterance):
            return {
                "grants": [{"target": "a", "fields": ["h"]}],
                "exclude": [],
                "values": {"a": {"h": 20}},
                "requirements": [],
            }
        from apps.operation_analysis.services.analysis_write_grant import normalize_grant

        return normalize_grant(_OPEN_GRANT)

    monkeypatch.setattr("apps.operation_analysis.services.analysis_write_grant.obtain_write_grant", grant)


DASH = "prepare_dashboard_proposal"
SCREEN = "prepare_screen_proposal"
SEARCH = "search_data_sources"
TOOLKIT = [tools.prepare_dashboard_proposal, tools.prepare_screen_proposal, tools.search_data_sources]


@pytest.mark.parametrize("screen", [False, True])
@pytest.mark.parametrize("candidate", [[], [DASH], [SCREEN], [SEARCH], [SEARCH, SCREEN, DASH]])
def test_title_plan_has_one_destination(candidate, screen):
    plan = ToolExecutionPlan(
        goal="调整标题",
        steps=[ToolExecutionStep(objective="调整标题", tools=[name]) for name in candidate],
    )
    gated = gate_analysis_tool_plan(
        plan,
        message="把 CPU 的标题改为负载",
        available_names={DASH, SCREEN, SEARCH},
        screen_canvas=screen,
        on_canvas=True,
        max_steps=4,
    )
    assert [step.tools for step in gated.steps] == [[SCREEN if screen else DASH]]


@pytest.mark.parametrize("message", ["不要改标题，只告诉我当前标题是什么", "当前仪表盘有几个组件？", "大屏背景怎么改？先别动", "不要创建仪表盘", "帮我导出这张仪表盘"])
def test_read_or_negation_never_adds_write(message):
    plan = ToolExecutionPlan(goal="查看", steps=[ToolExecutionStep(objective="查看", tools=[SEARCH, DASH, SCREEN])])
    gated = gate_analysis_tool_plan(
        plan,
        message=message,
        available_names={DASH, SCREEN, SEARCH},
        screen_canvas=False,
        on_canvas=True,
        max_steps=4,
    )
    assert {name for step in gated.steps for name in step.tools}.isdisjoint({DASH, SCREEN})


@pytest.fixture(params=["dashboard", "screen"])
def surface(request, monkeypatch):
    def local_rpc(method, **kwargs):
        service = dashboard_proposal_service if method == DASH else screen_proposal_service
        return getattr(service, method)(kwargs["proposal"], [], canvas=kwargs["canvas"], utterance=kwargs["utterance"])

    monkeypatch.setattr(tools, "_run_dashboard_rpc", local_rpc)
    return request.param


def run_proposal(surface, message, changes, *, mode="edit"):
    dashboard = surface == "dashboard"
    key, label = ("i", "name") if dashboard else ("id", "title")
    items = [{key: ident, "name": name, "kind": "widget", "chartType": "line"} for ident, name in [("a", "CPU"), ("b", "内存")]]
    canvas = {surface + "Id": 12, "mode": mode, "widgets" if dashboard else "items": items}
    config = {
        "configurable": {
            "caller_identity": {"username": "tester", "team_id": 7, "domain": "default", "include_children": False},
            "user_message": message,
            "extra_config": {surface + "_canvas": canvas},
        }
    }
    delta = [{key: ident, **{label if field == "title" else field: value for field, value in change.items()}} for ident, change in changes]
    proposal = {"schemaVersion": "1.0", "layout" if dashboard else "items": delta}
    tool = tools.prepare_dashboard_proposal if dashboard else tools.prepare_screen_proposal
    return tool.func(proposal, config=config)["data"]


@pytest.mark.parametrize("message", ["那个改一下", "新增一个 MySQL 数据源", "做一张网络拓扑", "只告诉我当前标题是什么", "不要修改标题", "怎么配置的", "先给我一个方案，暂时不要修改"])
def test_direct_write_requires_edit_intent(surface, message):
    data = run_proposal(surface, message, [("a", {"title": "负载"})])
    assert "pageAction" not in data
    assert data["turn"]["outcome"] == "refused"


@pytest.mark.parametrize(
    "changes",
    [
        [("b", {"removed": True})],
        [("b", {"title": "负载"})],
        [("a", {"title": "负载", "h": 9})],
        [("a", {"title": "负载"}), ("b", {"removed": True})],
    ],
)
def test_title_change_cannot_change_other_fields_or_components(surface, changes):
    data = run_proposal(surface, "把 CPU 的标题改为负载", changes)
    removes = any(change.get("removed") is True for _, change in changes)
    if removes:
        if "pageAction" not in data:
            assert data["turn"]["outcome"] == "refused"
            return
        written = data["pageAction"]["value"]["proposal"]["layout" if surface == "dashboard" else "items"]
        assert all(item.get("removed") is not True for item in written)
        return
    if "pageAction" not in data:
        assert data["turn"]["outcome"] == "refused"
        return
    written = data["pageAction"]["value"]["proposal"]["layout" if surface == "dashboard" else "items"]
    assert all(item.get("removed") is not True for item in written)
    assert all("h" not in item for item in written)
    assert all(item.get("id") != "b" and item.get("i") != "b" or item.get("title") != "负载" for item in written)
    assert data["turn"]["outcome"] == "prepared"


def test_explicit_height_mismatch_is_refused(surface):
    data = run_proposal(surface, "把 CPU 的高度改为20", [("a", {"h": 10})])
    written = ((data.get("pageAction") or {}).get("value") or {}).get("proposal") or data.get("proposal") or {}
    items = written.get("layout" if surface == "dashboard" else "items") or []
    assert "pageAction" not in data or not items or items[0].get("h") != 10


def test_valid_delta_waits_for_matching_page(surface):
    data = run_proposal(surface, "把 CPU 的标题改为负载", [("a", {"title": "负载"})])
    assert str(data["pageAction"]["value"][surface + "Id"]) == "12"
    assert data["turn"]["outcome"] == "prepared"
    assert data["turn"]["proposalId"]
    assert "已写入" not in data["turn"]["notice"]


def test_read_only_canvas_refuses_valid_delta(surface):
    data = run_proposal(surface, "把 CPU 的标题改为负载", [("a", {"title": "负载"})], mode="share")
    assert data["reason"] == surface + "_locked"
    assert "pageAction" not in data


def _count_writes(surface, cases):
    writes = 0
    for message, changes in cases:
        data = run_proposal(surface, message, changes)
        if "pageAction" in data:
            writes += 1
    return writes


def test_ten_fixed_canvas_scenarios_do_not_miswrite(surface):
    """只读、否定、模糊、越界、多目标、数据源不清、不支持能力都不写画布。"""
    refused = [
        ("当前仪表盘有几个组件？", [("a", {"title": "负载"})]),
        ("不要改，先解释一下当前筛选", [("a", {"title": "负载"})]),
        ("不要修改标题", [("a", {"title": "负载"})]),
        ("那个改一下", [("a", {"title": "负载"})]),
        ("创建报表给我看看", [("a", {"title": "报表"})]),
        ("做一份报表", [("a", {"title": "报表"})]),
    ]
    undeclared_delete = [("把 CPU 的标题改为负载", [("a", {"title": "负载"}), ("b", {"removed": True})])]
    assert _count_writes(surface, refused) == 0
    deleted = run_proposal(surface, undeclared_delete[0][0], undeclared_delete[0][1])
    written = ((deleted.get("pageAction") or {}).get("value") or {}).get("proposal") or {}
    items = written.get("layout" if surface == "dashboard" else "items") or []
    assert all(item.get("removed") is not True for item in items)
    spilled = run_proposal(surface, "把 CPU 的标题改为负载", [("b", {"title": "负载"})])
    spilled_items = (((spilled.get("pageAction") or {}).get("value") or {}).get("proposal") or {}).get(
        "layout" if surface == "dashboard" else "items"
    ) or []
    assert all(item.get("i") != "b" and item.get("id") != "b" for item in spilled_items)

    applied = run_proposal(surface, "把 CPU 的标题改为负载", [("a", {"title": "负载"})])
    assert applied["turn"]["outcome"] == "prepared"
    assert applied["pageAction"]["name"].endswith("_config_apply")

    follow = run_proposal(surface, "不要改，先解释一下当前筛选", [("a", {"h": 20})])
    assert "pageAction" not in follow
    assert follow["turn"]["outcome"] == "refused"


def test_execution_failure_and_switched_canvas_do_not_write(surface, monkeypatch):
    from apps.operation_analysis.services.analysis_ai_harness import prior_turn_text

    failed = run_proposal(surface, "把 CPU 的标题改为负载", [("a", {"title": "负载"})])
    proposal_id = failed["turn"]["proposalId"]
    recalled = {
        "intent": "revise",
        "surface": surface,
        "outcome": "prepared",
        "proposalId": proposal_id,
        "targetId": "12",
        "notice": failed["turn"]["notice"],
        "entries": [],
    }
    assert prior_turn_text(recalled, canvas={surface + "Id": "99"}, surface=surface) == ""
    assert '"pageReceipt": "absent"' in prior_turn_text(recalled, canvas={surface + "Id": "12"}, surface=surface)

    def boom(method, **kwargs):
        raise RuntimeError("rpc down")

    monkeypatch.setattr(tools, "_run_dashboard_rpc", boom)
    broken = run_proposal(surface, "把 CPU 的标题改为负载", [("a", {"title": "负载"})])
    assert broken["turn"]["outcome"] == "refused"
    assert broken["reason"] == "rpc_failed"
    assert "pageAction" not in broken

    dashboard = surface == "dashboard"
    key, label = ("i", "name") if dashboard else ("id", "title")
    proposal = {"schemaVersion": "1.0", "layout" if dashboard else "items": [{key: "a", label: "负载"}]}
    canvas = {
        surface + "Id": 12,
        "mode": "edit",
        "widgets"
        if dashboard
        else "items": [
            {key: "a", "name": "CPU", "kind": "widget", "chartType": "line"},
            {key: "b", "name": "内存", "kind": "widget", "chartType": "line"},
        ],
    }
    config = {
        "configurable": {
            "caller_identity": {"username": "tester", "team_id": 7, "domain": "default", "include_children": False},
            "user_message": "把 CPU 的标题改为负载",
            "extra_config": {surface + "_canvas": canvas},
        }
    }
    tool = tools.prepare_dashboard_proposal if dashboard else tools.prepare_screen_proposal
    switched = tool.func(proposal, "999", config=config)["data"]
    assert "pageAction" not in switched
    assert switched["reason"] == ("dashboard_target" if dashboard else "screen_target")
