"""OpsPilot 对话里的监控策略约束。其它令牌调用网关时不经过这里。"""

from __future__ import annotations

import hashlib
import json

from django.core.cache import cache

from apps.opspilot.metis.llm.tools.rpc_identity import configurable_from_config, resolve_rpc_user_info
from apps.opspilot.services.openapi_job_session import SessionDecision
from apps.opspilot.utils.pending_question import allows_user_questions

_PREFIX = "monitor/policy-admin/"
_PREVIEW_PATH = "monitor/policy-admin/preview"
_APPLY_PATH = "monitor/policy-admin/apply"
_WRITE_PATHS = frozenset({_PREVIEW_PATH, _APPLY_PATH})
_DRAFT_TTL = 600
_REFUSE = "当前会话不能修改监控策略"
_NEED_PREVIEW = "请先预览这次策略修改"


def is_policy_admin_path(path: str) -> bool:
    return str(path or "").startswith(_PREFIX)


def _runtime_extra(config) -> dict:
    configurable = configurable_from_config(config)
    request = configurable.get("graph_request")
    extra = getattr(request, "extra_config", None) if request is not None else None
    if not isinstance(extra, dict):
        extra = configurable.get("extra_config")
    if isinstance(extra, dict):
        return extra
    return configurable


def _session_key(config) -> str:
    configurable = configurable_from_config(config)
    return str(configurable.get("skill_session_id") or configurable.get("session_id") or configurable.get("conversation_key") or "").strip()


def _canonical_payload(payload) -> str:
    body = payload if isinstance(payload, dict) else {}
    return json.dumps(body, ensure_ascii=False, sort_keys=True, default=str)


def _draft_key(user: str, domain: str, session_key: str) -> str:
    material = json.dumps([user, domain, session_key], ensure_ascii=False, separators=(",", ":"))
    return "opspilot:openapi-policy-draft:" + hashlib.sha256(material.encode("utf-8")).hexdigest()


def load_draft(user: str, domain: str, session_key: str) -> dict:
    payload = cache.get(_draft_key(user, domain, session_key))
    return payload if isinstance(payload, dict) else {}


def save_draft(user: str, domain: str, session_key: str, draft: dict) -> None:
    cache.set(_draft_key(user, domain, session_key), draft, timeout=_DRAFT_TTL)


def _error(message: str) -> dict:
    return {"success": False, "error": message}


def prepare_policy_call(config, method, path, body, caller):
    """非策略路径和只读路径放行。不能提问的会话拒绝预览和保存。"""
    del method
    if not is_policy_admin_path(path):
        return SessionDecision(body=body, path=path)
    payload = dict(body or {})
    if path not in _WRITE_PATHS:
        return SessionDecision(body=payload, path=path)
    if not allows_user_questions(_runtime_extra(config)):
        return SessionDecision(blocked=_error(_REFUSE))
    if path != _APPLY_PATH:
        return SessionDecision(body=payload, path=path)
    session_key = _session_key(config)
    user = (caller or {}).get("user")
    domain = (caller or {}).get("domain")
    draft = load_draft(user, domain, session_key) if session_key and user and domain else {}
    if (
        not draft
        or draft.get("action") != payload.get("action")
        or draft.get("payload") != _canonical_payload(payload.get("payload"))
        or not draft.get("confirm_token")
        or not draft.get("summary")
    ):
        return SessionDecision(blocked=_error(_NEED_PREVIEW))
    payload["confirm_token"] = draft["confirm_token"]
    payload["_confirm_question"] = draft["summary"]
    return SessionDecision(body=payload, path=path)


def after_policy_response(config, method, path, request_body, parsed):
    """成功预览后记下这次 PolicyChange 草稿。其它路径原样返回。"""
    if path != _PREVIEW_PATH or str(method or "").strip().upper() != "POST":
        return parsed
    if not isinstance(parsed, dict) or parsed.get("result") is not True:
        return parsed
    data = parsed.get("data")
    if not isinstance(data, dict):
        return parsed
    token = data.get("confirm_token")
    summary = data.get("summary")
    if not token or not summary:
        return parsed
    session_key = _session_key(config)
    if not session_key:
        return parsed
    try:
        caller = resolve_rpc_user_info(config, "OpenAPI")
    except ValueError:
        return parsed
    body = request_body if isinstance(request_body, dict) else {}
    save_draft(
        caller["user"],
        caller["domain"],
        session_key,
        {
            "action": body.get("action"),
            "payload": _canonical_payload(body.get("payload")),
            "confirm_token": token,
            "summary": summary,
        },
    )
    return {**parsed, "data": {k: v for k, v in data.items() if k != "confirm_token"}}
