"""Log LLM tools: NATS RPC wrappers with caller_identity."""

import json
from unittest.mock import Mock, patch

import pytest

from apps.opspilot.metis.llm.tools.log import log_list_groups, log_search_raw, log_search_structured


@pytest.fixture(autouse=True)
def _skip_db_cleanup_on_tool_invoke(mocker):
    mocker.patch("apps.opspilot.utils.db_cleanup.close_old_connections")


CALLER_IDENTITY = {
    "username": "alice",
    "domain": "tenant-a.com",
    "team_id": 12,
    "include_children": True,
}


def cfg():
    return {"configurable": {"caller_identity": CALLER_IDENTITY}}


def test_log_constructor_has_no_identity_params():
    from apps.opspilot.metis.llm.tools.log import CONSTRUCTOR_PARAMS

    assert CONSTRUCTOR_PARAMS == []


def test_log_list_groups_maps_to_rpc():
    with patch("apps.opspilot.metis.llm.tools.log.utils.LogOperationAnaRpc") as rpc_cls:
        rpc_cls.return_value.list_log_groups.return_value = {"result": True, "data": [{"id": "default", "name": "默认"}]}
        out = log_list_groups.invoke({}, config=cfg())
    assert out["data"][0]["id"] == "default"
    kwargs = rpc_cls.return_value.list_log_groups.call_args.kwargs
    assert kwargs["user_info"]["team"] == 12


def test_log_search_structured_defaults_time_when_omitted():
    with patch("apps.opspilot.metis.llm.tools.log.utils.LogOperationAnaRpc") as rpc_cls:
        rpc_cls.return_value.search_structured.return_value = {"result": True, "data": []}
        out = log_search_structured.invoke({"keyword": "timeout"}, config=cfg())
    assert out["success"] is True
    query_data = rpc_cls.return_value.search_structured.call_args.kwargs["query_data"]
    assert query_data["keywords"] == ["timeout"]
    assert len(query_data["time_range"]) == 2


def test_log_search_structured_reads_naive_time_in_user_timezone():
    with patch("apps.opspilot.metis.llm.tools.log.utils.LogOperationAnaRpc") as rpc_cls:
        rpc_cls.return_value.search_structured.return_value = {"result": True, "data": []}
        config = cfg()
        config["configurable"]["user_timezone"] = "Asia/Shanghai"
        out = log_search_structured.invoke(
            {"keyword": "日志", "start": "2026-10-21 14:53:09", "end": "2026-10-21 15:03:09"},
            config=config,
        )
    assert out["success"] is True
    query_data = rpc_cls.return_value.search_structured.call_args.kwargs["query_data"]
    assert query_data["time_range"] == ["2026-10-21T06:53:09.000Z", "2026-10-21T07:03:09.000Z"]


def test_log_search_structured_requires_paired_time():
    out = log_search_structured.invoke({"start": "2026-09-11T00:00:00Z"}, config=cfg())
    assert "start and end must be provided together" in out["error"]


def test_log_search_status_and_time_do_not_become_keywords():
    config = cfg()
    config["configurable"]["user_timezone"] = "Asia/Shanghai"
    config["configurable"]["user_message"] = "查询最近24小时的日志"
    with patch("apps.opspilot.metis.llm.tools.log.utils.LogOperationAnaRpc") as rpc_cls:
        rpc_cls.return_value.search_structured.return_value = {"result": True, "data": []}
        log_search_structured.invoke(
            {"keyword": "活动", "start": "2026-10-21 14:53:09", "end": "2026-10-21 15:03:09"},
            config=config,
        )
    query_data = rpc_cls.return_value.search_structured.call_args.kwargs["query_data"]
    assert query_data["keywords"] == []
    assert query_data["time_range"] == ["2026-10-21T06:53:09.000Z", "2026-10-21T07:03:09.000Z"]


