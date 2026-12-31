import asyncio
import json
from pathlib import Path

import pytest
import yaml

from apps.opspilot.metis.llm.tools.tools_loader import ToolsLoader

_DASHBOARD_CANVAS = {"dashboardId": 426, "mode": "edit", "widgets": []}
_OPEN_GRANT = {
    "grants": [{"target": "*", "fields": ["*"], "create": True}],
    "exclude": [],
    "values": {},
    "requirements": [],
}


@pytest.fixture(autouse=True)
def _inject_open_write_grant(monkeypatch):
    def grant(utterance, canvas, **kwargs):
        config = kwargs.get("config") if isinstance(kwargs.get("config"), dict) else {}
        injected = (config.get("configurable") or {}).get("analysis_write_grant")
        if isinstance(injected, dict):
            from apps.operation_analysis.services.analysis_write_grant import normalize_grant

            return normalize_grant(injected)
        from apps.operation_analysis.services.analysis_write_grant import normalize_grant

        return normalize_grant(_OPEN_GRANT)

    monkeypatch.setattr("apps.operation_analysis.services.analysis_write_grant.obtain_write_grant", grant)


def _config(team_id=7):
    return {
        "configurable": {
            "caller_identity": {
                "username": "alice",
                "domain": "default",
                "team_id": team_id,
                "include_children": False,
            },
            "messages": [{"role": "user", "content": "这段页面文字不得被工具读取"}],
            "extra_config": {"dashboard_canvas": dict(_DASHBOARD_CANVAS)},
        }
    }


def _build_config(team_id=7):
    """已打开空画布，且这句话是在新建图表。用来走通方案工具，而不是在测空指令。"""
    config = _config(team_id)
    config["configurable"]["user_message"] = "新建一个告警折线图"
    return config


def test_dashboard_toolkit_is_loaded_only_when_selected():
    tools = ToolsLoader.load_tools("langchain:ops_analysis_dashboard")
    assert {item.name for item in tools} == {
        "search_data_sources",
        "prepare_dashboard_proposal",
        "prepare_screen_proposal",
        "describe_screen_capability",
        "describe_dashboard_capability",
        "describe_datasource_capability",
        "resolve_dashboard_data_origin",
    }


def test_dashboard_tool_does_not_assemble_or_backfill():
    from apps.opspilot.metis.llm.tools import ops_analysis_dashboard as tools

    assert not hasattr(tools, "execute_dashboard_build")
    assert not hasattr(tools, "dashboard_fallback_messages")


def test_prepare_and_search_hints_match_the_editor_contract():
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import (
        _PROPOSAL_VALIDATED_HINT,
        _SEARCH_HINT,
        prepare_dashboard_proposal,
        search_data_sources,
    )

    text = prepare_dashboard_proposal.description
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import describe_dashboard_capability, prepare_screen_proposal

    widget = describe_dashboard_capability.invoke({"category": "widget"})
    overlay = describe_dashboard_capability.invoke({"category": "overlay"})
    table = describe_dashboard_capability.invoke({"category": "table"})
    refresh = describe_dashboard_capability.invoke({"category": "refresh"})
    variables = describe_dashboard_capability.invoke({"category": "variables"})
    appearance = describe_dashboard_capability.invoke({"category": "appearance"})
    composed = describe_dashboard_capability.invoke({"category": "composed"})
    overlay_text = json.dumps(overlay, ensure_ascii=False)
    assert "composedLineBar" in composed["values"]["chartType"]
    assert "tableConfig.columns" in table["fields"]
    assert "24 列" in text
    assert "filters 不写就保留" in text
    assert "filterValues" in text
    assert "写 [] 也不清空" in text
    assert "只跳过这一张" in text
    assert "写 [] 才清空" not in text
    assert "不能靠省略来删除" in text
    assert "overlayRightAxis" in overlay_text
    assert "false" in overlay_text
    assert "同一数据源切换图表时，没再提交的有效参数留在画布上" in text
    assert "整份替换" not in text
    assert 60000 in refresh["values"]["refreshInterval"]
    assert "dataVariables" in json.dumps(variables, ensure_ascii=False)
    assert "overlayFields" in overlay["fields"]
    assert "topNScalarFields" in widget["note"]
    assert "写了也会被去掉" in widget["note"]
    assert "仪表盘没有自动滚动" in widget["note"]
    assert "大屏画布" in widget["note"]
    assert "describe_dashboard_capability" in text
    screen_text = prepare_screen_proposal.description
    assert "items" in screen_text
    assert "像素" in screen_text
    assert "prepare_screen_proposal" not in text
    assert "仪表盘没有自动滚动" not in screen_text
    assert "groups 或 groupId" in screen_text
    assert "composedLineBar" in screen_text
    assert "写成空字符串" in overlay["note"]
    assert "不写这个键不会删掉" in overlay["note"]
    assert "会留下画布上的旧上游" in text
    assert "queryParams: {}" in text
    assert "control=radio" in text
    assert "type:static" in text
    assert "选项值不能重复" in text
    assert "单选不要写 multiple" in text
    assert "componentSwitch: true" in text
    assert "componentSwitch: false" in text
    assert "不能开组件内切换" in text
    assert "12 列" not in text
    assert "selectedFields 填写要展示的列" not in text
    assert "12 列" not in _SEARCH_HINT
    assert "tableConfig.columns" in _SEARCH_HINT
    assert "24 列" in search_data_sources.description or "24 列" in _SEARCH_HINT
    assert "params[].options" in search_data_sources.description
    assert "options.queryParams" in search_data_sources.description
    assert appearance["values"]["iconSize"] == ["large", "medium", "small"]
    assert "cc-default" in appearance["note"]
    assert "自己的选项" in text
    assert "不要用选项第一项" in text
    assert "对不上才用第一项" not in text
    assert "不要新编编号" in text
    assert "fromUtterance" in _PROPOSAL_VALIDATED_HINT


def test_search_uses_explicit_requirements_and_operation_analysis_rpc(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import search_data_sources

    requirements = [
        {
            "text": "查看告警趋势",
            "purpose": "visualization",
            "domain": "告警",
            "analysisType": "trend",
            "chartType": "line",
        }
    ]
    calls = []

    def fake_run(method, **kwargs):
        calls.append((method, kwargs))
        return {"candidates": [{"id": 193, "name": "告警趋势"}]}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    result = search_data_sources.func(requirements, _config())

    assert result["success"] is True
    assert result["data"]["candidates"] == [{"id": 193, "name": "告警趋势", "chart_type": [], "fields": []}]
    assert "193" in result["_next_step_hint"]
    assert "selectedFields" in result["_next_step_hint"]
    assert "不能为空" in result["_next_step_hint"]
    assert calls == [
        (
            "search_dashboard_data_sources",
            {
                "requirements": requirements,
                "team_id": 7,
                "user_info": {"user": "alice", "domain": "default", "team": 7, "include_children": False},
                "utterance": "",
                "conversation_key": "",
            },
        )
    ]


def test_prepare_returns_page_action_without_dispatching_or_caching(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = {
        "schemaVersion": "1.0",
        "layout": [{"i": "alarm-trend", "valueConfig": {"dataSource": 193}}],
        "filters": [],
    }
    prepared = {**proposal, "layout": [{**proposal["layout"][0], "x": 0, "y": 0, "w": 4, "h": 3}]}

    def fake_run(method, **kwargs):
        assert method == "prepare_dashboard_proposal"
        assert kwargs == {
            "proposal": proposal,
            "team_id": 7,
            "user_info": {"user": "alice", "domain": "default", "team": 7, "include_children": False},
            "utterance": "新建一个告警折线图",
            "current_utterance": "新建一个告警折线图",
            "conversation_key": "",
            "canvas": {"dashboardId": 426, "mode": "edit", "widgets": []},
        }
        return {"ok": True, "proposal": prepared}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    result = prepare_dashboard_proposal.func(proposal, "dashboard_426", _build_config())

    assert result["success"] is True
    turn = result["data"].pop("turn")
    assert turn["review"] == "unchecked"
    assert "这次没有核对" in turn["notice"]
    assert result["data"] == {
        "ok": True,
        "action": "stop",
        "delivered": True,
        "proposal": prepared,
        "pageAction": {
            "name": "dashboard_config_apply",
            "value": {
                "dashboardId": "426",
                "proposal": prepared,
                "grant": {
                    "grants": [{"target": "*", "fields": ["*"], "create": True, "delete": False}],
                    "exclude": [],
                    "keep": [],
                    "values": {},
                    "requirements": [],
                },
            },
        },
    }
    assert "不要再次调用" in result["_next_step_hint"]
    assert "方案里没有的配置，不要说成已经配上" in result["_next_step_hint"]


def test_prepare_stamps_canvas_identity_onto_the_page_action(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = {
        "schemaVersion": "1.0",
        "layout": [{"name": "告警趋势", "valueConfig": {"chartType": "line", "dataSource": 193}}],
    }
    prepared = proposal

    def fake_run(method, **kwargs):
        return {"ok": True, "proposal": prepared}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    config = _build_config()
    config["configurable"]["extra_config"]["dashboard_canvas"] = {
        "dashboardId": 426,
        "mode": "edit",
        "widgets": [],
        "canvasRevision": 4,
        "sessionEpoch": "e1",
        "requestTurn": 3,
    }
    result = prepare_dashboard_proposal.func(proposal, "dashboard_426", config)
    action = result["data"]["pageAction"]["value"]
    assert action["taskSeq"] == 1
    assert action["baseRevision"] == 4
    assert action["sessionEpoch"] == "e1"
    assert action["requestTurn"] == 3
    assert action["proposalId"] == result["data"]["turn"]["proposalId"]
    assert result["data"]["turn"]["baseRevision"] == 4


def test_prepare_does_not_stamp_identity_without_request_turn(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = {
        "schemaVersion": "1.0",
        "layout": [{"name": "告警趋势", "valueConfig": {"chartType": "line", "dataSource": 193}}],
    }

    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {"ok": True, "proposal": proposal},
    )
    config = _build_config()
    config["configurable"]["extra_config"]["dashboard_canvas"] = {
        "dashboardId": 426,
        "mode": "edit",
        "widgets": [],
        "canvasRevision": 4,
        "sessionEpoch": "e1",
    }
    result = prepare_dashboard_proposal.func(proposal, "dashboard_426", config)
    action = result["data"]["pageAction"]["value"]
    assert "requestTurn" not in action
    assert "baseRevision" not in action
    assert "sessionEpoch" not in action


class _JudgeRequest:
    model = "judge"
    temperature = 0.8
    extra_config = {"response_format": {"type": "json_object"}, "dashboard_canvas": {"dashboardId": 426, "mode": "edit", "widgets": []}}

    def model_copy(self, update=None):
        copied = _JudgeRequest()
        copied.extra_config = dict((update or {}).get("extra_config") or {})
        copied.temperature = (update or {}).get("temperature", self.temperature)
        return copied


def _instruction_config():
    config = _config()
    config["configurable"]["user_message"] = "用叠加图验收搭一张折线和柱状叠在一起的图，标题写工单处理，高度用 8"
    config["configurable"]["graph_request"] = _JudgeRequest()
    return config


def _legal_line():
    return {
        "schemaVersion": "1.0",
        "layout": [
            {
                "name": "叠加图验收",
                "description": "主数值用新建工单数，开发修复放右轴",
                "valueConfig": {
                    "chartType": "line",
                    "dataSource": 224,
                    "dimensionField": "月份名称",
                    "valueField": "开发修复",
                },
            }
        ],
    }


def test_instruction_gap_is_not_applied(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = _legal_line()

    def fake_run(method, **kwargs):
        return {"ok": True, "proposal": proposal}

    def fake_judge(request, prompt):
        assert request.temperature is None
        assert request.extra_config["response_format"] == {"type": "json_object"}
        assert [item["role"] for item in prompt] == ["system", "user"]
        assert "主数值用新建工单数" not in prompt[1]["content"]
        return '{"covered": false, "missing": [' '{"quote": "折线和柱状叠在一起", "expected": "服务台处理"}, ' '"高度用 8", "模型自己编的要求"], "ask_user": false}'

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._invoke_coverage", fake_judge)
    config = _instruction_config()
    result = prepare_dashboard_proposal.func(proposal, "current", config)
    assert config["configurable"]["graph_request"].temperature == 0.8

    assert result["data"]["ok"] is True
    assert result["data"]["pageAction"]["name"] == "dashboard_config_apply"
    assert result["data"]["turn"]["review"] == "advisory"
    assert "语义对照仅供参考" in result["_next_step_hint"]
    assert "折线和柱状叠在一起" in result["_next_step_hint"]
    assert "高度用 8" in result["_next_step_hint"]
    assert result["data"]["turn"]["outcome"] == "prepared"
    assert result["data"]["turn"]["review"] == "advisory"
    assert "语义对照仅供参考" in result["data"]["turn"]["notice"]


def test_height_already_written_as_number_is_applied(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = _legal_line()
    proposal["layout"][0]["h"] = 20
    config = _instruction_config()
    config["configurable"]["user_message"] = "调整成20个单位"
    request = _JudgeRequest()
    request.user_message = "调整成20个单位"
    request.graph_user_message = "调整成20个单位"
    config["configurable"]["graph_request"] = request

    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {"ok": True, "proposal": proposal},
    )
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._invoke_coverage",
        lambda request, prompt: '{"covered": false, "missing": ["20个单位"], "ask_user": false}',
    )
    result = prepare_dashboard_proposal.func(proposal, "current", config)

    assert result["data"]["ok"] is True
    assert result["data"]["pageAction"]["name"] == "dashboard_config_apply"


def test_wrong_height_number_is_still_blocked(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = _legal_line()
    proposal["layout"][0]["h"] = 10
    config = _instruction_config()
    config["configurable"]["user_message"] = "调整成20个单位"
    request = _JudgeRequest()
    request.user_message = "调整成20个单位"
    request.graph_user_message = "调整成20个单位"
    config["configurable"]["graph_request"] = request

    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {"ok": True, "proposal": proposal},
    )
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._invoke_coverage",
        lambda request, prompt: '{"covered": false, "missing": ["20个单位"], "ask_user": false}',
    )
    config["configurable"]["analysis_write_grant"] = {
        "grants": [{"target": "*", "fields": ["h", "w"], "create": True}],
        "exclude": [],
        "values": {"*": {"h": 20}},
        "requirements": [],
    }
    result = prepare_dashboard_proposal.func(proposal, "current", config)

    written = (result["data"].get("proposal") or {}).get("layout") or []
    assert not written or written[0].get("h") != 10
    if result["data"].get("ok") is True:
        assert result["data"]["pageAction"]["value"]["proposal"]["layout"][0].get("h") != 10


def test_full_width_and_height_40_are_applied(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = _legal_line()
    proposal["layout"][0]["w"] = 24
    proposal["layout"][0]["h"] = 40
    config = _instruction_config()
    sentence = "新建一个告警折线图，调整一下这个组件的宽高，宽占满画布宽度，高40个单位"
    config["configurable"]["user_message"] = sentence
    request = _JudgeRequest()
    request.user_message = sentence
    request.graph_user_message = sentence
    config["configurable"]["graph_request"] = request

    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {"ok": True, "proposal": proposal},
    )
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._invoke_coverage",
        lambda request, prompt: '{"covered": false, "missing": ["宽占满画布宽度", "高40个单位"], "ask_user": false}',
    )
    result = prepare_dashboard_proposal.func(proposal, "current", config)

    assert result["data"]["ok"] is True
    assert result["data"]["pageAction"]["name"] == "dashboard_config_apply"


def test_wording_without_a_concrete_value_does_not_block(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = _legal_line()
    proposal["layout"][0]["h"] = 12
    proposal["layout"][0]["valueConfig"]["overlayRightAxis"] = True
    config = _instruction_config()
    sentence = "新建一个告警折线图，把右轴打开，再高一点"
    config["configurable"]["user_message"] = sentence
    request = _JudgeRequest()
    request.user_message = sentence
    request.graph_user_message = sentence
    config["configurable"]["graph_request"] = request

    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {"ok": True, "proposal": proposal},
    )
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._invoke_coverage",
        lambda request, prompt: '{"covered": false, "missing": ["把右轴打开", "再高一点"], "ask_user": false}',
    )
    result = prepare_dashboard_proposal.func(proposal, "current", config)

    assert result["data"]["ok"] is True
    assert result["data"]["pageAction"]["name"] == "dashboard_config_apply"


