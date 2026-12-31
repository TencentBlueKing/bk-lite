"""内置 HTTP 工具只使用运行时身份，坏令牌不发请求。"""

import json
from unittest.mock import patch

import pytest
from django.utils import timezone
from langchain_core.messages import AIMessage, ToolMessage

from apps.opspilot.metis.llm.tools.mlops.monitor_store import latest_monitor_metric_query
from apps.opspilot.metis.llm.tools.mlops.series import extract_monitor_series
from apps.opspilot.metis.llm.tools.openapi_http import (
    _gateway_base,
    catalog_followup_instruction,
    catalog_result_needs_business_call,
    catalog_step_needs_followup,
    invoke_openapi_http,
)
from apps.opspilot.services.builtin_http_tools import rewrite_skill_builtin_tools, rewrite_stored_skill_tools
from apps.opspilot.services.builtin_openapi_token import derive_builtin_secret
from apps.system_mgmt.models import SystemAPIToken

pytestmark = [pytest.mark.django_db]

_CALLER = {
    "username": "alice",
    "domain": "example.com",
    "team_id": 7,
    "include_children": True,
}


def _config():
    return {"configurable": {"caller_identity": dict(_CALLER)}}


def _row(**overrides):
    secret = derive_builtin_secret()
    values = {
        "system_id": "opspilot-built-in",
        "name": "opspilot-built-in",
        "secret_hash": SystemAPIToken.hash_secret(secret),
        "scope": {"mode": "allowlist", "endpoints": ["GET system-mgmt/openapi-catalog"]},
        "enabled": True,
        "expires_at": None,
        "created_by": "system",
        "created_by_domain": "domain.com",
    }
    values.update(overrides)
    return SystemAPIToken.objects.create(**values)


def test_catalog_success_still_needs_the_business_call():
    messages = [
        AIMessage(
            content="",
            tool_calls=[{"id": "call-1", "name": "openapi_http", "args": {"method": "GET", "path": "system-mgmt/openapi-catalog"}}],
        ),
        ToolMessage(content='{"success": true, "data": {"status": 200}}', tool_call_id="call-1", name="openapi_http"),
    ]
    assert catalog_result_needs_business_call(messages, "我现在有多少活动告警") is True

    messages.append(
        AIMessage(
            content="",
            tool_calls=[{"id": "call-2", "name": "openapi_http", "args": {"method": "GET", "path": "alerts/list"}}],
        )
    )
    messages.append(ToolMessage(content='{"success": true, "data": {"count": 3}}', tool_call_id="call-2", name="openapi_http"))
    assert catalog_result_needs_business_call(messages, "我现在有多少活动告警") is False
    assert catalog_result_needs_business_call(messages[:2], "系统有哪些可调用的接口") is False
    assert catalog_result_needs_business_call(messages[:2], "CMDB 里有哪些主机") is True

    hosts = catalog_followup_instruction("查询 CMDB 主机清单")
    alerts = catalog_followup_instruction("统计当前活动告警数量")
    assert "查询 CMDB 主机清单" in hosts
    assert "统计当前活动告警数量" in alerts
    assert "当前问题" not in hosts
    assert "当前问题" not in alerts
    assert "alerts/list" not in hosts
    assert "alerts/list" not in alerts
    assert "cmdb/" not in hosts
    assert "cmdb/" not in alerts
    assert catalog_step_needs_followup(messages[:2], "查询业务数据", [["openapi_http"]]) is False
    assert catalog_step_needs_followup(messages[:2], "查询业务数据", []) is True

    catalog_only = catalog_followup_instruction(
        "获取当前时间以界定排查时间窗口，并拉取 OpenAPI 目录确定可用查询接口",
        "排查下单失败的原因，定位相关告警、日志与主机监控异常",
    )
    assert "排查下单失败的原因，定位相关告警、日志与主机监控异常" in catalog_only
    assert "拉取 OpenAPI 目录确定可用查询接口" not in catalog_only
    assert "到此结束" not in catalog_only
    assert "alerts/list" not in catalog_only
    assert "cmdb/" not in catalog_only


def test_gateway_base_follows_the_process_listen_port(settings):
    settings.OPSPILOT_OPENAPI_BASE_URL = ""
    assert _gateway_base(["uvicorn", "asgi:application", "--host", "0.0.0.0", "--port", "8989"]) == "http://127.0.0.1:8989"
    assert _gateway_base(["gunicorn", "wsgi:application", "--bind", "0.0.0.0:8000"]) == "http://127.0.0.1:8000"
    assert _gateway_base(["manage.py", "runserver", "127.0.0.1:8989"]) == "http://127.0.0.1:8989"
    assert _gateway_base(["pytest"]) == "http://127.0.0.1:8000"

    settings.OPSPILOT_OPENAPI_BASE_URL = "http://server:8000/prefix"
    assert _gateway_base(["uvicorn", "--port", "8989"]) == "http://server:8000/prefix"


