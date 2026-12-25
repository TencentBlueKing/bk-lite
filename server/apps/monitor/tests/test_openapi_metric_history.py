"""按授权实例分页的历史指标网关契约。"""

import json
from types import SimpleNamespace

import pytest
from rest_framework.test import APIClient

from apps.monitor.models import MonitorInstance, MonitorInstanceOrganization
from apps.monitor.nats import monitor
from apps.monitor.tests.test_openapi_gateway import _auth, _make_tenant, _metric, _object

pytestmark = [pytest.mark.integration, pytest.mark.django_db]
_PATH = "/openapi/v1/monitor/metrics/history"
_PARAMS = {"start": "2026-01-01T00:00:00Z", "end": "2026-01-15T00:00:00Z", "step": "2h"}


@pytest.fixture
def world(monkeypatch):
    a = _make_tenant(team_name="a", username="alice", domain="a.test")
    b = _make_tenant(team_name="b", username="bob", domain="b.test")
    obj = _object("history-object")
    metric = _metric(obj)
    for host, tenant in (("host-a", a), ("host-b", b), ("host-c", a)):
        instance = MonitorInstance.objects.create(id=host, name=host, monitor_object=obj)
        MonitorInstanceOrganization.objects.create(monitor_instance=instance, organization=tenant.team.id)
    windows = []

    def read(_self, query, start, end, step):
        windows.append((start, end, step))
        records = [
            {"metric": {"instance_id": host, "path": "/", "__name__": "secret-label"}, "values": [[start, "80"], [end, "92"]]}
            for host in ("host-a", "host-b", "outside")
        ]
        return {"status": "success", "data": {"result": records}}

    monkeypatch.setattr(monitor, "get_permission_rules", lambda user, team, *a, **kw: {"team": [{"id": team, "permission": ["View"]}]})
    monkeypatch.setattr(monitor.VictoriaMetricsAPI, "query_range", read)
    return SimpleNamespace(a=a, b=b, windows=windows, params={**_PARAMS, "monitor_obj_id": obj.pk, "metric": metric.name})


def test_history_limits_series_to_authorized_instances(world):
    for tenant, own, foreign, count in ((world.a, "host-a", "host-b", 2), (world.b, "host-b", "host-a", 1)):
        response = APIClient().get(_PATH, world.params, HTTP_X_BKLITE_ACTING_TEAM=str(world.b.team.id), **_auth(tenant.token))
        assert response.status_code == 200, response.json()
        payload = response.json()["data"]
        assert payload["count"] == count
        assert payload["page"] == 1 and payload["page_size"] == 20
        assert payload["items"][0] == {
            "instance_id": own,
            "series": [{"labels": {"path": "/"}, "points": [{"timestamp": 1767225600, "value": "80"}, {"timestamp": 1768435200, "value": "92"}]}],
        }
        assert all(key not in json.dumps(payload) for key in (foreign, "outside", "secret-label", "slope_per_day", "threshold"))
    assert world.windows == [(1767225600, 1768435200, "2h")] * 2


def test_history_pages_retain_authorized_instances_without_data(world):
    pages = []
    for page in (1, 2, 3):
        response = APIClient().get(_PATH, {**world.params, "page_size": 1, "page": page}, **_auth(world.a.token))
        assert response.status_code == 200
        data = response.json()["data"]
        assert (data["page"], data["page_size"], data["count"]) == (page, 1, 2)
        pages.append(data["items"])
    assert [item["instance_id"] for page in pages for item in page] == ["host-a", "host-c"]
    assert pages[1][0]["series"] == [] and pages[2] == []
    assert len(world.windows) == 2


@pytest.mark.parametrize("bad", [{"team": 1}, {"step": "0s"}, {"end": _PARAMS["start"]}, {"threshold": 100}, {"instance_ids": ""}])
def test_history_rejects_bad_requests_before_read(world, bad):
    response = APIClient().get(_PATH, {**world.params, **bad}, **_auth(world.a.token))
    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"
    assert not world.windows


def test_history_rejects_oversized_windows_before_read(world):
    response = APIClient().get(_PATH, {**world.params, "step": "1s"}, **_auth(world.a.token))
    assert response.status_code == 400 and "步长" in response.json()["message"]
    assert not world.windows


def test_history_never_expands_an_unknown_instance_filter(world):
    response = APIClient().get(_PATH, {**world.params, "instance_ids": "host-b"}, **_auth(world.a.token))
    assert response.status_code == 400
    assert not world.windows
    partial = APIClient().get(_PATH, {**world.params, "instance_ids": "host-a,unknown"}, **_auth(world.a.token))
    assert partial.status_code == 200
    assert partial.json()["data"]["skipped_instance_ids"] == ["unknown"]
    assert partial.json()["data"]["count"] == 1


def test_history_matches_published_contract(world):
    from jsonschema import Draft7Validator

    from apps.core.openapi.registry import default_registry
    from apps.core.openapi.schema import serializer_to_schema, success_response_schema

    path, params = "metrics/history", world.params
    endpoint = default_registry.find("monitor", path, "GET")
    request = serializer_to_schema(endpoint.serializer_class)
    assert all(field.get("description") for field in request["properties"].values())
    Draft7Validator(request).validate(request["examples"][0])
    Draft7Validator(request).validate(params)
    contract = success_response_schema(endpoint.response_serializer_class)
    response = APIClient().get(f"/openapi/v1/monitor/{path}", params, **_auth(world.a.token))
    assert response.status_code == 200
    Draft7Validator(contract).validate(response.json())
    example = contract["properties"]["data"]["examples"][0]
    Draft7Validator(contract).validate({"result": True, "data": example})


