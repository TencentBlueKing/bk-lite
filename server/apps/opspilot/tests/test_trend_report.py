"""普通对话的趋势工具只返回小样本，成品仍包含授权范围内的风险明细。"""

import csv
import json
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest

from apps.monitor.services.metric_trend_summary import summarize_trend_rows
from apps.opspilot.metis.llm.tools.openapi_http import invoke_openapi_http
from apps.opspilot.metis.llm.tools.trend_report import TrendReportStore, can_access_report, report_content, report_coverage, trend_report_prompt

pytestmark = pytest.mark.unit
_QUESTION = "基于历史监控数据分析所有主机未来7天是否存在磁盘资源爆满的风险，梳理成word报告"
_REQUEST = {"monitor_obj_id": 1, "metric": "disk_used_percent", "threshold": 100}
_PATH = "monitor/metrics/history"
_HTTP = "apps.opspilot.metis.llm.tools.openapi_http"


def _config(question=_QUESTION):
    caller = {"username": "alice", "domain": "example.com", "team_id": 7, "include_children": True}
    return {"configurable": {"trend_report_store": TrendReportStore(question), "caller_identity": caller}}


def _envelope():
    hosts = [f"node-{index}" for index in range(65)]
    points = [{"timestamp": 1, "value": "98"}, {"timestamp": 86401, "value": "99"}]
    items = [{"instance_id": host, "series": [{"labels": {"path": f"/data-{index}"}, "points": points} for index in range(4)]} for host in hosts]
    items.append({"instance_id": "missing-host", "series": []})
    return 200, json.dumps({"result": True, "data": {"count": len(items), "page": 1, "page_size": 100, "items": items, "skipped_instance_ids": []}})


def test_assistant_retains_details_in_the_run_not_model_context():
    cfg = _config()
    prompt = trend_report_prompt(cfg["configurable"]["trend_report_store"])
    assert _PATH in prompt and "monitor/metrics/trend" not in prompt
    with patch(f"{_HTTP}.load_builtin_bearer", return_value="test"), patch(f"{_HTTP}.send_gateway_request", return_value=_envelope()) as send:
        result = invoke_openapi_http("GET", _PATH, _REQUEST, None, cfg)
        url = urlsplit(send.call_args.args[1])
        assert url.path == "/openapi/v1/monitor/metrics/history"
        assert "report" not in parse_qs(url.query)
        assert send.call_count == 1
    data = result["data"]["body"]["data"]["data"]
    assert data["risk_host_count"] == 65 and data["hit_count"] == 260
    assert data["partial"] and data["missing_count"] == 1
    assert len(data["rows"]) <= 5
    assert len(json.dumps(result)) < 3000
    assert "missing-host" not in json.dumps(result)
    assert len(report_coverage(cfg)["authorized_ids"]) == 66
    report = report_content(cfg, "原分析", "docx")
    assert report.startswith("原分析")
    assert report.count("/data-") == 260
    assert "missing-host" in report and "部分完成" in report
    assert report_content(_config(), "另一次分析", "docx") == "另一次分析"
    table = list(csv.reader(StringIO(report_content(cfg, "说明\n原分析", "xlsx"))))
    assert sum(1 for row in table if "/data-3" in row) == 65
    assert any("missing-host" in row for row in table)
    cfg["configurable"]["caller_identity"]["team_id"] = 8
    with pytest.raises(ValueError):
        report_content(cfg, "其他组织", "docx")


@pytest.mark.parametrize("points, analyzed", [([{"timestamp": 1, "value": "20"}, {"timestamp": 86401, "value": "20"}], 1), ([], 0)])
def test_empty_risk_examples_distinguish_coverage_from_missing_data(points, analyzed):
    items = [{"instance_id": "node-a", "series": [{"labels": {}, "points": points}]}]
    body = {"result": True, "data": {"count": 1, "page": 1, "page_size": 100, "items": items, "skipped_instance_ids": []}}
    with (
        patch(f"{_HTTP}.load_builtin_bearer", return_value="test"),
        patch(f"{_HTTP}.send_gateway_request", return_value=(200, json.dumps(body))),
    ):
        result = invoke_openapi_http("GET", _PATH, _REQUEST, None, _config())
    summary = result["data"]["body"]["data"]["data"]
    assert summary["rows"] == [] and summary["hit_count"] == 0
    assert summary["analyzed_count"] == analyzed and summary["missing_count"] == 1 - analyzed
    assert f"已分析 {analyzed}/1 个实例" in summary["note"]
    assert f"缺少有效样本 {1 - analyzed} 个" in summary["note"]
    assert "风险序列 0 条" in summary["note"]


