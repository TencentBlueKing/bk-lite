import asyncio
import json
from pathlib import Path

import pytest
import yaml

from apps.opspilot.metis.llm.tools.tools_loader import ToolsLoader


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
        }
    }


def test_dashboard_toolkit_is_loaded_only_when_selected():
    tools = ToolsLoader.load_tools("langchain:ops_analysis_dashboard")
    assert {item.name for item in tools} == {
        "search_data_sources",
        "prepare_dashboard_proposal",
    }


def test_dashboard_tool_does_not_assemble_or_backfill():
    from apps.opspilot.metis.llm.tools import ops_analysis_dashboard as tools

    assert not hasattr(tools, "execute_dashboard_build")
    assert not hasattr(tools, "dashboard_fallback_messages")


def test_prepare_and_search_hints_match_the_editor_contract():
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import (
        _PROPOSAL_APPLIED_HINT,
        _SEARCH_HINT,
        prepare_dashboard_proposal,
        search_data_sources,
    )

    text = prepare_dashboard_proposal.description
    assert "composedLineBar" in text
    assert "tableConfig.columns" in text
    assert "24 列" in text
    assert "filters 不写就保留" in text
    assert "filterValues" in text
    assert "写 [] 也不清空" in text
    assert "只跳过这一张" in text
    assert "写 [] 才清空" not in text
    assert "不能靠省略来删除" in text
    assert "overlayRightAxis 写 false" in text
    assert "整份替换" in text
    assert "60000" in text
    assert "dataVariables" in text
    assert "overlayFields" in text
    assert "overlayRightAxis" in text
    assert "不要写 topNScalarFields" in text
    assert "写了也会被去掉" in text
    assert "仪表盘没有自动滚动" in text
    assert "大屏画布" in text
    assert "写成空字符串" in text
    assert "不写这个键不会删掉" in text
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
    assert "iconSize 为 small、medium 或 large" in text
    assert "cc-default" in text
    assert "自己的选项" in text
    assert "不要用选项第一项" in text
    assert "对不上才用第一项" not in text
    assert "不要新编编号" in text
    assert "fromUtterance" in _PROPOSAL_APPLIED_HINT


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
            "utterance": "",
        }
        return {"ok": True, "proposal": prepared}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    result = prepare_dashboard_proposal.func(proposal, "dashboard_426", _config())

    assert result["success"] is True
    assert result["data"] == {
        "ok": True,
        "proposal": prepared,
        "pageAction": {
            "name": "dashboard_config_apply",
            "value": {
                "dashboardId": "dashboard_426",
                "proposal": prepared,
            },
        },
    }
    assert "不要再次调用" in result["_next_step_hint"]
    assert "方案里没有的配置，不要说成已经配上" in result["_next_step_hint"]


class _JudgeRequest:
    model = "judge"
    extra_config = {"response_format": {"type": "json_object"}}

    def model_copy(self, update=None):
        copied = _JudgeRequest()
        copied.extra_config = dict((update or {}).get("extra_config") or {})
        copied.temperature = (update or {}).get("temperature")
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
        assert request.temperature == 0
        assert "response_format" not in request.extra_config
        assert "主数值用新建工单数" not in prompt
        return '{"covered": false, "missing": [' '{"quote": "折线和柱状叠在一起", "expected": "服务台处理"}, ' '"高度用 8", "模型自己编的要求"], "ask_user": false}'

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._invoke_coverage", fake_judge)
    result = prepare_dashboard_proposal.func(proposal, "current", _instruction_config())

    assert result["data"]["ok"] is False
    assert result["data"]["reason"] == "instruction_gap"
    assert result["data"]["pending"] == [{"missing": ["折线和柱状叠在一起", "高度用 8"]}]
    assert "pageAction" not in result["data"]
    assert "不要问用户" in result["_next_step_hint"]
    assert "折线和柱状叠在一起" in result["_next_step_hint"]
    assert "高度用 8" in result["_next_step_hint"]
    assert "不要把原话抄进" in result["_next_step_hint"]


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
    result = prepare_dashboard_proposal.func(proposal, "current", config)

    assert result["data"]["reason"] == "instruction_gap"
    assert result["data"]["pending"] == [{"missing": ["20个单位"]}]
    assert "pageAction" not in result["data"]


