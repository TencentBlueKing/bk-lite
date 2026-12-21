"""中间件单元测试：AppExceptionMiddleware + RequestTimingMiddleware。

仅 mock 真实外部边界（ipware.get_client_ip 走真实纯函数, request 用轻量桩对象）。
断言真实输出：响应状态码、JSON body 内容、日志级别选择、排除路径逻辑、响应头注入。
"""

import json
import logging

import pytest

from apps.core.exceptions.base_app_exception import BaseAppException, UnauthorizedException, ValidationAppException
from apps.core.middlewares.app_exception_middleware import AppExceptionMiddleware
from apps.core.middlewares.request_timing_middleware import RequestTimingMiddleware

pytestmark = pytest.mark.unit


class _Req:
    def __init__(self, method="GET", path="/api/x/", user=None, meta=None):
        self.method = method
        self.path = path
        self.META = meta or {"REMOTE_ADDR": "10.0.0.5"}
        if user is not None:
            self.user = user


class _User:
    def __init__(self, username="alice"):
        self.username = username


def _body(response):
    return json.loads(response.content.decode("utf-8"))


class TestAppExceptionMiddlewareDispatch:
    def setup_method(self):
        self.mw = AppExceptionMiddleware(get_response=lambda r: None)

    def test_base_app_exception_uses_status_and_message(self):
        exc = BaseAppException(message="自定义业务错误")
        resp = self.mw.process_exception(_Req(), exc)
        assert resp.status_code == 500
        body = _body(resp)
        assert body["result"] is False
        assert body["message"] == "自定义业务错误"

    def test_base_app_exception_response_keeps_message_but_logs_only_metadata(self, caplog):
        message = "synthetic-private-exception-body"
        error = ValidationAppException(message, log=False)
        response = self.mw.process_exception(_Req(), error)
        assert response.status_code == 400
        assert _body(response)["message"] == str(error) == message
        record, = caplog.records
        assert message not in logging.Formatter().format(record)
        assert record.msg == "app_exception_response error_type=%s error_code=%s method=%s path=%s"
        assert record.args == ("ValidationAppException", "4000001", "GET", "/api/x/")
        assert record.exc_info is None

    def test_validation_exception_400(self):
        resp = self.mw.process_exception(_Req(), ValidationAppException())
        assert resp.status_code == 400
        assert _body(resp)["message"] == "请求参数非法"

    def test_unauthorized_exception_401(self):
        resp = self.mw.process_exception(_Req(), UnauthorizedException())
        assert resp.status_code == 401

    def test_drf_api_exception_dict_detail(self):
        from rest_framework.exceptions import ValidationError

        resp = self.mw.process_exception(_Req(user=_User()), ValidationError({"field": ["必填"]}))
        assert resp.status_code == 400
        # dict detail 被 str() 化
        assert "field" in _body(resp)["message"]

    def test_drf_api_exception_list_detail(self):
        from rest_framework.exceptions import APIException

        exc = APIException(detail=["e1", "e2"])
        resp = self.mw.process_exception(_Req(user=_User()), exc)
        assert "e1" in _body(resp)["message"]
        assert "e2" in _body(resp)["message"]

    def test_drf_permission_denied_403(self):
        from rest_framework.exceptions import PermissionDenied

        resp = self.mw.process_exception(_Req(user=_User()), PermissionDenied())
        assert resp.status_code == 403

    def test_system_exception_returns_generic_500(self):
        resp = self.mw.process_exception(_Req(user=_User()), RuntimeError("内部细节不应泄露"))
        assert resp.status_code == 500
        body = _body(resp)
        assert body["message"] == "系统异常,请联系管理员处理"
        assert "内部细节" not in body["message"]

    def test_middleware_self_error_falls_back(self, mocker, caplog):
        handler_error = RuntimeError("synthetic-handler-error")
        original = BaseAppException("synthetic-original-error", log=False)
        mocker.patch.object(self.mw, "_handle_app_exception", side_effect=handler_error)
        resp = self.mw.process_exception(_Req(), original)
        assert resp.status_code == 500
        assert _body(resp)["message"] == "系统异常,请联系管理员处理"
        record, = caplog.records
        formatted = logging.Formatter().format(record)
        assert str(handler_error) not in formatted
        assert str(original) not in formatted
        assert record.levelno == logging.CRITICAL
        assert record.msg == "exception_middleware_failed failed_stage=render_response error_type=%s original_error_type=%s path=%s"
        assert record.args == ("RuntimeError", "BaseAppException", "/api/x/")
        _, safe_error, tb = record.exc_info
        assert safe_error is not handler_error
        assert str(safe_error) == "RuntimeError"
        assert tb is handler_error.__traceback__
        assert tb.tb_frame.f_code.co_name == "process_exception"
        assert str(handler_error) == "synthetic-handler-error"


class TestGetUsername:
    def setup_method(self):
        self.mw = AppExceptionMiddleware(get_response=lambda r: None)

    def test_returns_username_when_present(self):
        assert self.mw._get_username(_Req(user=_User("bob"))) == "bob"

    def test_anonymous_when_no_user(self):
        assert self.mw._get_username(_Req()) == "anonymous"

    def test_anonymous_when_user_access_raises(self):
        class Bad:
            @property
            def user(self):
                raise RuntimeError("no user")

        assert self.mw._get_username(Bad()) == "anonymous"


class _Resp(dict):
    def __init__(self, status_code=200):
        super().__init__()
        self.status_code = status_code

    def __setitem__(self, k, v):
        super().__setitem__(k, v)