def test_retired_trend_returns_404_and_is_absent_from_catalog_and_scope(world, monkeypatch):
    from apps.core.openapi.opspilot_builtin_scope import opspilot_builtin_scope
    from apps.core.openapi.registry import default_registry

    monkeypatch.setattr("apps.core.openapi.renderer.get_external_catalog", lambda: [])
    auth = _auth(world.a.token)
    params = {key: world.params[key] for key in ("monitor_obj_id", "metric")}
    response = APIClient().get("/openapi/v1/monitor/metrics/trend", params, **auth)
    assert response.status_code == 404
    assert not world.windows
    assert default_registry.find("monitor", "metrics/trend", "GET") is None
    services = APIClient().get("/openapi/v1/_docs", **auth).json()["data"]["services"]
    paths = {ep["path"] for service in services if service["name"] == "monitor" for ep in service["endpoints"]}
    assert "monitor/metrics/history" in paths and "monitor/metrics/trend" not in paths
    scope = opspilot_builtin_scope()["endpoints"]
    assert "GET monitor/metrics/history" in scope and "GET monitor/metrics/trend" not in scope


def test_opspilot_history_uses_scoped_gateway_and_hides_points(world, monkeypatch):
    from urllib.parse import urlsplit

    from apps.core.openapi.opspilot_builtin_scope import opspilot_builtin_scope
    from apps.opspilot.metis.llm.tools import openapi_http
    from apps.opspilot.metis.llm.tools.trend_report import TrendReportStore, report_coverage
    from apps.system_mgmt.models import SystemAPIToken

    token = SystemAPIToken.generate_secret()
    SystemAPIToken.objects.create(
        system_id="report-history",
        name="report-history",
        secret_hash=SystemAPIToken.hash_secret(token),
        scope=opspilot_builtin_scope(),
        enabled=True,
        created_by="admin",
        created_by_domain="domain.com",
    )
    monkeypatch.setattr(openapi_http, "load_builtin_bearer", lambda: token)

    def send(method, url, headers, raw):
        path = urlsplit(url)
        assert method == "GET" and path.path == _PATH
        http_headers = {"HTTP_" + key.upper().replace("-", "_"): val for key, val in headers.items()}
        response = APIClient().get(f"{path.path}?{path.query}", **http_headers)
        return response.status_code, response.content.decode()

    monkeypatch.setattr(openapi_http, "send_gateway_request", send)
    for tenant, ids in ((world.a, ["host-a", "host-c"]), (world.b, ["host-b"])):
        caller = {"username": tenant.user.username, "domain": tenant.user.domain, "team_id": tenant.team.id, "include_children": False}
        cfg = {"configurable": {"caller_identity": caller, "trend_report_store": TrendReportStore("生成主机指标趋势 Word 报告")}}
        params = {"monitor_obj_id": world.params["monitor_obj_id"], "metric": world.params["metric"]}
        result = openapi_http.invoke_openapi_http("GET", "monitor/metrics/history", params, None, cfg)
        assert result["success"], result
        assert "points" not in str(result)
        assert report_coverage(cfg)["authorized_ids"] == ids
        assert report_coverage(cfg)["missing_count"] == len(ids) - 1
        chat = {"configurable": {"caller_identity": caller}}
        answer = openapi_http.invoke_openapi_http("GET", "monitor/metrics/history", params, None, chat)
        assert answer["success"] and "points" not in str(answer)
        summary = answer["data"]["body"]["data"]["data"]
        assert summary["instance_count"] == len(ids) and summary["missing_count"] == len(ids) - 1
        assert [row["instance_id"] for row in summary["rows"]] == ids[:1]
    assert len(world.windows) == 4
    assert all(end - start == 14 * 86400 and step == "2h" for start, end, step in world.windows)


def test_history_rejects_oversized_or_malformed_upstream(world, monkeypatch):
    def oversized(*args):
        record = {"metric": {"instance_id": "host-a"}, "values": [[1, "1"]] * 5}
        return {"status": "success", "data": {"result": [record]}}

    monkeypatch.setattr(monitor.VictoriaMetricsAPI, "query_range", oversized)
    monkeypatch.setattr(monitor.Metrics, "RANGE_QUERY_MAX_TOTAL_POINTS", 4)
    params = {**world.params, "end": "2026-01-01T02:00:00Z"}
    response = APIClient().get(_PATH, params, **_auth(world.a.token))
    assert response.status_code == 400 and "预算" in response.json()["message"]

    def malformed(*args):
        raise ValueError("private upstream payload")

    monkeypatch.setattr(monitor.VictoriaMetricsAPI, "query_range", malformed)
    response = APIClient().get(_PATH, params, **_auth(world.a.token))
    assert response.status_code == 400 and response.json()["message"] == "指标历史查询失败"
