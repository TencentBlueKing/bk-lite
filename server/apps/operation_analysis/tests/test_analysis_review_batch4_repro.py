"""第四批审查反例：失败分类、纠错指纹、生产复核和敏感信息。"""

import json

from langchain_core.messages import ToolMessage

from apps.opspilot.metis.llm.common.tool_failure import is_non_replanable_tool_failure, is_repairable_tool_failure, tool_failure_class
from apps.opspilot.metis.llm.common.tool_receipts import tool_receipt_fingerprint


def _query(ident, name, source, fields, chart="single"):
    return {
        "i": ident,
        "name": name,
        "valueConfig": {"chartType": chart, "dataSource": source, "selectedFields": fields, "dimensionField": fields[0], "valueField": fields[-1]},
    }


def _contains(value, sentinel: str) -> bool:
    if isinstance(value, dict):
        return any(_contains(key, sentinel) or _contains(item, sentinel) for key, item in value.items())
    if isinstance(value, list):
        return any(_contains(item, sentinel) for item in value)
    return sentinel in str(value)


def test_nested_failure_class_in_business_data_does_not_make_other_tools_repairable():
    payload = {
        "success": False,
        "error": "403 Forbidden",
        "data": {"rows": [{"failureClass": "repairable", "name": "host"}]},
    }
    wrapped = f"工具 query_cmdb 执行失败: {json.dumps(payload, ensure_ascii=False)}"
    assert tool_failure_class(payload) != "repairable"
    assert is_repairable_tool_failure(payload) is False
    assert is_repairable_tool_failure(wrapped) is False
    assert is_non_replanable_tool_failure(payload) is True
    assert is_non_replanable_tool_failure(wrapped) is True


def test_analysis_repairable_receipt_stays_replanable():
    payload = {
        "success": False,
        "error": "组件字段不合法，已暂存其他合法组件，尚未送页面。",
        "data": {"ok": False, "failureClass": "repairable", "reason": "unknown_field", "pending": [{"i": "d", "field": "selectedFields"}]},
    }
    wrapped = f"工具 prepare_dashboard_proposal 执行失败: {json.dumps(payload, ensure_ascii=False)}"
    assert is_repairable_tool_failure(payload) is True
    assert is_repairable_tool_failure(wrapped) is True
    assert is_non_replanable_tool_failure(payload) is False
    assert is_non_replanable_tool_failure(wrapped) is False


def test_same_widget_field_reason_stops_even_if_unrelated_args_change():
    first = ToolMessage(
        content=json.dumps(
            {
                "success": False,
                "data": {
                    "ok": False,
                    "failureClass": "repairable",
                    "reason": "unknown_field",
                    "pending": [{"i": "d", "field": "selectedFields", "reason": "unknown_field"}],
                },
            },
            ensure_ascii=False,
        ),
        name="prepare_dashboard_proposal",
        tool_call_id="1",
    )
    second = ToolMessage(content=first.content, name="prepare_dashboard_proposal", tool_call_id="2")
    left = tool_receipt_fingerprint('{"proposal":{"layout":[{"i":"d","x":0,"color":"red"}]}}', first, failed=True)
    right = tool_receipt_fingerprint('{"proposal":{"layout":[{"i":"d","x":8,"color":"blue"}]}}', second, failed=True)
    assert left == right