def test_same_window_does_not_issue_more_queries_to_page_by_threshold():
    cfg = _config()
    with patch(f"{_HTTP}.load_builtin_bearer", return_value="test"), patch(f"{_HTTP}.send_gateway_request", return_value=_envelope()) as send:
        invoke_openapi_http("GET", _PATH, _REQUEST, None, cfg)
        repeated = invoke_openapi_http("GET", _PATH, {**_REQUEST, "threshold": 95}, None, cfg)
        paged = invoke_openapi_http(
            "GET", "monitor/metrics/history", {**_REQUEST, "report": True, "page": 2, "step": "5m", "start": "2025-12-01T00:00:00Z"}, None, cfg
        )
        assert send.call_count == 1
        assert "阈值" in str(repeated) and "阈值" in str(paged)
    assert report_coverage(cfg)["threshold"] == 100
    assert report_content(cfg, "报告", "pdf").count("/data-") == 260


@pytest.mark.django_db
def test_report_scope_cannot_be_reused_after_authorization_changes():
    from apps.monitor.models import MonitorInstance, MonitorInstanceOrganization, MonitorObject

    user = SimpleNamespace(username="alice", domain="example.com", is_superuser=False, roles=[], permission={"monitor": ["view_list-View"]})
    obj = MonitorObject.objects.create(name="trend-test", display_name="trend-test")
    coverage = {"authorized_ids": ["host-a", "host-b"], "instance_count": 2, "monitor_obj_id": obj.pk}
    for host in coverage["authorized_ids"]:
        target = MonitorInstance.objects.create(id=host, name=host, monitor_object=obj)
        MonitorInstanceOrganization.objects.create(monitor_instance=target, organization=7)
    with patch("apps.monitor.nats.monitor.get_permission_rules", return_value={"team": [{"id": 7, "permission": ["View"]}]}) as permissions:
        assert can_access_report(user, 7, True, coverage)
        assert permissions.call_args.args[:3] == (user, 7, "monitor")
        assert permissions.call_args.kwargs == {"include_children": True}
        MonitorInstanceOrganization.objects.filter(monitor_instance_id="host-b").update(organization=8)
        assert not can_access_report(user, 7, True, coverage)
        user.permission = {}
        assert not can_access_report(user, 7, True, {"authorized_ids": ["host-a"], "instance_count": 1, "monitor_obj_id": obj.pk})


def test_chat_analyzes_growth_decline_and_missing_samples_locally():
    cfg = _config("查看一下磁盘趋势")
    samples = {"up": [96, 97], "stable": [70, 70], "down": [82, 80], "unknown": [21]}
    items = []
    for host, values in samples.items():
        points = [{"timestamp": i * 86400, "value": str(v)} for i, v in enumerate(values)]
        items.append({"instance_id": host, "series": [{"labels": {"path": "/"}, "points": points}]})
    body = {"result": True, "data": {"count": len(items), "page": 1, "page_size": 100, "items": items, "skipped_instance_ids": []}}
    with (
        patch(f"{_HTTP}.load_builtin_bearer", return_value="test"),
        patch(f"{_HTTP}.send_gateway_request", return_value=(200, json.dumps(body))) as send,
    ):
        result = invoke_openapi_http("GET", _PATH, _REQUEST, None, cfg)
        url = urlsplit(send.call_args.args[1])
        assert url.path == "/openapi/v1/monitor/metrics/history"
        assert set(parse_qs(url.query)) == {"monitor_obj_id", "metric", "start", "end", "step", "page", "page_size"}
    summary = result["data"]["body"]["data"]["data"]
    rows = {row["instance_id"]: row for row in summary["rows"]}
    assert summary["rising_series"] == summary["falling_series"] == summary["stable_series"] == 1
    assert rows["up"]["days_to_threshold"] == 3 and summary["hit_count"] == 1
    assert rows["stable"]["slope_per_day"] == 0 and rows["stable"]["days_to_threshold"] is None
    assert rows["down"]["slope_per_day"] == -2 and rows["down"]["days_to_threshold"] is None
    assert summary["partial"] and summary["missing_count"] == 1
    assert not {"points", "authorized_ids", "missing_ids"} & set(summary)
    assert "points" not in str(result)
    assert report_coverage(cfg) is None