def test_full_width_and_height_40_are_applied(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = _legal_line()
    proposal["layout"][0]["w"] = 24
    proposal["layout"][0]["h"] = 40
    config = _instruction_config()
    sentence = "调整一下这个组件的宽高，宽占满画布宽度，高40个单位"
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
    sentence = "把右轴打开，再高一点"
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

    assert result["data"]["reason"] == "instruction_gap"
    assert result["data"]["pending"] == [{"missing": ["折线和柱状叠在一起"]}]
    assert "pageAction" not in result["data"]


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
        assert "放在图表分组里" in prompt
        assert "用户原话：\n1\n" not in prompt
        return (
            '{"covered": false, "missing": ['
            '{"quote": "折线图和柱状图叠加", "expected": "柱状"}, '
            '{"quote": "放在图表分组里", "field": "groupId", "expected": "group_charts"}'
            '], "ask_user": false}'
        )

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._invoke_coverage", fake_judge)
    result = prepare_dashboard_proposal.func(proposal, "current", config)

    assert result["data"]["reason"] == "instruction_gap"
    assert "pageAction" not in result["data"]
    assert "放在图表分组里" in result["error"]


def test_delete_group_is_checked_against_that_sentence(monkeypatch):
    from apps.opspilot.metis.llm.common.tool_failure import is_tool_result_failure
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = _legal_line()
    config = _instruction_config()
    sentence = "删掉分组，但是保留现在的图表"
    config["configurable"]["user_message"] = sentence
    request = _JudgeRequest()
    request.user_message = sentence
    request.graph_user_message = sentence
    request.chat_history = [{"event": "user", "message": "用叠加图验收搭建折线图和柱状图叠加的图表，放在图表分组里"}]
    config["configurable"]["graph_request"] = request

    def fake_run(method, **kwargs):
        return {"ok": True, "proposal": proposal}

    def fake_judge(judge_request, prompt):
        assert "删掉分组，但是保留现在的图表" in prompt
        assert "放在图表分组里" not in prompt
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
    result = prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": []}, "current", _config())

    assert result["data"]["ok"] is False
    assert "方案未写入画布" in result["error"]
    assert is_tool_result_failure(result) is True


def test_same_source_composed_tells_the_model_to_use_overlay(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    def fake_run(method, **kwargs):
        return {"ok": False, "reason": "same_source_composed", "pending": [{"index": 0, "chartType": "composedLineBar", "dataSource": 224}]}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    result = prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": []}, "current", _config())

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

    assert result["data"]["reason"] == "instruction_unclear"
    assert "pageAction" not in result["data"]
    assert "request_user_choice" in result["_next_step_hint"]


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
    result = prepare_dashboard_proposal.func(proposal, "current", _config())
    hint = result["_next_step_hint"]
    assert "大屏画布" in hint
    assert "其余配置已写入" in hint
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
    mixed = prepare_dashboard_proposal.func(proposal, "current", _config())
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
    result = prepare_dashboard_proposal.func(proposal, "current", _config())
    hint = result["_next_step_hint"]
    assert "optionsSource 已去掉" in hint
    assert "其它 inputConfig 仍写入" in hint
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
    hint = prepare_dashboard_proposal.func(proposal, "current", _config())["_next_step_hint"]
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


def test_search_plan_without_prepare_gets_an_apply_step(caplog):
    import logging

    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep, ensure_dashboard_prepare_follows_search

    sentinel = "plan-goal-sentinel-not-for-logs"
    template = "event=dashboard_prepare_step_appended search_tool=%s prepare_tool=%s"
    plan = ToolExecutionPlan(
        goal=sentinel,
        steps=[ToolExecutionStep(objective="检索告警数据源", tools=["search_data_sources", "request_user_choice"])],
    )
    with caplog.at_level(logging.DEBUG, logger="opspilot"):
        fixed = ensure_dashboard_prepare_follows_search(
            plan,
            {"search_data_sources", "prepare_dashboard_proposal", "request_user_choice"},
            max_steps=4,
        )
    assert [step.tools for step in fixed.steps] == [
        ["search_data_sources"],
        ["prepare_dashboard_proposal"],
    ]
    records = [record for record in caplog.records if record.msg == template]
    assert len(records) == 1
    assert records[0].levelno == logging.DEBUG
    assert records[0].args == ("search_data_sources", "prepare_dashboard_proposal")
    assert records[0].getMessage() == (
        "event=dashboard_prepare_step_appended search_tool=search_data_sources prepare_tool=prepare_dashboard_proposal"
    )
    assert sentinel not in caplog.text
    assert not any(record.levelno >= logging.INFO and record.msg == template for record in caplog.records)

    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger="opspilot"):
        unchanged = ensure_dashboard_prepare_follows_search(
            fixed,
            {"search_data_sources", "prepare_dashboard_proposal", "request_user_choice"},
            max_steps=4,
        )
    assert [step.tools for step in unchanged.steps] == [
        ["search_data_sources"],
        ["prepare_dashboard_proposal"],
    ]
    assert not any(record.msg == template for record in caplog.records)

    asked = ensure_dashboard_prepare_follows_search(
        ToolExecutionPlan(
            goal="搭建",
            steps=[
                ToolExecutionStep(objective="检索", tools=["search_data_sources"]),
                ToolExecutionStep(objective="向用户澄清", tools=["request_user_choice"]),
                ToolExecutionStep(objective="套用", tools=["prepare_dashboard_proposal"]),
            ],
        ),
        {"search_data_sources", "prepare_dashboard_proposal", "request_user_choice"},
        max_steps=4,
        user_message="帮我搭建一个 CMDB 数据概览的仪表盘",
    )
    assert [step.tools for step in asked.steps] == [
        ["search_data_sources"],
        ["prepare_dashboard_proposal"],
    ]

    from apps.operation_analysis.services.dashboard_proposal_service import is_datasource_catalog_question
    from apps.opspilot.metis.llm.agent.tool_execution_planner import _DASHBOARD_PREPARE_OBJECTIVE

    assert is_datasource_catalog_question("柱状图开启叠加") is False
    assert is_datasource_catalog_question("打开图例") is False
    assert is_datasource_catalog_question("小数保留两位") is False
    assert is_datasource_catalog_question("按 24 列宽、高度 10 并放回「图表」分组重新调整。") is False
    assert is_datasource_catalog_question("现在有哪些能监控接口流量的数据源") is True
    for utterance in ("柱状图开启叠加", "打开图例", "按 24 列宽、高度 10 并放回「图表」分组重新调整。"):
        step = ensure_dashboard_prepare_follows_search(
            ToolExecutionPlan(goal="改画布", steps=[ToolExecutionStep(objective="检索", tools=["search_data_sources"])]),
            {"search_data_sources", "prepare_dashboard_proposal"},
            max_steps=4,
            user_message=utterance,
        )
        assert step.steps[-1].tools == ["prepare_dashboard_proposal"]
        assert step.steps[-1].objective == _DASHBOARD_PREPARE_OBJECTIVE
    assert "没点名的图表配置、位置、宽高和分组都不要写" in _DASHBOARD_PREPARE_OBJECTIVE


def test_search_catalog_stays_in_the_next_step_summary():
    from langchain_core.messages import AIMessage, ToolMessage

    from apps.opspilot.metis.llm.chain.deepagent_assembly import DeepAgentAssemblyMixin, compact_completed_step_line

    payload = {
        "success": True,
        "data": {
            "candidates": [
                {
                    "id": 218,
                    "name": "CMDB 覆盖概览",
                    "tags": ["CMDB"],
                    "chart_type": ["single", "gauge"],
                    "fields": [{"name": "covered"}, {"name": "total"}],
                }
            ]
        },
        "_next_step_hint": "说明" * 400,
    }
    messages = [
        ToolMessage(content=json.dumps(payload, ensure_ascii=False), name="search_data_sources", tool_call_id="1"),
        AIMessage(content="检索完成。" + "忽略" * 300),
    ]
    summary = DeepAgentAssemblyMixin._summarize_planned_step_messages(messages)
    line = compact_completed_step_line("检索 CMDB 数据源", summary)
    assert line.index("dataSource=218") < line.index("检索完成")
    assert "name=CMDB 覆盖概览" in line
    assert "tag=CMDB" in line
    assert "fields=covered,total" in line
    assert "概览源最多两个 single" in line
    assert "说明说明" not in line

    catalog_facts = DeepAgentAssemblyMixin._dashboard_source_facts(
        {
            "data": {
                "catalog": True,
                "candidates": [{"name": "监控接口最新指标", "desc": "接口流量", "chart_type": ["table"]}],
            }
        }
    )
    catalog_line = "\n".join(catalog_facts)
    assert "name=监控接口最新指标" in catalog_line
    assert "dataSource=" not in catalog_line
    assert "禁止写 id=数字" in catalog_line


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
        _config(),
    )

    widget = seen["proposal"]["layout"][0]
    assert widget["valueConfig"]["dataSource"] == 218
    assert "children" not in widget
    assert result["data"]["pageAction"]["value"]["proposal"]["layout"][0]["name"] == "实例总量"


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
        _config(),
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
        _config(),
    )

    assert "instance_count" in result["_next_step_hint"]
    assert "CI数量" in result["_next_step_hint"]
    assert result["_next_step_hint"].index("instance_count") < 180