class TestRequestTimingMiddleware:
    def setup_method(self):
        self.mw = RequestTimingMiddleware(get_response=lambda r: None)

    def test_process_request_sets_start_time(self):
        req = _Req()
        assert self.mw.process_request(req) is None
        assert hasattr(req, "_start_time")
        assert isinstance(req._start_time, float)

    def test_process_response_without_start_time_passthrough(self):
        resp = _Resp(200)
        out = self.mw.process_response(_Req(), resp)
        assert out is resp

    def test_excluded_path_skips_header(self):
        req = _Req(path="/health/")
        self.mw.process_request(req)
        resp = _Resp(200)
        out = self.mw.process_response(req, resp)
        assert "X-Request-Time" not in resp
        assert out is resp

    def test_exact_root_path_excluded(self):
        assert self.mw._should_exclude("/") is True

    def test_prefix_excluded(self):
        assert self.mw._should_exclude("/static/app.js") is True

    def test_normal_path_not_excluded(self):
        assert self.mw._should_exclude("/api/v1/core/x") is False

    def test_sidecar_path_detection(self):
        assert self.mw._is_sidecar_open_api_path("/node_mgmt/open_api/node/list") is True
        assert self.mw._is_sidecar_open_api_path("/api/v1/other") is False

    def test_timing_header_added_when_enabled(self, mocker):
        mocker.patch.object(RequestTimingMiddleware, "ADD_TIMING_HEADER", True)
        req = _Req(path="/api/v1/core/x")
        self.mw.process_request(req)
        resp = _Resp(200)
        self.mw.process_response(req, resp)
        assert "X-Request-Time" in resp
        assert resp["X-Request-Time"].endswith("ms")

    def test_log_request_slow_warning(self, mocker):
        from apps.core.middlewares import request_timing_middleware as mod

        warn = mocker.patch.object(mod.logger, "warning")
        self.mw._log_request(_Req(path="/api/slow"), _Resp(200), elapsed_time_ms=99999)
        warn.assert_called_once_with(
            "Slow %s (threshold: %sms)",
            "Request: GET /api/slow - 200 - 99999.00ms",
            self.mw.SLOW_REQUEST_THRESHOLD_MS,
        )

    def test_log_request_500_error(self, mocker):
        from apps.core.middlewares import request_timing_middleware as mod

        err = mocker.patch.object(mod.logger, "error")
        self.mw._log_request(_Req(path="/api/err"), _Resp(500), elapsed_time_ms=10)
        err.assert_called_once()

    def test_log_request_400_warning(self, mocker):
        from apps.core.middlewares import request_timing_middleware as mod

        warn = mocker.patch.object(mod.logger, "warning")
        self.mw._log_request(_Req(path="/api/bad"), _Resp(404), elapsed_time_ms=10)
        warn.assert_called_once()

    def test_log_request_sidecar_success_is_suppressed(self, mocker):
        from apps.core.middlewares import request_timing_middleware as mod

        log = mocker.patch.object(mod.logger, "info")
        self.mw._log_request(_Req(path="/node_mgmt/open_api/node/x"), _Resp(200), elapsed_time_ms=10)
        log.assert_not_called()

    def test_log_request_normal_info(self, mocker):
        from apps.core.middlewares import request_timing_middleware as mod

        info = mocker.patch.object(mod.logger, "info")
        self.mw._log_request(_Req(path="/api/v1/core/ok"), _Resp(200), elapsed_time_ms=10)
        info.assert_called_once()

    def test_stage_header_off_by_default(self, mocker, monkeypatch):
        monkeypatch.delenv("REQUEST_STAGE_TIMING", raising=False)
        wrappers = []
        mocker.patch("apps.core.middlewares.request_timing_middleware.connection.execute_wrappers", wrappers)
        req = _Req(path="/api/v1/core/x")
        self.mw.process_request(req)
        resp = _Resp(200)
        out = self.mw.process_response(req, resp)
        assert out is resp
        assert resp.status_code == 200
        assert "Server-Timing" not in resp
        assert wrappers == []

    def test_stage_header_and_slow_log_when_enabled(self, mocker, monkeypatch):
        import logging

        from apps.core.middlewares import request_timing_middleware as mod

        monkeypatch.setenv("REQUEST_STAGE_TIMING", "1")
        mocker.patch.object(RequestTimingMiddleware, "ADD_TIMING_HEADER", True)
        sentinel = "sql-secret-9f3c2a"
        wrappers = []
        mocker.patch("apps.core.middlewares.request_timing_middleware.connection.execute_wrappers", wrappers)
        handler = logging.Handler()
        handler.setLevel(logging.WARNING)
        records = []
        handler.emit = records.append
        previous_level = mod.logger.level
        mod.logger.addHandler(handler)
        mod.logger.setLevel(logging.WARNING)
        req = _Req(path="/api/v1/core/x")
        resp = _Resp(200)
        try:
            self.mw.process_request(req)

            def execute(sql, params, many, context):
                assert sentinel in sql
                return []

            wrappers[0](execute, f"select {sentinel}", {"password": sentinel}, False, None)
            self.mw._log_request(req, resp, elapsed_time_ms=99999)
            out = self.mw.process_response(req, resp)
        finally:
            mod.logger.removeHandler(handler)
            mod.logger.setLevel(previous_level)

        assert out is resp
        assert resp.status_code == 200
        assert resp["X-Request-Time"].endswith("ms")
        header = resp["Server-Timing"]
        assert "db;dur=" in header
        assert 'desc="q=1"' in header
        assert sentinel not in header
        assert len(records) == 1
        rendered = records[0].getMessage()
        assert rendered.startswith("Slow Request: GET /api/v1/core/x - 200 - 99999.00ms (threshold: ")
        assert "stages=db=" in rendered
        assert "q=1" in rendered
        assert sentinel not in rendered
        assert wrappers == []
