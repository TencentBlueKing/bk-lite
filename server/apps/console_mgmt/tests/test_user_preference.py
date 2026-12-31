import json
from unittest.mock import patch

import pytest
from django.test import Client
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.base.models import UserAPISecret
from apps.console_mgmt.models import UserPreference
from apps.console_mgmt.services.user_preference import ACTIVE_GROUP, CONSOLE_LAYOUT, read_active_group_id, read_console_layout
from apps.core.views import index_view
from apps.system_mgmt.models import Group
from apps.system_mgmt.models import User as SystemUser

pytestmark = [pytest.mark.django_db, pytest.mark.integration]

BASE = "/api/v1/console_mgmt/user_preferences/"


def _group(name, archived=False):
    return Group.objects.create(name=name, is_delete=archived)


def _user(make_client, username, group_ids, **attrs):
    user, client = make_client(username)
    user.group_list = [{"id": group_id, "name": str(group_id)} for group_id in group_ids]
    for key, value in attrs.items():
        setattr(user, key, value)
    return user, client


class TestSaveActiveGroup:
    def test_主动切换写入唯一一行(self, make_client):
        group = _group("sz")
        user, client = _user(make_client, "alice", [group.id])

        resp = client.post(f"{BASE}active_group/", {"group_id": group.id}, format="json")

        assert resp.status_code == 200
        assert resp.json()["result"] is True
        row = UserPreference.objects.get(username="alice", domain=user.domain, key=ACTIVE_GROUP)
        assert row.content == {"group_id": str(group.id)}

        other = _group("gd")
        user.group_list = [{"id": other.id, "name": "gd"}]
        again = client.post(f"{BASE}active_group/", {"group_id": str(other.id)}, format="json")
        assert again.status_code == 200
        assert UserPreference.objects.filter(username="alice", domain=user.domain).count() == 1
        row.refresh_from_db()
        assert row.content == {"group_id": str(other.id)}

    def test_不在可选范围或已归档时不写入(self, make_client):
        allowed = _group("allowed")
        outsider = _group("outsider")
        archived = _group("archived", archived=True)
        user, client = _user(make_client, "alice", [allowed.id, archived.id])

        denied = client.post(f"{BASE}active_group/", {"group_id": outsider.id}, format="json")
        stale = client.post(f"{BASE}active_group/", {"group_id": archived.id}, format="json")
        missing = client.post(f"{BASE}active_group/", {"group_id": "nope"}, format="json")

        assert denied.status_code == 400
        assert denied.json()["message"] == "group_not_selectable"
        assert stale.status_code == 400
        assert missing.json()["message"] == "invalid_group"
        assert UserPreference.objects.filter(username="alice", domain=user.domain).count() == 0

    def test_模块组织树里的组织可以保存(self, make_client):
        group = _group("module-org")
        user, client = _user(make_client, "alice", [])
        user.is_superuser = False
        user.is_auditor = False
        user.module_group_tree = [{"id": group.id, "name": "module-org", "subGroups": []}]

        resp = client.post(f"{BASE}active_group/", {"group_id": group.id}, format="json")

        assert resp.status_code == 200
        assert UserPreference.objects.filter(username="alice", domain=user.domain, key=ACTIVE_GROUP).exists()


class TestReadActiveGroup:
    def test_组织已删除时丢掉偏好_归档时保留(self, make_client):
        archived = _group("archived", archived=True)
        user, _ = make_client("alice")
        UserPreference.objects.create(
            username=user.username,
            domain=user.domain,
            key=ACTIVE_GROUP,
            content={"group_id": str(archived.id)},
        )
        assert read_active_group_id(user.username, user.domain) == str(archived.id)
        assert UserPreference.objects.filter(username=user.username).count() == 1

        archived.delete()
        assert read_active_group_id(user.username, user.domain) is None
        assert UserPreference.objects.filter(username=user.username).count() == 0