def test_chat_overview_bounds_rows_and_counts_truncation():
    with patch(f"{_HTTP}.load_builtin_bearer", return_value="test"), patch(f"{_HTTP}.send_gateway_request", return_value=_envelope()):
        result = invoke_openapi_http("GET", _PATH, _REQUEST, None, _config("查看磁盘趋势"))
    summary = result["data"]["body"]["data"]["data"]
    assert summary["rising_series"] == summary["hit_count"] == 260 and len(summary["rows"]) == 50
    assert summary["truncated"] and summary["omitted_count"] == 210


def test_explicit_history_window_keeps_raw_gateway_response():
    cfg = _config("查询历史点")
    params = {"monitor_obj_id": 1, "metric": "cpu", "start": "2026-01-01T00:00:00Z", "end": "2026-01-02T00:00:00Z", "step": "1h"}
    with patch(f"{_HTTP}.load_builtin_bearer", return_value="test"), patch(f"{_HTTP}.send_gateway_request", return_value=_envelope()) as send:
        mixed = invoke_openapi_http("GET", _PATH, {**params, "threshold": 90}, None, cfg)
        assert not mixed["success"] and not send.called
        result = invoke_openapi_http("GET", _PATH, params, None, cfg)
        assert parse_qs(urlsplit(send.call_args.args[1]).query) == {key: [str(v)] for key, v in params.items()}
    assert result["data"]["body"] == json.loads(_envelope()[1])


def test_two_report_windows_for_same_metric_keep_both_samples_before_trend_analysis():
    cfg = _config("请比较两个窗口的磁盘使用率，导出一份可下载的 CSV 文件。")
    common = {"monitor_obj_id": 1, "metric": "disk_used_percent", "instance_ids": ["node-a"]}
    windows = [{**common, "start": f"2026-01-01T{hour}:00:00Z", "end": f"2026-01-01T{hour}:01:00Z", "step": "60"} for hour in ("01", "02")]
    pages = []
    for start, value in [(1767229200, "24"), (1767232800, "61")]:
        points = [{"timestamp": start, "value": value}, {"timestamp": start + 60, "value": "30"}]
        items = [{"instance_id": "node-a", "series": [{"labels": {}, "points": points}]}]
        pages.append({"result": True, "data": {"count": 1, "page": 1, "page_size": 20, "items": items, "skipped_instance_ids": []}})
    replies = [(200, json.dumps(page)) for page in pages]
    trend_page = {"result": True, "data": {**pages[-1]["data"], "page_size": 100}}
    with (
        patch(f"{_HTTP}.load_builtin_bearer", return_value="test"),
        patch(f"{_HTTP}.send_gateway_request", side_effect=[*replies, (200, json.dumps(trend_page))]) as send,
    ):
        results = [invoke_openapi_http("GET", _PATH, params, None, cfg) for params in windows]
        assert send.call_count == 2
        for params, call, result, page in zip(windows, send.call_args_list, results, pages, strict=True):
            query = parse_qs(urlsplit(call.args[1]).query)
            assert query["instance_ids"] == ["node-a"]
            assert all(query[field] == [params[field]] for field in ("start", "end", "step"))
            assert result["data"]["body"] == page
        assert report_coverage(cfg)["authorized_ids"] == ["node-a"]
        assert report_content(cfg, "逐点比较", "csv") == "逐点比较"
        trend = invoke_openapi_http("GET", _PATH, {**common, "threshold": 90}, None, cfg)
        assert trend["success"] and send.call_count == 3
        duplicate = invoke_openapi_http("GET", _PATH, {**common, "threshold": 90}, None, cfg)
        assert not duplicate["success"] and "本轮已取得" in duplicate["error"] and send.call_count == 3