def test_log_search_structured_maps_to_rpc():
    with patch("apps.opspilot.metis.llm.tools.log.utils.LogOperationAnaRpc") as rpc_cls:
        rpc_cls.return_value.search_structured.return_value = {"result": True, "data": []}
        out = log_search_structured.invoke(
            {"start": "2026-09-11T00:00:00Z", "end": "2026-09-11T01:00:00Z", "keyword": "error"},
            config=cfg(),
        )
    assert out["success"] is True
    query_data = rpc_cls.return_value.search_structured.call_args.kwargs["query_data"]
    assert query_data["keywords"] == ["error"]
    assert query_data["time_range"][0].startswith("2026-09-11")


def test_log_search_clamps_limit_before_rpc():
    with patch("apps.opspilot.metis.llm.tools.log.utils.LogOperationAnaRpc") as rpc_cls:
        rpc_cls.return_value.search_structured.return_value = {"result": True, "data": []}
        log_search_structured.invoke(
            {"keyword": "error", "limit": 1000},
            config=cfg(),
        )
        log_search_raw.invoke({"query": 'host:"web-1"', "limit": 0}, config=cfg())
    structured = rpc_cls.return_value.search_structured.call_args_list[0].kwargs["query_data"]
    raw = rpc_cls.return_value.search_structured.call_args_list[1].kwargs["query_data"]
    assert structured["limit"] == 100
    assert raw["limit"] == 10


def test_log_search_raw_reads_naive_time_in_user_timezone():
    with patch("apps.opspilot.metis.llm.tools.log.utils.LogOperationAnaRpc") as rpc_cls:
        rpc_cls.return_value.search_structured.return_value = {"result": True, "data": []}
        config = cfg()
        config["configurable"]["user_timezone"] = "Asia/Shanghai"
        out = log_search_raw.invoke(
            {
                "query": 'host:"web-1"',
                "start": "2026-10-21 14:53:09",
                "end": "2026-10-21 15:03:09",
            },
            config=config,
        )
    assert out["success"] is True
    query_data = rpc_cls.return_value.search_structured.call_args.kwargs["query_data"]
    assert query_data["time_range"] == ["2026-10-21T06:53:09.000Z", "2026-10-21T07:03:09.000Z"]


def test_log_search_raw_requires_query():
    out = log_search_raw.invoke({"query": ""}, config=cfg())
    assert out["error"] == "query is required"


def test_log_search_raw_maps_to_structured_rpc():
    with patch("apps.opspilot.metis.llm.tools.log.utils.LogOperationAnaRpc") as rpc_cls:
        rpc_cls.return_value.search_structured.return_value = {"result": True, "data": []}
        out = log_search_raw.invoke(
            {
                "query": 'host:"web-1"',
                "start": "2026-09-11T00:00:00Z",
                "end": "2026-09-11T01:00:00Z",
                "log_group_ids": ["g1"],
            },
            config=cfg(),
        )
    assert out["success"] is True
    query_data = rpc_cls.return_value.search_structured.call_args.kwargs["query_data"]
    assert query_data["query"] == 'host:"web-1"'
    assert query_data["log_group_ids"] == ["g1"]


def test_log_tools_require_caller_identity():
    out = log_list_groups.invoke({}, config={"configurable": {}})
    assert "caller_identity" in out["error"]


@pytest.mark.parametrize(("size", "reached"), [(0, False), (1, False), (2, True)])
def test_log_scope_describes_returned_rows_without_inventing_total(size, reached):
    rows = [{"message": f"event-{i}"} for i in range(size)]
    with patch("apps.opspilot.metis.llm.tools.log.utils.LogOperationAnaRpc") as rpc:
        query = rpc.return_value.search_structured
        query.return_value = {"result": True, "data": rows}
        out = log_search_structured.invoke(
            {"keyword": "error", "start": "2026-03-06T12:00:00+05:30", "end": "2026-03-06T12:05:00+05:30", "limit": 2}, config=cfg()
        )
    query.assert_called_once()
    assert out["data"] == rows
    assert out["searched_keywords"] == ["error"]
    assert out["query_scope"] == {
        "time_range": ["2026-03-06T06:30:00.000Z", "2026-03-06T06:35:00.000Z"],
        "limit": 2,
        "returned": size,
        "limit_reached": reached,
    }
    assert ("可能不完整" in out["search_note"]) == reached


