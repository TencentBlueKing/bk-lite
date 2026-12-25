"""对话里的监控策略走 HTTP。预览记下草稿，保存先出确认卡。"""

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.core.cache import cache

from apps.core.openapi.opspilot_builtin_scope import OPSPILOT_BUILTIN_ENDPOINTS
from apps.opspilot.metis.llm.tools.openapi_http import invoke_openapi_http, openapi_http
from apps.opspilot.services.builtin_openapi_token import derive_builtin_secret
from apps.opspilot.services.job_tool_service import job_confirmation_decision
from apps.opspilot.services.openapi_confirm import CONFIRM_ENDPOINTS
from apps.system_mgmt.models import SystemAPIToken

pytestmark = pytest.mark.django_db

_CALLER = {
    "username": "alice",
    "domain": "example.com",
    "team_id": 7,
    "include_children": False,
}
_CHANGE = {"action": "update_group_rule", "payload": {"group_id": 3, "rule_id": 8}}
_SUMMARY = "将修改策略组 3 的规则 8"
_TOKEN = "draft-token"


@pytest.fixture(autouse=True)
def _local_cache(settings):
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "openapi-policy-http"}}
    cache.clear()
    yield
    cache.clear()


def _token():
    secret = derive_builtin_secret()
    SystemAPIToken.objects.create(
        system_id="opspilot-built-in",
        name="opspilot-built-in",
        secret_hash=SystemAPIToken.hash_secret(secret),
        scope={"mode": "allowlist", "endpoints": ["GET system-mgmt/openapi-catalog"]},
        enabled=True,
        created_by="system",
        created_by_domain="domain.com",
    )


def _config(message="", session="sess-policy", extra=None, **overrides):
    configurable = {
        "caller_identity": dict(_CALLER),
        "skill_session_id": session,
        "user_message": message,
    }
    if extra is not None:
        configurable["extra_config"] = extra
    configurable.update(overrides)
    return {"configurable": configurable}


def _preview_ok(*_args):
    return 200, json.dumps({"result": True, "data": {"summary": _SUMMARY, "confirm_token": _TOKEN, "action": _CHANGE["action"]}})


def _sent_body(send):
    payload = send.call_args.args[3]
    return json.loads(payload.decode("utf-8"))


def test_apply_is_on_allowlist_and_confirm_list_preview_is_not_confirmed():
    assert "POST monitor/policy-admin/apply" in OPSPILOT_BUILTIN_ENDPOINTS
    assert "POST monitor/policy-admin/apply" in CONFIRM_ENDPOINTS
    assert "POST monitor/policy-admin/preview" in OPSPILOT_BUILTIN_ENDPOINTS
    assert "POST monitor/policy-admin/preview" not in CONFIRM_ENDPOINTS


def test_unattended_session_cannot_preview_or_apply():
    _token()
    extra = {"unattended": True}
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request") as send:
        send.return_value = (200, '{"result": true, "data": {"items": []}}')
        preview = invoke_openapi_http("POST", "monitor/policy-admin/preview", dict(_CHANGE), None, _config(extra=extra))
        applied = invoke_openapi_http("POST", "monitor/policy-admin/apply", dict(_CHANGE), None, _config(extra=extra))
        listed = invoke_openapi_http("GET", "monitor/policy-admin/groups", None, None, _config(extra=extra))
    assert preview["success"] is False
    assert applied["success"] is False
    assert "不能修改监控策略" in preview["error"]
    assert "不能修改监控策略" in applied["error"]
    assert listed["success"] is True
    assert send.call_count == 1
    assert "monitor/policy-admin/groups" in send.call_args.args[1]


@pytest.mark.parametrize("channel", ["WECOM_BOT"])
def test_wecom_session_cannot_preview_or_apply(channel):
    _token()
    extra = {"reply_channel": channel}
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request") as send:
        preview = invoke_openapi_http("POST", "monitor/policy-admin/preview", dict(_CHANGE), None, _config(extra=extra))
        applied = invoke_openapi_http("POST", "monitor/policy-admin/apply", dict(_CHANGE), None, _config(extra=extra))
    assert preview["success"] is False
    assert applied["success"] is False
    send.assert_not_called()


