"""第三方用兑换得到的 JWT 调用 logout 后，同一枚 JWT 不能再通过 _me。"""

import json
import os

import jwt
import pytest
from django.contrib.auth.hashers import make_password
from django.test import RequestFactory

from apps.core.openapi.views import me_view
from apps.core.views import index_view
from apps.system_mgmt.models import User
from apps.system_mgmt.nats.auth import revoke_token, verify_token
from apps.system_mgmt.nats.common import _build_jwt_payload

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def use_locmem_cache(settings):
    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "logout-revokes-login-jwt",
        }
    }
    from django.core.cache import caches

    caches.close_all()
    yield
    caches.close_all()


class _DirectRevoke:
    """跳过 NATS，直接调用 logout 在生产环境会调用的同一处理函数。"""

    def revoke_token(self, token):
        return revoke_token(token)


def _user():
    return User.objects.create(
        username="third-logout-user",
        display_name="Third Logout",
        email="third-logout-user@example.com",
        password=make_password("OldP@ssw0rd!"),
        domain="domain.com",
        disabled=False,
        group_list=[],
        role_list=[],
    )


def _login_jwt(user, monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    payload = _build_jwt_payload(user.id)
    return jwt.encode(payload, os.environ["SECRET_KEY"], algorithm="HS256")


def _logout(token):
    request = RequestFactory().post(
        "/api/v1/core/api/logout/",
        data=json.dumps({"token": token}),
        content_type="application/json",
    )
    return index_view.logout(request)


def _me(token):
    request = RequestFactory().get(
        "/openapi/v1/_me",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    response = me_view(request)
    return response.status_code, json.loads(response.content)


def test_body_token_logout_rejects_the_same_jwt_on_me(monkeypatch):
    user = _user()
    token = _login_jwt(user, monkeypatch)
    status, before = _me(token)
    assert status == 200
    assert before["result"] is True
    assert before["data"]["user"] == user.username
    assert before["data"]["credential_type"] == "jwt"

    monkeypatch.setattr(index_view, "SystemMgmt", _DirectRevoke)
    response = _logout(token)

    assert response.status_code == 200
    assert json.loads(response.content) == {"result": True, "message": "Logout successful"}
    status, after = _me(token)
    assert status == 401
    assert after["result"] is False
    assert after["code"] == "AUTH_INVALID"
    assert after["message"] == "Token has been revoked"
    assert verify_token(token)["result"] is False