@pytest.mark.parametrize("pagination", [{}, {"page": 2, "page_size": 1}])
def test_explicit_report_window_preserves_samples_and_access_scope(pagination):
    cfg = _config("请按指定监控窗口导出一份可下载的 Word 报告")
    params = {"monitor_obj_id": 1, "metric": "cpu", "start": "2026-01-01T00:00:00Z", "end": "2026-01-01T00:10:00Z", "step": "1m", **pagination}
    page = {"count": 2 if pagination else 1, "page": 1, "page_size": 20, "skipped_instance_ids": [], **pagination}
    page["items"] = [{"instance_id": "node-b", "series": [{"points": [{"timestamp": 1767225600, "value": "26"}]}]}]
    body = {"result": True, "data": page}
    with (
        patch(f"{_HTTP}.load_builtin_bearer", return_value="test"),
        patch(f"{_HTTP}.send_gateway_request", return_value=(200, json.dumps(body))) as send,
    ):
        result = invoke_openapi_http("GET", _PATH, params, None, cfg)
        assert send.call_count == 1
        assert parse_qs(urlsplit(send.call_args.args[1]).query) == {key: [str(value)] for key, value in params.items()}
        assert result["data"]["body"] == body
        assert report_content(cfg, "原始采样", "docx") == "原始采样"
        assert not cfg["configurable"]["trend_report_store"].entries
        scope = report_coverage(cfg)
        assert scope["monitor_obj_id"] == 1 and scope["authorized_ids"] == ["node-b"] and scope["instance_count"] == 1
        assert not scope["partial"]
        cfg["configurable"]["caller_identity"]["team_id"] = 8
        with pytest.raises(ValueError, match="当前身份"):
            report_coverage(cfg)


def test_explicit_report_window_keeps_raw_and_trend_scopes_separate():
    cfg = _config()
    params = {"monitor_obj_id": 2, "metric": "cpu", "start": "2026-01-01T00:00:00Z", "end": "2026-01-01T00:10:00Z", "step": "1m"}
    page = {"items": [{"instance_id": "node-c", "series": []}], "skipped_instance_ids": ["unknown"], "count": 1, "page": 1, "page_size": 20}
    response = 200, json.dumps({"result": True, "data": page})
    samples = [{"instance_id": "node-0", "series": [{"points": [{"timestamp": 1767225600, "value": "42"}]}]}]
    raw = {"result": True, "data": {**page, "items": samples, "skipped_instance_ids": []}}
    with (
        patch(f"{_HTTP}.load_builtin_bearer", return_value="test"),
        patch(f"{_HTTP}.send_gateway_request", side_effect=[response, _envelope(), (200, json.dumps(raw))]) as send,
    ):
        assert invoke_openapi_http("GET", _PATH, params, None, cfg)["success"]
        assert invoke_openapi_http("GET", _PATH, _REQUEST, None, cfg)["success"]
        window = {**params, "monitor_obj_id": 1, "metric": "disk_used_percent"}
        result = invoke_openapi_http("GET", _PATH, window, None, cfg)
        assert result["success"] and result["data"]["body"] == raw
        assert parse_qs(urlsplit(send.call_args.args[1]).query) == {key: [str(value)] for key, value in window.items()}
        repeated = invoke_openapi_http("GET", _PATH, _REQUEST, None, cfg)
        assert not repeated["success"] and "本轮已取得" in repeated["error"] and send.call_count == 3
    coverage = report_coverage(cfg)
    trend = report_coverage(cfg, trends_only=True)
    assert coverage["partial"] and trend in coverage["scopes"] and len(trend["authorized_ids"]) == 66
    scopes = {scope["monitor_obj_id"]: scope for scope in coverage["scopes"] if scope != trend}
    assert scopes[2]["partial"] and scopes[2]["authorized_ids"] == ["node-c"]
    assert not scopes[1]["partial"] and scopes[1]["authorized_ids"] == ["node-0"]
    assert report_content(cfg, "报告", "docx").count("指标趋势核对表") == 1


def test_explicit_report_window_preserves_gateway_error():
    cfg = _config()
    params = {"monitor_obj_id": 1, "metric": "cpu", "start": "2026-01-01T00:00:00Z", "end": "2026-01-01T00:10:00Z", "step": "1m"}
    body = {"result": False, "message": "无权读取实例"}
    with (
        patch(f"{_HTTP}.load_builtin_bearer", return_value="test"),
        patch(f"{_HTTP}.send_gateway_request", return_value=(403, json.dumps(body))) as send,
    ):
        result = invoke_openapi_http("GET", _PATH, params, None, cfg)
    assert send.call_count == 1
    assert result["data"] == {"status": 403, "body": body}
    assert report_coverage(cfg) is None