def test_apply_without_preview_does_not_send():
    _token()
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request") as send:
        result = invoke_openapi_http("POST", "monitor/policy-admin/apply", dict(_CHANGE), None, _config("保存策略"))
    assert result["success"] is False
    assert "请先预览" in result["error"]
    send.assert_not_called()


def test_preview_then_apply_shows_confirm_card_with_summary():
    _token()
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request", side_effect=_preview_ok) as send:
        preview = invoke_openapi_http("POST", "monitor/policy-admin/preview", dict(_CHANGE), None, _config("预览策略"))
        applied = invoke_openapi_http(
            "POST",
            "monitor/policy-admin/apply",
            {**_CHANGE, "confirm_token": "model-token"},
            None,
            _config("保存策略"),
        )
    assert preview["success"] is True
    assert applied["success"] is True
    assert applied["data"]["ask"] is True
    assert applied["data"]["question"] == _SUMMARY
    assert applied["data"]["options"] == ["确认执行", "取消"]
    assert "确认保存" not in applied["data"]["options"]
    assert send.call_count == 1


def test_confirm_sends_injected_token_and_ignores_model_token():
    _token()
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request", side_effect=_preview_ok) as send:
        invoke_openapi_http("POST", "monitor/policy-admin/preview", dict(_CHANGE), None, _config("预览策略"))
        first = invoke_openapi_http(
            "POST",
            "monitor/policy-admin/apply",
            {**_CHANGE, "confirm_token": "model-token"},
            None,
            _config("保存策略"),
        )
        send.side_effect = lambda *_args: (200, json.dumps({"result": True, "data": {"id": 8}}))
        confirmed = invoke_openapi_http(
            "POST",
            "monitor/policy-admin/apply",
            {**_CHANGE, "confirm_token": "model-token"},
            None,
            _config(
                "确认执行",
                job_confirmation_reply={"id": first["data"]["job_confirmation_id"], "decision": "confirm"},
            ),
        )
    assert confirmed["success"] is True
    assert send.call_count == 2
    body = _sent_body(send)
    assert body["confirm_token"] == _TOKEN
    assert body["action"] == _CHANGE["action"]
    assert body["payload"] == _CHANGE["payload"]
    assert "_confirm_question" not in body


def test_confirm_save_label_does_not_send():
    _token()
    with patch("apps.opspilot.metis.llm.tools.openapi_http.send_gateway_request", side_effect=_preview_ok) as send:
        invoke_openapi_http("POST", "monitor/policy-admin/preview", dict(_CHANGE), None, _config("预览策略"))
        invoke_openapi_http("POST", "monitor/policy-admin/apply", dict(_CHANGE), None, _config("保存策略"))
        again = invoke_openapi_http("POST", "monitor/policy-admin/apply", dict(_CHANGE), None, _config("确认保存"))
    assert again["data"]["ask"] is True
    assert send.call_count == 1
    assert job_confirmation_decision("确认保存", [{"label": "确认执行"}, {"label": "取消"}]) == "unclear"


def test_http_tool_describes_policy_admin_paths_and_confirmation():
    interactive = openapi_http.description
    assert "POST monitor/policy-admin/preview" in interactive
    assert "POST monitor/policy-admin/apply" in interactive
    assert "GET monitor/policy-admin/condition-metrics" in interactive
    assert "确认执行" in interactive
    assert "确认保存" not in interactive


def test_unattended_tool_list_keeps_http_and_hides_choice():
    from apps.opspilot.metis.llm.tools.monitor.policies import MONITOR_POLICY_WRITE_TOOLS
    from apps.opspilot.services.pi_tools import BusinessTools

    node = BusinessTools()
    http = openapi_http
    choice = SimpleNamespace(name="request_user_choice")
    node.tools = [http, choice, *(SimpleNamespace(name=name) for name in MONITOR_POLICY_WRITE_TOOLS)]
    request = SimpleNamespace(extra_config={"unattended": True})
    with patch.object(BusinessTools, "_build_knowledge_retrieve_tool", return_value=None):
        tools = node.collect(request)
    assert [tool.name for tool in tools] == ["openapi_http"]
    assert "GET monitor/policy-admin/condition-metrics" in tools[0].description
    assert "POST monitor/policy-admin/preview" not in tools[0].description
    assert "POST monitor/policy-admin/apply" not in tools[0].description
    assert "POST monitor/policy-admin/apply" in openapi_http.description
