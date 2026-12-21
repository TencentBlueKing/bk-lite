import json

from apps.opspilot.metis.llm.common.tool_failure import attach_coverage, is_undelivered_slice, wrap_tool_error_payload
from apps.opspilot.metis.llm.tools.rpc_identity import wrap_success


def test_coverage_reads_a_page_inside_data():
    payload = wrap_success({"items": [{"id": "a"}], "count": 3, "page": 1, "page_size": 1})

    assert payload["coverage"] == {
        "returned": 1,
        "total": 3,
        "delivered": True,
        "has_next": True,
        "next": {"page": 2},
    }


def test_coverage_reads_page_fields_beside_a_list():
    payload = attach_coverage(
        {
            "success": True,
            "data": [{"id": "a"}, {"id": "b"}],
            "count": 2,
            "page": 1,
            "page_size": 20,
        }
    )

    assert payload["coverage"]["has_next"] is False
    assert "next" not in payload["coverage"]


def test_coverage_reads_a_nested_data_list():
    payload = wrap_success({"page": 2, "page_size": 10, "total": 45, "data": [{"id": "a"}]})

    assert payload["coverage"] == {
        "returned": 1,
        "total": 45,
        "delivered": True,
        "has_next": True,
        "next": {"page": 3},
    }


def test_coverage_stays_off_when_the_result_has_no_page():
    assert wrap_success({"ok": True}) == {"success": True, "data": {"ok": True}}
    assert wrap_success([1, 2]) == {"success": True, "data": [1, 2]}


def test_undelivered_slice_can_be_shrunk_and_is_not_a_replan_failure():
    payload = wrap_tool_error_payload("结果超出单条消息上限，请缩小范围")

    assert payload["coverage"] == {"returned": 0, "delivered": False, "shrink": ["page_size", "limit"]}
    assert is_undelivered_slice(payload) is True
    assert is_undelivered_slice(json.dumps(payload, ensure_ascii=False)) is True
    assert is_undelivered_slice({"success": False, "error": "denied"}) is False