def test_missing_or_unusable_token_does_not_send_or_create(client):
    del client
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request") as send:
        missing = invoke_openapi_http("GET", "system-mgmt/openapi-catalog", None, None, _config())
    assert missing["success"] is False
    send.assert_not_called()
    assert SystemAPIToken.objects.filter(system_id="opspilot-built-in").count() == 0

    _row(enabled=False)
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request") as send:
        disabled = invoke_openapi_http("GET", "system-mgmt/openapi-catalog", None, None, _config())
    assert disabled["success"] is False
    send.assert_not_called()
    assert SystemAPIToken.objects.filter(system_id="opspilot-built-in").count() == 1


def test_runtime_overwrites_model_identity_headers():
    _row()
    seen = {}

    def _capture(method, url, headers, payload):
        seen["method"] = method
        seen["url"] = url
        seen["headers"] = headers
        seen["payload"] = payload
        return 200, '{"result": true, "data": {"endpoints": []}}'

    model_headers = {
        "Authorization": "Bearer model-token",
        "X-Bklite-Acting-User": "mallory@example.com",
        "X-Bklite-Acting-Team": "99",
        "X-Bklite-Acting-Include-Children": "0",
        "X-Trace": "kept",
    }
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request", side_effect=_capture):
        result = invoke_openapi_http(
            "GET",
            "https://evil.example/openapi/v1/system-mgmt/openapi-catalog",
            {"user": "mallory", "team": 99},
            model_headers,
            _config(),
        )
    assert result["success"] is False

    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request", side_effect=_capture):
        result = invoke_openapi_http(
            "GET",
            "system-mgmt/openapi-catalog",
            {"user": "mallory", "team": 99},
            model_headers,
            _config(),
        )
    assert result["success"] is True
    assert seen["method"] == "GET"
    assert seen["url"].startswith("http://127.0.0.1:8000/openapi/v1/system-mgmt/openapi-catalog?")
    assert "user=mallory" in seen["url"]
    assert seen["headers"]["Authorization"].startswith("Bearer bksys_")
    assert seen["headers"]["Authorization"] != "Bearer model-token"
    assert seen["headers"]["X-Bklite-Acting-User"] == "alice@example.com"
    assert seen["headers"]["X-Bklite-Acting-Team"] == "7"
    assert seen["headers"]["X-Bklite-Acting-Include-Children"] == "1"
    assert seen["headers"]["X-Trace"] == "kept"
    assert seen["payload"] is None


def test_get_query_string_and_params_are_sent_as_gateway_query():
    _row()
    seen = {}

    def _capture(method, url, headers, payload):
        seen["url"] = url
        seen["payload"] = payload
        return 200, '{"result": true, "data": {"items": [], "limit": 20}}'

    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request", side_effect=_capture):
        dropped = invoke_openapi_http(
            "GET",
            "log/search",
            None,
            None,
            _config(),
            query=(
                "log_group_id=default&start=2026-12-21T17:37:48%2B08:00"
                "&end=2026-12-21T18:07:48%2B08:00&query=%E6%94%AF%E4%BB%98%E8%B6%85%E6%97%B6&limit=100"
            ),
        )
    assert dropped["success"] is True
    assert "log_group_id=default" in seen["url"]
    assert "limit=100" in seen["url"]
    assert seen["payload"] is None

    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request", side_effect=_capture):
        via_params = invoke_openapi_http(
            "GET",
            "log/search",
            None,
            None,
            _config(),
            params={"log_group_id": "default", "start": "2026-12-21T17:37:48+08:00", "end": "2026-12-21T18:07:48+08:00", "limit": 50},
        )
    assert via_params["success"] is True
    assert "log_group_id=default" in seen["url"]
    assert "limit=50" in seen["url"]

    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request", side_effect=_capture):
        body_wins = invoke_openapi_http(
            "GET",
            "log/search",
            {"log_group_id": "default", "limit": 20},
            None,
            _config(),
            query="log_group_id=other&limit=100",
        )
    assert body_wins["success"] is True
    assert "log_group_id=default" in seen["url"]
    assert "limit=20" in seen["url"]
    assert "log_group_id=other" not in seen["url"]


def test_expired_or_mismatched_token_does_not_send():
    _row(expires_at=timezone.now() - timezone.timedelta(minutes=1))
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request") as send:
        expired = invoke_openapi_http("GET", "log/search", None, None, _config())
    assert expired["success"] is False
    send.assert_not_called()

    SystemAPIToken.objects.all().delete()
    _row(secret_hash=SystemAPIToken.hash_secret("bksys_" + "ab" * 32))
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request") as send:
        mismatched = invoke_openapi_http("GET", "log/search", None, None, _config())
    assert mismatched["success"] is False
    send.assert_not_called()