def test_empty_effective_keyword_is_visible_in_offloaded_log_preview():
    from apps.opspilot.harness.workspace import Workspace

    config = cfg()
    config["configurable"]["user_message"] = "查询最近24小时的日志"
    rows = [{"message": "x" * 3000}]
    with patch("apps.opspilot.metis.llm.tools.log.utils.LogOperationAnaRpc") as rpc:
        rpc.return_value.search_structured.return_value = {"result": True, "data": rows}
        out = log_search_structured.invoke({"keyword": "活动", "limit": 1}, config=config)
    assert out["searched_keywords"] == []
    sandbox = Mock()
    preview = Workspace(sandbox).offload("log-preview", json.dumps(out, ensure_ascii=False), token_limit=100)
    assert "未按关键词过滤" in preview
    assert "可能不完整" in preview
    assert "limit_reached" in preview
    assert json.loads(sandbox.write_workspace_file.call_args.args[1])["data"] == rows


def test_raw_log_scope_counts_output_rows_without_changing_aggregate_or_identity():
    rows = [{"count": "8192"}]
    with patch("apps.opspilot.metis.llm.tools.log.utils.LogOperationAnaRpc") as rpc:
        query = rpc.return_value.search_structured
        query.return_value = {"result": True, "data": rows}
        out = log_search_raw.invoke({"query": "* | stats count()", "limit": 500, "log_group_ids": ["infra"]}, config=cfg())
    query.assert_called_once()
    assert query.call_args.kwargs["user_info"]["team"] == 12
    assert query.call_args.kwargs["query_data"]["log_group_ids"] == ["infra"]
    assert out["query_scope"]["limit"] == 100
    assert out["query_scope"]["returned"] == 1
    assert out["query_scope"]["limit_reached"] is False
    assert out["data"] == rows
    assert "searched_keywords" not in out


def test_log_scope_does_not_replace_denied_result():
    with patch("apps.opspilot.metis.llm.tools.log.utils.LogOperationAnaRpc") as rpc:
        rpc.return_value.search_structured.return_value = {"result": False, "message": "denied"}
        out = log_search_raw.invoke({"query": "*"}, config=cfg())
    assert out["success"] is False
    assert "denied" in out["error"]
    assert "query_scope" not in out


@pytest.mark.parametrize("team", [12, 24])
def test_metadata_only_reports_the_requested_window_and_returned_rows(team):
    config = cfg()
    config["configurable"]["caller_identity"] = {**CALLER_IDENTITY, "team_id": team}
    with patch("apps.opspilot.metis.llm.tools.log.utils.LogOperationAnaRpc") as rpc:
        search = rpc.return_value.search_structured
        search.return_value = {"result": True, "data": [{"count": "723"}]}
        value = log_search_raw.invoke(
            {"query": "* | stats count()", "limit": 1, "log_group_ids": ["ops"], "start": "2026-03-05T21:05:00Z", "end": "2026-03-05T21:15:00Z"},
            config=config,
        )
    search.assert_called_once()
    assert search.call_args.kwargs["user_info"]["team"] == team
    query = search.call_args.kwargs["query_data"]
    assert query["log_group_ids"] == ["ops"]
    assert value["query_scope"] == {"time_range": query["time_range"], "limit": 1, "returned": 1, "limit_reached": True}
    assert value["data"] == [{"count": "723"}]
    assert value["search_note"] == "返回行数已达上限，结果可能不完整。"


def test_log_scope_no_caller_does_not_dispatch():
    with patch("apps.opspilot.metis.llm.tools.log.utils.LogOperationAnaRpc") as rpc:
        value = log_search_raw.invoke({"query": "*"}, config={"configurable": {}})
    rpc.assert_not_called()
    assert not value["success"]
    assert "query_scope" not in value


def test_log_query_failure_not_empty():
    with patch("apps.opspilot.metis.llm.tools.log.utils.LogOperationAnaRpc") as rpc:
        rpc.return_value.search_structured.return_value = {"result": False, "message": "scan timeout"}
        value = log_search_structured.invoke({"keyword": "error"}, config=cfg())
    assert not value["success"]
    assert "query_scope" not in value and "search_note" not in value