def test_changed_repair_field_or_reason_is_a_new_failure():
    first = ToolMessage(
        content=json.dumps(
            {
                "success": False,
                "data": {
                    "failureClass": "repairable",
                    "reason": "unknown_field",
                    "pending": [{"i": "d", "field": "selectedFields", "reason": "unknown_field"}],
                },
            }
        ),
        name="prepare_dashboard_proposal",
        tool_call_id="1",
    )
    changed = ToolMessage(
        content=json.dumps(
            {
                "success": False,
                "data": {
                    "failureClass": "repairable",
                    "reason": "chart_type_mismatch",
                    "pending": [{"i": "d", "field": "chartType", "reason": "chart_type_mismatch"}],
                },
            }
        ),
        name="prepare_dashboard_proposal",
        tool_call_id="2",
    )
    other = ToolMessage(
        content=json.dumps(
            {
                "success": False,
                "data": {
                    "failureClass": "repairable",
                    "reason": "unknown_field",
                    "pending": [{"i": "e", "field": "selectedFields", "reason": "unknown_field"}],
                },
            }
        ),
        name="prepare_dashboard_proposal",
        tool_call_id="3",
    )
    original = tool_receipt_fingerprint("{}", first, failed=True)
    assert original != tool_receipt_fingerprint("{}", changed, failed=True)
    assert original != tool_receipt_fingerprint("{}", other, failed=True)


def test_other_tool_fingerprint_still_uses_arguments():
    first = ToolMessage(name="collect_config", tool_call_id="call-1", content='{"error":"unsupported_format","request_id":"request-1"}')
    same = ToolMessage(name="collect_config", tool_call_id="call-2", content='{"request_id":"request-2","error":"unsupported_format"}')
    original = tool_receipt_fingerprint('{"source":"inventory"}', first, failed=True)
    assert original == tool_receipt_fingerprint('{"source":"inventory"}', same, failed=True)
    assert original != tool_receipt_fingerprint('{"source":"metrics"}', same, failed=True)


def test_production_prepare_review_marks_omission_and_does_not_claim_complete(monkeypatch):
    from django.test import override_settings

    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import flush_held_analysis_delivery, prepare_dashboard_proposal

    widgets = [
        _query("host", "主机总数", 1, ["host_count"]),
        _query("db", "数据库数量", 2, ["db_count"]),
    ]

    def fake_run(method, **kwargs):
        return {"ok": True, "proposal": {"schemaVersion": "1.0", "layout": widgets}, "skipped": [], "origins": []}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    config = {
        "configurable": {
            "conversation_key": "conv-review",
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": "展示主机数量、数据库数量和网络设备数量",
            "extra_config": {
                "dashboard_canvas": {"dashboardId": "7", "mode": "edit", "widgets": [], "canvasRevision": 1, "sessionEpoch": "e1", "requestTurn": 1}
            },
            "analysis_write_grant": {
                "grants": [{"target": "*", "fields": ["*"], "create": True}],
                "exclude": [],
                "values": {},
                "requirements": [{"text": "主机数量"}, {"text": "数据库数量"}, {"text": "网络设备数量"}],
            },
        }
    }
    with override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "b4-review"}}):
        first = prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": widgets}, "current", config)
        flushed = flush_held_analysis_delivery(config)
    delivered = flushed or first
    review = (delivered.get("data") or {}).get("turn", {}).get("requirementReview") or {}
    assert review.get("complete") is not True
    missing = " ".join(review.get("missing") or [])
    unknown = " ".join(review.get("unknown") or [])
    assert "网络设备" in missing or "网络设备" in unknown
    assert "pageAction" in (delivered.get("data") or {})


def test_next_turn_review_uses_matched_receipt_and_canvas(monkeypatch):
    from apps.operation_analysis.services.analysis_ai_harness import prior_turn_text

    canvas = {
        "dashboardId": "7",
        "widgets": [_query("host", "主机总数", 1, ["host_count"])],
        "lastWrite": {"proposalId": "p1", "outcome": "partial", "appliedIds": ["host"], "taskSeq": 1},
    }
    text = prior_turn_text(
        {
            "intent": "build",
            "surface": "dashboard",
            "outcome": "prepared",
            "proposalId": "p1",
            "targetId": "7",
            "instruction": "展示主机数量、数据库数量和网络设备数量",
            "grant": {
                "requirements": [{"text": "主机数量"}, {"text": "数据库数量"}, {"text": "网络设备数量"}],
                "grants": [{"target": "*", "create": True, "fields": ["*"]}],
            },
        },
        canvas=canvas,
        surface="dashboard",
    )
    assert "partial" in text
    assert "数据库数量" in text or "网络设备数量" in text
    assert '"complete": true' not in text.replace(" ", "")