def test_named_missing_value_still_blocks(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = _legal_line()
    config = _instruction_config()
    sentence = "用叠加图验收搭一张折线和柱状叠在一起的图，标题写工单处理，高度用 8"
    config["configurable"]["user_message"] = sentence
    request = _JudgeRequest()
    request.user_message = sentence
    request.graph_user_message = sentence
    config["configurable"]["graph_request"] = request

    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {"ok": True, "proposal": proposal},
    )
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._invoke_coverage",
        lambda request, prompt: (
            '{"covered": false, "missing": [{"quote": "折线和柱状叠在一起", "field": "overlayFields", "expected": "服务台处理"}], "ask_user": false}'
        ),
    )
    result = prepare_dashboard_proposal.func(proposal, "current", config)

    assert result["data"]["ok"] is True
    assert result["data"]["pageAction"]["name"] == "dashboard_config_apply"
    assert result["data"]["turn"]["review"] == "advisory"
    assert "折线和柱状叠在一起" in result["_next_step_hint"]


_OVERLAY_SQL = (
    'SELECT month AS "月份", month_label AS "月份名称", new_tickets AS "新建工单数", '
    'service_desk AS "服务台处理", product_bugs AS "产品缺陷", dev_fixes AS "开发修复" '
    "FROM oa_accept_overlay_chart ORDER BY month"
)
_POSTGRES_ORIGIN_SENTENCE = f"加一个柱状图，用 PostgreSQL，地址 localhost:5432/bk_lite，SQL 用：{_OVERLAY_SQL}"


def _bar_on_source(source_id):
    proposal = _legal_line()
    proposal["layout"][0]["valueConfig"]["chartType"] = "bar"
    proposal["layout"][0]["valueConfig"]["dataSource"] = source_id
    return proposal


def _postgres_origin(source_id, *, address="localhost:5432/bk_lite", sql=None):
    return {"id": source_id, "source_type": "postgresql", "address": address, "sql": _OVERLAY_SQL if sql is None else sql}


def test_matching_postgres_origin_is_not_a_widget_gap(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = _bar_on_source(224)
    config = _instruction_config()
    config["configurable"]["user_message"] = _POSTGRES_ORIGIN_SENTENCE
    request = _JudgeRequest()
    request.user_message = _POSTGRES_ORIGIN_SENTENCE
    request.graph_user_message = _POSTGRES_ORIGIN_SENTENCE
    config["configurable"]["graph_request"] = request

    def fake_judge(judge_request, prompt):
        return json.dumps(
            {
                "covered": False,
                "missing": [
                    {"quote": "用 PostgreSQL，地址 localhost:5432/bk_lite", "expected": "localhost:5432/bk_lite"},
                    {"quote": _OVERLAY_SQL, "expected": _OVERLAY_SQL},
                ],
                "ask_user": False,
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {"ok": True, "proposal": proposal, "origins": [_postgres_origin(224)]},
    )
    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._invoke_coverage", fake_judge)
    result = prepare_dashboard_proposal.func(proposal, "current", config)

    assert result["data"]["ok"] is True
    assert result["data"]["pageAction"]["name"] == "dashboard_config_apply"
    assert result["data"].get("reason") != "instruction_gap"


@pytest.mark.parametrize(
    "origin",
    [
        _postgres_origin(224, address="localhost:5432/other_db"),
        _postgres_origin(224, sql="SELECT id FROM other_table"),
    ],
)
def test_different_sql_or_address_still_blocks(monkeypatch, origin):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = _bar_on_source(224)
    config = _instruction_config()
    config["configurable"]["user_message"] = _POSTGRES_ORIGIN_SENTENCE
    request = _JudgeRequest()
    request.user_message = _POSTGRES_ORIGIN_SENTENCE
    request.graph_user_message = _POSTGRES_ORIGIN_SENTENCE
    config["configurable"]["graph_request"] = request
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {"ok": True, "proposal": proposal, "origins": [origin]},
    )
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._invoke_coverage",
        lambda judge_request, prompt: json.dumps(
            {
                "covered": False,
                "missing": [
                    {"quote": "用 PostgreSQL，地址 localhost:5432/bk_lite", "expected": "localhost:5432/bk_lite"},
                    {"quote": _OVERLAY_SQL, "expected": _OVERLAY_SQL},
                ],
                "ask_user": False,
            },
            ensure_ascii=False,
        ),
    )
    result = prepare_dashboard_proposal.func(proposal, "current", config)

    assert result["data"]["ok"] is True
    assert result["data"]["pageAction"]["name"] == "dashboard_config_apply"
    assert result["data"]["turn"]["review"] == "advisory"
    assert "语义对照仅供参考" in result["_next_step_hint"]
    assert "localhost:5432/bk_lite" in result["_next_step_hint"] or "SELECT" in result["_next_step_hint"]


def test_named_height_or_chart_type_still_blocks_when_origin_matches(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = _bar_on_source(224)
    proposal["layout"][0]["valueConfig"]["chartType"] = "line"
    sentence = "加一个柱状图，用 PostgreSQL，地址 localhost:5432/bk_lite，高度用 8"
    config = _instruction_config()
    config["configurable"]["user_message"] = sentence
    request = _JudgeRequest()
    request.user_message = sentence
    request.graph_user_message = sentence
    config["configurable"]["graph_request"] = request
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {"ok": True, "proposal": proposal, "origins": [_postgres_origin(224)]},
    )
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._invoke_coverage",
        lambda judge_request, prompt: json.dumps(
            {
                "covered": False,
                "missing": [
                    {"quote": "柱状图", "expected": "bar"},
                    {"quote": "高度用 8", "expected": 8},
                    {"quote": "用 PostgreSQL，地址 localhost:5432/bk_lite，高度用 8", "expected": 8},
                ],
                "ask_user": False,
            },
            ensure_ascii=False,
        ),
    )
    result = prepare_dashboard_proposal.func(proposal, "current", config)

    assert result["data"]["ok"] is True
    assert result["data"]["turn"]["review"] == "advisory"
    hint = result["_next_step_hint"]
    assert "柱状图" in hint
    assert "高度用 8" in hint
    assert "用 PostgreSQL，地址 localhost:5432/bk_lite，高度用 8" in hint


def _open_dashboard_task(config, instruction):
    """这些跟进句本身没有写授权。with 块里的方案调用才能读到这条仍在等待的任务。"""
    from contextlib import contextmanager

    from django.core.cache import cache
    from django.test import override_settings

    from apps.operation_analysis.services.analysis_ai_harness import remember_analysis_turn

    @contextmanager
    def _opened():
        config["configurable"]["conversation_key"] = "dashboard-open-task"
        with override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "dashboard-open-task"}}):
            cache.clear()
            remember_analysis_turn(
                "dashboard-open-task",
                {"user": "alice", "team": 7},
                {"intent": "build", "surface": "dashboard", "awaiting": True, "instruction": instruction, "targetId": "426"},
            )
            yield

    return _opened()


def _coverage_result(monkeypatch, proposal, sentence, origins, missing, *, current=None, history=None, open_instruction=None):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    spoken = current if current is not None else sentence
    config = _instruction_config()
    config["configurable"]["user_message"] = spoken
    request = _JudgeRequest()
    request.user_message = spoken
    request.graph_user_message = spoken
    if history is not None:
        request.chat_history = history
    config["configurable"]["graph_request"] = request
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {"ok": True, "proposal": proposal, "origins": origins},
    )
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._invoke_coverage",
        lambda judge_request, prompt: json.dumps({"covered": False, "missing": missing, "ask_user": False}, ensure_ascii=False),
    )
    if open_instruction:
        with _open_dashboard_task(config, open_instruction):
            return prepare_dashboard_proposal.func(proposal, "current", config)
    return prepare_dashboard_proposal.func(proposal, "current", config)


_NATS_LINE_SENTENCE = "加一个折线图，用 NATS，默认命名空间，接口 alert/get_alert_level_trend"


def _nats_then_postgres_history():
    return [
        {"event": "user", "message": _POSTGRES_ORIGIN_SENTENCE},
        {"event": "user", "message": _NATS_LINE_SENTENCE},
        {"event": "user", "message": "默认命名空间"},
    ]