def test_prepare_schema_failure_tells_the_model_the_proposal_shape(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    rejected = {"ok": False, "reason": "schema", "pending": []}
    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", lambda method, **kwargs: rejected)
    result = prepare_dashboard_proposal.func({"title": "概览", "panels": []}, "current", _config())

    assert result["success"] is False
    assert result["data"] == rejected
    assert "不要按这份方案" in result["error"]
    assert "pageAction" not in result["data"]
    hint = result["_next_step_hint"]
    assert "layout" in hint
    assert "selectedFields" in hint
    assert "panels" in hint
    assert "data_source_id" in hint


def test_prepare_does_not_emit_page_action_when_validation_is_pending(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    pending = {"ok": False, "reason": "pending", "pending": [{"reason": "required_param"}]}
    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", lambda method, **kwargs: pending)
    result = prepare_dashboard_proposal.func({"schemaVersion": "1.0"}, "current", _config())

    assert result["success"] is False
    assert result["data"] == pending
    assert "不要按这份方案" in result["error"]
    assert "pageAction" not in result["data"]
    assert "required_param" in result["_next_step_hint"]
    assert "禁止原样重试" in result["_next_step_hint"]


@pytest.mark.parametrize("tool_name", ["search_data_sources", "prepare_dashboard_proposal"])
def test_dashboard_tools_require_caller_team(tool_name):
    from apps.opspilot.metis.llm.tools import ops_analysis_dashboard as module

    tool = getattr(module, tool_name)
    args = ([{"text": "告警"}], {}) if tool_name == "search_data_sources" else ({"schemaVersion": "1.0"}, "current", {})
    result = tool.func(*args)

    assert result["success"] is False
    assert "caller_identity" in result["error"]


def test_tool_metadata_and_translations_are_registered():
    opspilot = Path(__file__).resolve().parents[1]
    metadata = yaml.safe_load((opspilot / "management/tools/tools.yml").read_text(encoding="utf-8"))
    toolkit = next(item for item in metadata["toolkits"] if item["id"] == "ops_analysis_dashboard")

    assert {item["name"] for item in toolkit["tools"]} == {
        "search_data_sources",
        "prepare_dashboard_proposal",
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
        "apps.operation_analysis.nats.auth.sign_dashboard_request",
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

    from apps.opspilot.metis.llm.chain.graph import BasicGraph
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
        return [event async for event in prepare_dashboard_proposal.astream_events(tool_input, config=_config(), version="v2")]

    events = asyncio.run(collect())
    event = next(event for event in events if event["event"] == "on_tool_end")
    current_calls = {"apply-1": {"run_id": event["run_id"], "name": "prepare_dashboard_proposal"}}

    class DashboardGraph(BasicGraph):
        async def compile_graph(self, request):
            return None

    graph = DashboardGraph()
    wire_events = graph._handle_tool_end_event(event, event["data"], EventEncoder(), current_calls)
    result_event = next(json.loads(line[6:]) for line in wire_events if '"TOOL_CALL_RESULT"' in line)
    delivered = json.loads(result_event["content"])
    assert result_event["toolCallId"] == "apply-1"
    assert delivered["data"]["pageAction"]["value"]["proposal"] == proposal


def test_success_hint_survives_execution_result_compaction(monkeypatch):
    from types import SimpleNamespace

    from langchain_core.messages import ToolMessage

    from apps.opspilot.metis.llm.agent.tool_execution_planner import compact_planned_execution_messages
    from apps.opspilot.metis.llm.middleware.tool_runtime import terminal_success_denial
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    proposal = {"schemaVersion": "1.0", "layout": [{"name": "资产数量", "valueConfig": {"dataSource": 23}} for _ in range(20)]}
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {"ok": True, "proposal": proposal},
    )
    result = prepare_dashboard_proposal.func(proposal, "current", _config())
    message = ToolMessage(content=json.dumps(result, ensure_ascii=False), tool_call_id="apply-1", name="prepare_dashboard_proposal")
    compacted = compact_planned_execution_messages([message], max_tool_chars=1500)
    assert result["_next_step_hint"] in compacted[0].content
    retry = SimpleNamespace(tool_call={"id": "apply-2", "name": "prepare_dashboard_proposal", "args": {}}, messages=compacted)
    assert terminal_success_denial(retry) is not None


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
    result = prepare_dashboard_proposal.func(proposal, "current", _config())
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
    result = prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": []}, "current", _config())
    assert result["data"]["pageAction"]["value"]["proposal"]["layout"] == []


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


def test_catalog_question_searches_the_directory_and_does_not_apply(monkeypatch):
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep, ensure_dashboard_prepare_follows_search
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal, search_data_sources

    calls = []

    def fake_run(method, **kwargs):
        calls.append((method, kwargs["requirements"]))
        return {
            "candidates": [
                {"id": 58, "name": "监控接口最新指标", "chart_type": ["table"], "fields": [{"name": "ifDescr", "title": "接口名称"}]},
                {"id": 70, "name": "监控实例列表（选项）", "chart_type": [], "fields": [{"name": "instance_id"}]},
            ]
        }

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    result = search_data_sources.func([{"text": "搭一个盘", "purpose": "visualization", "chartType": "single"}], _catalog_config())

    assert calls == [("search_dashboard_data_sources", [{"text": "现在有哪些能监控接口流量的数据源", "purpose": "catalog"}])]
    assert result["data"]["catalog"] is True
    assert "id" not in result["data"]["candidates"][0]
    assert [item["name"] for item in result["data"]["candidates"]] == ["监控接口最新指标", "监控实例列表（选项）"]
    assert "禁止写 id=数字" in result["_next_step_hint"]
    assert "不要调用 prepare_dashboard_proposal" in result["_next_step_hint"]
    assert "准备套用" not in result["_next_step_hint"]

    def reject_prepare(method, **kwargs):
        raise AssertionError(method)

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", reject_prepare)
    refused = prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": []}, "current", _catalog_config())
    assert refused["success"] is False
    assert "数据源目录" in refused["error"]

    consulted = ensure_dashboard_prepare_follows_search(
        ToolExecutionPlan(
            goal="列数据源",
            steps=[
                ToolExecutionStep(objective="检索", tools=["search_data_sources"]),
                ToolExecutionStep(objective="套用", tools=["prepare_dashboard_proposal"]),
            ],
        ),
        {"search_data_sources", "prepare_dashboard_proposal"},
        max_steps=4,
        user_message="现在有哪些监控的数据源",
    )
    assert [step.tools for step in consulted.steps] == [["search_data_sources"]]

    missing_search = ensure_dashboard_prepare_follows_search(
        ToolExecutionPlan(goal="列数据源", steps=[ToolExecutionStep(objective="直接回答", tools=["prepare_dashboard_proposal"])]),
        {"search_data_sources", "prepare_dashboard_proposal"},
        max_steps=4,
        user_message="现在有哪些监控的数据源",
    )
    assert [step.tools for step in missing_search.steps] == [["search_data_sources"]]


def test_search_hands_option_lists_to_the_model_without_choosing_one(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import search_data_sources

    def fake_run(method, **kwargs):
        return {
            "candidates": [{"id": 58, "name": "监控接口最新指标", "chart_type": ["table"], "fields": [{"name": "ifDescr"}]}],
            "optionSources": [
                {"id": 70, "name": "监控实例列表（选项）", "desc": "监控实例下拉", "chart_type": [], "fields": [{"name": "instance_id"}, {"name": "display_name"}]},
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
        _PROPOSAL_APPLIED_HINT,
        _PROPOSAL_PENDING_HINT,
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
    assert "用了该参数选项的第一项" not in _PROPOSAL_APPLIED_HINT
    assert "声明默认" in _PROPOSAL_APPLIED_HINT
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
    config["configurable"]["graph_request"] = _HistoryRequest([{"event": "user", "message": "最近7天"}])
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
    config["configurable"]["user_message"] = "时间范围用下个世纪"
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
    assert result["data"] == {"candidates": []}
    assert "可出图" in result["_next_step_hint"]
    assert "17" not in result["_next_step_hint"]
