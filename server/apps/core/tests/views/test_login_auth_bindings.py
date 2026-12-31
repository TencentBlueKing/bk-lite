import json
import os
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

import pytest
from django.test import RequestFactory, override_settings


@pytest.mark.unit
@pytest.mark.django_db
class TestLoginAuthBindingViews:
    def _make_post_request(self, payload):
        request = RequestFactory().post("/api/v1/core/api/login/", data=json.dumps(payload), content_type="application/json")
        request.user = MagicMock()
        request.user.locale = "en"
        return request

    def _assert_callback_redirect(self, response, expected_status, expected_message):
        assert response.status_code == 302
        location = response["Location"]
        parsed = urlparse(location)
        assert parsed.path == "/auth/signin/login-auth-result"
        query = parse_qs(parsed.query)
        assert query["status"] == [expected_status]
        assert query["message"] == [expected_message]

    def _make_bound_auth_request(self, status="pending", login_result=None):
        from apps.core.services import login_auth_request_service as service

        origin_browser_token = service.create_browser_binding_token()
        other_browser_token = service.create_browser_binding_token()
        with patch.object(service, "cache", FakeCache()):
            auth_request = service.create_auth_request(
                binding_id=5,
                provider_key="feishu",
                callback_url="/console",
                browser_binding_token=origin_browser_token,
            )
        auth_request["status"] = status
        auth_request["auth_request_id"] = "auth-1"
        if login_result:
            auth_request["login_result"] = login_result
        return auth_request, origin_browser_token, other_browser_token

    @patch("apps.core.views.index_view.SystemMgmt")
    def test_get_login_auth_bindings_returns_public_payload(self, mock_system_mgmt):
        from apps.core.views.index_view import get_login_auth_bindings

        mock_system_mgmt.return_value.get_login_auth_bindings.return_value = {
            "result": True,
            "data": [
                {
                    "id": 3,
                    "name": "Platform Login",
                    "provider_key": "bk_lite_builtin",
                    "integration_instance_id": 1,
                    "integration_instance_name": "BK-Lite Builtin",
                }
            ],
        }

        request = RequestFactory().get("/api/v1/core/api/get_login_auth_bindings/")
        response = get_login_auth_bindings(request)
        data = json.loads(response.content)

        assert response.status_code == 200
        assert response["Cache-Control"] == "public, max-age=30"
        assert data["result"] is True
        assert data["data"][0]["provider_key"] == "bk_lite_builtin"

    @patch("apps.core.views.index_view.SystemMgmt")
    def test_get_login_auth_bindings_is_rate_limited(self, mock_system_mgmt):
        from apps.core import views
        from apps.core.views.index_view import get_login_auth_bindings

        fake_cache = FakeCache()
        mock_system_mgmt.return_value.get_login_auth_bindings.return_value = {"result": True, "data": []}

        with patch.object(views.index_view, "cache", fake_cache), patch.object(
            views.index_view,
            "LOGIN_AUTH_BINDINGS_RATE_LIMIT",
            1,
        ):
            first_response = get_login_auth_bindings(RequestFactory().get("/api/v1/core/api/get_login_auth_bindings/"))
            second_response = get_login_auth_bindings(RequestFactory().get("/api/v1/core/api/get_login_auth_bindings/"))

        assert first_response.status_code == 200
        assert second_response.status_code == 429
        mock_system_mgmt.return_value.get_login_auth_bindings.assert_called_once()

    @patch("apps.core.views.index_view.SystemMgmt")
    def test_login_with_binding_sets_cookie_and_redirect(self, mock_system_mgmt):
        from apps.core.views.index_view import login

        mock_system_mgmt.return_value.login_with_binding.return_value = {
            "result": True,
            "data": {
                "username": "feishu-user",
                "token": "binding-token",
            },
        }

        request = self._make_post_request({"binding_id": 5, "auth_code": "auth-code", "redirect_url": "/console"})
        response = login(request)
        data = json.loads(response.content)

        mock_system_mgmt.return_value.login_with_binding.assert_called_once_with(
            5,
            "auth-code",
            username="",
            password="",
        )
        assert response.status_code == 200
        assert data["result"] is True
        assert data["data"]["redirect_url"] == "/console"
        assert response.cookies["bklite_token"].value == "binding-token"

    @patch("apps.core.views.index_view.SystemMgmt")
    def test_login_with_binding_forwards_jsapi_evidence(self, mock_system_mgmt):
        from apps.core.views.index_view import login

        mock_system_mgmt.return_value.login_with_binding.return_value = {
            "result": True,
            "data": {"username": "feishu-user", "token": "binding-token"},
        }
        request = self._make_post_request(
            {
                "binding_id": 5,
                "auth_code": "jsapi-code",
                "evidence_mode": "jsapi",
                "jsapi_code_type": "request_access",
            }
        )
        response = login(request)

        assert response.status_code == 200
        mock_system_mgmt.return_value.login_with_binding.assert_called_once_with(
            5,
            "jsapi-code",
            username="",
            password="",
            evidence_mode="jsapi",
            jsapi_code_type="request_access",
        )
        assert "jsapi-code" not in response.content.decode()

    @patch("apps.core.views.index_view.SystemMgmt")
    def test_login_with_binding_rejects_unknown_evidence_mode(self, mock_system_mgmt):
        from apps.core.views.index_view import login

        request = self._make_post_request({"binding_id": 5, "auth_code": "jsapi-code", "evidence_mode": "qr"})
        response = login(request)

        assert json.loads(response.content)["result"] is False
        mock_system_mgmt.return_value.login_with_binding.assert_not_called()

    @patch("apps.core.views.index_view.SystemMgmt")
    def test_login_without_binding_keeps_legacy_password_flow(self, mock_system_mgmt):
        from apps.core.views.index_view import login

        mock_system_mgmt.return_value.login.return_value = {
            "result": True,
            "data": {
                "username": "legacy-user",
                "token": "legacy-token",
            },
        }

        request = self._make_post_request({"username": "legacy-user", "password": "secret", "domain": "domain.com"})
        response = login(request)
        data = json.loads(response.content)

        mock_system_mgmt.return_value.login.assert_called_once_with("legacy-user", "secret")
        mock_system_mgmt.return_value.login_with_binding.assert_not_called()
        assert response.status_code == 200
        assert data["result"] is True
        assert response.cookies["bklite_token"].value == "legacy-token"

    @patch("apps.core.views.index_view.SystemMgmt")
    def test_login_with_binding_supports_username_password_credentials(self, mock_system_mgmt):
        from apps.core.views.index_view import login

        mock_system_mgmt.return_value.login_with_binding.return_value = {
            "result": True,
            "data": {
                "username": "ad-user",
                "token": "ad-token",
            },
        }

        request = self._make_post_request(
            {
                "binding_id": 8,
                "username": "alice",
                "password": "secret",
                "redirect_url": "/console",
            }
        )
        response = login(request)
        data = json.loads(response.content)

        mock_system_mgmt.return_value.login_with_binding.assert_called_once_with(8, "", username="alice", password="secret")
        assert response.status_code == 200
        assert data["result"] is True
        assert response.cookies["bklite_token"].value == "ad-token"

    @patch("apps.core.views.index_view.build_login_auth_redirect")
    @patch("apps.core.views.index_view.create_auth_request")
    @patch("apps.core.views.index_view._get_login_auth_binding_by_id")
    def test_start_login_auth_uses_redirect_origin_for_redirect_uri(
        self,
        mock_get_binding,
        mock_create_auth_request,
        mock_build_redirect,
    ):
        from apps.core.views.index_view import start_login_auth

        binding = MagicMock()
        binding.id = 5
        binding.integration_instance.provider_key = "feishu"
        mock_get_binding.return_value = binding
        mock_create_auth_request.return_value = {
            "auth_request_id": "auth-1",
            "poll_token": "poll-1",
            "expires_at": "2026-06-12T10:00:00+00:00",
        }
        mock_build_redirect.return_value = MagicMock(
            success=True,
            payload={"login_url": "https://example.com/sso"},
            summary="",
            to_dict=MagicMock(return_value={"login_url": "https://example.com/sso"}),
        )

        request = RequestFactory().post(
            "/api/v1/core/api/start_login_auth/",
            data=json.dumps(
                {
                    "binding_id": 5,
                    "callback_url": "/console",
                    "redirect_origin": "https://app.example.com",
                }
            ),
            content_type="application/json",
            HTTP_ORIGIN="https://app.example.com",
        )
        response = start_login_auth(request)
        data = json.loads(response.content)

        mock_build_redirect.assert_called_once_with(
            binding,
            redirect_uri="https://app.example.com/api/v1/core/api/login_auth/callback/",
            state=mock_build_redirect.call_args.kwargs["state"],
        )
        assert mock_create_auth_request.call_args.kwargs["redirect_uri"] == ("https://app.example.com/api/v1/core/api/login_auth/callback/")
        assert response.status_code == 200
        assert data["result"] is True
        assert data["data"] == {
            "auth_request_id": "auth-1",
            "poll_token": "poll-1",
            "login_url": "https://example.com/sso",
            "expires_at": "2026-06-12T10:00:00+00:00",
        }
        browser_cookie = response.cookies["bklite_login_auth_browser_auth-1"]
        assert int(browser_cookie["max-age"]) == 300
        assert browser_cookie["httponly"] is True
        assert browser_cookie["samesite"] == "Lax"
        assert mock_create_auth_request.call_args.kwargs["browser_binding_token"] == browser_cookie.value

    @override_settings(LEGACY_THIRD_LOGIN_ALLOWED_CALLBACK_HOSTS="bklite.ai,bklite.cn")
    @patch("apps.core.views.index_view.build_login_auth_redirect")
    @patch("apps.core.views.index_view.create_auth_request")
    @patch("apps.core.views.index_view._get_login_auth_binding_by_id")
    def test_start_login_auth_accepts_legacy_external_callback_only_with_third_login_code(
        self,
        mock_get_binding,
        mock_create_auth_request,
        mock_build_redirect,
    ):
        from apps.core.views.index_view import start_login_auth

        binding = MagicMock()
        binding.id = 5
        binding.integration_instance.provider_key = "feishu"
        mock_get_binding.return_value = binding
        mock_create_auth_request.return_value = {
            "auth_request_id": "auth-legacy",
            "poll_token": "poll-legacy",
            "expires_at": "2026-06-12T10:00:00+00:00",
        }
        mock_build_redirect.return_value = MagicMock(
            success=True,
            payload={"login_url": "https://example.com/sso"},
            summary="",
            to_dict=MagicMock(return_value={"login_url": "https://example.com/sso"}),
        )

        request = RequestFactory().post(
            "/api/v1/core/api/start_login_auth/",
            data=json.dumps(
                {
                    "binding_id": 5,
                    "callback_url": "/",
                    "legacy_external_callback_url": "https://bklite.ai/playground?third_login_code=legacy-code",
                    "legacy_third_login_code": "legacy-code",
                }
            ),
            content_type="application/json",
        )

        response = start_login_auth(request)

        assert response.status_code == 200
        assert mock_create_auth_request.call_args.kwargs["callback_url"] == "/"
        assert mock_create_auth_request.call_args.kwargs["legacy_external_callback_url"] == (
            "https://bklite.ai/playground?third_login_code=legacy-code"
        )
        assert mock_create_auth_request.call_args.kwargs["legacy_third_login_code"] == "legacy-code"

    def test_start_login_auth_rejects_external_callback_without_legacy_code(self):
        from apps.core.views.index_view import start_login_auth

        request = RequestFactory().post(
            "/api/v1/core/api/start_login_auth/",
            data=json.dumps(
                {
                    "binding_id": 5,
                    "callback_url": "/",
                    "legacy_external_callback_url": "https://external.example/playground",
                }
            ),
            content_type="application/json",
        )

        response = start_login_auth(request)

        assert response.status_code == 400
        assert json.loads(response.content)["message"] == "legacy_external_callback_url requires third_login_code"

    def test_start_login_auth_rejects_non_whitelisted_legacy_callback(self):
        from apps.core.views.index_view import start_login_auth

        with override_settings(LEGACY_THIRD_LOGIN_ALLOWED_CALLBACK_HOSTS="bklite.ai,bklite.cn"):
            request = RequestFactory().post(
                "/api/v1/core/api/start_login_auth/",
                data=json.dumps(
                    {
                        "binding_id": 5,
                        "callback_url": "/",
                        "legacy_external_callback_url": "https://attacker.example/cb?third_login_code=x",
                        "legacy_third_login_code": "x",
                    }
                ),
                content_type="application/json",
            )
            response = start_login_auth(request)

        assert response.status_code == 400
        assert json.loads(response.content)["message"] == "legacy_external_callback_url is not allowed"

    def test_start_login_auth_rejects_legacy_callback_when_whitelist_empty(self):
        from apps.core.views.index_view import start_login_auth

        with override_settings(LEGACY_THIRD_LOGIN_ALLOWED_CALLBACK_HOSTS=""):
            request = RequestFactory().post(
                "/api/v1/core/api/start_login_auth/",
                data=json.dumps(
                    {
                        "binding_id": 5,
                        "callback_url": "/",
                        "legacy_external_callback_url": "https://bklite.ai/playground?third_login_code=legacy-code",
                        "legacy_third_login_code": "legacy-code",
                    }
                ),
                content_type="application/json",
            )
            response = start_login_auth(request)

        assert response.status_code == 400
        assert json.loads(response.content)["message"] == "legacy_external_callback_url is not allowed"

    @patch("apps.core.views.index_view.build_login_auth_redirect")
    @patch("apps.core.views.index_view.create_auth_request")
    @patch("apps.core.views.index_view._get_login_auth_binding_by_id")
    def test_start_login_auth_uses_redirect_origin_even_when_browser_origin_differs(
        self,
        mock_get_binding,
        mock_create_auth_request,
        mock_build_redirect,
    ):
        from apps.core.views.index_view import start_login_auth

        binding = MagicMock()
        binding.id = 5
        binding.integration_instance.provider_key = "feishu"
        mock_get_binding.return_value = binding
        mock_create_auth_request.return_value = {
            "auth_request_id": "auth-1",
            "poll_token": "poll-1",
            "expires_at": "2026-06-12T10:00:00+00:00",
        }
        mock_build_redirect.return_value = MagicMock(
            success=True,
            payload={"login_url": "https://example.com/sso"},
            summary="",
            to_dict=MagicMock(return_value={"login_url": "https://example.com/sso"}),
        )

        request = RequestFactory().post(
            "/api/v1/core/api/start_login_auth/",
            data=json.dumps(
                {
                    "binding_id": 5,
                    "callback_url": "/console",
                    "redirect_origin": "https://evil.example",
                }
            ),
            content_type="application/json",
            HTTP_ORIGIN="https://app.example.com",
            HTTP_HOST="internal.example.test",
        )
        request.META["wsgi.url_scheme"] = "https"
        response = start_login_auth(request)

        assert response.status_code == 200
        # validate_redirect_origin 只校验 URL 格式,跨域不再拦截,
        # 因此 redirect_origin 原样入 cache 并用于构造 redirect_uri。
        assert mock_build_redirect.call_args.kwargs["redirect_uri"] == ("https://evil.example/api/v1/core/api/login_auth/callback/")
        assert mock_create_auth_request.call_args.kwargs["redirect_origin"] == "https://evil.example"

    @patch.dict(os.environ, {}, clear=False)
    @patch("apps.core.views.index_view.build_login_auth_redirect")
    @patch("apps.core.views.index_view.create_auth_request")
    @patch("apps.core.views.index_view._get_login_auth_binding_by_id")
    def test_start_login_auth_uses_validated_redirect_origin_when_env_missing(
        self,
        mock_get_binding,
        mock_create_auth_request,
        mock_build_redirect,
    ):
        from apps.core.views.index_view import start_login_auth

        os.environ.pop("DEFAULT_ZONE_VAR_NODE_SERVER_URL", None)

        binding = MagicMock()
        binding.id = 5
        binding.integration_instance.provider_key = "feishu"
        mock_get_binding.return_value = binding
        mock_create_auth_request.return_value = {
            "auth_request_id": "auth-1",
            "poll_token": "poll-1",
            "expires_at": "2026-06-12T10:00:00+00:00",
        }
        mock_build_redirect.return_value = MagicMock(
            success=True,
            payload={"login_url": "https://example.com/sso"},
            summary="",
            to_dict=MagicMock(return_value={"login_url": "https://example.com/sso"}),
        )

        request = RequestFactory().post(
            "/api/v1/core/api/start_login_auth/",
            data=json.dumps(
                {
                    "binding_id": 5,
                    "callback_url": "/console",
                    "redirect_origin": "https://other.example",
                }
            ),
            content_type="application/json",
            HTTP_ORIGIN="https://other.example",
            HTTP_HOST="internal.example.test",
        )
        response = start_login_auth(request)

        assert response.status_code == 200
        assert mock_build_redirect.call_args.kwargs["redirect_uri"] == ("https://other.example/api/v1/core/api/login_auth/callback/")

    @patch.dict(os.environ, {}, clear=False)
    def test_get_login_auth_callback_uri_falls_back_to_request_origin_when_env_missing(self):
        from apps.core.services.login_auth_request_service import get_login_auth_callback_uri

        os.environ.pop("DEFAULT_ZONE_VAR_NODE_SERVER_URL", None)
        request = RequestFactory().get("/api/v1/core/api/start_login_auth/")
        request.META["HTTP_HOST"] = "bk.test"
        request.META["wsgi.url_scheme"] = "https"

        assert get_login_auth_callback_uri(request=request) == "https://bk.test/api/v1/core/api/login_auth/callback/"

    @patch.dict(os.environ, {"DEFAULT_ZONE_VAR_NODE_SERVER_URL": "http://public.example.test:443"}, clear=False)
    @patch.dict(os.environ, {}, clear=False)
    def test_build_login_auth_result_redirect_keeps_relative_path_when_env_configured(self):
        from apps.core.views.index_view import _build_login_auth_result_redirect

        os.environ.pop("DEFAULT_ZONE_VAR_NODE_SERVER_URL", None)
        request = RequestFactory().get("/api/v1/core/api/login_auth/callback/")
        request.META["HTTP_HOST"] = "bk.test"

        response = _build_login_auth_result_redirect(
            request,
            "success",
            "认证已完成，可返回原页面继续。",
        )

        parsed = urlparse(response["Location"])
        assert parsed.scheme == ""
        assert parsed.netloc == ""
        assert parsed.path == "/auth/signin/login-auth-result"
        query = parse_qs(parsed.query)
        assert query["status"] == ["success"]
        assert query["message"] == ["认证已完成，可返回原页面继续。"]

    @patch("apps.core.views.index_view.build_login_auth_redirect")
    @patch("apps.core.views.index_view.create_auth_request")
    @patch("apps.core.views.index_view._get_login_auth_binding_by_id")
    def test_start_login_auth_accepts_authorize_url_payload(
        self,
        mock_get_binding,
        mock_create_auth_request,
        mock_build_redirect,
    ):
        from apps.core.views.index_view import start_login_auth

        binding = MagicMock()
        binding.id = 5
        binding.integration_instance.provider_key = "feishu"
        mock_get_binding.return_value = binding
        mock_create_auth_request.return_value = {
            "auth_request_id": "auth-1",
            "poll_token": "poll-1",
            "expires_at": "2026-06-12T10:00:00+00:00",
        }
        mock_build_redirect.return_value = MagicMock(
            success=True,
            payload={"authorize_url": "https://example.com/feishu"},
            summary="Feishu login URL generated",
            to_dict=MagicMock(return_value={"authorize_url": "https://example.com/feishu"}),
        )

        request = RequestFactory().post(
            "/api/v1/core/api/start_login_auth/",
            data=json.dumps({"binding_id": 5, "callback_url": "/console"}),
            content_type="application/json",
        )
        response = start_login_auth(request)
        data = json.loads(response.content)

        assert response.status_code == 200
        assert data["result"] is True
        assert data["data"]["login_url"] == "https://example.com/feishu"

    @patch("apps.core.views.index_view.build_login_auth_redirect")
    @patch("apps.core.views.index_view.create_auth_request")
    @patch("apps.core.views.index_view._get_login_auth_binding_by_id")
    def test_start_login_auth_stores_in_site_result_path(
        self,
        mock_get_binding,
        mock_create_auth_request,
        mock_build_redirect,
    ):
        from apps.core.views.index_view import start_login_auth

        binding = MagicMock()
        binding.id = 5
        binding.integration_instance.provider_key = "feishu"
        mock_get_binding.return_value = binding
        mock_create_auth_request.return_value = {
            "auth_request_id": "auth-1",
            "poll_token": "poll-1",
            "expires_at": "2026-06-12T10:00:00+00:00",
        }
        mock_build_redirect.return_value = MagicMock(
            success=True,
            payload={"authorize_url": "https://example.com/feishu"},
            summary="",
            to_dict=MagicMock(return_value={}),
        )

        request = RequestFactory().post(
            "/api/v1/core/api/start_login_auth/",
            data=json.dumps(
                {
                    "binding_id": 5,
                    "callback_url": "/mobile/h5/",
                    "result_path": "/mobile/h5/auth/external",
                }
            ),
            content_type="application/json",
        )
        response = start_login_auth(request)

        assert response.status_code == 200
        assert mock_create_auth_request.call_args.kwargs["result_path"] == "/mobile/h5/auth/external"

    def test_start_login_auth_rejects_external_result_path(self):
        from apps.core.views.index_view import start_login_auth

        request = RequestFactory().post(
            "/api/v1/core/api/start_login_auth/",
            data=json.dumps({"binding_id": 5, "callback_url": "/", "result_path": "https://attacker.example/phish"}),
            content_type="application/json",
        )
        response = start_login_auth(request)

        assert response.status_code == 400
        assert json.loads(response.content)["message"] == "result_path must be an in-site relative path"

    @pytest.mark.parametrize("login_channel", ["jsapi", "QR", "snsapi_base", 1, {"channel": "oauth"}])
    def test_start_login_auth_rejects_unknown_login_channel(self, login_channel):
        from apps.core.views.index_view import start_login_auth

        request = RequestFactory().post(
            "/api/v1/core/api/start_login_auth/",
            data=json.dumps({"binding_id": 5, "callback_url": "/", "login_channel": login_channel}),
            content_type="application/json",
        )
        response = start_login_auth(request)

        assert response.status_code == 400
        assert json.loads(response.content)["message"] == "login_channel is invalid"

    @patch("apps.core.views.index_view.build_login_auth_redirect")
    @patch("apps.core.views.index_view.create_auth_request")
    @patch("apps.core.views.index_view._get_login_auth_binding_by_id")
    def test_start_login_auth_forwards_oauth_channel_without_changing_the_default(
        self,
        mock_get_binding,
        mock_create_auth_request,
        mock_build_redirect,
    ):
        from apps.core.views.index_view import start_login_auth

        binding = MagicMock()
        binding.id = 5
        binding.integration_instance.provider_key = "wecom"
        mock_get_binding.return_value = binding
        mock_create_auth_request.return_value = {
            "auth_request_id": "auth-1",
            "poll_token": "poll-1",
            "expires_at": "2026-06-12T10:00:00+00:00",
        }
        mock_build_redirect.return_value = MagicMock(
            success=True,
            payload={"authorize_url": "https://open.weixin.qq.com/connect/oauth2/authorize"},
            summary="",
            to_dict=MagicMock(return_value={}),
        )

        request = RequestFactory().post(
            "/api/v1/core/api/start_login_auth/",
            data=json.dumps({"binding_id": 5, "callback_url": "/mobile/h5/", "login_channel": " oauth "}),
            content_type="application/json",
        )
        response = start_login_auth(request)

        assert response.status_code == 200
        assert mock_build_redirect.call_args.kwargs["login_channel"] == "oauth"
        assert mock_create_auth_request.call_args.kwargs["callback_url"] == "/mobile/h5/"

    @patch("apps.core.views.index_view.validate_poll_token")
    @patch("apps.core.views.index_view.get_auth_request")
    def test_login_auth_status_requires_matching_poll_token(self, mock_get_auth_request, mock_validate_poll_token):
        from apps.core.views.index_view import get_login_auth_request_status

        mock_get_auth_request.return_value = {"poll_token": "expected", "status": "pending"}
        mock_validate_poll_token.return_value = False

        request = RequestFactory().get("/api/v1/core/api/login_auth_requests/auth-1/status?poll_token=wrong")
        response = get_login_auth_request_status(request, "auth-1")
        data = json.loads(response.content)

        assert response.status_code == 403
        assert data["result"] is False

    @patch("apps.core.views.index_view.get_auth_request")
    def test_login_auth_status_rejects_different_browser(self, mock_get_auth_request, api_client):
        auth_request, _origin_browser_token, other_browser_token = self._make_bound_auth_request(
            status="success",
            login_result={"username": "user", "token": "login-token"},
        )
        mock_get_auth_request.return_value = auth_request
        api_client.cookies["bklite_login_auth_browser_auth-1"] = other_browser_token

        response = api_client.get(f"/api/v1/core/api/login_auth_requests/auth-1/status?poll_token={auth_request['poll_token']}")
        data = response.json()

        assert response.status_code == 403
        assert data == {"result": False, "message": "Invalid browser binding"}

    @patch("apps.core.views.index_view.get_auth_request")
    def test_login_auth_status_rejects_missing_browser_cookie(self, mock_get_auth_request, api_client):
        auth_request, _origin_browser_token, _other_browser_token = self._make_bound_auth_request(
            status="success",
            login_result={"username": "user", "token": "login-token"},
        )
        mock_get_auth_request.return_value = auth_request

        response = api_client.get(f"/api/v1/core/api/login_auth_requests/auth-1/status?poll_token={auth_request['poll_token']}")
        data = response.json()

        assert response.status_code == 403
        assert data == {"result": False, "message": "Invalid browser binding"}

    @patch("apps.core.views.index_view.get_auth_request")
    def test_login_auth_status_keeps_same_browser_success_flow(self, mock_get_auth_request, api_client):
        auth_request, origin_browser_token, _other_browser_token = self._make_bound_auth_request(
            status="success",
            login_result={"username": "user", "token": "login-token"},
        )
        mock_get_auth_request.return_value = auth_request
        api_client.cookies["bklite_login_auth_browser_auth-1"] = origin_browser_token

        response = api_client.get(f"/api/v1/core/api/login_auth_requests/auth-1/status?poll_token={auth_request['poll_token']}")
        data = response.json()

        assert response.status_code == 200
        assert data["data"]["login_result"]["token"] == "login-token"

    @patch("apps.core.views.index_view.get_auth_request")
    def test_login_auth_status_returns_expired_when_cache_entry_missing(self, mock_get_auth_request):
        from apps.core.views.index_view import get_login_auth_request_status

        mock_get_auth_request.return_value = None

        request = RequestFactory().get("/api/v1/core/api/login_auth_requests/auth-1/status?poll_token=poll-1")
        response = get_login_auth_request_status(request, "auth-1")
        data = json.loads(response.content)

        assert response.status_code == 200
        assert data["result"] is True
        assert data["data"]["status"] == "expired"

    @patch("apps.core.views.index_view.get_auth_request")
    @patch("apps.core.views.index_view.parse_auth_request_state")
    @patch("apps.core.views.index_view.SystemMgmt")
    @patch("apps.core.views.index_view.update_auth_request_status")
    def test_login_auth_callback_marks_request_success_and_sets_cookie(
        self,
        mock_update_status,
        mock_system_mgmt,
        mock_parse_state,
        mock_get_auth_request,
    ):
        from apps.core.views.index_view import login_auth_callback

        mock_parse_state.return_value = {
            "auth_request_id": "auth-1",
            "binding_id": 5,
            "callback_url": "/console",
        }
        auth_request, origin_browser_token, _other_browser_token = self._make_bound_auth_request()
        mock_get_auth_request.return_value = auth_request
        mock_system_mgmt.return_value.login_with_binding.return_value = {
            "result": True,
            "data": {
                "id": 9,
                "username": "feishu-user",
                "token": "binding-token",
                "locale": "en",
                "timezone": "Asia/Shanghai",
            },
        }

        request = RequestFactory().get("/api/v1/core/api/login_auth/callback/?state=signed&code=auth-code")
        request.COOKIES["bklite_login_auth_browser_auth-1"] = origin_browser_token
        response = login_auth_callback(request)

        mock_system_mgmt.return_value.login_with_binding.assert_called_once()
        callback_kwargs = mock_system_mgmt.return_value.login_with_binding.call_args
        assert callback_kwargs.args[:2] == (5, "auth-code")
        assert callback_kwargs.kwargs["redirect_uri"].endswith("/api/v1/core/api/login_auth/callback/")
        mock_update_status.assert_called_once_with(
            "auth-1",
            status="success",
            login_result={
                "id": 9,
                "username": "feishu-user",
                "token": "binding-token",
                "locale": "en",
                "timezone": "Asia/Shanghai",
                "redirect_url": "/console",
            },
        )
        self._assert_callback_redirect(response, "success", "认证已完成，可返回原页面继续。")
        assert response.cookies["bklite_token"].value == "binding-token"

    @patch("apps.core.views.index_view.get_auth_request")
    @patch("apps.core.views.index_view.parse_auth_request_state")
    @patch("apps.core.views.index_view.SystemMgmt")
    @patch("apps.core.views.index_view.update_auth_request_status")
    def test_login_auth_callback_reuses_start_redirect_uri_when_host_differs(
        self,
        mock_update_status,
        mock_system_mgmt,
        mock_parse_state,
        mock_get_auth_request,
    ):
        from apps.core.views.index_view import login_auth_callback

        start_redirect_uri = "https://app.example.com/api/v1/core/api/login_auth/callback/"
        mock_parse_state.return_value = {
            "auth_request_id": "auth-1",
            "binding_id": 5,
            "callback_url": "/console",
        }
        auth_request, origin_browser_token, _other_browser_token = self._make_bound_auth_request()
        auth_request["redirect_uri"] = start_redirect_uri
        mock_get_auth_request.return_value = auth_request
        mock_system_mgmt.return_value.login_with_binding.return_value = {
            "result": True,
            "data": {
                "id": 9,
                "username": "teams-user",
                "token": "binding-token",
                "locale": "en",
                "timezone": "Asia/Shanghai",
            },
        }

        request = RequestFactory().get(
            "/api/v1/core/api/login_auth/callback/?state=signed&code=auth-code",
            HTTP_HOST="internal-api.test",
        )
        request.COOKIES["bklite_login_auth_browser_auth-1"] = origin_browser_token
        response = login_auth_callback(request)

        mock_system_mgmt.return_value.login_with_binding.assert_called_once_with(
            5,
            "auth-code",
            redirect_uri=start_redirect_uri,
        )
        self._assert_callback_redirect(response, "success", "认证已完成，可返回原页面继续。")
        mock_update_status.assert_called_once()
        assert response.cookies["bklite_token"].value == "binding-token"

    @patch("apps.core.views.index_view.get_auth_request")
    @patch("apps.core.views.index_view.parse_auth_request_state")
    @patch("apps.core.views.index_view.SystemMgmt")
    @patch("apps.core.views.index_view.update_auth_request_status")
    def test_login_auth_callback_redirects_to_stored_result_path(
        self,
        mock_update_status,
        mock_system_mgmt,
        mock_parse_state,
        mock_get_auth_request,
    ):
        from apps.core.views.index_view import login_auth_callback

        mock_parse_state.return_value = {
            "auth_request_id": "auth-1",
            "binding_id": 5,
            "callback_url": "/mobile/h5/",
        }
        auth_request, origin_browser_token, _other_browser_token = self._make_bound_auth_request()
        auth_request["result_path"] = "/mobile/h5/auth/external"
        mock_get_auth_request.return_value = auth_request
        mock_system_mgmt.return_value.login_with_binding.return_value = {
            "result": True,
            "data": {"id": 9, "username": "feishu-user", "token": "binding-token"},
        }

        request = RequestFactory().get("/api/v1/core/api/login_auth/callback/?state=signed&code=auth-code")
        request.COOKIES["bklite_login_auth_browser_auth-1"] = origin_browser_token
        response = login_auth_callback(request)

        parsed = urlparse(response["Location"])
        assert parsed.path == "/mobile/h5/auth/external"
        assert parse_qs(parsed.query)["status"] == ["success"]
        mock_update_status.assert_called_once()

    @patch("apps.core.views.index_view.get_auth_request")
    @patch("apps.core.views.index_view.parse_auth_request_state")
    @patch("apps.core.views.index_view.SystemMgmt")
    @patch("apps.core.views.index_view.update_auth_request_status")
    def test_login_auth_callback_rejects_different_browser_before_provider_exchange(
        self,
        mock_update_status,
        mock_system_mgmt,
        mock_parse_state,
        mock_get_auth_request,
        api_client,
    ):
        mock_parse_state.return_value = {
            "auth_request_id": "auth-1",
            "binding_id": 5,
            "callback_url": "/console",
        }
        auth_request, _origin_browser_token, other_browser_token = self._make_bound_auth_request()
        mock_get_auth_request.return_value = auth_request
        api_client.cookies["bklite_login_auth_browser_auth-1"] = other_browser_token

        response = api_client.get("/api/v1/core/api/login_auth/callback/?state=signed&code=auth-code")

        mock_system_mgmt.return_value.login_with_binding.assert_not_called()
        mock_update_status.assert_not_called()
        self._assert_callback_redirect(response, "failed", "认证请求与发起浏览器不匹配，请返回原页面重新发起认证。")

    @override_settings(LEGACY_THIRD_LOGIN_ALLOWED_CALLBACK_HOSTS="bklite.ai,bklite.cn")
    @patch("apps.core.views.index_view.get_auth_request")
    @patch("apps.core.views.index_view.parse_auth_request_state")
    @patch("apps.core.views.index_view.SystemMgmt")
    @patch("apps.core.views.index_view.update_auth_request_status")
    def test_login_auth_callback_returns_legacy_redirect_url(
        self,
        mock_update_status,
        mock_system_mgmt,
        mock_parse_state,
        mock_get_auth_request,
    ):
        from apps.core.views.index_view import login_auth_callback

        mock_parse_state.return_value = {
            "auth_request_id": "auth-legacy",
            "binding_id": 5,
            "callback_url": "/",
        }
        auth_request, origin_browser_token, _other_browser_token = self._make_bound_auth_request()
        auth_request.update(
            {
                "auth_request_id": "auth-legacy",
                "legacy_external_callback_url": "https://bklite.ai/playground?third_login_code=legacy-code",
                "legacy_third_login_code": "legacy-code",
            }
        )
        mock_get_auth_request.return_value = auth_request
        mock_system_mgmt.return_value.login_with_binding.return_value = {
            "result": True,
            "data": {"id": 9, "username": "legacy-user", "token": "binding-token"},
        }

        request = RequestFactory().get("/api/v1/core/api/login_auth/callback/?state=signed&code=auth-code")
        request.COOKIES["bklite_login_auth_browser_auth-legacy"] = origin_browser_token
        response = login_auth_callback(request)

        assert response.status_code == 302
        login_result = mock_update_status.call_args.kwargs["login_result"]
        redirect_url = login_result["legacy_redirect_url"]
        query = parse_qs(urlparse(redirect_url).query)
        assert query["third_login_code"] == ["legacy-code"]
        assert query["bk_lite_code"]
        assert "token" not in query
        assert "binding-token" not in redirect_url
        assert "legacy_external_callback_url" not in login_result
        assert "legacy_third_login_code" not in login_result

    @override_settings(LEGACY_THIRD_LOGIN_ALLOWED_CALLBACK_HOSTS="bklite.ai,bklite.cn")
    @patch("apps.core.views.index_view.get_auth_request")
    @patch("apps.core.views.index_view.parse_auth_request_state")
    @patch("apps.core.views.index_view.SystemMgmt")
    @patch("apps.core.views.index_view.update_auth_request_status")
    def test_login_auth_callback_ignores_cached_non_whitelisted_legacy_url(
        self,
        mock_update_status,
        mock_system_mgmt,
        mock_parse_state,
        mock_get_auth_request,
    ):
        from apps.core.views.index_view import login_auth_callback

        mock_parse_state.return_value = {
            "auth_request_id": "auth-legacy-stale",
            "binding_id": 5,
            "callback_url": "/",
        }
        auth_request, origin_browser_token, _other_browser_token = self._make_bound_auth_request()
        auth_request.update(
            {
                "auth_request_id": "auth-legacy-stale",
                "legacy_external_callback_url": "https://attacker.example/cb?third_login_code=legacy-code",
                "legacy_third_login_code": "legacy-code",
            }
        )
        mock_get_auth_request.return_value = auth_request
        mock_system_mgmt.return_value.login_with_binding.return_value = {
            "result": True,
            "data": {"id": 9, "username": "legacy-user", "token": "binding-token"},
        }

        request = RequestFactory().get("/api/v1/core/api/login_auth/callback/?state=signed&code=auth-code")
        request.COOKIES["bklite_login_auth_browser_auth-legacy-stale"] = origin_browser_token
        response = login_auth_callback(request)

        assert response.status_code == 302
        login_result = mock_update_status.call_args.kwargs["login_result"]
        assert "legacy_redirect_url" not in login_result
        assert "legacy_external_callback_url" not in login_result

    @patch("apps.core.views.index_view.get_auth_request")
    @patch("apps.core.views.index_view.parse_auth_request_state")
    @patch("apps.core.views.index_view.update_auth_request_status")
    def test_login_auth_callback_marks_cancelled_on_access_denied(
        self,
        mock_update_status,
        mock_parse_state,
        mock_get_auth_request,
    ):
        from apps.core.views.index_view import login_auth_callback

        mock_parse_state.return_value = {
            "auth_request_id": "auth-1",
            "binding_id": 5,
            "callback_url": "/console",
        }
        mock_get_auth_request.return_value = {"auth_request_id": "auth-1", "status": "pending"}

        request = RequestFactory().get("/api/v1/core/api/login_auth/callback/?state=signed&error=access_denied&error_description=user_cancelled")
        response = login_auth_callback(request)

        mock_update_status.assert_called_once_with("auth-1", status="cancelled", error_message="user_cancelled")
        self._assert_callback_redirect(response, "cancelled", "认证已取消，可返回原页面重试。")

    @patch("apps.core.views.index_view.get_auth_request")
    @patch("apps.core.views.index_view.parse_auth_request_state")
    @patch("apps.core.views.index_view.SystemMgmt")
    @patch("apps.core.views.index_view.update_auth_request_status")
    def test_login_auth_callback_keeps_success_state_for_replayed_callback(
        self,
        mock_update_status,
        mock_system_mgmt,
        mock_parse_state,
        mock_get_auth_request,
    ):
        from apps.core.views.index_view import login_auth_callback

        mock_parse_state.return_value = {
            "auth_request_id": "auth-1",
            "binding_id": 5,
            "callback_url": "/console",
        }
        auth_request, origin_browser_token, _other_browser_token = self._make_bound_auth_request(
            status="success",
            login_result={"username": "feishu-user", "token": "binding-token"},
        )
        mock_get_auth_request.return_value = auth_request

        request = RequestFactory().get("/api/v1/core/api/login_auth/callback/?state=signed&code=replayed-code")
        request.COOKIES["bklite_login_auth_browser_auth-1"] = origin_browser_token
        response = login_auth_callback(request)

        mock_system_mgmt.return_value.login_with_binding.assert_not_called()
        mock_update_status.assert_not_called()
        self._assert_callback_redirect(response, "success", "认证已完成，可返回原页面继续。")

    @patch("apps.core.views.index_view.parse_auth_request_state")
    def test_login_auth_callback_rejects_invalid_state(self, mock_parse_state):
        from apps.core.views.index_view import login_auth_callback

        mock_parse_state.return_value = None

        request = RequestFactory().get("/api/v1/core/api/login_auth/callback/?state=invalid&code=auth-code")
        response = login_auth_callback(request)

        self._assert_callback_redirect(response, "failed", "认证状态无效或已过期，请返回原页面重试。")

    @patch("apps.core.views.index_view.validate_poll_token")
    @patch("apps.core.views.index_view.get_auth_request")
    def test_login_auth_status_returns_failed_payload(self, mock_get_auth_request, mock_validate_poll_token):
        from apps.core.views.index_view import get_login_auth_request_status

        mock_get_auth_request.return_value = {
            "status": "failed",
            "error_message": "provider failed",
            "expires_at": "2026-06-12T10:00:00+00:00",
            "completed_at": "2026-06-12T09:58:00+00:00",
        }
        mock_validate_poll_token.return_value = True

        request = RequestFactory().get("/api/v1/core/api/login_auth_requests/auth-1/status?poll_token=ok")
        response = get_login_auth_request_status(request, "auth-1")
        data = json.loads(response.content)

        assert response.status_code == 200
        assert data["data"]["status"] == "failed"
        assert data["data"]["error_message"] == "provider failed"

    @patch("apps.core.views.index_view.validate_poll_token")
    @patch("apps.core.views.index_view.get_auth_request")
    def test_login_auth_status_returns_login_result_on_success(self, mock_get_auth_request, mock_validate_poll_token):
        from apps.core.views.index_view import get_login_auth_request_status

        mock_get_auth_request.return_value = {
            "status": "success",
            "error_message": "",
            "expires_at": "2026-06-12T10:00:00+00:00",
            "completed_at": "2026-06-12T09:58:00+00:00",
            "login_result": {
                "id": 9,
                "username": "feishu-user",
                "token": "binding-token",
                "locale": "en",
            },
        }
        mock_validate_poll_token.return_value = True

        request = RequestFactory().get("/api/v1/core/api/login_auth_requests/auth-1/status?poll_token=ok")
        response = get_login_auth_request_status(request, "auth-1")
        data = json.loads(response.content)

        assert response.status_code == 200
        assert data["data"]["status"] == "success"
        assert data["data"]["login_result"]["token"] == "binding-token"

    @patch("apps.core.views.index_view.validate_poll_token")
    @patch("apps.core.views.index_view.get_auth_request")
    def test_login_auth_status_returns_otp_challenge_payload_on_success(self, mock_get_auth_request, mock_validate_poll_token):
        from apps.core.views.index_view import get_login_auth_request_status

        mock_get_auth_request.return_value = {
            "status": "success",
            "error_message": "",
            "expires_at": "2026-06-12T10:00:00+00:00",
            "completed_at": "2026-06-12T09:58:00+00:00",
            "login_result": {
                "require_otp": True,
                "challenge_id": "challenge-1",
                "qr_code": "qr-data",
                "username": "otp-user",
            },
        }
        mock_validate_poll_token.return_value = True

        request = RequestFactory().get("/api/v1/core/api/login_auth_requests/auth-1/status?poll_token=ok")
        response = get_login_auth_request_status(request, "auth-1")
        data = json.loads(response.content)

        assert response.status_code == 200
        assert data["data"]["login_result"]["require_otp"] is True
        assert data["data"]["login_result"]["challenge_id"] == "challenge-1"

    @patch.dict(os.environ, {}, clear=False)
    def test_build_login_auth_result_redirect_prefers_validated_origin(self):
        from apps.core.views.index_view import _build_login_auth_result_redirect

        os.environ.pop("DEFAULT_ZONE_VAR_NODE_SERVER_URL", None)
        request = RequestFactory().get("/api/v1/core/api/login_auth/callback/")
        request.META["HTTP_X_FORWARDED_HOST"] = "bk.test"
        request.META["HTTP_X_FORWARDED_PROTO"] = "https"

        response = _build_login_auth_result_redirect(
            request,
            "success",
            "认证已完成，可返回原页面继续。",
            redirect_origin="https://bk.test",
        )

        assert response.status_code == 302
        assert response["Location"] == (
            "https://bk.test/auth/signin/login-auth-result?status=success"
            "&message=%E8%AE%A4%E8%AF%81%E5%B7%B2%E5%AE%8C%E6%88%90%EF%BC%8C"
            "%E5%8F%AF%E8%BF%94%E5%9B%9E%E5%8E%9F%E9%A1%B5%E9%9D%A2%E7%BB%A7%E7%BB%AD%E3%80%82"
        )

    @patch.dict(os.environ, {}, clear=False)
    def test_build_login_auth_result_redirect_uses_relative_when_origin_missing(self):
        from apps.core.views.index_view import _build_login_auth_result_redirect

        os.environ.pop("DEFAULT_ZONE_VAR_NODE_SERVER_URL", None)
        request = RequestFactory().get("/api/v1/core/api/login_auth/callback/")
        request.META["HTTP_HOST"] = "bk.test"

        # 不传 redirect_origin,沿用相对路径契约(原有行为)
        response = _build_login_auth_result_redirect(
            request,
            "success",
            "认证已完成，可返回原页面继续。",
        )

        parsed = urlparse(response["Location"])
        assert parsed.scheme == ""
        assert parsed.netloc == ""
        assert parsed.path == "/auth/signin/login-auth-result"