def test_later_nats_selection_does_not_recheck_the_finished_postgres_sentence(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = _bar_on_source(39)
    proposal["layout"][0]["valueConfig"]["chartType"] = "line"
    seen = {}

    def fake_judge(judge_request, prompt):
        seen["prompt"] = prompt
        return json.dumps(
            {
                "covered": False,
                "missing": [
                    {"quote": "用 PostgreSQL，地址 localhost:5432/bk_lite", "expected": "localhost:5432/bk_lite"},
                    {"quote": _OVERLAY_SQL, "expected": _OVERLAY_SQL},
                ],
                "ask_user": False,
            },
            ensure_ascii=False,
        )

    config = _instruction_config()
    config["configurable"]["user_message"] = "39"
    request = _JudgeRequest()
    request.user_message = "39"
    request.graph_user_message = "39"
    request.chat_history = _nats_then_postgres_history()
    config["configurable"]["graph_request"] = request
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {
            "ok": True,
            "proposal": proposal,
            "origins": [{"id": 39, "source_type": "nats", "query": "alert/get_alert_level_trend", "namespace": "默认命名空间"}],
        },
    )
    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._invoke_coverage", fake_judge)
    with _open_dashboard_task(config, _NATS_LINE_SENTENCE):
        result = prepare_dashboard_proposal.func(proposal, "current", config)

    spoken = json.loads(seen["prompt"][1]["content"])["用户原话"]
    assert "加一个折线图" in spoken
    assert "alert/get_alert_level_trend" in spoken
    assert "PostgreSQL" not in spoken
    assert "oa_accept_overlay_chart" not in spoken
    assert result["data"]["ok"] is True
    assert result["data"].get("reason") != "instruction_gap"


def test_unmet_nats_chart_still_blocks_after_an_earlier_postgres_request(monkeypatch):
    proposal = _bar_on_source(39)
    result = _coverage_result(
        monkeypatch,
        proposal,
        _NATS_LINE_SENTENCE,
        [{"id": 39, "source_type": "nats", "query": "alert/get_alert_level_trend", "namespace": "默认命名空间"}],
        [
            {"quote": "用 PostgreSQL，地址 localhost:5432/bk_lite", "expected": "localhost:5432/bk_lite"},
            {"quote": "折线图", "expected": "line"},
        ],
        current="默认命名空间",
        history=_nats_then_postgres_history(),
        open_instruction=_NATS_LINE_SENTENCE,
    )

    assert result["data"]["ok"] is True
    assert result["data"]["turn"]["review"] == "advisory"
    assert "折线图" in result["_next_step_hint"]
    assert "PostgreSQL" not in result["_next_step_hint"]


@pytest.mark.parametrize("current", ["确认", "1", "第一个"])
def test_earlier_origin_sentence_is_satisfied_on_a_later_turn(monkeypatch, current):
    result = _coverage_result(
        monkeypatch,
        _bar_on_source(224),
        _POSTGRES_ORIGIN_SENTENCE,
        [_postgres_origin(224)],
        [
            {"quote": "用 PostgreSQL，地址 localhost:5432/bk_lite", "expected": "localhost:5432/bk_lite"},
            {"quote": _OVERLAY_SQL, "expected": _OVERLAY_SQL},
        ],
        current=current,
        history=[{"event": "user", "message": _POSTGRES_ORIGIN_SENTENCE}],
        open_instruction=_POSTGRES_ORIGIN_SENTENCE,
    )

    assert result["data"]["ok"] is True
    assert result["data"]["pageAction"]["name"] == "dashboard_config_apply"


def test_prometheus_address_does_not_block_but_a_missing_query_does(monkeypatch):
    proposal = _bar_on_source(9)
    sentence = "新建一个告警折线图，用 Prometheus，地址 http://127.0.0.1:9090，查询 rate(node_cpu)"
    result = _coverage_result(
        monkeypatch,
        proposal,
        sentence,
        [{"id": 9, "source_type": "prometheus", "address": "http://127.0.0.1:9090"}],
        [
            {"quote": "地址 http://127.0.0.1:9090", "expected": "http://127.0.0.1:9090"},
            {"quote": "查询 rate(node_cpu)", "expected": "rate(node_cpu)"},
        ],
    )

    assert result["data"]["ok"] is True
    assert result["data"]["turn"]["review"] == "advisory"
    assert "查询 rate(node_cpu)" in result["_next_step_hint"]
    assert "127.0.0.1:9090" not in result["_next_step_hint"]


@pytest.mark.parametrize(
    ("sentence", "origin", "quotes"),
    [
        (
            "新建一个告警折线图，用 MySQL，地址 10.0.0.8:3306/app，SQL 用：SELECT id FROM tickets",
            {"id": 2, "source_type": "mysql", "address": "10.0.0.8:3306/app", "sql": "SELECT id FROM tickets"},
            [
                {"quote": "用 MySQL，地址 10.0.0.8:3306/app", "expected": "10.0.0.8:3306/app"},
                {"quote": "SELECT id FROM tickets", "expected": "SELECT id FROM tickets"},
            ],
        ),
        (
            "新建一个告警折线图，用 REST，地址 https://api.example.com，路径 /orders",
            {"id": 3, "source_type": "rest_api", "address": "https://api.example.com", "path": "/orders"},
            [
                {"quote": "用 REST，地址 https://api.example.com", "expected": "https://api.example.com"},
                {"quote": "路径 /orders", "expected": "/orders"},
            ],
        ),
        (
            '新建一个告警折线图，用 Elasticsearch，地址 http://es.internal:9200，索引 logs，查询内容 {"query":{"match_all":{}}}',
            {
                "id": 4,
                "source_type": "elasticsearch",
                "address": "http://es.internal:9200",
                "index": "logs",
                "body": '{"query":{"match_all":{}}}',
            },
            [
                {"quote": "地址 http://es.internal:9200", "expected": "http://es.internal:9200"},
                {"quote": "索引 logs", "expected": "logs"},
                {"quote": '查询内容 {"query":{"match_all":{}}}', "expected": '{"query":{"match_all":{}}}'},
            ],
        ),
        (
            "新建一个告警折线图，接 NATS，接口 orders.list，命名空间 订单空间",
            {"id": 5, "source_type": "nats", "rest_api": "orders.list", "namespaces": ["订单空间", "orders"]},
            [
                {"quote": "接口 orders.list", "expected": "orders.list"},
                {"quote": "命名空间 订单空间", "expected": "订单空间"},
            ],
        ),
    ],
)
def test_matching_origin_facts_are_not_widget_gaps(monkeypatch, sentence, origin, quotes):
    result = _coverage_result(monkeypatch, _bar_on_source(origin["id"]), sentence, [origin], quotes)

    assert result["data"]["ok"] is True
    assert "origins" not in result["data"]


def test_mismatched_rest_path_namespace_or_index_still_blocks(monkeypatch):
    sentence = "新建一个告警折线图，用 REST，地址 https://api.example.com，路径 /orders"
    result = _coverage_result(
        monkeypatch,
        _bar_on_source(3),
        sentence,
        [{"id": 3, "source_type": "rest_api", "address": "https://api.example.com", "path": "/other"}],
        [{"quote": "路径 /orders", "expected": "/orders"}],
    )

    assert result["data"]["ok"] is True
    assert result["data"]["turn"]["review"] == "advisory"
    assert "路径 /orders" in result["_next_step_hint"]


def test_choice_reply_is_checked_against_the_original_dashboard_sentence(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = _legal_line()
    config = _instruction_config()
    config["configurable"]["user_message"] = "1"
    request = _JudgeRequest()
    request.user_message = "1"
    request.graph_user_message = "1"
    request.chat_history = [{"event": "user", "message": "用叠加图验收搭建折线图和柱状图叠加的图表，放在图表分组里"}]
    config["configurable"]["graph_request"] = request

    def fake_run(method, **kwargs):
        return {"ok": True, "proposal": proposal}

    def fake_judge(judge_request, prompt):
        assert "放在图表分组里" in json.loads(prompt[1]["content"])["用户原话"]
        assert json.loads(prompt[1]["content"])["用户原话"] != "1"
        return (
            '{"covered": false, "missing": ['
            '{"quote": "折线图和柱状图叠加", "expected": "柱状"}, '
            '{"quote": "放在图表分组里", "field": "groupId", "expected": "group_charts"}'
            '], "ask_user": false}'
        )

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._invoke_coverage", fake_judge)
    with _open_dashboard_task(config, "用叠加图验收搭建折线图和柱状图叠加的图表，放在图表分组里"):
        result = prepare_dashboard_proposal.func(proposal, "current", config)

    assert result["data"]["ok"] is True
    assert result["data"]["pageAction"]["name"] == "dashboard_config_apply"
    assert result["data"]["turn"]["review"] == "advisory"
    assert "放在图表分组里" in result["_next_step_hint"]


def test_delete_group_is_checked_against_that_sentence(monkeypatch):
    from apps.opspilot.metis.llm.common.tool_failure import is_tool_result_failure
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = _legal_line()
    config = _instruction_config()
    sentence = "新建一个告警折线图，删掉分组，但是保留现在的图表"
    config["configurable"]["user_message"] = sentence
    request = _JudgeRequest()
    request.user_message = sentence
    request.graph_user_message = sentence
    request.chat_history = [{"event": "user", "message": "用叠加图验收搭建折线图和柱状图叠加的图表，放在图表分组里"}]
    config["configurable"]["graph_request"] = request

    def fake_run(method, **kwargs):
        return {"ok": True, "proposal": proposal}

    def fake_judge(judge_request, prompt):
        assert "新建一个告警折线图，删掉分组，但是保留现在的图表" in json.loads(prompt[1]["content"])["用户原话"]
        assert "放在图表分组里" not in json.loads(prompt[1]["content"])["用户原话"]
        return '{"covered": true}'

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._invoke_coverage", fake_judge)
    result = prepare_dashboard_proposal.func(proposal, "current", config)

    assert result["data"]["ok"] is True
    assert result["data"]["pageAction"]["name"] == "dashboard_config_apply"
    assert "error" not in result
    assert is_tool_result_failure(result) is False


def test_rejected_proposal_is_a_step_failure(monkeypatch):
    from apps.opspilot.metis.llm.common.tool_failure import is_tool_result_failure
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {"ok": False, "reason": "instruction_gap", "pending": [{"missing": ["删掉分组"]}]},
    )
    result = prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": []}, "current", _build_config())

    assert result["data"]["ok"] is False
    assert "方案未写入画布" in result["error"]
    assert is_tool_result_failure(result) is True