class TestLoginInfoPreference:
    def _login(self, user, token=None):
        factory = APIRequestFactory()
        req = factory.get("/api/v1/core/login_info/", HTTP_AUTHORIZATION=f"Bearer {token}" if token else "")
        force_authenticate(req, user=user)
        return req

    def test_控制台登录带回已保存组织(self, make_client):
        group = _group("sz")
        user, _ = make_client("alice")
        UserPreference.objects.create(
            username=user.username,
            domain=user.domain,
            key=ACTIVE_GROUP,
            content={"group_id": str(group.id)},
        )
        with patch.object(index_view, "_safe_get_user_id_by_username", return_value=user.id):
            resp = index_view.login_info(self._login(user))
        data = json.loads(resp.content)["data"]
        assert data["active_group_id"] == str(group.id)
        assert data["console_layout"] is None

    def test_控制台登录带回已保存布局(self, make_client):
        user, _ = make_client("alice")
        UserPreference.objects.create(
            username=user.username,
            domain=user.domain,
            key=CONSOLE_LAYOUT,
            content={"layout": "classic"},
        )
        with patch.object(index_view, "_safe_get_user_id_by_username", return_value=user.id):
            resp = index_view.login_info(self._login(user))
        data = json.loads(resp.content)["data"]
        assert data["console_layout"] == "classic"

    def test_读取失败不挡住登录信息(self, make_client):
        user, _ = make_client("alice")
        with patch.object(index_view, "_safe_get_user_id_by_username", return_value=user.id), patch(
            "apps.console_mgmt.services.user_preference.read_active_group_id",
            side_effect=RuntimeError("db down"),
        ):
            resp = index_view.login_info(self._login(user))
        body = json.loads(resp.content)
        assert body["result"] is True
        assert body["data"]["active_group_id"] is None
        assert body["data"]["console_layout"] is None
        assert body["data"]["username"] == user.username

    def test_布局读取失败不挡住登录信息(self, make_client, caplog):
        import logging

        user, _ = make_client("alice")
        sentinel = "layout-secret-token"
        with patch.object(index_view, "_safe_get_user_id_by_username", return_value=user.id), patch(
            "apps.console_mgmt.services.user_preference.read_console_layout",
            side_effect=RuntimeError(sentinel),
        ), caplog.at_level(logging.WARNING, logger="app"):
            resp = index_view.login_info(self._login(user))
        body = json.loads(resp.content)
        assert body["result"] is True
        assert body["data"]["console_layout"] is None
        assert body["data"]["username"] == user.username
        records = [
            record for record in caplog.records if record.levelno == logging.WARNING and record.msg.startswith("event=read_console_layout_failed")
        ]
        assert len(records) == 1
        record = records[0]
        assert record.msg == ("event=read_console_layout_failed username=%s failed_stage=login_info error_type=%s call_chain=%s")
        assert record.args[0] == user.username
        assert record.args[1] == "RuntimeError"
        assert isinstance(record.args[2], str)
        message = record.getMessage()
        assert message.startswith("event=read_console_layout_failed username=")
        assert "failed_stage=login_info" in message
        assert "error_type=RuntimeError" in message
        assert sentinel not in message
        assert sentinel not in repr(record.args)
        assert record.exc_info is not None
        formatted = logging.Formatter().format(record)
        assert sentinel not in formatted
        assert record.exc_info[2] is not None

    def test_external_token不读取偏好(self, make_client):
        group = _group("sz")
        user, _ = make_client("alice")
        UserPreference.objects.create(
            username=user.username,
            domain=user.domain,
            key=ACTIVE_GROUP,
            content={"group_id": str(group.id)},
        )
        with patch.object(index_view, "_safe_get_user_id_by_username", return_value=user.id), patch(
            "apps.system_mgmt.utils.login_session.decode_claims",
            return_value={"token_use": "external"},
        ):
            resp = index_view.login_info(self._login(user, token="api-key"))
        data = json.loads(resp.content)["data"]
        assert "active_group_id" not in data
        assert "console_layout" not in data
        assert UserPreference.objects.filter(username=user.username).count() == 1

    def test_api_key不更新偏好(self, make_client):
        group = _group("sz")
        other = _group("gd")
        user, client = _user(make_client, "alice", [group.id, other.id])
        UserPreference.objects.create(
            username=user.username,
            domain=user.domain,
            key=ACTIVE_GROUP,
            content={"group_id": str(group.id)},
        )
        with patch("apps.system_mgmt.utils.login_session.decode_claims", return_value={"token_use": "external"}):
            resp = client.post(
                f"{BASE}active_group/",
                {"group_id": other.id},
                format="json",
                HTTP_AUTHORIZATION="Bearer api-key",
            )
        assert resp.status_code == 403
        row = UserPreference.objects.get(username=user.username, domain=user.domain, key=ACTIVE_GROUP)
        assert row.content == {"group_id": str(group.id)}

    def test_api_key不更新布局(self, make_client):
        user, client = make_client("alice")
        UserPreference.objects.create(
            username=user.username,
            domain=user.domain,
            key=CONSOLE_LAYOUT,
            content={"layout": "classic"},
        )
        with patch("apps.system_mgmt.utils.login_session.decode_claims", return_value={"token_use": "external"}):
            resp = client.post(
                f"{BASE}console_layout/",
                {"layout": "app-top"},
                format="json",
                HTTP_AUTHORIZATION="Bearer api-key",
            )
        assert resp.status_code == 403
        row = UserPreference.objects.get(username=user.username, domain=user.domain, key=CONSOLE_LAYOUT)
        assert row.content == {"layout": "classic"}