class FakeCache:
    def __init__(self):
        self.store = {}
        self.timeouts = {}

    def get(self, key, default=None):
        return self.store.get(key, default)

    def set(self, key, value, timeout=None):
        self.store[key] = value
        self.timeouts[key] = timeout
        return True

    def add(self, key, value, timeout=None):
        if key in self.store:
            return False
        self.store[key] = value
        self.timeouts[key] = timeout
        return True

    def incr(self, key, delta=1):
        if key not in self.store:
            raise ValueError("Key not found")
        self.store[key] += delta
        return self.store[key]


def _load_login_auth_request_service():
    try:
        from apps.core.services import login_auth_request_service
    except ImportError as exc:
        pytest.fail(f"login_auth_request_service import failed: {exc}")
    return login_auth_request_service


@pytest.mark.unit
class TestLoginAuthRequestService:
    def test_create_auth_request_returns_pending_payload(self):
        service = _load_login_auth_request_service()
        fake_cache = FakeCache()

        with patch.object(service, "cache", fake_cache), patch.object(service, "logger") as mock_logger:
            auth_request = service.create_auth_request(
                binding_id=7,
                provider_key="feishu",
                callback_url="/console",
                browser_binding_token=service.create_browser_binding_token(),
            )

        assert auth_request["binding_id"] == 7
        assert auth_request["provider_key"] == "feishu"
        assert auth_request["callback_url"] == "/console"
        assert auth_request["status"] == "pending"
        assert auth_request["auth_request_id"]
        assert auth_request["poll_token"]
        assert auth_request["expires_at"]
        mock_logger.info.assert_called_once()
        assert "Created login auth request" in mock_logger.info.call_args.args[0]

    def test_validate_poll_token_accepts_only_matching_token(self):
        service = _load_login_auth_request_service()
        fake_cache = FakeCache()

        with patch.object(service, "cache", fake_cache):
            auth_request = service.create_auth_request(
                binding_id=8,
                provider_key="wechat",
                callback_url="/",
                browser_binding_token=service.create_browser_binding_token(),
            )

        assert service.validate_poll_token(auth_request, auth_request["poll_token"]) is True
        assert service.validate_poll_token(auth_request, "wrong-token") is False

    def test_get_auth_request_returns_none_on_cache_miss(self):
        service = _load_login_auth_request_service()
        fake_cache = FakeCache()

        with patch.object(service, "cache", fake_cache), patch.object(service, "logger") as mock_logger:
            auth_request = service.get_auth_request("missing-auth-request")

        assert auth_request is None
        mock_logger.info.assert_called_once()
        assert "Login auth request cache miss" in mock_logger.info.call_args.args[0]

    def test_build_and_parse_auth_request_state_round_trip(self):
        service = _load_login_auth_request_service()

        state = service.build_auth_request_state(
            auth_request_id="auth-request-1",
            binding_id=11,
            callback_url="/welcome",
        )
        parsed = service.parse_auth_request_state(state)

        assert parsed == {
            "auth_request_id": "auth-request-1",
            "binding_id": 11,
            "callback_url": "/welcome",
        }
        assert service.parse_auth_request_state("invalid-state") is None

    def test_update_auth_request_status_tracks_success_and_clears_stale_login_result(self):
        service = _load_login_auth_request_service()
        fake_cache = FakeCache()

        with patch.object(service, "cache", fake_cache), patch.object(service, "logger") as mock_logger:
            auth_request = service.create_auth_request(
                binding_id=9,
                provider_key="feishu",
                callback_url="/console",
                browser_binding_token=service.create_browser_binding_token(),
            )
            updated = service.update_auth_request_status(
                auth_request["auth_request_id"],
                status="success",
                login_result={
                    "id": 9,
                    "token": "secret-token",
                    "username": "demo",
                    "locale": "en",
                    "timezone": "Asia/Shanghai",
                    "temporary_pwd": False,
                    "require_otp": True,
                    "challenge_id": "challenge-1",
                    "qr_code": "qr-data",
                    "need_bindng": True,
                    "external_user": {"id": "provider-user"},
                },
            )
            failed = service.update_auth_request_status(
                auth_request["auth_request_id"],
                status="failed",
                error_message="provider failed",
            )

        assert updated["status"] == "success"
        assert updated["completed_at"]
        assert updated["login_result"] == {
            "id": 9,
            "token": "secret-token",
            "username": "demo",
            "locale": "en",
            "timezone": "Asia/Shanghai",
            "temporary_pwd": False,
            "require_otp": True,
            "challenge_id": "challenge-1",
            "qr_code": "qr-data",
            "need_binding": True,
        }
        assert "need_bindng" not in updated["login_result"]
        assert failed["status"] == "failed"
        assert failed["error_message"] == "provider failed"
        assert "login_result" not in failed
        logged_messages = [call.args[0] for call in mock_logger.info.call_args_list]
        assert any("Updated login auth request status" in message for message in logged_messages)

    def test_get_login_auth_callback_uri_uses_validated_redirect_origin(self):
        service = _load_login_auth_request_service()

        request = RequestFactory().get("/api/v1/core/api/start_login_auth/")
        request.META["HTTP_HOST"] = "internal.example.test"
        request.META["HTTP_ORIGIN"] = "https://other.example"

        assert (
            service.get_login_auth_callback_uri(
                request=request,
                redirect_origin="https://other.example",
            )
            == "https://other.example/api/v1/core/api/login_auth/callback/"
        )

    def test_get_login_auth_callback_uri_returns_empty_when_request_and_origin_missing(self):
        service = _load_login_auth_request_service()

        assert service.get_login_auth_callback_uri() == ""

    def test_create_auth_request_stores_redirect_origin_in_cache(self):
        service = _load_login_auth_request_service()
        fake_cache = FakeCache()

        with patch.object(service, "cache", fake_cache):
            auth_request = service.create_auth_request(
                binding_id=12,
                provider_key="feishu",
                callback_url="/console",
                browser_binding_token=service.create_browser_binding_token(),
                redirect_origin="http://bk.test:3000",
            )

            # 返回的 dict 含新字段
            assert auth_request["redirect_origin"] == "http://bk.test:3000"
            # cache 中能读出(后续 login_auth_callback 依赖此字段做回跳拼接)
            cached = service.get_auth_request(auth_request["auth_request_id"])
            assert cached["redirect_origin"] == "http://bk.test:3000"

    def test_create_auth_request_stores_start_redirect_uri_in_cache(self):
        service = _load_login_auth_request_service()
        fake_cache = FakeCache()
        start_redirect_uri = "https://app.example.com/api/v1/core/api/login_auth/callback/"

        with patch.object(service, "cache", fake_cache):
            auth_request = service.create_auth_request(
                binding_id=12,
                provider_key="teams",
                callback_url="/console",
                browser_binding_token=service.create_browser_binding_token(),
                redirect_uri=start_redirect_uri,
            )

            assert auth_request["redirect_uri"] == start_redirect_uri
            cached = service.get_auth_request(auth_request["auth_request_id"])
            assert cached["redirect_uri"] == start_redirect_uri

    def test_create_auth_request_stores_legacy_external_callback_data(self):
        service = _load_login_auth_request_service()
        fake_cache = FakeCache()

        with patch.object(service, "cache", fake_cache):
            auth_request = service.create_auth_request(
                binding_id=12,
                provider_key="feishu",
                callback_url="/",
                browser_binding_token=service.create_browser_binding_token(),
                legacy_external_callback_url="https://bklite.ai/playground?third_login_code=legacy-code",
                legacy_third_login_code="legacy-code",
            )

            cached = service.get_auth_request(auth_request["auth_request_id"])

        assert cached["legacy_external_callback_url"] == "https://bklite.ai/playground?third_login_code=legacy-code"
        assert cached["legacy_third_login_code"] == "legacy-code"


