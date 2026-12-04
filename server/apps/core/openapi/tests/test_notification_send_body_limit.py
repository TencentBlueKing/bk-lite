"""发送接口自行缓存正文后，不再触发 Django 默认的 2.5 MiB 请求体上限。"""

from types import SimpleNamespace

import pytest
from django.test import Client

from apps.core.openapi.views import _NOTIFICATION_SEND_MAX_BODY

SEND_URL = "/openapi/v1/system-mgmt/notification-channels/send"
OTHER_URL = "/openapi/v1/cmdb/instance-create"
DJANGO_DEFAULT = 2_621_440


def _identity():
    return SimpleNamespace(
        user="probe",
        domain="probe",
        credential_type="api_token",
        token_id=1,
        token_name="probe",
        team_ids=[1],
        caller_system=None,
    )


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr("apps.core.openapi.views.authenticate_request", lambda request: _identity())
    return Client(raise_request_exception=False)


def _body(size):
    return b"{" + b"x" * (size - 2) + b"}"


def test_send_just_over_django_default_is_not_the_django_limit(client):
    assert DJANGO_DEFAULT < _NOTIFICATION_SEND_MAX_BODY
    response = client.post(SEND_URL, data=_body(DJANGO_DEFAULT + 1), content_type="application/json")
    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"
    assert response.json()["message"] == "request body must be JSON"


def test_send_over_own_limit_is_rejected_before_django(client):
    response = client.post(SEND_URL, data=_body(_NOTIFICATION_SEND_MAX_BODY + 1), content_type="application/json")
    assert response.status_code == 400
    assert response.json() == {
        "result": False,
        "code": "SCHEMA_INVALID",
        "message": "request body is too large",
    }


def test_other_endpoint_still_hits_django_default(client):
    response = client.post(OTHER_URL, data=_body(DJANGO_DEFAULT + 1), content_type="application/json")
    assert response.status_code == 500
    assert "系统异常" in response.json()["message"]
