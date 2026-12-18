"""登录心跳接口按凭证种类返回结果。"""

import json
import time
from unittest.mock import MagicMock

import pytest
from django.core.cache import close_caches
from django.test.utils import override_settings
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.core.views.index_view import login_session_heartbeat
from apps.system_mgmt.utils.login_session import decode_claims, encode_claims, external_claims

pytestmark = pytest.mark.django_db

_LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "login-idle-session-views",
    }
}


@pytest.fixture(autouse=True)
def isolated_cache():
    with override_settings(CACHES=_LOCMEM):
        close_caches()
        yield
        close_caches()


def _post(token):
    request = APIRequestFactory().post(
        "/api/login_session_heartbeat/",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    force_authenticate(request, user=MagicMock())
    response = login_session_heartbeat(request)
    return response, json.loads(response.content)


def test_external_token_heartbeat_fails_without_changing_expiry(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    claims = external_claims(1)
    token = encode_claims(claims)

    response, body = _post(token)

    assert response.status_code == 401
    assert body == {"result": False, "message": "Token is invalid"}
    assert decode_claims(token)["exp"] == claims["exp"]


def test_pre_change_token_heartbeat_returns_its_existing_expiry(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    now = int(time.time())
    exp = now + 500
    token = encode_claims({"user_id": 1, "login_time": now - 100, "jti": "legacy", "exp": exp})

    response, body = _post(token)

    assert response.status_code == 200
    assert body["data"]["idle_deadline"] == exp
