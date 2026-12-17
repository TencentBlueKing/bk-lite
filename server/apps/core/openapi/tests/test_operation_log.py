"""网关声明式操作日志：注册约束、成功才写、失败不写、保存点不拖垮业务。"""

import json
import logging
from concurrent.futures import TimeoutError as FutureTimeoutError

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.test import RequestFactory
from rest_framework import serializers

from apps.core.openapi.decorators import openapi_expose
from apps.core.openapi.dispatcher import OPERATION_LOG_ENTRY, dispatch
from apps.core.openapi.envelope import ErrorCode
from apps.core.openapi.identity import CREDENTIAL_API_TOKEN, CREDENTIAL_SYSTEM_TOKEN, CallerIdentity
from apps.core.openapi.registry import Endpoint, OpenAPIRegistry, OperationLogSpec
from apps.core.openapi.serializers import OpenAPIRequestSerializer
from apps.core.openapi.views import _invoke
from apps.system_mgmt.models import App, OperationLog
from apps.system_mgmt.utils.operation_log_utils import OPERATION_LOG_WRITE_FAILED, SENSITIVE_VALUE_PLACEHOLDER

pytestmark = pytest.mark.django_db

SENTINEL = "gateway-command-sentinel-9f3a"
SOURCE_IP = "203.0.113.10"


class NameSerializer(OpenAPIRequestSerializer):
    name = serializers.CharField()


def _business(name, team=None):
    return {"id": "thing-1", "name": name, "command": SENTINEL, "password": SENTINEL}


def _describe(kwargs, result):
    return {
        "target_type": "thing",
        "target_id": result["id"],
        "target_name": result["name"],
        "detail": {"submitted_name": kwargs["name"], "command": SENTINEL},
    }


def _identity(**overrides):
    params = dict(
        user="alice",
        domain="example.com",
        credential_type=CREDENTIAL_API_TOKEN,
        team_ids=[1],
        token_id=15,
        caller_system=None,
    )
    params.update(overrides)
    return CallerIdentity(**params)


def _endpoint(**overrides):
    params = dict(
        service="monitor",
        sub_path="things",
        method="POST",
        func=_business,
        serializer_class=NameSerializer,
        inject="team_list",
        permission="",
        permission_app="monitor",
        operation_log=OperationLogSpec(action="create", summary="新建事物", describe=_describe),
    )
    params.update(overrides)
    return Endpoint(**params)


def _body(response):
    return json.loads(response.content)


def test_operation_log_without_permission_app_fails_registration(monkeypatch):
    registry = OpenAPIRegistry()
    monkeypatch.setattr("apps.core.openapi.decorators.default_registry", registry)

    with pytest.raises(ImproperlyConfigured, match="operation_log"):

        @openapi_expose(
            path="node/collectors",
            method="POST",
            schema=NameSerializer,
            inject="team_list",
            operation_log=OperationLogSpec(action="execute", summary="安装采集器"),
        )
        def install_collector(name, team=None):
            return {}

    assert registry.find("node", "collectors", "POST") is None


def test_operation_log_with_permission_app_registers():
    registry = OpenAPIRegistry()
    spec = OperationLogSpec(action="execute", summary="安装采集器")
    endpoint = registry.register(
        path="node/collectors",
        method="POST",
        serializer_class=NameSerializer,
        func=_business,
        inject="team_list",
        permission_app="node",
        operation_log=spec,
    )
    assert endpoint.operation_log is spec
    assert endpoint.permission_app == "node"


@pytest.mark.parametrize(
    ("credential_type", "username", "caller_system", "token_id"),
    [
        (CREDENTIAL_API_TOKEN, "alice", None, 15),
        (CREDENTIAL_SYSTEM_TOKEN, "acting-user", "itsm", 9),
    ],
)
def test_dispatch_writes_one_log_after_success(credential_type, username, caller_system, token_id):
    before = OperationLog.objects.count()
    response = dispatch(
        _identity(user=username, credential_type=credential_type, caller_system=caller_system, token_id=token_id),
        _endpoint(),
        {"name": "web"},
        source_ip=SOURCE_IP,
    )
    assert response.status_code == 200
    body = _body(response)
    assert body["result"] is True
    assert body["data"]["id"] == "thing-1"
    assert OperationLog.objects.count() == before + 1
    log = OperationLog.objects.order_by("-id").first()
    assert log.app == "monitor"
    assert log.action_type == "create"
    assert log.summary == "新建事物"
    assert log.outcome == "success"
    assert log.username == username
    assert log.domain == "example.com"
    assert log.source_ip == SOURCE_IP
    assert log.target_type == "thing"
    assert log.target_id == "thing-1"
    assert log.target_name == "web"
    assert log.detail["entry"] == OPERATION_LOG_ENTRY
    assert log.detail["credential_type"] == credential_type
    assert log.detail["token_id"] == token_id
    assert log.detail["caller_system"] == caller_system
    assert log.detail["submitted_name"] == "web"
    assert log.detail["command"] == SENSITIVE_VALUE_PLACEHOLDER
    raw = json.dumps({"summary": log.summary, "detail": log.detail}, ensure_ascii=False)
    assert SENTINEL not in raw