@pytest.mark.asyncio
async def test_explicit_report_window_partial_history_does_not_require_trend_statistics():
    from unittest.mock import AsyncMock

    from apps.opspilot.metis.llm.tools.attachment import generate_attachment_file
    from apps.opspilot.metis.llm.tools.rpc_identity import resolve_rpc_user_info
    from apps.opspilot.services.pi_tools import ToolSession

    cfg = _config()
    store = cfg["configurable"]["trend_report_store"]
    params = {"monitor_obj_id": 2, "metric": "cpu"}
    request = SimpleNamespace(system_message_prompt="", user_message=_QUESTION, extra_config=cfg["configurable"], user_id="alice")
    session = ToolSession(request, AsyncMock())
    caller = resolve_rpc_user_info(session.config, "OpenAPI")
    store.remember_history(caller, params, {"items": [{"instance_id": "node-c", "series": []}]})
    call = {"name": "generate_attachment_file", "args": {"filename": "cpu.docx", "content": "该时段没有采样。"}, "id": "file"}
    tool = SimpleNamespace(func=generate_attachment_file.func, ainvoke=AsyncMock(return_value="published"))
    assert await session._invoke(SimpleNamespace(tool_call=call, tool=tool)) == "published"
    session.published_files[1] = "cpu.docx"
    assert session.finalize_answer("该时段没有采样。") == "该时段没有采样。"
    assert report_coverage(session.config)["authorized_ids"] == ["node-c"]


def test_generated_docx_contains_every_risk_and_missing_instance_in_separate_tables():
    from io import BytesIO

    from docx import Document

    from apps.opspilot.services.attachment_verification import verify_document
    from apps.opspilot.services.workflow_attachment_service import build_attachment_bytes

    cfg = _config()
    with patch(f"{_HTTP}.load_builtin_bearer", return_value="test"), patch(f"{_HTTP}.send_gateway_request", return_value=_envelope()):
        invoke_openapi_http("GET", _PATH, _REQUEST, None, cfg)
    raw = build_attachment_bytes(report_content(cfg, "磁盘风险核对", "docx"), "docx", "趋势")
    verify_document(raw, "docx")
    doc = Document(BytesIO(raw))
    risks, missing = doc.tables[-2:]
    assert len(risks.rows) == 261
    assert set(risks._tbl.xpath(".//w:tr[position()>1]/w:tc[1]//w:t/text()")) == {f"node-{i}" for i in range(65)}
    assert [cell.text for cell in missing.rows[1].cells] == ["missing-host", "缺少有效样本"]


def test_monitor_arguments_and_prompt_for_attachment_tasks():
    assert trend_report_prompt(TrendReportStore("梳理项目预算生成 Word 报告")) == ""
    cfg = _config()
    with patch(f"{_HTTP}.load_builtin_bearer", return_value="test"), patch(f"{_HTTP}.send_gateway_request", return_value=_envelope()) as send:
        result = invoke_openapi_http("GET", _PATH, {"monitor_object_id": 1}, None, cfg)
        assert "metric" in str(result) and not send.called
        invoke_openapi_http("GET", "monitor/metrics", {"monitor_obj_id": 1}, None, cfg)
        assert parse_qs(urlsplit(send.call_args.args[1]).query) == {"monitor_object_id": ["1"]}
        invoke_openapi_http("GET", _PATH, {"monitor_object_id": 1, "metric": "disk_used_percent"}, None, cfg)
        assert parse_qs(urlsplit(send.call_args.args[1]).query)["monitor_obj_id"] == ["1"]
        assert send.call_count == 2


def test_long_mount_names_stay_in_the_report_not_the_model_prompt():
    cfg = _config()
    payload = json.loads(_envelope()[1])
    long_path = "/" + "z" * 5000
    payload["data"]["items"][0]["series"][0]["labels"]["path"] = long_path
    with patch(f"{_HTTP}.load_builtin_bearer", return_value="test"), patch(f"{_HTTP}.send_gateway_request", return_value=(200, json.dumps(payload))):
        result = invoke_openapi_http("GET", _PATH, _REQUEST, None, cfg)
    assert len(json.dumps(result)) < 3000
    assert long_path in report_content(cfg, "", "docx")