class TestValidateRedirectOrigin:
    """validate_redirect_origin URL 格式校验测试。

    历史上校验 redirect_origin 跟请求 header(HTTP_ORIGIN /
    X-Forwarded-Host / HTTP_HOST)的一致性。生产环境反代链路会改写
    Host header(X-Forwarded-Host 通常是反代或上游服务地址),无法
    还原到用户真实域名。因此简化为只校验 redirect_origin 的 URL
    格式合法性,跟 request 无关。
    """

    def _load_service(self):
        return _load_login_auth_request_service()

    @pytest.mark.parametrize(
        "redirect_origin",
        [
            "http://bk.test",
            "https://bk.test",
            "http://bk.test:3000",
            "https://app.example.com",
            "http://localhost:3000",
        ],
    )
    def test_accepts_well_formed_origin(self, redirect_origin):
        service = self._load_service()
        request = RequestFactory().get("/api/v1/core/api/start_login_auth/")

        assert service.validate_redirect_origin(request, redirect_origin) is True

    def test_rejects_origin_with_path(self):
        service = self._load_service()
        request = RequestFactory().get("/api/v1/core/api/start_login_auth/")

        assert service.validate_redirect_origin(request, "http://bk.test/console") is False

    def test_rejects_origin_with_query(self):
        service = self._load_service()
        request = RequestFactory().get("/api/v1/core/api/start_login_auth/")

        assert service.validate_redirect_origin(request, "http://bk.test?x=1") is False

    def test_rejects_origin_with_fragment(self):
        service = self._load_service()
        request = RequestFactory().get("/api/v1/core/api/start_login_auth/")

        assert service.validate_redirect_origin(request, "http://bk.test#anchor") is False

    def test_rejects_non_http_scheme(self):
        service = self._load_service()
        request = RequestFactory().get("/api/v1/core/api/start_login_auth/")

        assert service.validate_redirect_origin(request, "javascript:alert(1)") is False
        assert service.validate_redirect_origin(request, "file:///etc/passwd") is False
        request = RequestFactory().get("/api/v1/core/api/start_login_auth/")
        request.META["HTTP_HOST"] = "bk.test"

        assert service.validate_redirect_origin(request, "javascript:alert(1)") is False
        assert service.validate_redirect_origin(request, "file:///etc/passwd") is False

    def test_rejects_empty_or_non_string_or_missing_netloc(self):
        service = self._load_service()
        request = RequestFactory().get("/api/v1/core/api/start_login_auth/")
        request.META["HTTP_HOST"] = "bk.test"

        assert service.validate_redirect_origin(request, "") is False
        assert service.validate_redirect_origin(request, None) is False
        assert service.validate_redirect_origin(request, 123) is False
        assert service.validate_redirect_origin(request, "http://") is False