def test_skill_tools_replace_covered_builtins_including_monitor():
    rewritten = rewrite_skill_builtin_tools(
        [
            {"id": -7, "name": "cmdb", "kwargs": []},
            {"id": -8, "name": "alerts", "kwargs": []},
            {"id": -12, "name": "job_mgmt", "kwargs": []},
            {"id": -6, "name": "monitor", "kwargs": []},
            {"id": 3, "name": "custom", "kwargs": []},
        ]
    )
    ids = [item["id"] for item in rewritten]
    assert ids == [3, -14]

    from apps.opspilot.models import LLMSkill

    skill = LLMSkill.objects.create(name="old", tools=[{"id": -9, "name": "log", "kwargs": []}])
    named = LLMSkill.objects.create(
        name="named",
        tools=[{"name": "cmdb", "kwargs": []}, {"name": "alerts", "kwargs": []}, {"name": "monitor", "kwargs": []}],
    )
    rewrite_stored_skill_tools()
    skill.refresh_from_db()
    named.refresh_from_db()
    assert skill.tools == [{"id": -14, "name": "openapi_http", "kwargs": []}]
    assert named.tools == [{"id": -14, "name": "openapi_http", "kwargs": []}]


def test_metric_range_success_is_cached_for_the_same_turn():
    _row()
    payload = {
        "result": True,
        "data": {
            "metric_id": 42,
            "instance_id": "7",
            "series": [{"labels": {"instance": "host-a"}, "points": [{"timestamp": 100, "value": 1}]}],
        },
    }
    config = {"configurable": {"caller_identity": dict(_CALLER), "execution_id": "exec-range"}}

    def _ok(*_args):
        return 200, json.dumps(payload)

    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request", side_effect=_ok):
        result = invoke_openapi_http("GET", "monitor/metrics/range", {"metric_id": 42, "instance_id": "7"}, None, config)
    assert result["success"] is True
    entry = latest_monitor_metric_query("exec-range", "42")
    assert entry["instance_ids"] == ["7"]
    series = extract_monitor_series(entry["payload"])
    assert series[0]["points"] == [{"timestamp": 100, "value": 1}]

    with patch(
        "apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request",
        side_effect=lambda *_args: (200, '{"result": true, "data": {"endpoints": []}}'),
    ):
        catalog = invoke_openapi_http("GET", "system-mgmt/openapi-catalog", None, None, config)
    assert catalog["success"] is True
    assert latest_monitor_metric_query("exec-range", "42")["instance_ids"] == ["7"]


@pytest.mark.parametrize(
    ("successes", "status", "reusable"),
    [(0, "failed", False), (1, "partial", None), (2, "complete", True)],
)
def test_batch_result_keeps_rows_and_only_reuses_complete_queries(successes, status, reusable):
    from apps.opspilot.metis.llm.common.tool_failure import openapi_result_success

    _row()
    ids = ["east", "west"]
    items = [
        {"instance_id": pk, "result": True, "series": []} if i < successes else {"instance_id": pk, "result": False, "message": "missing"}
        for i, pk in enumerate(ids)
    ]
    body = {"result": True, "data": {"metric_id": 75, "items": items}}
    config = {"configurable": {"caller_identity": dict(_CALLER), "execution_id": f"exec-batch-{successes}"}}
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request", return_value=(200, json.dumps(body))):
        reply = invoke_openapi_http("GET", "monitor/metrics/range", {"metric_id": 75, "instance_ids": ids}, None, config)
        unrelated = invoke_openapi_http("GET", "cmdb/models", None, None, config)

    assert reply["data"]["body"] == body
    assert reply["data"]["batch"] == {"status": status, "succeeded": successes, "failed": 2 - successes, "empty_series": successes}
    assert openapi_result_success(json.dumps(reply)) is reusable
    assert latest_monitor_metric_query(f"exec-batch-{successes}", "75") is None
    assert "batch" not in unrelated["data"]
    assert openapi_result_success(json.dumps(unrelated)) is True


@pytest.mark.parametrize("complete", [False, True])
def test_batch_forecast_cache_uses_only_complete_read_with_series(complete):
    _row()
    ids = ["east,1", "west"]
    rows = [{"instance_id": pk, "result": True, "series": [{"points": [{"timestamp": 100, "value": 1}]}]} for pk in ids]
    if not complete:
        rows[1] = {"instance_id": ids[1], "result": False, "message": "unavailable"}
    body = {"result": True, "data": {"metric_id": 76, "items": rows}}
    execution = f"exec-forecast-{complete}"
    config = {"configurable": {"caller_identity": dict(_CALLER), "execution_id": execution}}
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request", return_value=(200, json.dumps(body))):
        invoke_openapi_http("GET", "monitor/metrics/range", {"metric_id": 76, "instance_ids": ids}, None, config)

    entry = latest_monitor_metric_query(execution, "76")
    if complete:
        assert entry["instance_ids"] == ids
        assert len(entry["payload"]["series"]) == 2
    else:
        assert entry is None