def _enable_api_auth_middleware(settings):
    settings.MIDDLEWARE = (
        "django.contrib.sessions.middleware.SessionMiddleware",
        "django.contrib.auth.middleware.AuthenticationMiddleware",
        "apps.core.middlewares.api_middleware.APISecretMiddleware",
        "apps.core.middlewares.auth_middleware.AuthMiddleware",
    )


def _issue_api_key(user):
    SystemUser.objects.create(
        username=user.username,
        domain=user.domain,
        display_name=user.username,
        email=f"{user.username}@example.com",
        group_list=[1],
    )
    secret = UserAPISecret.generate_api_secret()
    UserAPISecret.objects.create(
        username=user.username,
        domain=user.domain,
        team=1,
        api_secret=UserAPISecret.hash_api_secret(secret),
    )
    return secret


class TestApiAuthorizationPreference:
    def test_api_authorization不读取布局(self, make_client, settings):
        _enable_api_auth_middleware(settings)
        user, _ = make_client("alice")
        secret = _issue_api_key(user)
        UserPreference.objects.create(
            username=user.username,
            domain=user.domain,
            key=CONSOLE_LAYOUT,
            content={"layout": "classic"},
        )

        resp = Client().get("/api/v1/core/api/login_info/", HTTP_API_AUTHORIZATION=secret)

        assert resp.status_code == 200
        data = resp.json()["data"]
        assert "console_layout" not in data
        assert "active_group_id" not in data
        assert UserPreference.objects.get(username=user.username, domain=user.domain, key=CONSOLE_LAYOUT).content == {"layout": "classic"}

    def test_api_authorization不更新布局(self, make_client, settings):
        _enable_api_auth_middleware(settings)
        user, _ = make_client("alice")
        secret = _issue_api_key(user)
        UserPreference.objects.create(
            username=user.username,
            domain=user.domain,
            key=CONSOLE_LAYOUT,
            content={"layout": "classic"},
        )

        resp = Client().post(
            f"{BASE}console_layout/",
            data=json.dumps({"layout": "app-top"}),
            content_type="application/json",
            HTTP_API_AUTHORIZATION=secret,
        )

        assert resp.status_code == 403
        row = UserPreference.objects.get(username=user.username, domain=user.domain, key=CONSOLE_LAYOUT)
        assert row.content == {"layout": "classic"}

    def test_无效api_authorization被拒绝(self, make_client, settings):
        _enable_api_auth_middleware(settings)
        user, _ = make_client("alice")
        _issue_api_key(user)

        resp = Client().get("/api/v1/core/api/login_info/", HTTP_API_AUTHORIZATION="invalid-api-key")

        assert resp.status_code == 403


class TestSaveConsoleLayout:
    def test_切换布局写入唯一一行(self, make_client):
        user, client = make_client("alice")

        resp = client.post(f"{BASE}console_layout/", {"layout": "classic"}, format="json")

        assert resp.status_code == 200
        assert resp.json()["result"] is True
        row = UserPreference.objects.get(username="alice", domain=user.domain, key=CONSOLE_LAYOUT)
        assert row.content == {"layout": "classic"}

        again = client.post(f"{BASE}console_layout/", {"layout": "app-top"}, format="json")
        assert again.status_code == 200
        assert UserPreference.objects.filter(username="alice", domain=user.domain, key=CONSOLE_LAYOUT).count() == 1
        row.refresh_from_db()
        assert row.content == {"layout": "app-top"}

    def test_非法布局不写入(self, make_client):
        user, client = make_client("alice")

        resp = client.post(f"{BASE}console_layout/", {"layout": "side"}, format="json")

        assert resp.status_code == 400
        assert resp.json()["message"] == "invalid_layout"
        assert UserPreference.objects.filter(username="alice", domain=user.domain, key=CONSOLE_LAYOUT).count() == 0

    def test_布局和已保存组织各占一行(self, make_client):
        group = _group("sz")
        user, client = _user(make_client, "alice", [group.id])
        client.post(f"{BASE}active_group/", {"group_id": group.id}, format="json")
        client.post(f"{BASE}console_layout/", {"layout": "classic"}, format="json")

        assert UserPreference.objects.filter(username="alice", domain=user.domain).count() == 2
        assert read_active_group_id(user.username, user.domain) == str(group.id)
        assert read_console_layout(user.username, user.domain) == "classic"


class TestReadConsoleLayout:
    def test_内容无效时返回空且保留原行(self, make_client):
        user, _ = make_client("alice")
        UserPreference.objects.create(
            username=user.username,
            domain=user.domain,
            key=CONSOLE_LAYOUT,
            content={"layout": "side"},
        )
        assert read_console_layout(user.username, user.domain) is None
        row = UserPreference.objects.get(username=user.username, domain=user.domain, key=CONSOLE_LAYOUT)
        assert row.content == {"layout": "side"}