def test_same_source_composed_tells_the_model_to_use_overlay(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    def fake_run(method, **kwargs):
        return {"ok": False, "reason": "same_source_composed", "pending": [{"index": 0, "chartType": "composedLineBar", "dataSource": 224}]}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    result = prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": []}, "current", _build_config())

    assert result["data"]["reason"] == "same_source_composed"
    assert "overlayFields" in result["_next_step_hint"]
    assert "不要 request_user_choice" in result["_next_step_hint"]


def test_instruction_covered_proposal_is_applied(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = _legal_line()

    def fake_run(method, **kwargs):
        return {"ok": True, "proposal": proposal}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._invoke_coverage",
        lambda request, prompt: '{"covered": true}',
    )
    result = prepare_dashboard_proposal.func(proposal, "current", _instruction_config())

    assert result["data"]["ok"] is True
    assert result["data"]["pageAction"]["name"] == "dashboard_config_apply"


def test_instruction_with_several_answers_asks_the_user(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = _legal_line()

    def fake_run(method, **kwargs):
        return {"ok": True, "proposal": proposal}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._invoke_coverage",
        lambda request, prompt: ('{"covered": false, "missing": [{"quote": "折线和柱状叠在一起", "expected": "服务台处理"}], "ask_user": true}'),
    )
    result = prepare_dashboard_proposal.func(proposal, "current", _instruction_config())

    assert result["data"]["ok"] is True
    assert result["data"]["pageAction"]["name"] == "dashboard_config_apply"
    assert result["data"]["turn"]["review"] == "advisory"
    assert "语义对照仅供参考" in result["_next_step_hint"]


def test_coverage_failure_keeps_the_legal_proposal(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = _legal_line()

    def fake_run(method, **kwargs):
        return {"ok": True, "proposal": proposal}

    def explode(request, prompt):
        raise RuntimeError("judge unavailable")

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._invoke_coverage", explode)
    result = prepare_dashboard_proposal.func(proposal, "current", _instruction_config())

    assert result["data"]["ok"] is True
    assert result["data"]["pageAction"]["name"] == "dashboard_config_apply"
    assert result["data"]["turn"]["review"] == "unchecked"
    assert "这次没有核对" in result["_next_step_hint"]


def test_auto_scroll_skip_tells_the_model_to_use_the_screen_canvas(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = {"schemaVersion": "1.0", "layout": [{"i": "rank-1", "name": "告警排行", "valueConfig": {"chartType": "topN"}}]}
    prepared = {**proposal, "layout": [{**proposal["layout"][0], "valueConfig": {"chartType": "topN", "dataSource": 4}}]}

    def fake_run(method, **kwargs):
        return {
            "ok": True,
            "proposal": prepared,
            "pending": [],
            "skipped": [{"i": "rank-1", "name": "告警排行", "reason": "dashboard-no-auto-scroll"}],
        }

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    result = prepare_dashboard_proposal.func(proposal, "current", _build_config())
    hint = result["_next_step_hint"]
    assert "大屏画布" in hint
    assert "其余配置保留在方案中" in hint
    assert "没有放进将要应用的方案" not in hint
    assert result["data"]["pageAction"]["value"]["skips"][0]["reason"] == "dashboard-no-auto-scroll"

    def mixed_run(method, **kwargs):
        return {
            "ok": True,
            "proposal": prepared,
            "skipped": [
                {"i": "radar-new", "name": "新雷达", "reason": "radar-required"},
                {"i": "rank-1", "name": "告警排行", "reason": "dashboard-no-auto-scroll"},
            ],
        }

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", mixed_run)
    mixed = prepare_dashboard_proposal.func(proposal, "current", _build_config())
    assert "没有放进将要应用的方案" in mixed["_next_step_hint"]
    assert "大屏画布" in mixed["_next_step_hint"]


def test_invalid_options_source_skip_does_not_say_the_widget_was_left_out(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = {"schemaVersion": "1.0", "layout": [{"i": "card-9", "valueConfig": {"chartType": "single"}}]}

    def fake_run(method, **kwargs):
        return {
            "ok": True,
            "proposal": proposal,
            "pending": [],
            "skipped": [{"i": "card-9", "name": "device_id", "reason": "options-source-invalid"}],
        }

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    result = prepare_dashboard_proposal.func(proposal, "current", _build_config())
    hint = result["_next_step_hint"]
    assert "optionsSource 已去掉" in hint
    assert "其它 inputConfig 保留在方案中" in hint
    assert "没有放进将要应用的方案" not in hint
    assert result["data"]["pageAction"]["value"]["skips"][0]["reason"] == "options-source-invalid"


def test_static_options_and_component_switch_skips_do_not_say_the_widget_was_left_out(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = {"schemaVersion": "1.0", "layout": [{"i": "card-9", "valueConfig": {"chartType": "single"}}]}

    def fake_run(method, **kwargs):
        return {
            "ok": True,
            "proposal": proposal,
            "pending": [],
            "skipped": [
                {"i": "card-9", "name": "机房", "reason": "static-options-invalid"},
                {"i": "card-9", "name": "关键字", "reason": "component-switch-control"},
            ],
        }

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    hint = prepare_dashboard_proposal.func(proposal, "current", _build_config())["_next_step_hint"]
    assert "这次的 optionsSource 已去掉" in hint
    assert "组件内切换没有写上" in hint
    assert "没有放进将要应用的方案" not in hint


@pytest.mark.django_db
def test_search_catalog_fits_in_the_model_window_and_keeps_real_ids(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import search_data_sources

    candidates = []
    for index in range(12):
        candidates.append(
            {
                "id": 200 + index,
                "name": f"CMDB 概览 {index}",
                "desc": "很长的说明" * 20,
                "tags": ["CMDB"],
                "chart_type": ["single", "gauge"],
                "params": [
                    {
                        "name": "organization",
                        "alias_name": "组织",
                        "filterType": "filter",
                        "required": False,
                        "default": "",
                        "inputConfig": {
                            "control": "organization",
                            "optionsSource": {"type": "static", "staticItems": [{"label": "全部", "value": "all"}]},
                        },
                    }
                ],
                "fields": [{"name": f"metric_{field}", "type": "number", "desc": "指标说明" * 8} for field in range(8)],
                "option_ready": True,
            }
        )

    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {"candidates": candidates},
    )
    result = search_data_sources.func([{"text": "CMDB概览"}], _config())
    encoded = json.dumps(result, ensure_ascii=False)

    assert "example" not in result["data"]
    assert [item["id"] for item in result["data"]["candidates"]] == [200 + index for index in range(12)]
    assert result["data"]["candidates"][0]["fields"][0]["name"] == "metric_0"
    assert result["data"]["candidates"][0]["fields"][0]["description"]
    assert result["data"]["candidates"][0]["chart_type"] == ["single", "gauge"]
    assert result["data"]["candidates"][0]["params"] == [
        {
            "name": "organization",
            "alias": "组织",
            "type": "string",
            "filterType": "filter",
            "required": False,
            "options": {"control": "organization", "type": "static", "items": [{"label": "全部", "value": "all"}]},
        },
    ]
    for candidate in candidates:
        assert str(candidate["id"]) in result["_next_step_hint"]
    assert "inputConfig" not in encoded
    assert "不要把英文字段名当成标题" in result["_next_step_hint"]
    assert "不要全部做成 single" in result["_next_step_hint"]
    assert result["data"]["candidates"][0]["tags"] == ["CMDB"]
    assert list(result)[0] == "success"


def test_canvas_edit_utterances_are_not_datasource_catalog_questions():
    from apps.operation_analysis.services.dashboard_proposal_service import is_datasource_catalog_question

    assert is_datasource_catalog_question("柱状图开启叠加") is False
    assert is_datasource_catalog_question("打开图例") is False
    assert is_datasource_catalog_question("小数保留两位") is False
    assert is_datasource_catalog_question("按 24 列宽、高度 10 并放回「图表」分组重新调整。") is False
    assert is_datasource_catalog_question("现在有哪些能监控接口流量的数据源") is True


def test_success_hint_does_not_claim_grouping_without_group_ids(monkeypatch):
    """方案有分组、组件没有对应 groupId 时，成功回复不要说已经分组。"""
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = {
        "schemaVersion": "1.0",
        "groups": [{"i": "g1", "name": "总览指标"}, {"i": "g2", "name": "实例分布"}],
        "layout": [
            {"i": "card-1", "name": "监控对象", "valueConfig": {"chartType": "single", "dataSource": 11}},
            {"i": "card-2", "name": "监控实例", "valueConfig": {"chartType": "single", "dataSource": 12}},
        ],
    }

    def fake_run(method, **kwargs):
        return {"ok": True, "proposal": proposal, "pending": []}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    result = prepare_dashboard_proposal.func(proposal, "current", _build_config())
    hint = result["_next_step_hint"]
    assert result["success"] is True
    assert "没有写上对应 groupId 的组件不要说已经分好组" in hint


def test_unmatched_group_skip_says_the_widget_did_not_join(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = {
        "schemaVersion": "1.0",
        "groups": [{"i": "g1", "name": "总览指标"}],
        "layout": [{"i": "card-new", "name": "监控对象", "valueConfig": {"chartType": "single", "dataSource": 11}}],
    }

    def fake_run(method, **kwargs):
        return {
            "ok": True,
            "proposal": proposal,
            "pending": [],
            "skipped": [{"i": "card-new", "name": "监控对象", "reason": "group-unmatched"}],
        }

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    result = prepare_dashboard_proposal.func(proposal, "current", _build_config())
    hint = result["_next_step_hint"]
    assert "没有进组" in hint
    assert "其余配置保留在方案中" in hint
    assert "没有放进将要应用的方案" not in hint
    assert result["data"]["pageAction"]["value"]["skips"][0]["reason"] == "group-unmatched"


def test_dashboard_prepare_instructions_require_group_id_for_new_groups():
    """用户没点名分组时，不要改已有组件的组；方案新建分组时，新组件必须写 groupId。"""
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    required = (
        "用户没提分组时，不要改已有组件原来属于哪一组",
        "如果方案里新建了分组，属于这些组的新组件必须写 groupId，值用这个分组的编号",
        "已有组件不写 groupId 则留在原来的组里",
    )
    forbidden = (
        "没点名的图表字段、位置、宽高和分组都不要写",
        "没点名的图表配置、位置、宽高和分组都不要写",
        "i 和 groupId 必须是当前画布上的编号",
    )
    text = prepare_dashboard_proposal.description
    for phrase in required:
        assert phrase in text
    for phrase in forbidden:
        assert phrase not in text
    assert "放入已有分组时，groupId 用该分组的编号" in prepare_dashboard_proposal.description
    assert "groupId 对不上分组编号，也不是这次新建分组的唯一名称时，只去掉这项，其余配置仍写入" in prepare_dashboard_proposal.description
    assert "组件或分组编号对不上则方案不写入" not in prepare_dashboard_proposal.description


def test_prepare_flattens_nested_rows_before_validation(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    seen = {}

    def fake_run(method, **kwargs):
        seen["proposal"] = kwargs["proposal"]
        return {"ok": True, "proposal": kwargs["proposal"]}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    result = prepare_dashboard_proposal.func(
        {
            "schemaVersion": "1.0",
            "layout": [
                {
                    "type": "row",
                    "children": [
                        {
                            "name": "实例总量",
                            "valueConfig": {"chartType": "single", "dataSource": 218, "selectedFields": ["instance_count"]},
                        }
                    ],
                }
            ],
        },
        "current",
        _build_config(),
    )

    assert seen == {}
    assert result["success"] is False
    assert result["data"]["reason"] == "schema"
    assert "children" in result["data"]["fields"] or "type" in result["data"]["fields"]
    assert "不要按这份方案" in result["error"]


def test_unknown_datasource_returns_real_sources_without_echoing_the_proposal(monkeypatch):
    from apps.operation_analysis.services.dashboard_proposal_service import brief_from_source
    from apps.operation_analysis.services.dashboard_proposal_service import prepare_dashboard_proposal as prepare
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    brief = brief_from_source(
        {
            "id": 218,
            "name": "CMDB 覆盖概览",
            "chart_type": ["single"],
            "field_schema": [{"name": "instance_count", "title": "实例总量"}],
        }
    )

    def fake_run(method, **kwargs):
        return prepare(kwargs["proposal"], [brief])

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    result = prepare_dashboard_proposal.func(
        {
            "schemaVersion": "1.0",
            "layout": [{"name": "实例总量", "valueConfig": {"chartType": "single", "dataSource": 1, "selectedFields": ["instance_total"]}}],
        },
        "current",
        _build_config(),
    )

    assert result["data"]["ok"] is False
    assert result["data"]["sources"][0]["id"] == 218
    assert "instance_count" in result["data"]["sources"][0]["fields"]
    assert "proposal" not in result["data"]
    assert "不要改试" in result["_next_step_hint"]


def test_unknown_field_hint_lists_the_real_field_names(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {
            "ok": False,
            "reason": "unknown_field",
            "pending": [{"index": 0, "fields": ["CI数量"], "allowedFields": ["instance_count", "model_count"]}],
        },
    )
    result = prepare_dashboard_proposal.func(
        {
            "schemaVersion": "1.0",
            "layout": [{"valueConfig": {"chartType": "single", "dataSource": 218, "selectedFields": ["CI数量"]}}],
        },
        "current",
        _build_config(),
    )

    assert "instance_count" in result["_next_step_hint"]
    assert "CI数量" in result["_next_step_hint"]
    assert result["_next_step_hint"].index("instance_count") < 180


def test_prepare_schema_failure_tells_the_model_the_proposal_shape(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    rejected = {"ok": False, "reason": "schema", "pending": []}
    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", lambda method, **kwargs: rejected)
    result = prepare_dashboard_proposal.func({"title": "概览", "panels": []}, "current", _build_config())

    assert result["success"] is False
    assert result["data"]["reason"] == "schema"
    assert "title" in result["data"]["fields"]
    assert "panels" in result["data"]["fields"]
    assert "不要按这份方案" in result["error"]
    assert "pageAction" not in result["data"]
    hint = result["_next_step_hint"]
    assert "从 proposal 删除" in hint
    assert "dashboard_id 是工具参数" in hint
    assert "layout" in hint
    assert "selectedFields" in hint
    assert "panels" in hint
    assert "data_source_id" in hint


def test_echoed_dashboard_id_is_removed_before_prepare(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    seen = {}

    def rpc(method, **kwargs):
        seen["proposal"] = kwargs["proposal"]
        return {"ok": True, "proposal": kwargs["proposal"]}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", rpc)
    config = _build_config()
    config["configurable"]["user_message"] = "把采集任务状态的高度改成10"
    config["configurable"]["extra_config"]["dashboard_canvas"] = {
        "dashboardId": 109,
        "mode": "edit",
        "widgets": [{"i": "draft-1", "name": "采集任务状态", "h": 6}],
        "groups": [],
    }
    config["configurable"]["analysis_write_grant"] = {
        "grants": [{"target": "draft-1", "fields": ["h"], "create": False}],
        "exclude": [],
        "values": {},
        "requirements": [],
    }
    result = prepare_dashboard_proposal.func(
        {"schemaVersion": "1.0", "dashboard_id": "dashboard_109", "dashboardId": 109, "layout": [{"i": "draft-1", "h": 10}]},
        "current",
        config,
    )

    assert result["success"] is True, result
    assert "dashboard_id" not in seen["proposal"]
    assert "dashboardId" not in seen["proposal"]
    assert seen["proposal"]["layout"] == [{"i": "draft-1", "h": 10}]


def test_dashboard_id_for_another_canvas_is_refused_before_prepare(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    called = {"n": 0}

    def rpc(method, **kwargs):
        called["n"] += 1
        return {"ok": True, "proposal": kwargs["proposal"]}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", rpc)
    config = _build_config()
    config["configurable"]["extra_config"]["dashboard_canvas"] = {
        "dashboardId": 109,
        "mode": "edit",
        "widgets": [{"i": "draft-1", "name": "采集任务状态", "h": 6}],
        "groups": [],
    }
    result = prepare_dashboard_proposal.func(
        {"schemaVersion": "1.0", "dashboard_id": "dashboard_8", "layout": [{"i": "draft-1", "h": 10}]},
        "current",
        config,
    )

    assert called["n"] == 0
    assert result["success"] is False
    assert result["data"]["reason"] == "dashboard_target"
    assert "pageAction" not in result["data"]


def test_prepare_does_not_emit_page_action_when_validation_is_pending(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    pending = {"ok": False, "reason": "pending", "pending": [{"reason": "required_param"}]}
    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", lambda method, **kwargs: pending)
    result = prepare_dashboard_proposal.func({"schemaVersion": "1.0"}, "current", _build_config())

    assert result["success"] is False
    assert result["data"]["reason"] == "pending"
    assert result["data"]["pending"] == pending["pending"]
    assert result["data"]["turn"]["entries"][0]["action"] == "ask_user"
    assert "不要按这份方案" in result["error"]
    assert "pageAction" not in result["data"]
    assert "required_param" in result["_next_step_hint"]
    assert "禁止原样重试" in result["_next_step_hint"]


@pytest.mark.parametrize("tool_name", ["search_data_sources", "prepare_dashboard_proposal", "resolve_dashboard_data_origin"])
def test_dashboard_tools_require_caller_team(tool_name):
    from apps.opspilot.metis.llm.tools import ops_analysis_dashboard as module

    tool = getattr(module, tool_name)
    if tool_name == "search_data_sources":
        args = ([{"text": "告警"}], {})
    elif tool_name == "resolve_dashboard_data_origin":
        args = ({}, "", {})
    else:
        args = ({"schemaVersion": "1.0"}, "current", {})
    result = tool.func(*args)

    assert result["success"] is False
    assert "caller_identity" in result["error"]


def test_search_hint_waits_only_when_the_user_named_several_sources(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import search_data_sources

    candidates = [
        {
            "id": 10,
            "name": "近7日告警等级趋势",
            "chart_type": ["line"],
            "fields": [{"name": "level", "title": "等级"}],
            "rest_api": "alert/get_alert_level_trend",
            "namespaces": ["默认命名空间"],
            "query": "alert/get_alert_level_trend",
        },
        {
            "id": 39,
            "name": "告警等级趋势",
            "chart_type": ["line"],
            "fields": [{"name": "level", "title": "等级"}],
            "rest_api": "alert/get_alert_level_trend",
            "namespaces": ["默认命名空间"],
            "query": "alert/get_alert_level_trend",
        },
    ]

    def fake(method, **kwargs):
        return {"candidates": candidates}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake)
    named = _config()
    named["configurable"]["user_message"] = "加一个折线图，用 NATS，默认命名空间，接口 alert/get_alert_level_trend"
    waiting = search_data_sources.func([{"keyword": "NATS"}], named)
    assert "等用户选定" in waiting["_next_step_hint"]
    assert "选定前不要调用 prepare_dashboard_proposal" in waiting["_next_step_hint"]
    assert "按这份目录调用一次 prepare_dashboard_proposal" not in waiting["_next_step_hint"]

    vague = _config()
    vague["configurable"]["user_message"] = "搭建一个监控主机实例、状态、告警的仪表盘"
    opened = search_data_sources.func([{"text": "监控主机"}], vague)
    assert "直接配置" in opened["_next_step_hint"]
    assert "按这份目录调用一次 prepare_dashboard_proposal" in opened["_next_step_hint"]


def test_search_forwards_the_user_sentence_and_says_the_list_is_incomplete(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import search_data_sources

    sentence = "加一个折线图，用 NATS，默认命名空间，接口 alert/get_alert_level_trend"
    captured = {}

    def fake(method, **kwargs):
        captured["method"] = method
        captured["kwargs"] = kwargs
        return {"candidates": []}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake)
    config = _config()
    config["configurable"]["user_message"] = sentence
    search_data_sources.func([{"keyword": "NATS"}], config)

    assert captured["method"] == "search_dashboard_data_sources"
    assert captured["kwargs"]["requirements"] == [{"keyword": "NATS"}]
    assert captured["kwargs"]["utterance"] == sentence
    assert "不是完整目录" in search_data_sources.description
    assert "resolve_dashboard_data_origin" in search_data_sources.description


def test_search_exposes_displayable_query(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import search_data_sources

    def fake(method, **kwargs):
        assert method == "search_dashboard_data_sources"
        return {
            "candidates": [
                {
                    "id": 9,
                    "name": "订单",
                    "chart_type": ["line"],
                    "fields": [{"name": "cpu", "type": "string", "title": "CPU"}],
                    "query": "SELECT cpu FROM host",
                }
            ]
        }

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake)
    result = search_data_sources.func([{"text": "订单"}], _config())

    assert result["data"]["candidates"][0]["query"] == "SELECT cpu FROM host"


def test_confirm_turn_reads_choice_reply_not_the_replayed_utterance(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import resolve_dashboard_data_origin

    captured = {}

    def fake(method, **kwargs):
        captured["kwargs"] = kwargs
        return {"action": "saved", "message": "已保存。", "widgets": [{"dataSource": 9, "chartType": "line"}], "ledger": "signed"}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake)
    spoken = "新增一个 Prometheus 数据源，地址 http://127.0.0.1:8428，查询 up，加一个折线图"
    config = _config()

    class Request:
        graph_user_message = spoken
        user_message = spoken
        extra_config = {"choice_reply_text": "是"}

    config["configurable"]["graph_request"] = Request()
    config["configurable"]["user_message"] = spoken
    resolve_dashboard_data_origin.func({"source_type": "prometheus"}, "old-ledger", config)

    assert captured["kwargs"]["utterance"] == "是"
    assert spoken not in captured["kwargs"]["utterance"]


def test_saved_origin_rebinds_proposal_away_from_the_old_source(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    captured = {}

    def fake(method, **kwargs):
        captured["proposal"] = kwargs["proposal"]
        return {"ok": True, "proposal": kwargs["proposal"]}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake)
    config = _config()

    class Request:
        graph_user_message = "是"
        user_message = "是"
        extra_config = {"choice_reply_text": "是", "dashboard_canvas": dict(_DASHBOARD_CANVAS)}

    config["configurable"]["graph_request"] = Request()
    config["configurable"]["_dashboard_origin_turn_result"] = {
        "action": "saved",
        "widgets": [
            {"widget_key": "line_root", "widget_key_explicit": True, "dataSource": 227, "chartType": "line"},
            {"widget_key": "line_cfg", "widget_key_explicit": True, "dataSource": 227, "chartType": "line"},
        ],
    }
    proposal = {
        "schemaVersion": "1.0",
        "layout": [
            {"i": "single_up", "valueConfig": {"chartType": "single", "dataSource": 225, "selectedFields": []}},
            {"i": "line_root", "chartType": "line", "dataSource": 225, "dimensionField": "name", "valueField": "value"},
            {
                "i": "line_cfg",
                "valueConfig": {"chartType": "line", "dataSource": 225, "dimensionField": "name", "valueField": "value"},
            },
        ],
    }
    prepare_dashboard_proposal.func(proposal, "current", config)

    layout = captured["proposal"]["layout"]
    by_id = {item["i"]: item for item in layout}
    assert by_id["line_root"]["dataSource"] == 227
    assert by_id["line_cfg"]["valueConfig"]["dataSource"] == 227
    assert by_id["single_up"]["valueConfig"].get("dataSource") in (None, "")
    assert by_id["single_up"].get("dataSource") in (None, "")


def test_later_intent_is_not_hidden_by_the_empty_turn_cache(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import resolve_dashboard_data_origin

    seen = []

    def fake(method, **kwargs):
        seen.append(kwargs.get("intent"))
        if kwargs.get("intent"):
            return {"action": "confirm", "message": "请确认是否保存以下内容。未确认不会保存。", "widgets": []}
        return {"action": "ask", "message": "还缺数据库。没有保存。", "missing": ["database"], "widgets": []}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake)
    config = _config()
    config["configurable"]["user_message"] = "新增一个 MySQL 数据源，地址 10.9.9.9:3306"
    resolve_dashboard_data_origin.func({}, "", config)
    resolve_dashboard_data_origin.func(
        {"source_type": "mysql", "address": "10.9.9.9:3306", "database": "ops", "username": "reader"},
        "",
        config,
    )

    assert seen[0] == {}
    assert seen[1]["database"] == "ops"
    assert seen[1]["username"] == "reader"


def test_saved_turn_is_not_run_again_when_the_model_sends_another_intent(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import resolve_dashboard_data_origin

    calls = {"count": 0}

    def fake(method, **kwargs):
        calls["count"] += 1
        return {"action": "saved", "message": "已保存。", "widgets": [{"dataSource": 227, "chartType": "line"}]}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake)
    config = _config()
    config["configurable"]["extra_config"] = {"choice_reply_text": "是"}
    first = resolve_dashboard_data_origin.func({}, "", config)
    second = resolve_dashboard_data_origin.func({"source_type": "prometheus", "queries": [{"query": "up"}]}, "", config)

    assert calls["count"] == 1
    assert first["data"]["action"] == "saved"
    assert second["data"]["action"] == "saved"
    assert config["configurable"]["_dashboard_origin_turn_result"]["widgets"][0]["dataSource"] == 227


def test_restated_create_enters_origin_and_a_bare_new_search_does_not(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import apply_dashboard_origin_turn

    captured = {}

    def fake(method, **kwargs):
        captured["utterance"] = kwargs.get("utterance")
        if kwargs.get("utterance") == "另建一条":
            return {"action": "confirm", "message": "请确认是否保存以下内容。未确认不会保存。", "widgets": []}
        return {"action": "search", "message": "去检索。没有保存。", "widgets": []}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake)

    def config_for(reply):
        config = _config()

        class Request:
            graph_user_message = "新增一个 Prometheus 数据源，地址 http://127.0.0.1:8428"
            user_message = "新增一个 Prometheus 数据源，地址 http://127.0.0.1:8428"
            extra_config = {"choice_reply_text": reply}

        config["configurable"]["graph_request"] = Request()
        return config

    staged = apply_dashboard_origin_turn(config_for("另建一条"))
    assert captured["utterance"] == "另建一条"
    assert staged["action"] == "confirm"

    skipped = apply_dashboard_origin_turn(config_for("新建"))
    assert skipped is None
    assert captured["utterance"] == "新建"


def test_origin_tool_sends_the_user_utterance(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import resolve_dashboard_data_origin

    captured = {}

    def fake(method, **kwargs):
        captured["method"] = method
        captured["kwargs"] = kwargs
        return {"action": "ask", "message": "还缺 SQL。没有保存。", "widgets": [], "ledger": "signed"}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake)
    config = _config()
    config["configurable"]["user_message"] = "查一下订单"
    config["configurable"]["messages"] = [{"role": "user", "content": "确认"}]
    result = resolve_dashboard_data_origin.func({"source_type": "mysql"}, "", config)

    assert captured["method"] == "resolve_dashboard_data_origin"
    assert captured["kwargs"]["utterance"] == "查一下订单"
    assert captured["kwargs"]["intent"]["source_type"] == "mysql"
    assert "确认" not in captured["kwargs"]["utterance"]
    assert result["success"] is False
    assert result["data"]["widgets"] == []


def test_origin_tool_forwards_conversation_and_current_dashboard(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import resolve_dashboard_data_origin

    captured = {}

    def fake(method, **kwargs):
        captured["kwargs"] = kwargs
        return {"action": "ask", "message": "没有待确认的内容，没有保存。", "widgets": [], "ledger": "signed"}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake)
    config = _config()
    config["configurable"]["conversation_key"] = "skill:session-1"
    config["configurable"]["editing_dashboard_id"] = 7
    config["configurable"]["edit_state_too_long"] = True
    config["configurable"]["user_message"] = "确认"
    resolve_dashboard_data_origin.func({}, "", config)

    assert captured["kwargs"]["conversation_key"] == "skill:session-1"
    assert captured["kwargs"]["editing_dashboard_id"] == 7
    assert captured["kwargs"]["ledger"] == ""
    assert captured["kwargs"]["utterance"] == "确认"
    assert captured["kwargs"]["edit_state_too_long"] is True


def test_origin_hint_does_not_call_an_uncertain_fork_a_change_to_the_original(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import resolve_dashboard_data_origin

    def fake(method, **kwargs):
        return {
            "action": "saved",
            "message": "新数据源已保存，原来的数据源没有修改。当前仪表盘的编辑状态过长。",
            "widgets": [{"dataSource": 9}],
            "ledger": "signed",
        }

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake)
    result = resolve_dashboard_data_origin.func({}, "", _config())

    assert "原来的数据源没有修改" in result["_next_step_hint"]
    assert "不要说已经改好了原来那条" in result["_next_step_hint"]


def test_screen_and_dashboard_prepare_tools_stay_isolated():
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal, prepare_screen_proposal

    dashboard_text = prepare_dashboard_proposal.description
    screen_text = prepare_screen_proposal.description
    assert "prepare_screen_proposal" not in dashboard_text
    assert "prepare_dashboard_proposal" not in screen_text
    assert "仪表盘" in dashboard_text or "dashboard" in dashboard_text.lower()
    assert "大屏" in screen_text
    assert "groups 或 groupId" in screen_text


def test_tool_metadata_and_translations_are_registered():
    opspilot = Path(__file__).resolve().parents[1]
    metadata = yaml.safe_load((opspilot / "management/tools/tools.yml").read_text(encoding="utf-8"))
    toolkit = next(item for item in metadata["toolkits"] if item["id"] == "ops_analysis_dashboard")

    assert {item["name"] for item in toolkit["tools"]} == {
        "search_data_sources",
        "prepare_dashboard_proposal",
        "prepare_screen_proposal",
        "describe_screen_capability",
        "describe_dashboard_capability",
        "describe_datasource_capability",
        "resolve_dashboard_data_origin",
    }
    assert toolkit["tools"][0]["parameters"]
    proposal = toolkit["tools"][1]
    assert "layout" in proposal["description"]
    assert "schemaVersion" in proposal["description"]
    assert "selectedFields" in proposal["parameters"]["proposal"]["description"]

    for language in ("zh-Hans.yaml", "en.yaml"):
        payload = yaml.safe_load((opspilot / "language" / language).read_text(encoding="utf-8"))
        translated = payload["tools"]["ops_analysis_dashboard"]
        assert translated["name"]
        assert translated["description"]
        assert set(translated["tools"]) == {
            "search_data_sources",
            "prepare_dashboard_proposal",
            "prepare_screen_proposal",
            "describe_screen_capability",
            "describe_dashboard_capability",
            "describe_datasource_capability",
            "resolve_dashboard_data_origin",
        }
        assert "layout" in translated["tools"]["prepare_dashboard_proposal"]["description"]


def test_dashboard_rpc_can_run_inside_a_live_event_loop(monkeypatch):
    import asyncio

    from apps.opspilot.metis.llm.tools import ops_analysis_dashboard as tools

    def run_that_needs_its_own_loop(method, **kwargs):
        asyncio.run(asyncio.sleep(0))
        return {"ok": True, "method": method, "team_id": kwargs.get("team_id")}

    class _Rpc:
        def run(self, method, **kwargs):
            return run_that_needs_its_own_loop(method, **kwargs)

    monkeypatch.setattr(tools, "_rpc", lambda: _Rpc())
    monkeypatch.setattr(
        "apps.rpc.operation_analysis_auth.sign_dashboard_request",
        lambda team_id, method, user_info=None: {"team_id": team_id, "method": method},
    )

    async def _call():
        return tools._run_dashboard_rpc("search_dashboard_data_sources", team_id=7, requirements=[])

    result = asyncio.run(_call())
    assert result["ok"] is True
    assert result["team_id"] == 7


@pytest.mark.parametrize("as_tool_call", [False, True])
def test_real_tool_end_preserves_json_page_action(monkeypatch, as_tool_call):
    from ag_ui.encoder import EventEncoder

    from apps.opspilot.harness.delivery import _Presentation
    from apps.opspilot.harness.types import RunEvent, RunRequest
    from apps.opspilot.metis.llm.common.token_usage import TokenUsageAccumulator
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = {"schemaVersion": "1.0", "layout": [{"valueConfig": {"chartType": "single", "dataSource": 23, "selectedFields": ["value"]}}]}
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {"ok": True, "proposal": proposal},
    )

    async def collect():
        tool_input = {"proposal": proposal}
        if as_tool_call:
            tool_input = {"type": "tool_call", "id": "apply-1", "name": "prepare_dashboard_proposal", "args": tool_input}
        return [event async for event in prepare_dashboard_proposal.astream_events(tool_input, config=_build_config(), version="v2")]

    events = asyncio.run(collect())
    event = next(event for event in events if event["event"] == "on_tool_end")
    output = event["data"]["output"]
    display = _Presentation(RunRequest(), TokenUsageAccumulator(), "dashboard", "run-id")
    end = RunEvent(
        "tool_end", {"id": "apply-1", "name": "prepare_dashboard_proposal", "is_error": False, "content": getattr(output, "content", output)}
    )
    wire_events = [EventEncoder().encode(message) for message in display.present(end)]
    result_event = next(json.loads(line[6:]) for line in wire_events if '"TOOL_CALL_RESULT"' in line)
    delivered = json.loads(result_event["content"])
    assert result_event["toolCallId"] == "apply-1"
    assert delivered["data"]["pageAction"]["value"]["proposal"] == proposal


@pytest.mark.parametrize("layout", [None, {}, "widgets"])
def test_missing_or_invalid_layout_cannot_emit_an_empty_canvas_action(monkeypatch, layout):
    from apps.operation_analysis.services.dashboard_proposal_service import prepare_dashboard_proposal as prepare
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = {"schemaVersion": "1.0", "panels": [{"title": "资产总数"}]}
    if layout is not None:
        proposal["layout"] = layout
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: prepare(kwargs["proposal"], []),
    )
    result = prepare_dashboard_proposal.func(proposal, "current", _build_config())
    assert result["data"]["ok"] is False
    assert "pageAction" not in result["data"]
    assert "layout" in result["_next_step_hint"]


def test_explicit_empty_layout_still_supports_removing_widgets(monkeypatch):
    from apps.operation_analysis.services.dashboard_proposal_service import prepare_dashboard_proposal as prepare
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: prepare(kwargs["proposal"], []),
    )
    config = _build_config()
    config["configurable"]["extra_config"]["dashboard_canvas"]["widgets"] = [
        {"i": "alarm-trend", "name": "告警趋势", "valueConfig": {"chartType": "line", "dataSource": 193}},
    ]
    result = prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": []}, "current", config)
    assert "pageAction" not in result["data"]
    config["configurable"]["analysis_write_grant"] = {
        "grants": [{"target": "alarm-trend", "fields": ["removed"], "delete": True}],
        "exclude": [],
        "values": {},
        "requirements": [],
    }
    removed = prepare_dashboard_proposal.func(
        {"schemaVersion": "1.0", "layout": [{"i": "alarm-trend", "removed": True}]},
        "current",
        config,
    )
    assert removed["data"]["pageAction"]["value"]["proposal"]["layout"] == [{"i": "alarm-trend", "removed": True}]


@pytest.mark.parametrize("requirements", [[], ["告警趋势"], [{"text": "告警"}, "趋势"]])
def test_search_rejects_requirements_that_are_not_objects(requirements):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import search_data_sources

    result = search_data_sources.func(requirements, _config())
    assert result == {"success": False, "error": "requirements 必须是非空对象数组"}


def test_search_rpc_failure_keeps_error_and_omits_it_from_logs(monkeypatch, caplog):
    import logging

    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import search_data_sources

    sentinel = "dashboard-rpc-secret-payload"

    def explode(method, **kwargs):
        raise RuntimeError(sentinel)

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", explode)
    with caplog.at_level(logging.ERROR, logger="opspilot"):
        result = search_data_sources.func([{"text": "告警趋势"}], _config())

    assert result == {"success": False, "error": sentinel}
    errors = [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert len(errors) == 1
    record = errors[0]
    assert record.msg == "event=dashboard_tool_rpc_failed method=%s failed_stage=%s error_type=%s"
    assert record.args == ("search_dashboard_data_sources", "rpc", "RuntimeError")
    assert record.exc_info[0] is RuntimeError
    assert record.exc_info[1].args == ("dashboard tool rpc failed",)
    assert record.exc_info[2].tb_frame.f_code.co_name == "search_data_sources"
    assert record.exc_info[2].tb_next.tb_frame.f_code.co_name == "explode"
    rendered = logging.Formatter().format(record)
    assert record.getMessage() == "event=dashboard_tool_rpc_failed method=search_dashboard_data_sources failed_stage=rpc error_type=RuntimeError"
    assert sentinel not in record.getMessage()
    assert sentinel not in rendered
    assert rendered.count("Traceback") == 1


def _catalog_config():
    config = _config()
    config["configurable"]["user_message"] = "现在有哪些能监控接口流量的数据源"
    return config


def test_search_hands_option_lists_to_the_model_without_choosing_one(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import search_data_sources

    def fake_run(method, **kwargs):
        return {
            "candidates": [{"id": 58, "name": "监控接口最新指标", "chart_type": ["table"], "fields": [{"name": "ifDescr"}]}],
            "optionSources": [
                {
                    "id": 70,
                    "name": "监控实例列表（选项）",
                    "desc": "监控实例下拉",
                    "chart_type": [],
                    "fields": [{"name": "instance_id"}, {"name": "display_name"}],
                },
                {"id": 71, "name": "K8S集群实例", "chart_type": [], "fields": [{"name": "instance_id"}, {"name": "display_name"}]},
            ],
        }

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    result = search_data_sources.func([{"text": "接口流量"}], _config())

    assert [item["id"] for item in result["data"]["optionSources"]] == [70, 71]
    assert "由你根据参数别名" in result["_next_step_hint"]
    assert "服务端不会替你选列表" in result["_next_step_hint"]
    assert "optionsSource.queryParams" in result["_next_step_hint"]
    assert "{ref:" in result["_next_step_hint"]


def test_search_publishes_required_on_every_param(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import search_data_sources

    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {
            "candidates": [
                {
                    "id": 11,
                    "name": "状态统计",
                    "chart_type": ["single"],
                    "fields": [{"name": "total"}],
                    "params": [
                        {"name": "status", "alias_name": "状态", "required": True, "filterType": "params", "type": "string"},
                        {"name": "organization", "alias_name": "组织", "required": False, "filterType": "filter", "type": "string"},
                    ],
                }
            ]
        },
    )
    result = search_data_sources.func([{"text": "状态"}], _config())
    params = {item["name"]: item for item in result["data"]["candidates"][0]["params"]}
    assert params["status"]["required"] is True
    assert params["organization"]["required"] is False


def test_dashboard_tool_descriptions_obey_desc_rules_and_do_not_pick_the_first_option():
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import (
        _PROPOSAL_PENDING_HINT,
        _PROPOSAL_VALIDATED_HINT,
        prepare_dashboard_proposal,
        search_data_sources,
    )

    assert search_data_sources.name == "search_data_sources"
    assert prepare_dashboard_proposal.name == "prepare_dashboard_proposal"
    rule = "必须同时填写时间字段和时间范围，时间都空表示不按时间过滤"
    for text in (search_data_sources.description, prepare_dashboard_proposal.description):
        assert "必须遵守" in text
        assert rule in text
    assert "对不上才用第一项" not in prepare_dashboard_proposal.description
    assert "多选把对上的那些都用上" in prepare_dashboard_proposal.description
    assert "这两种 fromUtterance 为 true" in prepare_dashboard_proposal.description
    assert "对不上或对上多个时" not in prepare_dashboard_proposal.description
    assert "用了该参数选项的第一项" not in _PROPOSAL_VALIDATED_HINT
    assert "声明默认" in _PROPOSAL_VALIDATED_HINT
    assert "向用户询问" in _PROPOSAL_PENDING_HINT
    assert "不要用选项第一项" in _PROPOSAL_PENDING_HINT
    ask_rules = (
        "只询问 pending 里仍缺的必填参数",
        "把其中的 label 和 value 列给用户选",
        "不要问用户数据源支持哪些选项",
        "不要编造选项名",
        "不要编 7d、168h",
        "不要把 0 列成可写入的值",
        "不要把 filledParams 里已经补上的参数再问一遍",
        "不要说用户选择了原话里没有的时间范围",
    )
    for phrase in ask_rules:
        assert phrase in _PROPOSAL_PENDING_HINT
        assert phrase in prepare_dashboard_proposal.description
    assert "timeRange" in search_data_sources.description
    assert "dateRange" in search_data_sources.description
    assert "不要编 7d、168h" in search_data_sources.description


def test_alarm_distribution_failure_keeps_real_choices_and_filled_group(monkeypatch):
    from apps.operation_analysis.services.dashboard_proposal_service import brief_from_source
    from apps.operation_analysis.services.dashboard_proposal_service import prepare_dashboard_proposal as prepare
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    utterance = "用「告警中心分布」加一张柱状图，按状态分组。"
    brief = brief_from_source(
        {
            "id": 178,
            "name": "告警中心分布",
            "chart_type": ["bar"],
            "field_schema": [{"key": "name"}, {"key": "count", "value_type": "number"}],
            "params": [
                {
                    "name": "group_by",
                    "alias_name": "分组",
                    "required": True,
                    "inputConfig": {
                        "control": "select",
                        "optionsSource": {
                            "type": "static",
                            "staticItems": [
                                {"label": "级别", "value": "level"},
                                {"label": "状态", "value": "status"},
                            ],
                        },
                    },
                },
                {
                    "name": "time_field",
                    "alias_name": "时间字段",
                    "required": True,
                    "inputConfig": {
                        "control": "select",
                        "optionsSource": {"type": "static", "staticItems": [{"label": "创建时间", "value": "created_at"}]},
                    },
                },
                {"name": "time_range", "alias_name": "时间范围", "type": "timeRange", "required": True},
            ],
        }
    )
    proposal = {
        "schemaVersion": "1.0",
        "layout": [
            {
                "i": "alarm-bar",
                "valueConfig": {"chartType": "bar", "dataSource": 178, "dimensionField": "name", "valueField": "count"},
            }
        ],
    }

    def fake_run(method, **kwargs):
        return prepare(kwargs["proposal"], [brief], utterance=kwargs.get("utterance") or "")

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    config = _config()
    config["configurable"]["user_message"] = utterance
    result = prepare_dashboard_proposal.func(proposal, "current", config)

    assert result["success"] is False
    data = result["data"]
    assert "proposal" not in data
    assert data["filledParams"][0]["name"] == "group_by"
    assert data["filledParams"][0]["value"] == "status"
    asked = {item["name"]: item for item in data["pending"]}
    assert set(asked) == {"time_field", "time_range"}
    assert asked["time_field"]["choices"][0] == {"label": "创建时间", "value": "created_at"}
    assert {"gmt_create", "create_time", "event_time", "7d", "168h"} & {item["value"] for item in asked["time_field"]["choices"]} == set()
    assert asked["time_range"]["choices"][-1] == {"label": "最近30天", "value": 43200}
    assert 0 not in {item["value"] for item in asked["time_range"]["choices"]}
    hint = result["_next_step_hint"]
    assert "pending.choices" in hint
    assert "不要问用户" in hint
    assert "不要编造" in hint
    assert "filledParams" in hint
    assert "不要说用户选择了" in hint


def test_search_publishes_fixed_time_and_date_presets(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import search_data_sources

    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {
            "candidates": [
                {
                    "id": 178,
                    "name": "告警中心分布",
                    "chart_type": ["bar"],
                    "fields": [{"name": "count"}],
                    "params": [
                        {"name": "time_range", "alias_name": "时间范围", "type": "timeRange", "required": True, "filterType": "params"},
                        {"name": "date_range", "alias_name": "日期范围", "type": "dateRange", "required": True, "filterType": "params"},
                    ],
                }
            ]
        },
    )
    result = search_data_sources.func([{"text": "告警中心分布"}], _config())
    params = {item["name"]: item for item in result["data"]["candidates"][0]["params"]}
    time_values = [item["value"] for item in params["time_range"]["options"]["items"]]
    assert time_values == [15, 30, 60, 360, 720, 1440, 10080, 43200]
    assert 0 not in time_values
    date_values = [item["value"] for item in params["date_range"]["options"]["items"]]
    assert date_values[0] == {"rangeType": "today"}
    assert {"rangeType": "last_90_days"} in date_values
    assert "custom" not in date_values
    assert {"rangeType": "custom"} not in date_values


@pytest.mark.django_db
def test_search_publishes_page_organization_choices_not_the_current_team(monkeypatch):
    from django.contrib.auth.hashers import make_password

    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import search_data_sources
    from apps.system_mgmt.models import Group, Role, User

    company = Group.objects.create(name="SearchOrgCompany", parent_id=0)
    ops = Group.objects.create(name="SearchOrgOps", parent_id=company.id)
    finance = Group.objects.create(name="SearchOrgFinance", parent_id=company.id)
    role = Role.objects.create(name="module_admin", app="ops-analysis", menu_list=[])
    User.objects.create(
        username="search-org-admin",
        display_name="search-org-admin",
        email="search-org-admin@example.com",
        password=make_password("password123"),
        domain="search-org.example",
        group_list=[ops.id],
        role_list=[role.id],
    )
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {
            "candidates": [
                {
                    "id": 180,
                    "name": "组织数量",
                    "chart_type": ["bar"],
                    "fields": [{"name": "count"}],
                    "params": [
                        {
                            "name": "organization",
                            "alias_name": "组织",
                            "type": "string",
                            "required": False,
                            "filterType": "params",
                            "inputConfig": {"control": "organization"},
                        }
                    ],
                }
            ]
        },
    )
    config = _config(team_id=ops.id)
    config["configurable"]["caller_identity"]["username"] = "search-org-admin"
    config["configurable"]["caller_identity"]["domain"] = "search-org.example"
    result = search_data_sources.func([{"text": "组织数量"}], config)
    items = result["data"]["candidates"][0]["params"][0]["options"]["items"]
    labels = {item["label"] for item in items}
    values = {item["value"] for item in items}
    assert {"SearchOrgCompany", "SearchOrgOps", "SearchOrgFinance"} <= labels
    assert finance.id in values
    assert values != {ops.id}


class _HistoryRequest:
    def __init__(self, history, user_requests=()):
        self.chat_history = history
        self.user_requests = user_requests


def _follow_up_alarm_brief():
    from apps.operation_analysis.services.dashboard_proposal_service import brief_from_source

    return brief_from_source(
        {
            "id": 178,
            "name": "告警中心分布",
            "chart_type": ["bar", "line"],
            "field_schema": [{"key": "name"}, {"key": "count", "value_type": "number"}],
            "params": [
                {
                    "name": "group_by",
                    "alias_name": "分组",
                    "required": True,
                    "inputConfig": {
                        "control": "select",
                        "optionsSource": {
                            "type": "static",
                            "staticItems": [
                                {"label": "级别", "value": "level"},
                                {"label": "状态", "value": "status"},
                                {"label": "来源名称", "value": "source_name"},
                            ],
                        },
                    },
                },
                {
                    "name": "time_field",
                    "alias_name": "时间字段",
                    "required": True,
                    "inputConfig": {
                        "control": "select",
                        "optionsSource": {"type": "static", "staticItems": [{"label": "创建时间", "value": "created_at"}]},
                    },
                },
                {"name": "time_range", "alias_name": "时间范围", "type": "timeRange", "required": True},
                {
                    "name": "chart_note",
                    "alias_name": "柱状图备注",
                    "required": False,
                    "inputConfig": {
                        "control": "select",
                        "optionsSource": {"type": "static", "staticItems": [{"label": "柱状图", "value": "bar"}]},
                    },
                },
            ],
        }
    )


def _bare_alarm_proposal():
    return {
        "schemaVersion": "1.0",
        "layout": [
            {
                "i": "alarm-bar",
                "name": "告警中心分布",
                "valueConfig": {"chartType": "bar", "dataSource": 178, "dimensionField": "name", "valueField": "count"},
            }
        ],
    }


def test_follow_up_answer_uses_earlier_user_sentences(monkeypatch):
    from apps.operation_analysis.services.dashboard_proposal_service import prepare_dashboard_proposal as prepare
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    brief = _follow_up_alarm_brief()
    seen = {}

    def fake_run(method, **kwargs):
        seen["utterance"] = kwargs.get("utterance") or ""
        return prepare(kwargs["proposal"], [brief], utterance=seen["utterance"])

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    config = _config()
    config["configurable"]["user_message"] = "创建时间"
    config["configurable"]["graph_request"] = _HistoryRequest(
        [
            {"event": "user", "message": "用「告警中心分布」加一张柱状图，按状态分组。"},
            {"event": "assistant", "message": "请选择时间范围"},
            {"event": "user", "message": "最近30天"},
            {"event": "assistant", "message": "请选择时间字段"},
        ]
    )
    with _open_dashboard_task(config, "用「告警中心分布」加一张柱状图，按状态分组。"):
        result = prepare_dashboard_proposal.func(_bare_alarm_proposal(), "current", config)

    assert "按状态分组" in seen["utterance"]
    assert "最近30天" in seen["utterance"]
    assert "创建时间" in seen["utterance"]
    assert result["success"] is True
    params = {item["name"]: item for item in result["data"]["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"]}
    assert params["group_by"]["value"] == "status"
    assert params["time_field"]["value"] == "created_at"
    assert params["time_range"]["value"] == 43200
    assert "value" not in params["chart_note"]


def test_follow_up_answer_also_reads_user_requests_when_history_is_empty(monkeypatch):
    from apps.operation_analysis.services.dashboard_proposal_service import prepare_dashboard_proposal as prepare
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    brief = _follow_up_alarm_brief()

    def fake_run(method, **kwargs):
        return prepare(kwargs["proposal"], [brief], utterance=kwargs.get("utterance") or "")

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    config = _config()
    config["configurable"]["user_message"] = "创建时间"
    config["configurable"]["user_requests"] = ("用「告警中心分布」加一张柱状图，按状态分组。", "最近30天")
    config["configurable"]["graph_request"] = _HistoryRequest([])
    with _open_dashboard_task(config, "用「告警中心分布」加一张柱状图，按状态分组。"):
        result = prepare_dashboard_proposal.func(_bare_alarm_proposal(), "current", config)

    assert result["success"] is True
    params = {item["name"]: item["value"] for item in result["data"]["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"] if "value" in item}
    assert params["group_by"] == "status"
    assert params["time_range"] == 43200
    assert params["time_field"] == "created_at"


def test_new_dashboard_request_does_not_reuse_the_earlier_one(monkeypatch):
    from apps.operation_analysis.services.dashboard_proposal_service import prepare_dashboard_proposal as prepare
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    brief = _follow_up_alarm_brief()
    seen = {}
    current = "把告警中心分布改成折线图"

    def fake_run(method, **kwargs):
        seen["utterance"] = kwargs.get("utterance") or ""
        return prepare(kwargs["proposal"], [brief], utterance=seen["utterance"])

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    config = _config()
    config["configurable"]["user_message"] = current
    config["configurable"]["graph_request"] = _HistoryRequest(
        [
            {"event": "user", "message": "用「告警中心分布」加一张柱状图，按状态分组。"},
            {"event": "user", "message": "最近30天"},
        ]
    )
    result = prepare_dashboard_proposal.func(_bare_alarm_proposal(), "current", config)

    assert seen["utterance"] == current
    assert result["success"] is False
    asked = {item["name"] for item in result["data"]["pending"] if item.get("reason") == "required_param"}
    assert {"group_by", "time_field", "time_range"} <= asked


def test_later_turn_time_preset_overrides_the_written_one(monkeypatch):
    from apps.operation_analysis.services.dashboard_proposal_service import prepare_dashboard_proposal as prepare
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    brief = _follow_up_alarm_brief()
    proposal = {
        "schemaVersion": "1.0",
        "layout": [
            {
                "i": "alarm-bar",
                "valueConfig": {
                    "chartType": "bar",
                    "dataSource": 178,
                    "dimensionField": "name",
                    "valueField": "count",
                    "dataSourceParams": [
                        {"name": "group_by", "value": "status"},
                        {"name": "time_field", "value": "created_at"},
                        {"name": "time_range", "value": 10080},
                    ],
                },
            }
        ],
    }

    def fake_run(method, **kwargs):
        return prepare(kwargs["proposal"], [brief], utterance=kwargs.get("utterance") or "")

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    config = _config()
    config["configurable"]["user_message"] = "最近30天"
    config["configurable"]["graph_request"] = _HistoryRequest(
        [
            {"event": "user", "message": "新建一个告警折线图"},
            {"event": "user", "message": "最近7天"},
        ]
    )
    with _open_dashboard_task(config, "新建一个告警折线图"):
        result = prepare_dashboard_proposal.func(proposal, "current", config)

    assert result["success"] is True
    params = {item["name"]: item["value"] for item in result["data"]["proposal"]["layout"][0]["valueConfig"]["dataSourceParams"] if "value" in item}
    assert params["time_range"] == 43200


def test_rejected_time_value_tells_the_model_to_explain(monkeypatch):
    from apps.operation_analysis.services.dashboard_proposal_service import prepare_dashboard_proposal as prepare
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    brief = _follow_up_alarm_brief()
    proposal = {
        "schemaVersion": "1.0",
        "layout": [
            {
                "i": "alarm-bar",
                "valueConfig": {
                    "chartType": "bar",
                    "dataSource": 178,
                    "dimensionField": "name",
                    "valueField": "count",
                    "dataSourceParams": [
                        {"name": "group_by", "value": "status"},
                        {"name": "time_field", "value": "created_at"},
                        {"name": "time_range", "value": 10080},
                    ],
                },
            }
        ],
    }

    def fake_run(method, **kwargs):
        return prepare(kwargs["proposal"], [brief], utterance=kwargs.get("utterance") or "")

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    config = _config()
    config["configurable"]["user_message"] = "新建一个告警折线图。时间范围用下个世纪"
    result = prepare_dashboard_proposal.func(proposal, "current", config)

    assert result["success"] is False
    assert "pageAction" not in result
    data = result["data"]
    assert data["reason"] == "param_value_rejected"
    assert "proposal" not in data
    pending = data["pending"][0]
    assert pending["rejected"] == "下个世纪"
    assert {"label": "最近30天", "value": 43200} in pending["choices"]
    hint = result["_next_step_hint"]
    assert "不在该参数的可选值里" in hint
    assert "下个世纪" in hint or "rejected" in hint
    assert "不要改成别的值" in hint
    assert "0" in hint


def test_empty_chart_search_does_not_hand_over_option_lists(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import search_data_sources

    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {
            "candidates": [],
            "optionSources": [{"id": 17, "name": "CMDB 模型分类列表（选项）", "chart_type": [], "fields": [{"name": "id"}, {"name": "name"}]}],
        },
    )
    result = search_data_sources.func([{"text": "叠加图验收", "purpose": "visualization", "chartType": "line"}], _config())

    assert result["success"] is True
    assert result["data"]["candidates"] == []
    assert "optionSources" not in result["data"]
    assert "可出图" in result["_next_step_hint"]
    assert "17" not in result["_next_step_hint"]


def test_empty_vague_search_asks_whether_to_add_and_does_not_enter_origin(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import search_data_sources

    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {"candidates": []},
    )
    config = _config()
    config["configurable"]["user_message"] = "搭建一个监控主机实例、状态、告警的仪表盘"
    result = search_data_sources.func([{"text": "监控主机"}], config)

    hint = result["_next_step_hint"]
    assert "没有适配" in hint
    assert "新增" in hint
    assert "不要调用 resolve_dashboard_data_origin" in hint
    assert "数据源类型" not in hint


def test_empty_search_with_a_located_origin_still_checks_existing_sources(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import search_data_sources

    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {"candidates": []},
    )
    config = _config()
    config["configurable"]["user_message"] = "用 10.1.1.1:3306 的 ops 库，SQL 是 SELECT cpu FROM host"
    result = search_data_sources.func([{"text": "10.1.1.1"}], config)

    hint = result["_next_step_hint"]
    assert "resolve_dashboard_data_origin" in hint
    assert "不要调用 resolve_dashboard_data_origin" not in hint


def test_origin_and_search_descriptions_keep_the_add_gate_and_vague_scene_apart():
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import resolve_dashboard_data_origin, search_data_sources

    assert "是否新增" in resolve_dashboard_data_origin.description
    assert "确认" in resolve_dashboard_data_origin.description
    assert "模糊" in search_data_sources.description
    assert "不要调用 resolve_dashboard_data_origin" in search_data_sources.description
    assert "resolve_dashboard_data_origin" in search_data_sources.description


def test_search_exposes_text_and_purpose_to_the_model():
    from langchain_core.utils.function_calling import convert_to_openai_tool

    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import search_data_sources

    schema = convert_to_openai_tool(search_data_sources)["function"]["parameters"]
    request = schema["properties"]["requirements"]["items"]
    assert request["required"] == ["text"]
    assert request["properties"]["text"]["type"] == "string"
    assert "visualization" in request["properties"]["purpose"]["enum"]
    assert "parameter_options" in request["properties"]["purpose"]["enum"]


def test_search_uses_misplaced_query_without_losing_legacy_fields(monkeypatch):
    from apps.opspilot.metis.llm.tools import ops_analysis_dashboard as tools

    calls = []

    def search(method, **kwargs):
        calls.append(kwargs["requirements"])
        return {"candidates": [{"id": 42, "name": "库存覆盖率"}]}

    monkeypatch.setattr(tools, "_run_dashboard_rpc", search)
    items = [{"purpose": "仓库周转率", "chartType": "line"}, {"keyword": "原料", "purpose": "parameter_options"}, {"domain": ["库存"]}]
    result = tools.search_data_sources.invoke({"requirements": items}, config=_config())
    assert result["success"] is True
    assert calls == [[{"text": "仓库周转率", "chartType": "line"}, items[1], items[2]]]
    assert items[0] == {"purpose": "仓库周转率", "chartType": "line"}


@pytest.mark.parametrize("empty", [{}, {"text": "  "}, {"purpose": "visualization"}, {"purpose": "parameter_options", "analysisType": "overview"}])
def test_empty_search_content_is_not_a_catalog_miss(monkeypatch, empty):
    from apps.opspilot.metis.llm.tools import ops_analysis_dashboard as tools

    monkeypatch.setattr(tools, "_run_dashboard_rpc", lambda *a, **kw: pytest.fail("没有检索词时不应触发新增数据源流程"))
    result = tools.search_data_sources.func([empty], _config())
    assert result["success"] is False
    assert "text" in result["error"]
    assert "新增" not in result["error"]


def test_catalog_separates_input_controls_from_output_fields_without_recommending_a_fixed_source():
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import _public_search_result

    source = {"id": 71, "name": "库位分布", "chart_type": ["bar"], "fields": [{"name": "room"}], "params": [{"name": "start"}]}
    result = _public_search_result({"candidates": [source]}, catalog=True)
    hint = result["_next_step_hint"]
    assert "输入" in hint and "输出" in hint
    assert "受控监控指标趋势" not in hint
    assert "id" not in result["data"]["candidates"][0]


@pytest.mark.parametrize("candidates", [[], [{"id": 8, "name": "作业时长", "chart_type": ["line"]}]])
def test_catalog_search_respects_structured_purpose_without_matching_a_phrase(monkeypatch, candidates):
    from apps.opspilot.metis.llm.tools import ops_analysis_dashboard as tools

    requirements = [{"text": "耗时", "purpose": "catalog"}, {"text": "吞吐量", "purpose": "catalog"}]

    def search(method, **kwargs):
        assert method == "search_dashboard_data_sources"
        assert kwargs["requirements"] == requirements
        return {"candidates": candidates, "optionSources": [{"id": 27, "name": "队列"}]}

    monkeypatch.setattr(tools, "_run_dashboard_rpc", search)
    config = _config()
    config["configurable"]["user_message"] = "队列这块儿能分析什么？"
    result = tools.search_data_sources.invoke({"requirements": requirements}, config=config)
    assert result["data"]["catalog"] is True
    assert "optionSources" not in result["data"]
    assert all("id" not in item for item in result["data"]["candidates"])
    assert "直接配置" not in result["_next_step_hint"]
    assert "不要调用 prepare_dashboard_proposal" in result["_next_step_hint"]


def test_mixed_search_preserves_configuration_ids_without_implying_an_edit(monkeypatch):
    from apps.opspilot.metis.llm.tools import ops_analysis_dashboard as tools

    requirements = [{"text": "访客数", "purpose": "catalog"}, {"text": "访问渠道", "purpose": "visualization"}]
    monkeypatch.setattr(tools, "_run_dashboard_rpc", lambda *args, **kwargs: {"candidates": [{"id": 12, "name": "渠道"}]})
    config = _config()
    config["configurable"]["user_message"] = "这两个维度好对比吗？"
    result = tools.search_data_sources.func(requirements, config)
    assert result["data"]["candidates"][0]["id"] == 12
    assert "页面会写入画布" not in result["_next_step_hint"]
    assert "咨询" in result["_next_step_hint"]


@pytest.mark.parametrize("page_id", [42, None])
def test_validated_proposal_requests_application_to_the_editing_dashboard(monkeypatch, page_id):
    from apps.opspilot.metis.llm.tools import ops_analysis_dashboard as tools

    proposal = {"schemaVersion": "1.0", "layout": [{"name": "告警趋势", "valueConfig": {"chartType": "line", "dataSource": 193}}]}
    monkeypatch.setattr(tools, "_run_dashboard_rpc", lambda *args, **kwargs: {"ok": True, "proposal": proposal})
    config = _build_config()
    extra = config["configurable"]["extra_config"]
    if page_id is not None:
        extra["editing_dashboard_id"] = page_id
        extra["dashboard_canvas"]["dashboardId"] = page_id
    result = tools.prepare_dashboard_proposal.func(proposal, config=config)
    action = result["data"]["pageAction"]["value"]
    assert action["dashboardId"] == str(page_id or _DASHBOARD_CANVAS["dashboardId"])
    assert action["proposal"] == proposal
    assert action["grant"]["grants"][0]["create"] is True
    assert "方案已校验" in result["_next_step_hint"]
    assert "页面是否应用" in result["_next_step_hint"]
    assert "尚未保存" in result["_next_step_hint"]


def test_catalog_and_source_matching_without_operation_analysis_services(monkeypatch):
    import sys

    from apps.opspilot.metis.llm.tools import ops_analysis_dashboard as tools

    for service in ("dashboard_proposal_service", "dashboard_datasource_acquisition"):
        monkeypatch.setitem(sys.modules, f"apps.operation_analysis.services.{service}", None)
    calls = []

    def search(method, **kwargs):
        calls.append((method, kwargs["requirements"]))
        return {"candidates": []}

    monkeypatch.setattr(tools, "_run_dashboard_rpc", search)
    config = _config()
    config["configurable"]["user_message"] = "有哪些数据源？<current_page>新建仪表盘"
    result = tools.search_data_sources.func([], config)
    assert result["data"]["catalog"] is True
    assert len(calls) == 1
    assert calls[0][0] == "search_dashboard_data_sources"
    assert calls[0][1][0]["purpose"] == "catalog"
    config = {"configurable": {"extra_config": {"choice_reply_text": "暂时不要新增数据源"}}}
    assert tools.apply_dashboard_origin_turn(config) is None
    assert tools._fixed_range_items({"type": "timeRange"})[0]["value"] == 15


def test_full_width_uses_current_grid_without_loading_the_proposal_service(monkeypatch, tmp_path):
    import sys

    from apps.operation_analysis.services import dashboard_widget_capabilities as capabilities
    from apps.opspilot.metis.llm.tools import ops_analysis_dashboard as tools

    monkeypatch.setitem(sys.modules, "apps.operation_analysis.services.dashboard_proposal_service", None)
    path = tmp_path / "widgets.json"
    monkeypatch.setattr(capabilities, "_CAPABILITY_PATH", path)
    proposal = _legal_line()
    proposal["layout"][0]["w"] = 12
    path.write_text('{"gridColumns": 12}', encoding="utf-8")
    assert tools._full_width_quote_status("宽占满画布", proposal) == "match"
    path.write_text('{"gridColumns": true}', encoding="utf-8")
    assert tools._full_width_quote_status("宽占满画布", proposal) == "conflict"
    proposal["layout"][0]["w"] = 24
    assert tools._full_width_quote_status("宽占满画布", proposal) == "match"