def test_tool_result_does_not_leak_origin_sql_or_ledger(monkeypatch):
    from django.test import override_settings

    from apps.operation_analysis.services.analysis_ai_harness import prior_turn_text, review_analysis_requirements
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    sentinel = "SELECT secret_sql_sentinel FROM vault"
    review = review_analysis_requirements(
        "展示主机总数",
        candidate=[_query("host", "主机总数", 1, ["host_count"])],
        origins=[{"id": 1, "sql": sentinel, "password": "plain-secret-9f3a", "ledger": "ledger-sentinel", "address": "10.0.0.8:3306"}],
    )
    text = prior_turn_text(
        {
            "intent": "build",
            "surface": "dashboard",
            "outcome": "prepared",
            "proposalId": "p1",
            "targetId": "7",
            "instruction": "展示主机总数",
            "requirementReview": review,
            "origins": [{"sql": sentinel, "password": "plain-secret-9f3a"}],
            "held": {"origins": [{"sql": sentinel, "ledger": "ledger-sentinel"}]},
        },
        canvas={"dashboardId": "7", "widgets": []},
        surface="dashboard",
    )
    blob = json.dumps(review, ensure_ascii=False) + text
    assert sentinel not in blob
    assert "plain-secret-9f3a" not in blob
    assert "ledger-sentinel" not in blob
    assert "10.0.0.8:3306" not in blob

    widgets = [_query("host", "主机总数", 1, ["host_count"])]

    def fake_run(method, **kwargs):
        return {
            "ok": True,
            "proposal": {"schemaVersion": "1.0", "layout": widgets},
            "skipped": [],
            "origins": [
                {"id": 1, "name": "主机", "sql": sentinel, "password": "plain-secret-9f3a", "address": "10.0.0.8:3306", "ledger": "ledger-sentinel"}
            ],
        }

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    config = {
        "configurable": {
            "conversation_key": "conv-leak",
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": "展示主机总数",
            "extra_config": {
                "dashboard_canvas": {"dashboardId": "7", "mode": "edit", "widgets": [], "canvasRevision": 1, "sessionEpoch": "e1", "requestTurn": 1}
            },
            "analysis_write_grant": {
                "grants": [{"target": "*", "fields": ["*"], "create": True}],
                "exclude": [],
                "values": {},
                "requirements": [{"text": "主机总数"}],
            },
        }
    }
    with override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "b4-leak"}}):
        result = prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": widgets}, "current", config)
    assert not _contains(result, sentinel)
    assert not _contains(result, "plain-secret-9f3a")
    assert not _contains(result, "ledger-sentinel")
    assert not _contains(result, "10.0.0.8:3306")


def test_capability_lookup_matches_validation_and_screen_prepare_tool():
    from apps.operation_analysis.services.dashboard_datasource_acquisition import origin_create_fields, origin_identity_fields
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import (
        describe_datasource_capability,
        origin_turn_plan_tools,
        resolve_dashboard_data_origin,
    )

    mysql = describe_datasource_capability.invoke({"category": "mysql"})
    rest = describe_datasource_capability.invoke({"category": "rest_api"})
    prometheus = describe_datasource_capability.invoke({"category": "prometheus"})
    assert mysql["required"]["identity"] == origin_identity_fields("mysql")
    assert mysql["required"]["create"] == origin_create_fields("mysql")
    assert "username" in rest["optional"] and "password" in rest["optional"]
    assert "username" in prometheus["optional"] and "password" in prometheus["optional"]
    origin = resolve_dashboard_data_origin.description
    assert "prepare_screen_proposal" in origin
    planned = origin_turn_plan_tools([["resolve_dashboard_data_origin"]], "saved", prepare_tool="prepare_screen_proposal")
    tools = [tool for step in planned for tool in step]
    assert "prepare_screen_proposal" in tools
    assert "prepare_dashboard_proposal" not in tools