def test_report_with_no_samples_says_risk_is_unknown():
    cfg = _config()
    payload = json.loads(_envelope()[1])
    payload["data"].update(count=1, items=[{"instance_id": "node", "series": []}])
    with patch(f"{_HTTP}.load_builtin_bearer", return_value="test"), patch(f"{_HTTP}.send_gateway_request", return_value=(200, json.dumps(payload))):
        result = invoke_openapi_http("GET", _PATH, _REQUEST, None, cfg)
    assert result["data"]["body"]["data"]["data"]["partial"]
    assert "无法判断风险" in report_content(cfg, "", "docx")


def test_insufficient_report_storage_does_not_expose_raw_gateway_body():
    cfg = _config()
    cfg["configurable"]["trend_report_store"].remaining = 1
    with patch(f"{_HTTP}.load_builtin_bearer", return_value="test"), patch(f"{_HTTP}.send_gateway_request", return_value=_envelope()):
        result = invoke_openapi_http("GET", _PATH, _REQUEST, None, cfg)
    assert "容量" in str(result)
    assert "node-" not in str(result)
    assert report_coverage(cfg) is None


def test_gateway_limits_the_trend_response_before_decoding():
    from apps.opspilot.services.attachment_verification import MAX_FILE_BYTES

    cfg = _config()
    with patch(f"{_HTTP}.load_builtin_bearer", return_value="test"), patch(f"{_HTTP}.urlopen") as request:
        response = request.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = b"z" * (MAX_FILE_BYTES + 1)
        result = invoke_openapi_http("GET", _PATH, _REQUEST, None, cfg)
        response.read.assert_called_once_with(MAX_FILE_BYTES + 1)
    assert result["success"] is False and "预算" in str(result)
    assert report_coverage(cfg) is None


def test_disk_exhaustion_uses_one_window_and_does_not_substitute_a_warning():
    cfg = _config()
    with patch(f"{_HTTP}.load_builtin_bearer", return_value="test"), patch(f"{_HTTP}.send_gateway_request", return_value=_envelope()) as send:
        invoke_openapi_http("GET", _PATH, {**_REQUEST, "threshold": 85}, None, cfg)
        query = parse_qs(urlsplit(send.call_args.args[1]).query)
        assert "threshold" not in query and report_coverage(cfg)["threshold"] == 100
        invoke_openapi_http("GET", _PATH, {**_REQUEST, "lookback_days": 10}, None, cfg)
        assert send.call_count == 1
        warning = _config("生成 Word 报告，磁盘用量达到 90% 的主机")
        invoke_openapi_http("GET", _PATH, {**_REQUEST, "threshold": 90}, None, warning)
        assert report_coverage(warning)["threshold"] == 90


@pytest.mark.parametrize("field", ["params", "query"])
def test_monitor_get_accepts_serialized_argument_objects_and_preserves_body_precedence(field):
    params = json.dumps({"monitor_object_id": 3, "keyword": "disk", "page_size": 10})
    with patch(f"{_HTTP}.load_builtin_bearer", return_value="test"), patch(f"{_HTTP}.send_gateway_request", return_value=(200, "{}")) as send:
        result = invoke_openapi_http("GET", "monitor/metrics", {"page_size": 20}, None, _config(), **{field: params})
        assert result["success"] is True
        assert parse_qs(urlsplit(send.call_args.args[1]).query) == {"monitor_object_id": ["3"], "keyword": ["disk"], "page_size": ["20"]}


