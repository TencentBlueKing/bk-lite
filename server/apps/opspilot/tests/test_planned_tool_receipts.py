from langchain_core.messages import AIMessage, ToolMessage

from apps.opspilot.metis.llm.chain.planned_tool_receipts import latest_tool_receipts, tool_receipt_fingerprint


def test_latest_tool_receipts_keep_results_for_distinct_targets():
    def call(call_id, target):
        return {"name": "collect_config", "id": call_id, "args": {"target": target}}

    failed_a = ToolMessage(name="collect_config", tool_call_id="a1", content="Timeout", status="error")
    failed_b = ToolMessage(name="collect_config", tool_call_id="b1", content="Permission denied", status="error")
    success_a = ToolMessage(name="collect_config", tool_call_id="a2", content="Workers: 4")

    receipts = latest_tool_receipts(
        [
            AIMessage(content="", tool_calls=[call("a1", "A"), call("b1", "B")]),
            failed_a,
            failed_b,
            AIMessage(content="", tool_calls=[call("a2", "A")]),
            success_a,
        ]
    )

    assert {receipt.tool_call_id for _, receipt in receipts} == {"a2", "b1"}


def test_retry_progress_uses_actual_error_and_arguments_instead_of_diagnostic_ids():
    first = ToolMessage(name="collect_config", tool_call_id="call-1", content='{"error":"unsupported_format","request_id":"request-1"}')
    same = ToolMessage(name="collect_config", tool_call_id="call-2", content='{"request_id":"request-2","error":"unsupported_format"}')
    changed = ToolMessage(name="collect_config", tool_call_id="call-3", content='{"error":"missing_section","request_id":"request-3"}')

    original = tool_receipt_fingerprint('{"source":"inventory"}', first, failed=True)
    assert original == tool_receipt_fingerprint('{"source":"inventory"}', same, failed=True)
    assert original != tool_receipt_fingerprint('{"source":"metrics"}', same, failed=True)
    assert original != tool_receipt_fingerprint('{"source":"inventory"}', changed, failed=True)


def test_later_success_can_resolve_missing_parameters_in_the_same_scope():
    def attempt(call_id, args, content, status="success"):
        name = "read_stats"
        return [
            AIMessage(content="", tool_calls=[{"name": name, "id": call_id, "args": args}]),
            ToolMessage(name=name, tool_call_id=call_id, content=content, status=status),
        ]

    receipts = latest_tool_receipts(
        [
            *attempt("a1", {"target": "A"}, "start is required", "error"),
            *attempt("b1", {"target": "B"}, "start is required", "error"),
            *attempt("a2", {"target": "A", "start": 1}, "Workers: 4"),
        ]
    )

    assert [receipt.tool_call_id for _, receipt in receipts] == ["b1", "a2"]
