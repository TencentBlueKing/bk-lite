"""风险执行的确认名单。HTTP 工具在发出请求前用方法、路径和正文核对这一次确认。"""

import hashlib
import json
import uuid

from django.core.cache import cache

CONFIRM_ENDPOINTS = (
    "POST job-mgmt/script-execute",
    "POST job-mgmt/script-execute-async",
    "POST job-mgmt/file-distribute",
    "POST job-mgmt/playbook-execute",
    "POST node/controllers/install",
    "POST node/collectors/install",
    "POST node/collectors/operate",
    "POST node/collectors/uninstall",
    "POST workflow/trigger",
    "POST workflow/execute-async",
    "POST monitor/policy-admin/apply",
)

_CONFIRM_SET = frozenset(CONFIRM_ENDPOINTS)
_CACHE_TTL = 1800


def endpoint_key(method: str, path: str) -> str:
    return f"{str(method or '').strip().upper()} {str(path or '').strip().lstrip('/')}"


def needs_confirm(method: str, path: str) -> bool:
    return endpoint_key(method, path) in _CONFIRM_SET


def canonical_body(body) -> dict:
    if not isinstance(body, dict):
        return {}
    return json.loads(json.dumps(body, ensure_ascii=False, sort_keys=True, default=str))


def request_fingerprint(method: str, path: str, body) -> str:
    material = {
        "method": str(method or "").strip().upper(),
        "path": str(path or "").strip().lstrip("/"),
        "body": canonical_body(body),
    }
    raw = json.dumps(material, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _cache_key(user: str, domain: str, session_key: str) -> str:
    material = json.dumps([user, domain, session_key], ensure_ascii=False, separators=(",", ":"))
    return "opspilot:openapi-confirm:" + hashlib.sha256(material.encode("utf-8")).hexdigest()


def load_pending(user: str, domain: str, session_key: str) -> dict:
    pending = cache.get(_cache_key(user, domain, session_key))
    if not isinstance(pending, dict) or not pending.get("id") or cache.get(_claim_key(pending["id"])):
        return {}
    return pending


def _claim_key(confirmation_id):
    return "opspilot:openapi-claimed:" + confirmation_id


def claim_confirmation(confirmation_id):
    """在所有工作进程中只允许一次消费，旧卡不能删除同会话的新卡。"""
    return cache.add(_claim_key(confirmation_id), True, timeout=_CACHE_TTL)


def save_pending(user: str, domain: str, session_key: str, pending: dict) -> None:
    cache.set(_cache_key(user, domain, session_key), pending, timeout=_CACHE_TTL)


def _choice_key(user: str, domain: str, session_key: str) -> str:
    material = json.dumps([user, domain, session_key], ensure_ascii=False, separators=(",", ":"))
    return "opspilot:openapi-choice:" + hashlib.sha256(material.encode("utf-8")).hexdigest()


def save_choice_candidates(user: str, domain: str, session_key: str, payload: dict) -> None:
    cache.set(_choice_key(user, domain, session_key), payload, timeout=_CACHE_TTL)


def load_choice_candidates(user: str, domain: str, session_key: str) -> dict:
    payload = cache.get(_choice_key(user, domain, session_key))
    return payload if isinstance(payload, dict) else {}


def new_confirmation_id() -> str:
    return uuid.uuid4().hex


def ask_payload(question: str, options: list[str], confirmation_id: str, *, method: str, path: str) -> dict:
    return {
        "ask": True,
        "question": question,
        "options": options,
        "job_confirmation_id": confirmation_id,
        "method": method,
        "path": path,
    }