def test_report_fetches_generic_history_once_per_page_and_computes_risk_locally():
    cfg = _config()
    history = "monitor/metrics/history"
    calls = []

    def gateway(method, url, headers, raw):
        assert method == "GET" and urlsplit(url).path == "/openapi/v1/" + history
        assert headers["X-Bklite-Acting-Team"] == "7"
        params = parse_qs(urlsplit(url).query)
        assert not {"threshold", "horizon_days", "lookback_days", "report"} & params.keys()
        calls.append(params)
        page = int(params["page"][0])
        first = (page - 1) * int(params["page_size"][0])
        items = [{"instance_id": f"node-{i}", "series": []} for i in range(first, min(501, first + int(params["page_size"][0])))]
        if page == 1:
            items[0]["series"].append({"labels": {"path": "/"}, "points": [{"timestamp": 1, "value": "96"}, {"timestamp": 86401, "value": "97"}]})
        return 200, json.dumps(
            {
                "result": True,
                "data": {"count": 501, "items": items, "page": page, "page_size": int(params["page_size"][0]), "skipped_instance_ids": []},
            }
        )

    with patch(f"{_HTTP}.load_builtin_bearer", return_value="test"), patch(f"{_HTTP}.send_gateway_request", side_effect=gateway):
        result = invoke_openapi_http("GET", history, _REQUEST, None, cfg)
    coverage = report_coverage(cfg)
    assert coverage["instance_count"] == 501 and coverage["missing_count"] == 500
    assert coverage["risk_host_count"] == 1
    assert len({(call["start"][0], call["end"][0], call["step"][0]) for call in calls}) == 1
    assert 2 <= len(calls) < 56
    assert result["data"]["body"]["data"]["data"]["rows"][0]["days_to_threshold"] == 3
    assert "points" not in str(result)


def test_local_analysis_matches_report_rows_and_missing_coverage():
    cfg = _config()
    samples = {"full": ["100", "100"], "soon": ["98", "99"], "stable": ["78", "78"], "incomplete": ["10"], "empty": []}
    records = [
        {"metric": {"instance_id": host, "path": "/"}, "values": [[1 + i * 86400, value] for i, value in enumerate(values)]}
        for host, values in samples.items()
    ]
    expected = summarize_trend_rows(records, threshold=100, horizon_days=7, report_ids=list(samples))
    items = [
        {
            "instance_id": record["metric"]["instance_id"],
            "series": [{"labels": {"path": "/"}, "points": [{"timestamp": ts, "value": v} for ts, v in record["values"]]}],
        }
        for record in records
    ]
    body = {"result": True, "data": {"count": len(items), "page": 1, "page_size": 100, "items": items, "skipped_instance_ids": []}}
    with patch(f"{_HTTP}.load_builtin_bearer", return_value="test"), patch(f"{_HTTP}.send_gateway_request", return_value=(200, json.dumps(body))):
        invoke_openapi_http("GET", "monitor/metrics/history", _REQUEST, None, cfg)
    stored = next(iter(cfg["configurable"]["trend_report_store"].entries.values()))
    assert {key: stored[key] for key in expected} == expected
    assert stored["sample_step"] == "2h" and stored["lookback_days"] == 14


@pytest.mark.parametrize("status,body", [(403, {"result": False}), (200, {"result": True, "data": {}})])
def test_history_read_failure_never_uses_legacy_endpoint_or_leaks_samples(status, body):
    cfg = _config()
    body["sensitive"] = "private-sample"
    with patch(f"{_HTTP}.load_builtin_bearer", return_value="test"), patch(
        f"{_HTTP}.send_gateway_request", return_value=(status, json.dumps(body))
    ) as send:
        result = invoke_openapi_http("GET", _PATH, _REQUEST, None, cfg)
        assert send.call_count == 1 and "/openapi/v1/monitor/metrics/history?" in send.call_args.args[1]
    assert not result["success"] and "private-sample" not in str(result)
    assert report_coverage(cfg) is None


def test_invalid_lookback_rejected_before_reading_history():
    cfg = _config()
    with patch(f"{_HTTP}.load_builtin_bearer", return_value="test"), patch(f"{_HTTP}.send_gateway_request") as send:
        result = invoke_openapi_http("GET", _PATH, {**_REQUEST, "lookback_days": 31}, None, cfg)
        assert not result["success"] and not send.called


def test_paged_content_keeps_authorized_trend_details_after_analysis():
    cfg = _config()
    pages = ["运维分析", "复查建议"]
    assert report_content(cfg, pages, "pdf") == pages
    with patch(f"{_HTTP}.load_builtin_bearer", return_value="test"), patch(f"{_HTTP}.send_gateway_request", return_value=_envelope()):
        invoke_openapi_http("GET", _PATH, _REQUEST, None, cfg)
    first, second, details = report_content(cfg, pages, "pdf")
    assert [first, second] == pages
    assert details.count("/data-") == 260
    assert "missing-host" in details and "部分完成" in details
