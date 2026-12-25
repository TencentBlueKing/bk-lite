"""在真实网关测试中核对成功响应。仅由 OpenAPI CI 显式加载。"""

import json
from pathlib import Path

import pytest

from scripts.check_openapi import response_errors

_verified = set()
_passed = set()


def pytest_runtest_logreport(report):
    if report.when == "call" and report.passed:
        # 参数化用例的登记指向测试函数，任一参数失败仍由 pytest 阻断。
        _passed.add(report.nodeid.partition("[")[0])


def assert_response_contract(key, data):
    from django.http import JsonResponse

    from apps.core.openapi.registry import default_registry
    from apps.core.openapi.schema import success_response_schema

    method, path = key.split(" ", 1)
    service, sub_path = path.split("/", 1)
    endpoint = default_registry.find(service, sub_path, method)
    body = json.loads(JsonResponse({"result": True, "data": data}).content)
    errors = response_errors(success_response_schema(endpoint.response_serializer_class), body)
    if errors:
        pytest.fail(f"{key}: " + ", ".join(errors), pytrace=False)
    _verified.add(key)


def pytest_addoption(parser):
    parser.addoption("--openapi-changed", required=True, help="check_openapi.py --changed 生成的接口清单")


@pytest.fixture(scope="session", autouse=True)
def verify_wire_contract(request):
    from apps.core.openapi import views
    from apps.core.openapi.schema import success_response_schema
    from apps.core.openapi.tests.tenant_coverage import TENANT_ISOLATION_COVERAGE
    from apps.core.openapi.token_scope import endpoint_key

    selected = set(json.loads(Path(request.config.getoption("--openapi-changed")).read_text(encoding="utf-8")))
    dispatch = views.dispatch
    violations = set()
    _verified.clear()
    _passed.clear()

    def validate(identity, endpoint, payload, **kwargs):
        response = dispatch(identity, endpoint, payload, **kwargs)
        key = endpoint_key(endpoint.method, endpoint.path)
        if key in selected and response.status_code == 200:
            _verified.add(key)
            schema = success_response_schema(endpoint.response_serializer_class)
            for error in response_errors(schema, json.loads(response.content), payload):
                violations.add(f"{key} {error}")
        return response

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(views, "dispatch", validate)
        yield
    for key in selected - _verified:
        violations.add(f"{key} 没有成功响应验证")
    for key in selected:
        for ref in TENANT_ISOLATION_COVERAGE.get(key, []):
            module, _, test = ref.partition("::")
            node = module.replace(".", "/") + ".py::" + test
            if node not in _passed:
                violations.add(f"{key} 已登记的租户用例未执行通过 {ref}")
    if violations:
        pytest.fail("\n".join(sorted(violations)), pytrace=False)
