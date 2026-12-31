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


def test_nested_openapi_page_lists_every_returned_row_before_the_records():
    payload = wrap_success(
        {
            "status": 200,
            "body": {
                "result": True,
                "data": {
                    "count": 51,
                    "page": 1,
                    "page_size": 20,
                    "items": [
                        {"alert_id": "a", "title": "disk full", "content": "x" * 200},
                        {"alert_id": "b", "title": "order failed", "content": "y" * 200},
                        {"alert_id": "c", "title": "pay timeout", "content": "z" * 200},
                    ],
                },
            },
        }
    )
    text = json.dumps(payload, ensure_ascii=False)

    assert list(payload)[:2] == ["coverage", "index"]
    assert text.index('"order failed"') < text.index('"data"')
    assert [row["title"] for row in payload["index"]] == ["disk full", "order failed", "pay timeout"]
    assert payload["coverage"]["has_next"] is True


def test_coverage_reads_a_page_nested_under_an_openapi_body():
    payload = wrap_success(
        {
            "status": 200,
            "body": {
                "result": True,
                "data": {
                    "count": 51,
                    "page": 1,
                    "page_size": 20,
                    "items": [{"alert_id": "a"}, {"alert_id": "b"}],
                },
            },
        }
    )

    assert payload["coverage"] == {
        "returned": 2,
        "records_path": "data.body.data.items",
        "total": 51,
        "delivered": True,
        "has_next": True,
        "next": {"page": 2},
    }


def test_coverage_stays_off_when_the_result_has_no_page():
    assert wrap_success({"ok": True}) == {"success": True, "data": {"ok": True}}
    assert wrap_success([1, 2]) == {"success": True, "data": [1, 2]}


def test_nested_limit_list_marks_a_full_slice_as_truncated():
    payload = wrap_success(
        {
            "status": 200,
            "body": {
                "result": True,
                "data": {
                    "limit": 2,
                    "items": [
                        {
                            "message": "checkout failed on host",
                            "fields": {"level": "ERROR", "app": "checkout-web", "host": "web-1"},
                            "truncated": False,
                            "time": "2026-12-21T10:00:00Z",
                        },
                        {
                            "message": "checkout failed again",
                            "fields": {"level": "ERROR", "app": "pay-callback", "host": "pay-callback"},
                            "truncated": False,
                            "time": "2026-12-21T10:00:01Z",
                        },
                    ],
                },
            },
        }
    )

    assert payload["coverage"] == {
        "returned": 2,
        "records_path": "data.body.data.items",
        "limit": 2,
        "delivered": True,
        "truncated": True,
    }
    assert payload["index"][0]["host"] == "web-1"
    assert payload["index"][1]["host"] == "pay-callback"


def test_undelivered_slice_can_be_shrunk_and_is_not_a_replan_failure():
    payload = wrap_tool_error_payload("结果超出单条消息上限，请缩小范围")

    assert payload["coverage"] == {"returned": 0, "delivered": False, "shrink": ["page_size", "limit"]}
    assert is_undelivered_slice(payload) is True
    assert is_undelivered_slice(json.dumps(payload, ensure_ascii=False)) is True
    assert is_undelivered_slice({"success": False, "error": "denied"}) is False


def test_gateway_preview_locates_full_records_even_when_index_omits_fields():
    records = [{"id": n, "name": "a" * 60, "group": {"kind": "alpha"}, "unit": "ms"} for n in range(60)]
    payload = wrap_success({"status": 200, "body": {"data": {"count": 60, "page": 1, "page_size": 60, "items": records}}})
    preview = json.dumps(payload)[:512]

    assert "unit" not in payload["index"][0]
    path = payload["coverage"]["records_path"]
    assert path in preview
    node = payload
    for key in path.split("."):
        node = node[key]
    assert node is records


def test_gateway_path_matches_returned_list_not_an_unrelated_collection():
    rows = [{"score": 10}]
    nested = {"items": ["hint"], "page_info": {"count": 1, "page": 1, "page_size": 1, "results": rows}}
    payload = wrap_success({"status": 200, "body": {"data": nested}})
    assert "records_path" not in payload["coverage"]


def test_cursor_page_reports_authoritative_continuation_without_copying_cursor():
    for cursor, expected in [(None, False), ("signed-value", True)]:
        for extra in [{}, {"limit": 1}]:
            data = {"items": [{"entry": 7}], "next_cursor": cursor, **extra}
            page = wrap_success({"status": 200, "body": {"result": True, "data": data}})
            coverage = page["coverage"]
            assert coverage["records_path"] == "data.body.data.items"
            assert coverage["has_next"] is expected
            assert "truncated" not in coverage and "signed-value" not in str(coverage)


def test_statistical_result_does_not_become_an_empty_page():
    from apps.opspilot.metis.llm.common.tool_failure import attach_coverage

    counts = {"field": "category", "unique": 9, "complete": False}
    result = {"success": True, "data": {"body": {"data": {"aggregation": counts, "items": [], "limit": 100, "next_cursor": None}}}}
    assert "coverage" not in attach_coverage(result)