def test_endpoint_without_operation_log_writes_nothing():
    before = OperationLog.objects.count()
    response = dispatch(_identity(), _endpoint(operation_log=None), {"name": "web"}, source_ip=SOURCE_IP)
    assert response.status_code == 200
    assert _body(response)["result"] is True
    assert OperationLog.objects.count() == before


@pytest.mark.parametrize(
    ("func", "payload", "permission", "token_scope", "status", "code"),
    [
        (lambda name, team=None: {"result": False, "message": "rejected"}, {"name": "web"}, "", None, 400, ErrorCode.BUSINESS_REJECTED),
        (_business, {}, "", None, 400, ErrorCode.SCHEMA_INVALID),
        (_business, {"name": "web"}, "Thing-Add", None, 403, ErrorCode.PERM_MISSING),
        (
            lambda name, team=None: (_ for _ in ()).throw(RuntimeError("explode")),
            {"name": "web"},
            "",
            None,
            500,
            ErrorCode.INTERNAL_ERROR,
        ),
        (
            _business,
            {"name": "web"},
            "",
            {"mode": "allowlist", "endpoints": ["GET other/path"]},
            403,
            ErrorCode.SCOPE_DENIED,
        ),
    ],
)
def test_rejected_dispatch_writes_nothing(func, payload, permission, token_scope, status, code):
    before = OperationLog.objects.count()
    response = dispatch(
        _identity(token_scope=token_scope),
        _endpoint(func=func, permission=permission),
        payload,
        source_ip=SOURCE_IP,
    )
    assert response.status_code == status
    assert _body(response)["code"] == code
    assert OperationLog.objects.count() == before


def test_timeout_writes_nothing(monkeypatch):
    def _timeout(endpoint, kwargs):
        raise FutureTimeoutError()

    monkeypatch.setattr("apps.core.openapi.dispatcher._call", _timeout)
    before = OperationLog.objects.count()
    response = dispatch(_identity(), _endpoint(), {"name": "web"}, source_ip=SOURCE_IP)
    assert response.status_code == 504
    assert _body(response)["code"] == ErrorCode.TIMEOUT
    assert OperationLog.objects.count() == before


def test_describe_failure_keeps_business_response(monkeypatch, caplog):
    def _boom(kwargs, result):
        raise RuntimeError("describe-failed")

    before = OperationLog.objects.count()
    with caplog.at_level(logging.ERROR, logger="system-manager"):
        response = dispatch(
            _identity(),
            _endpoint(operation_log=OperationLogSpec(action="create", summary="新建事物", describe=_boom)),
            {"name": "web"},
            source_ip=SOURCE_IP,
        )
    assert response.status_code == 200
    assert _body(response)["data"]["name"] == "web"
    assert OperationLog.objects.count() == before
    records = [item for item in caplog.records if item.msg == OPERATION_LOG_WRITE_FAILED]
    assert len(records) == 1
    assert records[0].args == ("RuntimeError",)
    assert SENTINEL not in records[0].getMessage()


def test_gateway_write_failure_keeps_outer_transaction_and_response(monkeypatch):
    from django.db import transaction

    real_create = OperationLog.objects.create
    holder = {}

    def _conflict(**kwargs):
        row = {
            "username": "sp",
            "source_ip": "127.0.0.1",
            "app": "monitor",
            "action_type": "create",
            "idempotency_key": "gateway-savepoint-key",
        }
        real_create(**row)
        real_create(**row)

    def _create_app(name, team=None):
        holder["app"] = App.objects.create(name="gateway-savepoint-app", display_name="before", url="/gw-sp", is_build_in=False)
        return {"id": str(holder["app"].id), "name": name}

    monkeypatch.setattr(OperationLog.objects, "create", _conflict)
    with transaction.atomic():
        response = dispatch(
            _identity(),
            _endpoint(func=_create_app, operation_log=OperationLogSpec(action="create", summary="新建事物")),
            {"name": "web"},
            source_ip=SOURCE_IP,
        )
        assert response.status_code == 200
        assert _body(response) == {"result": True, "data": {"id": str(holder["app"].id), "name": "web"}}
        app = holder["app"]
        app.display_name = "after"
        app.save(update_fields=["display_name"])
        app.refresh_from_db()
        assert app.display_name == "after"
    assert not OperationLog.objects.filter(idempotency_key="gateway-savepoint-key").exists()


def test_invoke_passes_client_ip(monkeypatch):
    captured = {}

    def _fake_dispatch(identity, endpoint, payload, source_ip=None):
        captured["source_ip"] = source_ip
        captured["payload"] = payload
        from apps.core.openapi.envelope import ok

        return ok({"id": "1"})

    monkeypatch.setattr("apps.core.openapi.views.default_registry.find", lambda *args, **kwargs: _endpoint())
    monkeypatch.setattr("apps.core.openapi.views.dispatch", _fake_dispatch)
    request = RequestFactory().post(
        "/openapi/v1/monitor/things",
        data=b'{"name": "web"}',
        content_type="application/json",
        REMOTE_ADDR=SOURCE_IP,
    )
    response = _invoke(request, "monitor", "things", _identity())
    assert response.status_code == 200
    assert captured["payload"] == {"name": "web"}
    assert captured["source_ip"] == SOURCE_IP
