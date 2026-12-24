from core.collection.progress_callback import build_progress_messages


def test_manual_round_emits_collect_then_upload():
    messages = build_progress_messages(
        params={"progress_subject": "receive_collection_progress", "collect_task_id": 15, "tags": {"instance_id": "cmdb_15"}},
        round_key="round-15",
        summary={"total": 2, "collection_succeeded": 2, "collection_failed": 0, "round_complete_marker_published": 1},
        status="completed",
    )

    assert [item["stage"] for item in messages] == ["collect", "upload"]
    assert messages[0]["result"] == "succeeded"
    assert messages[0]["done"] == 2
    assert messages[1]["round_key"] == "round-15"
    assert messages[1]["result"] == "succeeded"


def test_periodic_round_without_progress_subject_emits_nothing():
    messages = build_progress_messages(
        params={"collect_task_id": 15},
        round_key="round-15",
        summary={"total": 1, "collection_succeeded": 1, "round_complete_marker_published": 1},
        status="completed",
    )

    assert messages == []


def test_single_snmp_failure_reports_that_code():
    messages = build_progress_messages(
        params={"progress_subject": "receive_collection_progress", "collect_task_id": 57, "tags": {"instance_id": "cmdb_57"}},
        round_key="round-57",
        summary={
            "total": 1,
            "collection_succeeded": 0,
            "collection_failed": 1,
            "collection_error_code": "snmp_no_response",
        },
        status="completed_with_errors",
    )

    assert len(messages) == 1
    assert messages[0]["stage"] == "collect"
    assert messages[0]["result"] == "failed"
    assert messages[0]["error_code"] == "snmp_no_response"


def test_partial_success_keeps_one_error_code_and_still_uploads():
    messages = build_progress_messages(
        params={"progress_subject": "receive_collection_progress", "collect_task_id": 15, "tags": {"instance_id": "cmdb_15"}},
        round_key="round-15",
        summary={
            "total": 3,
            "collection_succeeded": 2,
            "collection_failed": 1,
            "collection_error_code": "snmp_no_response",
            "round_complete_marker_published": 1,
        },
        status="completed_with_errors",
    )

    assert [item["stage"] for item in messages] == ["collect", "upload"]
    assert messages[0]["result"] == "succeeded"
    assert messages[0]["failed"] == 1
    assert messages[0]["error_code"] == "snmp_no_response"


def test_plugin_timeout_detail_is_forwarded_when_it_names_the_budget():
    messages = build_progress_messages(
        params={"progress_subject": "receive_collection_progress", "collect_task_id": 292, "tags": {"instance_id": "cmdb_292"}},
        round_key="round-292",
        summary={
            "total": 1,
            "collection_succeeded": 0,
            "collection_failed": 1,
            "collection_error_code": "plugin_timeout",
            "collection_error_detail": "10.11.27.147 的远程脚本在15秒内没有返回",
        },
        status="completed_with_errors",
    )

    assert messages[0]["result"] == "failed"
    assert messages[0]["error_code"] == "plugin_timeout"
    assert messages[0]["detail"] == "10.11.27.147 的远程脚本在15秒内没有返回"


def test_plugin_timeout_detail_drops_untrusted_text():
    messages = build_progress_messages(
        params={"progress_subject": "receive_collection_progress", "collect_task_id": 292},
        round_key="round-292",
        summary={
            "total": 1,
            "collection_succeeded": 0,
            "collection_failed": 1,
            "collection_error_code": "plugin_timeout",
            "collection_error_detail": "password=secret",
        },
        status="completed_with_errors",
    )

    assert "detail" not in messages[0]


def test_script_output_detail_is_forwarded():
    messages = build_progress_messages(
        params={"progress_subject": "receive_collection_progress", "collect_task_id": 292, "tags": {"instance_id": "cmdb_292"}},
        round_key="round-292",
        summary={
            "total": 1,
            "collection_succeeded": 0,
            "collection_failed": 1,
            "collection_error_code": "collection_failed",
            "collection_error_detail": "10.11.27.147 的脚本输出不符合解析条件，无法解析。脚本输出：<<<not-json weird output %%%",
        },
        status="completed_with_errors",
    )

    assert messages[0]["detail"] == "10.11.27.147 的脚本输出不符合解析条件，无法解析。脚本输出：<<<not-json weird output %%%"


def test_all_unreachable_stops_at_collect_not_upload():
    messages = build_progress_messages(
        params={"progress_subject": "receive_collection_progress", "collect_task_id": 15, "tags": {"instance_id": "cmdb_15"}},
        round_key="round-15",
        summary={
            "total": 2,
            "collection_succeeded": 0,
            "collection_failed": 0,
            "unreachable": 2,
            "collection_error_code": "dns_resolution_failed",
            "failure_samples": "bad.example|collect|dns_resolution_failed",
        },
        status="completed_with_errors",
    )

    assert [item["stage"] for item in messages] == ["collect"]
    assert messages[0]["result"] == "failed"
    assert messages[0]["error_code"] == "dns_resolution_failed"
    assert messages[0]["failed"] == 2
    assert messages[0]["failures"] == "bad.example|collect|dns_resolution_failed"


def test_config_file_round_stops_after_collect_progress():
    messages = build_progress_messages(
        params={
            "progress_subject": "receive_collection_progress",
            "callback_subject": "receive_config_file_result",
            "collect_task_id": 9,
        },
        round_key="round-9",
        summary={"total": 1, "collection_succeeded": 1, "round_complete_marker_published": 0},
        status="completed",
    )

    assert [item["stage"] for item in messages] == ["collect"]
