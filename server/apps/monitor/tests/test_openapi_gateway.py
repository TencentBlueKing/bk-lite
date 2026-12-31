"""统一 OpenAPI 网关：监控只读目录双租户契约。"""

import json
import uuid
from types import SimpleNamespace

import pytest
from django.core.cache import cache
from django.test import override_settings
from jsonschema import Draft7Validator
from rest_framework.test import APIClient

from apps.base.models import User, UserAPISecret
from apps.monitor.models import (
    Metric,
    MetricGroup,
    MonitorInstance,
    MonitorInstanceOrganization,
    MonitorObject,
    MonitorPlugin,
    MonitorPluginUITemplate,
    MonitorPolicy,
    PolicyGroup,
    PolicyOrganization,
)
from apps.monitor.openapi_serializers import MonitorObjectQuerySerializer
from apps.monitor.services.manual_collect import ManualCollectService
from apps.monitor.services.metrics import Metrics
from apps.monitor.services.monitor_instance_removal import MonitorInstanceRemovalService
from apps.monitor.services.node_mgmt import InstanceConfigService
from apps.monitor.utils.victoriametrics_api import VictoriaMetricsAPI
from apps.node_mgmt.models import CloudRegion, Node, NodeOrganization
from apps.system_mgmt.models import Group, Menu, Role
from apps.system_mgmt.models import User as SystemUser
from apps.system_mgmt.models.operation_log import OperationLog

pytestmark = [pytest.mark.integration, pytest.mark.django_db]

_LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "monitor-openapi-policy-confirm",
    }
}


@pytest.fixture(autouse=True)
def policy_confirm_cache():
    with override_settings(CACHES=_LOCMEM):
        cache.clear()
        yield
        cache.clear()


OBJECTS_URL = "/openapi/v1/monitor/objects"
INSTANCES_URL = "/openapi/v1/monitor/instances"
POLICIES_URL = "/openapi/v1/monitor/policies"
METRICS_URL = "/openapi/v1/monitor/metrics"
INSTANT_URL = "/openapi/v1/monitor/metrics/instant"
RANGE_URL = "/openapi/v1/monitor/metrics/range"
INSTANT_BY_NAME_URL = "/openapi/v1/monitor/metrics/instant-by-name"
RANGE_BY_NAME_URL = "/openapi/v1/monitor/metrics/range-by-name"
PLUGINS_URL = "/openapi/v1/monitor/plugins"
PLUGIN_FORM_URL = "/openapi/v1/monitor/plugins/form"
POLICY_GROUPS_URL = "/openapi/v1/monitor/policy-groups"
INTEGRATIONS_URL = "/openapi/v1/monitor/integrations"
CLUSTER_URL = "/openapi/v1/monitor/cluster-collectors"
CLUSTER_COMMAND_URL = "/openapi/v1/monitor/cluster-collectors/install-command"
CLUSTER_STATUS_URL = "/openapi/v1/monitor/cluster-collectors/status"
STANDALONE_LIST_URL = "/openapi/v1/monitor/standalone-policies"
STANDALONE_DETAIL_URL = "/openapi/v1/monitor/standalone-policies/detail"
POLICY_SEARCH_URL = "/openapi/v1/monitor/policies/search"
CONDITION_METRICS_URL = "/openapi/v1/monitor/condition-metrics"
PREVIEW_CREATE_URL = "/openapi/v1/monitor/standalone-policies/preview-create"
APPLY_CREATE_URL = "/openapi/v1/monitor/standalone-policies/apply-create"
PREVIEW_UPDATE_URL = "/openapi/v1/monitor/standalone-policies/preview-update"
APPLY_UPDATE_URL = "/openapi/v1/monitor/standalone-policies/apply-update"
PREVIEW_DELETE_URL = "/openapi/v1/monitor/standalone-policies/preview-delete"
APPLY_DELETE_URL = "/openapi/v1/monitor/standalone-policies/apply-delete"
QUERY_SENTINEL = "SENTINEL_PROMQL_SHOULD_NOT_LEAK"


def _auth(token):
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


def _assert_gateway_log(action, summary):
    rows = list(OperationLog.objects.all())
    assert len(rows) == 1, [(row.summary, row.action_type) for row in rows]
    row = rows[0]
    assert row.app == "monitor"
    assert row.action_type == action
    assert row.summary == summary
    assert row.outcome == OperationLog.OUTCOME_SUCCESS
    assert row.detail["entry"] == "openapi"
    return row


def _assert_no_log():
    assert OperationLog.objects.count() == 0


def _grant(system_user, app, names):
    menu_ids = []
    for name in names:
        menu, _ = Menu.objects.get_or_create(
            name=name,
            app=app,
            defaults={"display_name": name, "url": "", "menu_type": "button"},
        )
        menu_ids.append(menu.id)
    role, _ = Role.objects.update_or_create(
        name=f"openapi-{app}-reader",
        app=app,
        defaults={"menu_list": menu_ids},
    )
    system_user.role_list = [role.id]
    system_user.save(update_fields=["role_list"])


def _make_tenant(*, team_name, username, domain, grant=True):
    team = Group.objects.create(name=f"{team_name}-{uuid.uuid4().hex[:8]}")
    user = User.objects.create(username=f"{username}-{uuid.uuid4().hex[:8]}", domain=domain)
    system_user = SystemUser.objects.create(username=user.username, domain=user.domain, group_list=[team.id])
    if grant:
        _grant(
            system_user,
            "monitor",
            [
                "object-View",
                "asset-View",
                "strategy_list-View",
                "strategy_list-Add",
                "strategy_list-Edit",
                "strategy_list-Delete",
                "view_list-View",
                "integration_list-View",
                "integration_configure-View",
                "integration_configure-Add",
                "asset-Delete",
            ],
        )
    token = UserAPISecret.generate_api_secret()
    UserAPISecret.objects.create(
        username=user.username,
        domain=user.domain,
        api_secret=UserAPISecret.hash_api_secret(token),
        team=team.id,
    )
    return SimpleNamespace(team=team, user=user, token=token)


@pytest.fixture
def tenants():
    return SimpleNamespace(
        a=_make_tenant(team_name="mon-gw-a", username="mon-gw-a", domain="a.test.com"),
        b=_make_tenant(team_name="mon-gw-b", username="mon-gw-b", domain="b.test.com"),
    )


def _object(name, visible=True):
    return MonitorObject.objects.create(name=name, display_name=name, is_visible=visible)


def test_object_schema_documents_page_bounds():
    fields = MonitorObjectQuerySerializer().fields
    assert fields["page"].min_value == 1
    assert fields["page"].default == 1
    assert fields["page_size"].min_value == 1
    assert fields["page_size"].default == 20
    assert "team" not in fields


def test_api_tenant_can_list_visible_objects(tenants):
    visible = _object(f"host-{uuid.uuid4().hex[:6]}")
    hidden = _object(f"hidden-{uuid.uuid4().hex[:6]}", visible=False)

    response = APIClient().get(OBJECTS_URL, **_auth(tenants.a.token))

    assert response.status_code == 200, response.json()
    ids = {item["id"] for item in response.json()["data"]["items"]}
    assert visible.id in ids
    assert hidden.id not in ids
    _assert_no_log()


def test_other_tenant_sees_the_same_visible_objects(tenants):
    visible = _object(f"shared-{uuid.uuid4().hex[:6]}")

    response = APIClient().get(OBJECTS_URL, **_auth(tenants.b.token))

    assert response.status_code == 200, response.json()
    ids = {item["id"] for item in response.json()["data"]["items"]}
    assert visible.id in ids


def test_objects_forged_team_is_rejected(tenants):
    response = APIClient().get(OBJECTS_URL, {"team": str(tenants.b.team.id)}, **_auth(tenants.a.token))

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_catalog_order_matches_gateway_even_when_names_and_ids_disagree(tenants):
    prefix = uuid.uuid4().hex[:8]
    for suffix, rank in (("a", 8), ("c", 2), ("b", 2)):
        MonitorObject.objects.create(name=prefix + suffix, display_name=suffix, order=rank, is_visible=True)
    response = APIClient().get(OBJECTS_URL, {"keyword": prefix}, **_auth(tenants.a.token))
    assert response.status_code == 200, response.json()
    assert [row["display_name"] for row in response.json()["data"]["items"]] == ["c", "b", "a"]

    catalog = APIClient().get("/openapi/v1/system-mgmt/openapi-catalog", **_auth(tenants.a.token))
    summaries = {row["path"]: row["summary"] for row in catalog.json()["data"]["endpoints"] if row["method"] == "GET"}
    assert "order" in summaries["monitor/objects"] and "id" in summaries["monitor/objects"] and "升序" in summaries["monitor/objects"]
    assert "sort_order" in summaries["monitor/metrics"] and "采样" in summaries["monitor/metrics"]
    assert "only_with_data" in summaries["monitor/instances/metrics"] and "count" in summaries["monitor/instances/metrics"]


def test_builtin_catalog_describes_sampling_interval_and_instance_policy_id(tenants):
    response = APIClient().get("/openapi/v1/system-mgmt/openapi-catalog", **_auth(tenants.a.token))
    assert response.status_code == 200, response.json()
    endpoints = {row["path"]: row for row in response.json()["data"]["endpoints"] if row["method"] == "GET"}
    summary = endpoints["monitor/instances"]["summary"]
    assert "interval_seconds" in summary and "采集周期" in summary and "秒" in summary
    policy = endpoints["monitor/policy-admin/instance-policy"]
    description = policy["request_schema"]["properties"]["instance_id"]["description"]
    assert "monitor/instances" in description and "items[].id" in description and "name" in description


def test_api_tenant_can_list_own_instances(tenants):
    obj = _object(f"obj-{uuid.uuid4().hex[:6]}")
    own = MonitorInstance.objects.create(id=f"inst-a-{uuid.uuid4().hex[:6]}", name="own", monitor_object=obj, interval=47)
    MonitorInstanceOrganization.objects.create(monitor_instance=own, organization=tenants.a.team.id)
    other = MonitorInstance.objects.create(id=f"inst-b-{uuid.uuid4().hex[:6]}", name="other", monitor_object=obj, interval=120)
    MonitorInstanceOrganization.objects.create(monitor_instance=other, organization=tenants.b.team.id)
    unassigned = MonitorInstance.objects.create(id=f"inst-u-{uuid.uuid4().hex[:6]}", name="none", monitor_object=obj)
    deleted = MonitorInstance.objects.create(
        id=f"inst-d-{uuid.uuid4().hex[:6]}",
        name="deleted",
        monitor_object=obj,
        is_deleted=True,
    )
    MonitorInstanceOrganization.objects.create(monitor_instance=deleted, organization=tenants.a.team.id)

    response = APIClient().get(INSTANCES_URL, **_auth(tenants.a.token))

    assert response.status_code == 200, response.json()
    ids = {item["id"] for item in response.json()["data"]["items"]}
    assert own.id in ids
    assert other.id not in ids
    assert unassigned.id not in ids
    assert deleted.id not in ids
    assert next(item for item in response.json()["data"]["items"] if item["id"] == own.id)["interval_seconds"] == 47

    response_b = APIClient().get(INSTANCES_URL, {"monitor_object_id": obj.id}, **_auth(tenants.b.token))
    assert response_b.status_code == 200, response_b.json()
    data_b = response_b.json()["data"]
    assert data_b["count"] == 1
    assert [(item["id"], item["interval_seconds"]) for item in data_b["items"]] == [(other.id, 120)]


def test_api_tenant_cannot_list_other_org_instances(tenants):
    obj = _object(f"obj-{uuid.uuid4().hex[:6]}")
    other = MonitorInstance.objects.create(id=f"inst-x-{uuid.uuid4().hex[:6]}", name="hidden", monitor_object=obj)
    MonitorInstanceOrganization.objects.create(monitor_instance=other, organization=tenants.a.team.id)

    response = APIClient().get(INSTANCES_URL, **_auth(tenants.b.token))

    assert response.status_code == 200, response.json()
    ids = {item["id"] for item in response.json()["data"]["items"]}
    assert other.id not in ids


def test_instances_count_by_object_uses_filtered_tenant_not_page(tenants):
    prefix = uuid.uuid4().hex
    visible = _object(f"visible-{prefix}")
    hidden = _object(f"hidden-{prefix}", visible=False)
    for i, obj in enumerate([visible, visible, hidden, visible, visible]):
        name = f"{prefix}-{i}" if i != 4 else "unrelated"
        instance = MonitorInstance.objects.create(id=f"{prefix}-{i}", name=name, monitor_object=obj)
        MonitorInstanceOrganization.objects.create(monitor_instance=instance, organization=(tenants.b if i == 3 else tenants.a).team.id)

    def query(tenant, **extra):
        params = {"keyword": prefix, "page_size": 1, **extra}
        return APIClient().get(INSTANCES_URL, params, **_auth(tenant.token)).json()["data"]

    result = query(tenants.a, page=2)
    assert result["count"] == 3 and len(result["items"]) == 1
    assert result["by_monitor_object"] == [
        {"monitor_object_id": visible.id, "monitor_object_name": visible.name, "count": 2},
        {"monitor_object_id": hidden.id, "monitor_object_name": None, "count": 1},
    ]
    assert query(tenants.a, monitor_object_id=visible.id)["count"] == 2
    assert query(tenants.b)["by_monitor_object"] == [{"monitor_object_id": visible.id, "monitor_object_name": visible.name, "count": 1}]
    assert query(tenants.b, monitor_object_id=hidden.id)["by_monitor_object"] == []


def test_instances_forged_team_is_rejected(tenants):
    response = APIClient().get(INSTANCES_URL, {"team": str(tenants.b.team.id)}, **_auth(tenants.a.token))

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_api_tenant_can_list_own_policies(tenants):
    obj = _object(f"obj-{uuid.uuid4().hex[:6]}")
    own = MonitorPolicy.objects.create(name="own-policy", monitor_object=obj, algorithm="avg")
    PolicyOrganization.objects.create(policy=own, organization=tenants.a.team.id)
    other = MonitorPolicy.objects.create(name="other-policy", monitor_object=obj, algorithm="avg")
    PolicyOrganization.objects.create(policy=other, organization=tenants.b.team.id)
    unassigned = MonitorPolicy.objects.create(name="loose-policy", monitor_object=obj, algorithm="avg")

    response = APIClient().get(POLICIES_URL, **_auth(tenants.a.token))

    assert response.status_code == 200, response.json()
    ids = {item["id"] for item in response.json()["data"]["items"]}
    assert own.id in ids
    assert other.id not in ids
    assert unassigned.id not in ids


def test_api_tenant_cannot_list_other_org_policies(tenants):
    obj = _object(f"obj-{uuid.uuid4().hex[:6]}")
    other = MonitorPolicy.objects.create(name="hidden-policy", monitor_object=obj, algorithm="avg")
    PolicyOrganization.objects.create(policy=other, organization=tenants.a.team.id)

    response = APIClient().get(POLICIES_URL, **_auth(tenants.b.token))

    assert response.status_code == 200, response.json()
    ids = {item["id"] for item in response.json()["data"]["items"]}
    assert other.id not in ids


def test_policies_forged_team_is_rejected(tenants):
    response = APIClient().get(POLICIES_URL, {"team": str(tenants.b.team.id)}, **_auth(tenants.a.token))

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def _metric(obj):
    group = MetricGroup.objects.create(monitor_object=obj, name=f"group-{uuid.uuid4().hex[:6]}")
    return Metric.objects.create(
        monitor_object=obj,
        metric_group=group,
        name="cpu_usage",
        display_name="CPU",
        unit="%",
        query="cpu_usage{__$labels__}",
        instance_id_keys=["instance_id"],
        dimensions=[{"name": "instance_id"}],
    )


def test_api_tenant_can_list_metrics_without_query(tenants):
    obj = _object(f"obj-{uuid.uuid4().hex[:6]}")
    metric = _metric(obj)
    hidden = _object(f"hidden-{uuid.uuid4().hex[:6]}", visible=False)
    _metric(hidden)

    response = APIClient().get(METRICS_URL, {"monitor_object_id": obj.id}, **_auth(tenants.a.token))

    assert response.status_code == 200, response.json()
    items = response.json()["data"]["items"]
    assert [item["id"] for item in items] == [metric.id]
    assert "query" not in items[0]
    assert items[0]["dimensions"] == ["instance_id"]


def test_hidden_object_metrics_are_rejected(tenants):
    hidden = _object(f"hidden-{uuid.uuid4().hex[:6]}", visible=False)

    response = APIClient().get(METRICS_URL, {"monitor_object_id": hidden.id}, **_auth(tenants.a.token))

    assert response.status_code == 400
    assert response.json()["message"] == "监控对象不存在"


def test_api_tenant_can_query_own_metric_instant(tenants, monkeypatch):
    obj = _object(f"obj-{uuid.uuid4().hex[:6]}")
    metric = _metric(obj)
    instance = MonitorInstance.objects.create(id=f"inst-{uuid.uuid4().hex[:6]}", name="own", monitor_object=obj)
    MonitorInstanceOrganization.objects.create(monitor_instance=instance, organization=tenants.a.team.id)
    monkeypatch.setattr(
        Metrics,
        "get_metrics",
        lambda query, time=None: {
            "status": "success",
            "data": {"result": [{"metric": {"instance_id": "own", "__name__": "cpu_usage"}, "value": [1, "12"]}]},
        },
    )

    response = APIClient().get(
        INSTANT_URL,
        {"instance_id": instance.id, "metric_id": metric.id},
        **_auth(tenants.a.token),
    )

    assert response.status_code == 200, response.json()
    data = response.json()["data"]
    assert data["series"] == [{"labels": {"instance_id": "own"}, "point": {"timestamp": 1, "value": "12"}}]
    assert "query" not in data


def test_api_tenant_cannot_query_other_org_metric(tenants, monkeypatch):
    obj = _object(f"obj-{uuid.uuid4().hex[:6]}")
    metric = _metric(obj)
    instance = MonitorInstance.objects.create(id=f"inst-{uuid.uuid4().hex[:6]}", name="other", monitor_object=obj)
    MonitorInstanceOrganization.objects.create(monitor_instance=instance, organization=tenants.a.team.id)
    monkeypatch.setattr(Metrics, "get_metrics", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("queried")))

    response = APIClient().get(
        INSTANT_URL,
        {"instance_id": instance.id, "metric_id": metric.id},
        **_auth(tenants.b.token),
    )

    assert response.status_code == 400
    assert response.json()["message"] == "监控实例不存在"


def test_metric_query_rejects_raw_query(tenants):
    response = APIClient().get(INSTANT_URL, {"instance_id": "x", "metric_id": 1, "query": "up"}, **_auth(tenants.a.token))

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_metric_range_batch_is_scoped_bounded_and_matches_documentation(tenants, monkeypatch):
    monkeypatch.setattr("apps.core.openapi.renderer.get_external_catalog", list)
    obj = _object("host-range")
    metric = _metric(obj)
    for tenant, name in [(tenants.a, "nodeA"), (tenants.b, "nodeB")]:
        instance = MonitorInstance.objects.create(id=name, name=name, monitor_object=obj)
        MonitorInstanceOrganization.objects.create(monitor_instance=instance, organization=tenant.team.id)
    calls = []

    def read_range(query, start, end, step, card_budget):
        calls.append((query, start, end, step, card_budget))
        return {
            "status": "success",
            "data": {"result": [{"metric": {"device": "sda", "__name__": "cpu"}, "values": [[start / 1000, "2"], [end / 1000, None]]}]},
        }

    monkeypatch.setattr(Metrics, "get_metrics_range", read_range)
    client = APIClient()
    auth = _auth(tenants.a.token)
    catalog = client.get("/openapi/v1/_docs", **auth).json()["data"]["services"]
    schemas = {"/openapi/v1/" + e["path"]: e["response_schema"] for module in catalog if module["name"] == "monitor" for e in module["endpoints"]}
    window = {"start": "2026-01-01T00:00:00Z", "end": "2026-01-01T01:00:00Z"}
    query = {**window, "metric_id": metric.id}
    for tenant, index in [(tenants.a, 0), (tenants.b, 1)]:
        response = client.get(RANGE_URL, {**query, "instance_ids": "nodeA,nodeB"}, **_auth(tenant.token))
        assert response.status_code == 200, response.json()
        items = response.json()["data"]["items"]
        assert [row["instance_id"] for row in items] == ["nodeA", "nodeB"]
        assert items[1 - index]["result"] is False and items[1 - index]["message"] == "监控实例不存在"
        assert "series" not in items[1 - index]
        assert items[index]["series"][0]["labels"] == {"device": "sda"}
        assert items[index]["series"][0]["points"][1]["value"] is None
        Draft7Validator(schemas[RANGE_URL]).validate(response.json())
    assert len(calls) == 2
    assert "nodeA" in calls[0][0] and "nodeB" in calls[1][0]
    assert calls[0][3:] == ("5m", True)
    for url, params in [
        (RANGE_URL, {**query, "instance_id": "nodeA"}),
        (RANGE_BY_NAME_URL, {**window, "instance_name": "nodeA", "metric_name": metric.name}),
    ]:
        response = client.get(url, params, **auth)
        assert response.status_code == 200
        assert response.json()["data"]["instance_id"] == "nodeA"
        Draft7Validator(schemas[url]).validate(response.json())
    for params in [
        {"instance_ids": "nodeA,nodeB", "instance_id": "nodeA"},
        {"instance_ids": ",".join(["nodeA"] * 6)},
        {"instance_ids": "nodeA", "step": "invalid"},
        {"instance_ids": "nodeA", "end": "2026-01-01T07:00:00Z"},
        {},
    ]:
        response = client.get(RANGE_URL, {**query, **params}, **auth)
        assert response.status_code == 400, response.json()
    assert len(calls) == 4


def test_api_tenant_cannot_query_other_org_metric_range(tenants, monkeypatch):
    obj = _object(f"obj-{uuid.uuid4().hex[:6]}")
    metric = _metric(obj)
    instance = MonitorInstance.objects.create(id=f"inst-{uuid.uuid4().hex[:6]}", name="other", monitor_object=obj)
    MonitorInstanceOrganization.objects.create(monitor_instance=instance, organization=tenants.a.team.id)
    monkeypatch.setattr(
        Metrics,
        "get_metrics_range",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("queried")),
    )

    response = APIClient().get(
        RANGE_URL,
        {
            "instance_id": instance.id,
            "metric_id": metric.id,
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-01T01:00:00Z",
        },
        **_auth(tenants.b.token),
    )

    assert response.status_code == 400
    assert response.json()["message"] == "监控实例不存在"


def test_api_tenant_can_query_own_metric_instant_by_name(tenants, monkeypatch):
    obj = _object(f"obj-{uuid.uuid4().hex[:6]}")
    _metric(obj)
    instance = MonitorInstance.objects.create(id=f"inst-{uuid.uuid4().hex[:6]}", name="own-host", monitor_object=obj)
    MonitorInstanceOrganization.objects.create(monitor_instance=instance, organization=tenants.a.team.id)
    monkeypatch.setattr(
        Metrics,
        "get_metrics",
        lambda query, time=None: {
            "status": "success",
            "data": {"result": [{"metric": {"instance_id": "own-host", "__name__": "cpu_usage"}, "value": [1, "12"]}]},
        },
    )

    response = APIClient().get(
        INSTANT_BY_NAME_URL,
        {"instance_name": "own-host", "metric_name": "cpu_usage"},
        **_auth(tenants.a.token),
    )

    assert response.status_code == 200, response.json()
    data = response.json()["data"]
    assert data["series"] == [{"labels": {"instance_id": "own-host"}, "point": {"timestamp": 1, "value": "12"}}]
    assert data["instance_name"] == "own-host"
    assert data["metric_name"] == "cpu_usage"
    assert data["object_name"] == obj.name
    assert "query" not in data


def test_api_tenant_cannot_query_other_org_metric_by_name(tenants, monkeypatch):
    obj = _object(f"obj-{uuid.uuid4().hex[:6]}")
    _metric(obj)
    instance = MonitorInstance.objects.create(id=f"inst-{uuid.uuid4().hex[:6]}", name="other-host", monitor_object=obj)
    MonitorInstanceOrganization.objects.create(monitor_instance=instance, organization=tenants.a.team.id)
    monkeypatch.setattr(Metrics, "get_metrics", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("queried")))

    response = APIClient().get(
        INSTANT_BY_NAME_URL,
        {"instance_name": "other-host", "metric_name": "cpu_usage"},
        **_auth(tenants.b.token),
    )

    assert response.status_code == 400
    assert response.json()["message"] == "监控实例不存在"


def test_metric_by_name_rejects_raw_query(tenants):
    response = APIClient().get(
        INSTANT_BY_NAME_URL,
        {"instance_name": "x", "metric_name": "cpu_usage", "query": "up"},
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_api_tenant_cannot_query_other_org_metric_range_by_name(tenants, monkeypatch):
    obj = _object(f"obj-{uuid.uuid4().hex[:6]}")
    _metric(obj)
    instance = MonitorInstance.objects.create(id=f"inst-{uuid.uuid4().hex[:6]}", name="other-host", monitor_object=obj)
    MonitorInstanceOrganization.objects.create(monitor_instance=instance, organization=tenants.a.team.id)
    monkeypatch.setattr(
        Metrics,
        "get_metrics_range",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("queried")),
    )

    response = APIClient().get(
        RANGE_BY_NAME_URL,
        {
            "instance_name": "other-host",
            "metric_name": "cpu_usage",
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-01T01:00:00Z",
        },
        **_auth(tenants.b.token),
    )

    assert response.status_code == 400
    assert response.json()["message"] == "监控实例不存在"


def test_metric_range_by_name_rejects_window_over_six_hours(tenants):
    response = APIClient().get(
        RANGE_BY_NAME_URL,
        {
            "instance_name": "x",
            "metric_name": "cpu_usage",
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-01T07:00:00Z",
        },
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["message"] == "查询时间范围不能超过 6 小时"


def test_metric_range_rejects_window_over_six_hours(tenants):
    response = APIClient().get(
        RANGE_URL,
        {
            "instance_id": "x",
            "metric_id": 1,
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-01T07:00:00Z",
        },
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["message"] == "查询时间范围不能超过 6 小时"


def test_missing_permission_is_denied():
    tenant = _make_tenant(team_name="mon-gw-none", username="mon-gw-none", domain="none.test.com", grant=False)

    response = APIClient().get(OBJECTS_URL, **_auth(tenant.token))

    assert response.status_code == 403
    assert response.json()["code"] == "PERM_MISSING"


def _plugin(obj, name="host"):
    plugin = MonitorPlugin.objects.create(name=f"{name}-{uuid.uuid4().hex[:6]}", display_name=name, collector="telegraf", collect_type="exec")
    plugin.monitor_object.add(obj)
    MonitorPluginUITemplate.objects.create(plugin=plugin, content={"fields": ["interval"]})
    return plugin


def _node(organization):
    region = CloudRegion.objects.create(name=f"region-{uuid.uuid4().hex[:6]}")
    node = Node.objects.create(
        id=f"node-{uuid.uuid4().hex[:8]}",
        name="node",
        ip="10.0.0.8",
        operating_system="linux",
        collector_configuration_directory="/tmp",
        cloud_region=region,
    )
    NodeOrganization.objects.create(node=node, organization=organization)
    return node


def test_api_tenant_can_list_plugins_and_form(tenants):
    obj = _object("host")
    plugin = _plugin(obj)

    listed = APIClient().get(PLUGINS_URL, {"monitor_object_id": obj.id}, **_auth(tenants.a.token))
    form = APIClient().get(PLUGIN_FORM_URL, {"plugin_id": plugin.id}, **_auth(tenants.a.token))

    assert listed.status_code == 200, listed.json()
    assert plugin.id in {item["id"] for item in listed.json()["data"]["items"]}
    assert "status_query" not in listed.json()["data"]["items"][0]
    assert form.status_code == 200, form.json()
    assert form.json()["data"]["form"] == {"fields": ["interval"]}


def test_hidden_object_plugins_are_rejected(tenants):
    hidden = _object("hidden", visible=False)

    response = APIClient().get(PLUGINS_URL, {"monitor_object_id": hidden.id}, **_auth(tenants.a.token))

    assert response.status_code == 400
    assert response.json()["message"] == "监控对象不存在"


def test_api_tenant_can_list_own_policy_groups(tenants):
    obj = _object("host")
    own = PolicyGroup.objects.create(organization=tenants.a.team.id, monitor_object=obj, name="own-group")
    PolicyGroup.objects.create(organization=tenants.b.team.id, monitor_object=obj, name="other-group")

    response = APIClient().get(POLICY_GROUPS_URL, {"monitor_object_id": obj.id}, **_auth(tenants.a.token))

    assert response.status_code == 200, response.json()
    ids = {item["id"] for item in response.json()["data"]["items"]}
    assert ids == {own.id}


def test_policy_groups_forged_team_is_rejected(tenants):
    obj = _object("host")

    response = APIClient().get(
        POLICY_GROUPS_URL,
        {"monitor_object_id": obj.id, "team": str(tenants.b.team.id)},
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_api_tenant_can_save_integration_for_own_node(tenants, monkeypatch):
    obj = _object("host")
    plugin = _plugin(obj)
    node = _node(tenants.a.team.id)
    seen = {}

    def _create(data, actor_context=None):
        seen["data"] = data
        seen["actor"] = actor_context
        for item in data.get("configs") or []:
            if isinstance(item, dict):
                item.pop("credential_source", None)
                item.pop("vault_credential_id", None)
                item.pop("vault_variant", None)
                item.pop("inline_fields", None)
        return ["inst-1"]

    monkeypatch.setattr(InstanceConfigService, "create_monitor_instance_by_node_mgmt", staticmethod(_create))
    response = APIClient().post(
        INTEGRATIONS_URL,
        {
            "monitor_object_id": obj.id,
            "monitor_plugin_id": plugin.id,
            "instances": [{"instance_name": "web", "node_ids": [node.id]}],
            "policy_group": {"join": False},
            "credential": {"id": 99, "password": "gateway-cred-sentinel-9f3a"},
            "configs": [
                {
                    "type": "snmp",
                    "credential_source": "vault",
                    "vault_credential_id": "cred-7",
                    "vault_variant": "v2",
                    "inline_fields": {"password": "gateway-cred-sentinel-9f3a"},
                }
            ],
        },
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 200, response.json()
    assert response.json()["data"]["instance_ids"] == ["inst-1"]
    assert seen["actor"]["data_team_ids"] == [tenants.a.team.id]
    assert seen["data"]["instances"][0]["node_ids"] == [node.id]
    assert seen["data"]["configs"][0]["type"] == "snmp"
    assert "vault_credential_id" not in seen["data"]["configs"][0]
    row = _assert_gateway_log("create", "创建监控接入")
    rendered = json.dumps(row.detail, ensure_ascii=False)
    assert "gateway-cred-sentinel-9f3a" not in row.summary
    assert "gateway-cred-sentinel-9f3a" not in rendered
    assert row.detail["credential_id"] == "cred-7"
    assert "configs" not in row.detail
    assert "inline_fields" not in row.detail


def test_integration_inline_credential_is_not_logged(tenants, monkeypatch):
    obj = _object("host")
    plugin = _plugin(obj)
    node = _node(tenants.a.team.id)

    monkeypatch.setattr(
        InstanceConfigService,
        "create_monitor_instance_by_node_mgmt",
        staticmethod(lambda data, actor_context=None: ["inst-inline"]),
    )
    response = APIClient().post(
        INTEGRATIONS_URL,
        {
            "monitor_object_id": obj.id,
            "monitor_plugin_id": plugin.id,
            "instances": [{"instance_name": "web", "node_ids": [node.id]}],
            "policy_group": {"join": False},
            "configs": [{"credential_source": "inline", "inline_fields": {"password": "gateway-cred-sentinel-9f3a"}}],
        },
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 200, response.json()
    assert response.json()["data"]["instance_ids"] == ["inst-inline"]
    row = _assert_gateway_log("create", "创建监控接入")
    rendered = json.dumps(row.detail, ensure_ascii=False)
    assert "credential_id" not in row.detail
    assert "inline_fields" not in row.detail
    assert "gateway-cred-sentinel-9f3a" not in row.summary
    assert "gateway-cred-sentinel-9f3a" not in rendered


@pytest.mark.parametrize("missing_provider", [False, True])
def test_api_tenant_cannot_save_integration_for_other_org_node(tenants, monkeypatch, missing_provider):
    obj = _object("host")
    plugin = _plugin(obj)
    node = _node(tenants.a.team.id if missing_provider else tenants.b.team.id)
    if missing_provider:
        from django.apps import apps

        installed = apps.is_installed
        monkeypatch.setattr(apps, "is_installed", lambda name: name != "apps.node_mgmt" and installed(name))
    called = {"value": False}

    def _create(data, actor_context=None):
        called["value"] = True
        return []

    monkeypatch.setattr(InstanceConfigService, "create_monitor_instance_by_node_mgmt", staticmethod(_create))
    response = APIClient().post(
        INTEGRATIONS_URL,
        {
            "monitor_object_id": obj.id,
            "monitor_plugin_id": plugin.id,
            "instances": [{"instance_name": "web", "node_ids": [node.id]}],
        },
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["message"] == "节点不存在"
    assert called["value"] is False
    _assert_no_log()


def test_api_tenant_can_delete_own_integration(tenants, monkeypatch):
    obj = _object("host")
    own = MonitorInstance.objects.create(id=f"inst-del-{uuid.uuid4().hex[:6]}", name="own", monitor_object=obj)
    MonitorInstanceOrganization.objects.create(monitor_instance=own, organization=tenants.a.team.id)
    seen = {}
    original = MonitorInstanceRemovalService.remove

    def _remove(instance_ids, **kwargs):
        seen["ids"] = list(instance_ids)
        seen["kwargs"] = kwargs
        return original(instance_ids, **kwargs)

    monkeypatch.setattr(MonitorInstanceRemovalService, "remove", _remove)
    response = APIClient().delete(
        INTEGRATIONS_URL,
        {"instance_ids": [own.id]},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 200, response.json()
    assert response.json()["data"]["instance_ids"] == [own.id]
    assert seen["ids"] == [own.id]
    assert seen["kwargs"]["operator"] == tenants.a.user.username
    assert seen["kwargs"]["reason"] == "manual_instance_deleted"
    assert not MonitorInstance.objects.filter(id=own.id).exists()
    _assert_gateway_log("delete", "删除监控实例")


def test_api_tenant_cannot_delete_other_org_integration(tenants, monkeypatch):
    obj = _object("host")
    other = MonitorInstance.objects.create(id=f"inst-other-{uuid.uuid4().hex[:6]}", name="other", monitor_object=obj)
    MonitorInstanceOrganization.objects.create(monitor_instance=other, organization=tenants.b.team.id)
    called = {"value": False}

    def _remove(*args, **kwargs):
        called["value"] = True

    monkeypatch.setattr(MonitorInstanceRemovalService, "remove", _remove)
    response = APIClient().delete(
        INTEGRATIONS_URL,
        {"instance_ids": [other.id]},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["message"] == "监控实例不存在"
    assert called["value"] is False
    assert MonitorInstance.objects.filter(id=other.id).exists()
    _assert_no_log()


def test_delete_integration_keeps_own_instance_when_batch_includes_other_org(tenants, monkeypatch):
    obj = _object("host")
    own = MonitorInstance.objects.create(id=f"inst-keep-{uuid.uuid4().hex[:6]}", name="own", monitor_object=obj)
    MonitorInstanceOrganization.objects.create(monitor_instance=own, organization=tenants.a.team.id)
    other = MonitorInstance.objects.create(id=f"inst-mix-{uuid.uuid4().hex[:6]}", name="other", monitor_object=obj)
    MonitorInstanceOrganization.objects.create(monitor_instance=other, organization=tenants.b.team.id)
    called = {"value": False}

    def _remove(*args, **kwargs):
        called["value"] = True

    monkeypatch.setattr(MonitorInstanceRemovalService, "remove", _remove)
    response = APIClient().delete(
        INTEGRATIONS_URL,
        {"instance_ids": [own.id, other.id]},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["message"] == "监控实例不存在"
    assert called["value"] is False
    assert MonitorInstance.objects.filter(id__in=[own.id, other.id]).count() == 2


def test_delete_integration_forged_team_is_rejected(tenants):
    response = APIClient().delete(
        INTEGRATIONS_URL,
        {"instance_ids": ["inst-x"], "team": tenants.b.team.id},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_api_tenant_can_create_kubernetes_collector(tenants, monkeypatch):
    obj = _object("k8s")
    seen = {}

    def _create(data, actor_context=None, allow_flow_fields=False):
        seen["organizations"] = data["organizations"]
        return {"instance_id": "('cluster',)"}

    monkeypatch.setattr(ManualCollectService, "create_manual_collect_instance", staticmethod(_create))
    response = APIClient().post(
        CLUSTER_URL,
        {
            "collector_type": "kubernetes",
            "monitor_object_id": obj.id,
            "name": "cluster",
            "instance_id": "cluster",
        },
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 200, response.json()
    assert seen["organizations"] == [tenants.a.team.id]
    row = _assert_gateway_log("create", "新建集群采集实例")
    assert row.target_name == "cluster"
    assert "install_command" not in row.detail


def test_api_tenant_cannot_generate_other_org_cluster_command(tenants, monkeypatch):
    obj = _object("k8s")
    other = MonitorInstance.objects.create(id=f"('k8s-{uuid.uuid4().hex[:6]}',)", name="other", monitor_object=obj)
    MonitorInstanceOrganization.objects.create(monitor_instance=other, organization=tenants.b.team.id)
    called = {"value": False}

    def _command(*args, **kwargs):
        called["value"] = True
        return "kubectl apply"

    monkeypatch.setattr(ManualCollectService, "generate_install_command", staticmethod(_command))
    response = APIClient().post(
        CLUSTER_COMMAND_URL,
        {"collector_type": "kubernetes", "instance_id": other.id, "cloud_region_id": 1},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["message"] == "采集实例不存在"
    assert called["value"] is False
    _assert_no_log()


def test_cluster_command_rejects_k3s_tolerations(tenants):
    response = APIClient().post(
        CLUSTER_COMMAND_URL,
        {
            "collector_type": "k3s",
            "instance_id": "cluster-a",
            "cloud_region_id": 1,
            "tolerations": [{"key": "dedicated"}],
        },
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"
    _assert_no_log()


def test_api_tenant_cannot_read_other_org_cluster_status(tenants, monkeypatch):
    obj = _object("k8s")
    other = MonitorInstance.objects.create(id=f"('k8s-{uuid.uuid4().hex[:6]}',)", name="other", monitor_object=obj)
    MonitorInstanceOrganization.objects.create(monitor_instance=other, organization=tenants.b.team.id)
    called = {"value": False}

    def _check(object_id, instance_id):
        called["value"] = True
        return True

    monkeypatch.setattr(ManualCollectService, "check_collect_status", staticmethod(_check))
    response = APIClient().get(
        CLUSTER_STATUS_URL,
        {"collector_type": "kubernetes", "instance_id": other.id, "monitor_object_id": obj.id},
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["message"] == "采集实例不存在"
    assert called["value"] is False
    _assert_no_log()


COMMAND_SENTINEL = "gateway-install-command-sentinel-9f3a"


def test_cluster_install_command_logs_action_without_command_body(tenants, monkeypatch):
    obj = _object("k8s-cmd")
    own = MonitorInstance.objects.create(id=f"('k8s-{uuid.uuid4().hex[:6]}',)", name="own", monitor_object=obj)
    MonitorInstanceOrganization.objects.create(monitor_instance=own, organization=tenants.a.team.id)

    def _command(*args, **kwargs):
        return COMMAND_SENTINEL

    monkeypatch.setattr(ManualCollectService, "generate_install_command", staticmethod(_command))
    response = APIClient().post(
        CLUSTER_COMMAND_URL,
        {"collector_type": "kubernetes", "instance_id": own.id, "cloud_region_id": 1},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 200, response.json()
    assert response.json()["data"]["install_command"] == COMMAND_SENTINEL
    row = _assert_gateway_log("execute", "生成集群安装命令")
    rendered = json.dumps(row.detail, ensure_ascii=False)
    assert COMMAND_SENTINEL not in row.summary
    assert COMMAND_SENTINEL not in rendered
    assert "install_command" not in row.detail
    assert row.detail["tolerations_updated"] is False


def _policy_world(tenant, name="cpu-high"):
    obj = _object(f"obj-{uuid.uuid4().hex[:6]}")
    plugin = _plugin(obj)
    group = MetricGroup.objects.create(monitor_object=obj, monitor_plugin=plugin, name="os")
    metric = Metric.objects.create(
        monitor_object=obj,
        monitor_plugin=plugin,
        metric_group=group,
        name="cpu_usage_total",
        display_name="CPU使用率",
        query=QUERY_SENTINEL,
        unit="percent",
    )
    instance = MonitorInstance.objects.create(id=f"inst-{uuid.uuid4().hex[:8]}", name="own-host", monitor_object=obj)
    MonitorInstanceOrganization.objects.create(monitor_instance=instance, organization=tenant.team.id)
    policy = MonitorPolicy.objects.create(
        name=name,
        monitor_object=obj,
        algorithm="avg_over_time",
        query_condition={"type": "metric", "metric_id": metric.id, "filter": []},
        threshold=[{"level": "critical", "method": ">", "value": 80}],
        source={"type": "instance", "values": [instance.id]},
        schedule={"type": "min", "value": 5},
        period={"type": "min", "value": 5},
    )
    PolicyOrganization.objects.create(policy=policy, organization=tenant.team.id)
    return SimpleNamespace(obj=obj, metric=metric, instance=instance, policy=policy)


def _create_payload(world, name="手写CPU"):
    return {
        "name": name,
        "monitor_object_id": world.obj.id,
        "query_condition": {"type": "metric", "metric_id": world.metric.id, "filter": []},
        "threshold": [{"level": "critical", "method": ">", "value": 80}],
        "algorithm": "avg_over_time",
        "schedule": {"type": "min", "value": 5},
        "period": {"type": "min", "value": 5},
        "source": {"type": "instance", "values": [world.instance.id]},
        "metric_unit": "percent",
        "calculation_unit": "percent",
        "threshold_unit": "percent",
    }


def test_api_tenant_can_list_own_standalone_policies(tenants):
    own = _policy_world(tenants.a, "own-standalone")
    other = _policy_world(tenants.b, "other-standalone")

    response = APIClient().get(STANDALONE_LIST_URL, **_auth(tenants.a.token))

    assert response.status_code == 200, response.json()
    ids = {item["id"] for item in response.json()["data"]["items"]}
    assert own.policy.id in ids
    assert other.policy.id not in ids


def test_api_tenant_cannot_list_other_org_standalone_policies(tenants):
    own = _policy_world(tenants.a, "hidden-standalone")

    response = APIClient().get(STANDALONE_LIST_URL, **_auth(tenants.b.token))

    assert response.status_code == 200, response.json()
    ids = {item["id"] for item in response.json()["data"]["items"]}
    assert own.policy.id not in ids


def test_standalone_policies_forged_team_is_rejected(tenants):
    response = APIClient().get(STANDALONE_LIST_URL, {"team": str(tenants.b.team.id)}, **_auth(tenants.a.token))

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_api_tenant_can_get_own_standalone_policy(tenants):
    own = _policy_world(tenants.a, "detail-own")

    response = APIClient().get(STANDALONE_DETAIL_URL, {"policy_id": own.policy.id}, **_auth(tenants.a.token))

    assert response.status_code == 200, response.json()
    data = response.json()["data"]
    assert data["id"] == own.policy.id
    assert data["query_condition"]["metric_id"] == own.metric.id
    assert QUERY_SENTINEL not in json.dumps(data)


def test_api_tenant_cannot_get_other_org_standalone_policy(tenants):
    own = _policy_world(tenants.a, "detail-hidden")

    response = APIClient().get(STANDALONE_DETAIL_URL, {"policy_id": own.policy.id}, **_auth(tenants.b.token))

    assert response.status_code == 400
    assert response.json()["code"] == "BUSINESS_REJECTED"


def test_standalone_detail_forged_team_is_rejected(tenants):
    own = _policy_world(tenants.a, "detail-forge")

    response = APIClient().get(
        STANDALONE_DETAIL_URL,
        {"policy_id": own.policy.id, "team": str(tenants.b.team.id)},
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_policy_search_pages_same_name_policies_inside_the_caller_org(tenants):
    _policy_world(tenants.a, "repeated")
    _policy_world(tenants.b, "repeated")
    last = _policy_world(tenants.a, "repeated")
    response = APIClient().get(POLICY_SEARCH_URL, {"name": "repeated", "page": 2, "page_size": 1}, **_auth(tenants.a.token))
    assert response.status_code == 200
    data = response.json()["data"]
    assert (data["count"], data["page"], data["page_size"]) == (2, 2, 1)
    assert [row["id"] for row in data["items"]] == [last.policy.id]


def test_api_tenant_can_search_own_policy_by_exact_name(tenants):
    own = _policy_world(tenants.a, "exact-policy-name")
    _policy_world(tenants.b, "exact-policy-name")

    response = APIClient().get(POLICY_SEARCH_URL, {"name": "exact-policy-name"}, **_auth(tenants.a.token))

    assert response.status_code == 200, response.json()
    ids = {item["id"] for item in response.json()["data"]["items"]}
    assert ids == {own.policy.id}


def test_api_tenant_cannot_search_other_org_policy(tenants):
    _policy_world(tenants.a, "search-hidden")

    response = APIClient().get(POLICY_SEARCH_URL, {"name": "search-hidden"}, **_auth(tenants.b.token))

    assert response.status_code == 200, response.json()
    assert response.json()["data"]["items"] == []


def test_policy_search_forged_team_is_rejected(tenants):
    response = APIClient().get(
        POLICY_SEARCH_URL,
        {"name": "x", "team": str(tenants.b.team.id)},
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_api_tenant_can_list_condition_metrics_without_query(tenants):
    own = _policy_world(tenants.a, "metric-own")

    response = APIClient().get(CONDITION_METRICS_URL, {"monitor_object_id": own.obj.id}, **_auth(tenants.a.token))

    assert response.status_code == 200, response.json()
    rendered = json.dumps(response.json())
    assert QUERY_SENTINEL not in rendered
    names = {item["name"] for item in response.json()["data"]["items"]}
    assert "cpu_usage_total" in names


def test_condition_metrics_forged_team_is_rejected(tenants):
    own = _policy_world(tenants.a, "metric-forge")

    response = APIClient().get(
        CONDITION_METRICS_URL,
        {"monitor_object_id": own.obj.id, "team": str(tenants.b.team.id)},
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_api_tenant_can_create_own_standalone_policy(tenants):
    world = _policy_world(tenants.a, "seed-policy")
    payload = _create_payload(world, "created-by-openapi")

    preview = APIClient().post(PREVIEW_CREATE_URL, {"payload": payload}, format="json", **_auth(tenants.a.token))
    assert preview.status_code == 200, preview.json()
    token = preview.json()["data"]["confirm_token"]
    assert MonitorPolicy.objects.filter(name="created-by-openapi").count() == 0

    applied = APIClient().post(
        APPLY_CREATE_URL,
        {"payload": payload, "confirm_token": token},
        format="json",
        **_auth(tenants.a.token),
    )
    assert applied.status_code == 200, applied.json()
    policy_id = applied.json()["data"]["id"]
    assert PolicyOrganization.objects.filter(policy_id=policy_id, organization=tenants.a.team.id).exists()
    assert not PolicyOrganization.objects.filter(policy_id=policy_id, organization=tenants.b.team.id).exists()


def test_api_tenant_cannot_create_standalone_policy_on_other_org_instance(tenants):
    world = _policy_world(tenants.a, "seed-other")
    payload = _create_payload(world, "stolen-policy")

    preview = APIClient().post(PREVIEW_CREATE_URL, {"payload": payload}, format="json", **_auth(tenants.b.token))

    assert preview.status_code == 400
    assert preview.json()["code"] == "BUSINESS_REJECTED"
    assert not MonitorPolicy.objects.filter(name="stolen-policy").exists()


def test_preview_create_forged_team_is_rejected(tenants):
    world = _policy_world(tenants.a, "seed-forge")

    response = APIClient().post(
        PREVIEW_CREATE_URL,
        {"payload": _create_payload(world), "team": tenants.b.team.id},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_apply_create_forged_team_is_rejected(tenants):
    world = _policy_world(tenants.a, "seed-apply-forge")

    response = APIClient().post(
        APPLY_CREATE_URL,
        {"payload": _create_payload(world), "confirm_token": "x", "team": tenants.b.team.id},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_api_tenant_can_update_own_standalone_policy(tenants):
    world = _policy_world(tenants.a, "to-update")
    payload = {"policy_id": world.policy.id, "enable": False}

    preview = APIClient().post(PREVIEW_UPDATE_URL, {"payload": payload}, format="json", **_auth(tenants.a.token))
    assert preview.status_code == 200, preview.json()
    applied = APIClient().post(
        APPLY_UPDATE_URL,
        {"payload": payload, "confirm_token": preview.json()["data"]["confirm_token"]},
        format="json",
        **_auth(tenants.a.token),
    )
    assert applied.status_code == 200, applied.json()
    world.policy.refresh_from_db()
    assert world.policy.enable is False


def test_api_tenant_cannot_update_other_org_standalone_policy(tenants):
    world = _policy_world(tenants.a, "update-hidden")

    preview = APIClient().post(
        PREVIEW_UPDATE_URL,
        {"payload": {"policy_id": world.policy.id, "enable": False}},
        format="json",
        **_auth(tenants.b.token),
    )

    assert preview.status_code == 400
    world.policy.refresh_from_db()
    assert world.policy.enable is True


def test_preview_update_forged_team_is_rejected(tenants):
    world = _policy_world(tenants.a, "update-forge")

    response = APIClient().post(
        PREVIEW_UPDATE_URL,
        {"payload": {"policy_id": world.policy.id, "enable": False}, "team": tenants.b.team.id},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_apply_update_forged_team_is_rejected(tenants):
    world = _policy_world(tenants.a, "apply-update-forge")

    response = APIClient().post(
        APPLY_UPDATE_URL,
        {"payload": {"policy_id": world.policy.id, "enable": False}, "confirm_token": "x", "team": tenants.b.team.id},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_api_tenant_can_delete_own_standalone_policy(tenants):
    world = _policy_world(tenants.a, "to-delete")
    payload = {"policy_id": world.policy.id}

    preview = APIClient().post(PREVIEW_DELETE_URL, {"payload": payload}, format="json", **_auth(tenants.a.token))
    assert preview.status_code == 200, preview.json()
    applied = APIClient().post(
        APPLY_DELETE_URL,
        {"payload": payload, "confirm_token": preview.json()["data"]["confirm_token"]},
        format="json",
        **_auth(tenants.a.token),
    )
    assert applied.status_code == 200, applied.json()
    assert not MonitorPolicy.objects.filter(id=world.policy.id).exists()


def test_api_tenant_cannot_delete_other_org_standalone_policy(tenants):
    world = _policy_world(tenants.a, "delete-hidden")

    preview = APIClient().post(
        PREVIEW_DELETE_URL,
        {"payload": {"policy_id": world.policy.id}},
        format="json",
        **_auth(tenants.b.token),
    )

    assert preview.status_code == 400
    assert MonitorPolicy.objects.filter(id=world.policy.id).exists()


def test_preview_delete_forged_team_is_rejected(tenants):
    world = _policy_world(tenants.a, "delete-forge")

    response = APIClient().post(
        PREVIEW_DELETE_URL,
        {"payload": {"policy_id": world.policy.id}, "team": tenants.b.team.id},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_apply_delete_forged_team_is_rejected(tenants):
    world = _policy_world(tenants.a, "apply-delete-forge")

    response = APIClient().post(
        APPLY_DELETE_URL,
        {"payload": {"policy_id": world.policy.id}, "confirm_token": "x", "team": tenants.b.team.id},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_preview_create_rejects_raw_query(tenants):
    world = _policy_world(tenants.a, "raw-query")
    payload = _create_payload(world, "raw-policy")
    payload["query_condition"] = {"type": "pmq", "query": QUERY_SENTINEL}

    preview = APIClient().post(PREVIEW_CREATE_URL, {"payload": payload}, format="json", **_auth(tenants.a.token))

    assert preview.status_code == 400
    assert QUERY_SENTINEL not in json.dumps(preview.json())
    assert not MonitorPolicy.objects.filter(name="raw-policy").exists()


def test_history_keeps_authorized_instances_per_tenant(tenants, monkeypatch):
    from apps.monitor.nats import monitor

    obj = _object(f"obj-{uuid.uuid4().hex[:6]}")
    metric = _metric(obj)
    instances = []
    for tenant in (tenants.a, tenants.b):
        host = MonitorInstance.objects.create(id=f"host-{tenant.team.id}", name="host", monitor_object=obj)
        MonitorInstanceOrganization.objects.create(monitor_instance=host, organization=tenant.team.id)
        instances.append(host.id)
    monkeypatch.setattr(monitor, "get_permission_rules", lambda user, team, *a, **kw: {"team": [{"id": team, "permission": ["View"]}]})
    records = [{"metric": {"instance_id": host}, "values": [[1, "98"], [86401, "99"]]} for host in instances]
    monkeypatch.setattr(monitor.VictoriaMetricsAPI, "query_range", lambda *a: {"status": "success", "data": {"result": records}})

    window = {"start": "2026-01-01T00:00:00Z", "end": "2026-01-15T00:00:00Z", "step": "2h"}
    for tenant, expected in zip((tenants.a, tenants.b), instances):
        response = APIClient().get(
            "/openapi/v1/monitor/metrics/history",
            {"monitor_obj_id": obj.id, "metric": metric.name, **window},
            HTTP_X_BKLITE_ACTING_TEAM=str(tenants.b.team.id),
            **_auth(tenant.token),
        )
        assert response.status_code == 200, response.json()
        detail = response.json()["data"]
        assert detail["count"] == 1
        assert [item["instance_id"] for item in detail["items"]] == [expected]
        assert len(detail["items"][0]["series"]) == 1

    monkeypatch.setattr(Metrics, "RANGE_QUERY_MAX_SERIES", 1)
    # 缩小目标范围后，仅计算请求内的授权实例，不因组织内的其他实例拒绝查询。
    extra = MonitorInstance.objects.create(id="another-host", name="extra", monitor_object=obj)
    MonitorInstanceOrganization.objects.create(monitor_instance=extra, organization=tenants.a.team.id)
    monkeypatch.setattr(monitor.VictoriaMetricsAPI, "query_range", lambda *a: {"status": "success", "data": {"result": records[:1]}})
    narrowed = APIClient().get(
        "/openapi/v1/monitor/metrics/history",
        {"monitor_obj_id": obj.id, "metric": metric.name, **window, "instance_ids": instances[0]},
        **_auth(tenants.a.token),
    )
    assert narrowed.status_code == 200, narrowed.json()
    assert [item["instance_id"] for item in narrowed.json()["data"]["items"]] == instances[:1]


def test_host_policy_creation_rejects_other_organization(tenants):
    response = APIClient().post(
        STANDALONE_LIST_URL,
        {"name": "cpu-policy", "host": "node-a", "threshold": 90, "organization_id": tenants.b.team.id},
        format="json",
        **_auth(tenants.a.token),
    )
    assert response.status_code == 400
    assert response.json()["code"] == "BUSINESS_REJECTED"
    _assert_no_log()


def test_gateway_cluster_reports_status_for_own_instance(tenants, monkeypatch):
    world = _policy_world(tenants.a)
    monkeypatch.setattr(ManualCollectService, "check_collect_status", staticmethod(lambda obj, instance: instance == world.instance.id))
    response = APIClient().get(
        CLUSTER_STATUS_URL,
        {"collector_type": "kubernetes", "instance_id": world.instance.id, "monitor_object_id": world.obj.id},
        **_auth(tenants.a.token),
    )
    assert response.status_code == 200, response.json()
    assert response.json()["data"] == {"status": "success"}


def test_gateway_standalone_policy_created_only_in_current_organization(tenants):
    world = _policy_world(tenants.a)
    _policy_world(tenants.b)
    payload = {"name": "host-cpu", "host": world.instance.name, "threshold": 93}
    response = APIClient().post(STANDALONE_LIST_URL, payload, format="json", **_auth(tenants.a.token))
    assert response.status_code == 200, response.json()
    data = response.json()["data"]
    assert data["created"] is True
    assert data["instance_id"] == world.instance.id
    assert list(PolicyOrganization.objects.filter(policy_id=data["id"]).values_list("organization", flat=True)) == [tenants.a.team.id]


@pytest.mark.parametrize("host", ["own-host", "10.0.0"])
def test_gateway_standalone_policy_resolves_name_or_partial_ip_in_current_organization(tenants, host):
    own = _policy_world(tenants.a)
    own.instance.ip = "10.0.0.8"
    own.instance.save(update_fields=["ip"])
    foreign = _policy_world(tenants.b)
    foreign.instance.ip = "10.0.0.8"
    foreign.instance.save(update_fields=["ip"])

    response = APIClient().post(
        STANDALONE_LIST_URL,
        {"name": f"host-cpu-{host}", "host": host, "threshold": 93},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 200, response.json()
    assert response.json()["data"]["instance_id"] == own.instance.id
    assert list(PolicyOrganization.objects.filter(policy_id=response.json()["data"]["id"]).values_list("organization", flat=True)) == [
        tenants.a.team.id
    ]


def test_gateway_standalone_policy_prefers_exact_ip_over_matching_name(tenants):
    world = _policy_world(tenants.a)
    world.instance.ip = "10.0.0.8"
    world.instance.save(update_fields=["ip"])
    other = MonitorInstance.objects.create(id=f"inst-{uuid.uuid4().hex[:8]}", name="10.0.0.8", monitor_object=world.obj)
    MonitorInstanceOrganization.objects.create(monitor_instance=other, organization=tenants.a.team.id)

    response = APIClient().post(
        STANDALONE_LIST_URL,
        {"name": "host-cpu-exact-ip", "host": "10.0.0.8", "threshold": 93},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 200, response.json()
    assert response.json()["data"]["instance_id"] == world.instance.id


@pytest.fixture
def query_worlds(tenants, monkeypatch):
    from apps.monitor.nats import monitor

    worlds = [_policy_world(tenant) for tenant in (tenants.a, tenants.b)]
    monkeypatch.setattr(monitor, "get_permission_rules", lambda user, team, *a, **kw: {"team": [{"id": team, "permission": ["View"]}]})
    monkeypatch.setattr(monitor, "get_permissions_rules", lambda *a, **kw: {"data": {}})
    return worlds


def test_gateway_instance_metrics_paginate_before_filtering(tenants, query_worlds):
    first, second = query_worlds
    for tenant, world, other in [(tenants.a, first, second), (tenants.b, second, first)]:
        metric = Metric.objects.create(monitor_object=world.obj, metric_group=world.metric.metric_group, name="second")
        params = {"monitor_obj_id": world.obj.id, "instance_id": world.instance.id, "page": 2, "page_size": 1}
        url = "/openapi/v1/monitor/instances/metrics"
        response = APIClient().get(url, params, **_auth(tenant.token))
        assert response.status_code == 200, response.json()
        data = response.json()["data"]["data"]
        assert (data["count"], data["page"], data["page_size"]) == (2, 2, 1)
        assert [row["metric"] for row in data["items"]] == [metric.name]
        empty = APIClient().get(url, {**params, "only_with_data": "true"}, **_auth(tenant.token))
        assert empty.status_code == 200, empty.json()
        assert empty.json()["data"]["data"]["items"] == []
        assert empty.json()["data"]["data"]["count"] == 2
        assert (
            APIClient().get(url, {**params, "monitor_obj_id": other.obj.id, "instance_id": other.instance.id}, **_auth(tenant.token)).status_code
            == 400
        )


@pytest.mark.parametrize("path", ["active", "segments"])
def test_gateway_alerts_paginate_only_authorized_rows(tenants, query_worlds, path):
    from datetime import datetime, timezone

    from apps.monitor.models.monitor_policy import MonitorAlert

    url = f"/openapi/v1/monitor/policy-alerts/{path}"
    for tenant, world in zip((tenants.a, tenants.b), query_worlds):
        for _ in range(2):
            MonitorAlert.objects.create(
                policy_id=world.policy.id,
                monitor_instance_id=world.instance.id,
                organizations=[tenant.team.id],
                level="warning",
                start_event_time=datetime(2026, 1, 1, 12, tzinfo=timezone.utc),
            )
    for tenant, world in zip((tenants.a, tenants.b), query_worlds):
        params = {}
        if path == "segments":
            params = {"monitor_obj_id": world.obj.id, "start": "2026-01-01T20:00:00+08:00", "end": "2026-01-01T12:01:00Z"}
        else:
            legacy = APIClient().get(url, {}, **_auth(tenant.token))
            assert legacy.json()["data"]["data"]["page_size"] == 10
            limited = APIClient().get(url, {"limit": 1}, **_auth(tenant.token))
            assert limited.json()["data"]["data"]["page_size"] == 1
        ids = []
        for page in (1, 2, 3):
            response = APIClient().get(url, {**params, "page": page, "page_size": 1}, **_auth(tenant.token))
            assert response.status_code == 200, response.json()
            data = response.json()["data"]["data"]
            assert (data["count"], data["page"], data["page_size"]) == (2, page, 1)
            ids.extend(row["id"] for row in data["items"])
        assert ids == list(MonitorAlert.objects.filter(policy_id=world.policy.id).order_by("-id").values_list("id", flat=True))


def test_segment_window_across_authorized_objects(tenants, query_worlds):
    from datetime import datetime, timezone

    from apps.monitor.models.monitor_policy import MonitorAlert

    url = "/openapi/v1/monitor/policy-alerts/segments"
    local, foreign = query_worlds
    extra = _policy_world(tenants.a)
    for tenant, world in ((tenants.a, local), (tenants.b, foreign), (tenants.a, extra)):
        MonitorAlert.objects.create(
            policy_id=world.policy.id,
            monitor_instance_id=world.instance.id,
            organizations=[tenant.team.id],
            level="warning",
            start_event_time=datetime(2026, 1, 1, 12, tzinfo=timezone.utc),
        )

    window = {"start": "2026-01-01T12:00:00Z", "end": "2026-01-01T12:01:00Z"}
    assert APIClient().get(url, window, **_auth(tenants.a.token)).status_code == 400
    params = {**window, "scope": "all_authorized", "page_size": 1}
    for tenant, expected in ((tenants.a, [extra, local]), (tenants.b, [foreign])):
        for page, world in enumerate(expected, start=1):
            response = APIClient().get(url, {**params, "page": page}, **_auth(tenant.token))
            assert response.status_code == 200, response.json()
            data = response.json()["data"]["data"]
            assert data["count"] == len(expected)
            assert data["scope"] == "all_authorized"
            assert [(i["monitor_obj_id"], i["policy_id"]) for i in data["items"]] == [(str(world.obj.id), world.policy.id)]

    narrow = APIClient().get(url, {**params, "monitor_obj_id": extra.obj.id}, **_auth(tenants.a.token))
    assert narrow.json()["data"]["data"]["count"] == 1
    assert narrow.json()["data"]["data"]["query_scope"]["monitor_object_id"] == extra.obj.id
    filtered = APIClient().get(url, {**params, "instance_ids": local.instance.id}, **_auth(tenants.a.token))
    assert filtered.json()["data"]["data"]["count"] == 1
    assert filtered.json()["data"]["data"]["items"][0]["monitor_instance_id"] == local.instance.id


def test_gateway_host_summaries_ignore_foreign_series(tenants, query_worlds, monkeypatch):
    from apps.monitor.nats import monitor

    window = {"start": "2026-01-01T00:00:00Z", "end": "2026-01-01T01:00:00Z"}
    rows = [{"metric": {"instance_id": world.instance.id}, "values": [[1767225600, "50"]]} for world in query_worlds]
    monkeypatch.setattr(monitor.VictoriaMetricsAPI, "query_range", lambda *a, **kw: {"status": "success", "data": {"result": rows}})
    for tenant, world in zip((tenants.a, tenants.b), query_worlds):
        top = APIClient().get("/openapi/v1/monitor/hosts/top", {**window, "metric_type": "cpu"}, **_auth(tenant.token))
        assert top.status_code == 200, top.json()
        assert [row["instance_id"] for row in top.json()["data"]["data"]] == [world.instance.id]
        params = {**window, "instance_ids": ",".join(item.instance.id for item in query_worlds)}
        snapshot = APIClient().get("/openapi/v1/monitor/hosts/snapshot", params, **_auth(tenant.token))
        assert snapshot.status_code == 200, snapshot.json()
        data = snapshot.json()["data"]["data"]
        assert data["host_count"] == 1
        assert data["cpu_host_count"] == data["memory_host_count"] == data["disk_host_count"] == 1


def test_range_array_encoding_keeps_opaque_instance_ids_scoped(tenants, monkeypatch):
    from apps.opspilot.metis.llm.tools.openapi_http import _query

    obj = _object("range-array")
    metric = _metric(obj)
    ids = ["('alpha',)", "北区,west + /"]
    for tenant, pk in zip((tenants.a, tenants.b), ids):
        instance = MonitorInstance.objects.create(id=pk, name=pk, monitor_object=obj)
        MonitorInstanceOrganization.objects.create(monitor_instance=instance, organization=tenant.team.id)

    monkeypatch.setattr(Metrics, "get_metrics_range", lambda *a, **kw: {"status": "success", "data": {"result": []}})
    query = {"metric_id": metric.id, "start": "2026-02-05T01:00:00Z", "end": "2026-02-05T01:05:00Z"}
    client = APIClient()
    for tenant, own in zip((tenants.a, tenants.b), ids):
        for requested in ([own], ids, [own] * 5):
            response = client.get(RANGE_URL + "?" + _query({**query, "instance_ids": requested}), **_auth(tenant.token))
            assert response.status_code == 200, response.json()
            items = response.json()["data"]["items"]
            assert [r["instance_id"] for r in items] == requested
            assert [r["result"] for r in items] == [pk == own for pk in requested]

    assert _query({"instance_ids": ["a", "b"]}) == "instance_ids=a%2Cb"
    collision = _query({**query, "instance_ids": ids, "instance_ids[]": ["third"]})
    response = client.get(RANGE_URL + "?" + collision, **_auth(tenants.a.token))
    assert response.status_code == 400, response.json()
    for bad in [
        {"instance_ids[]": ids, "instance_ids": "a"},
        {"instance_ids[]": ids * 3},
        {"instance_ids[]": ids, "team[]": [tenants.b.team.id]},
        {"instance_id[]": ids},
    ]:
        response = client.get(RANGE_URL, {**query, **bad}, **_auth(tenants.a.token))
        assert response.status_code == 400, response.json()


WINDOW_URL = "/openapi/v1/monitor/metrics/query"


@pytest.fixture
def window_request(tenants):
    obj = _object(f"obj-{uuid.uuid4().hex[:6]}")
    metric = _metric(obj)
    metric.query = "sum by (instance_id, model) (increase(requests_counter{__$labels__}[1h]))"
    metric.dimensions = [{"name": name} for name in ("instance_id", "model", "customer_id", "virtual_key_id")]
    metric.unit = "count"
    metric.save()
    instance = MonitorInstance.objects.create(id="gateway01", name="gateway", monitor_object=obj)
    MonitorInstanceOrganization.objects.create(monitor_instance=instance, organization=tenants.a.team.id)
    return {"instance_name": instance.name, "object_name": obj.name, "metric_name": metric.name, "window": "7d"}


def test_metric_window_is_scoped_to_tenant(tenants, window_request, monkeypatch):
    queries = []

    def get_metrics(query):
        queries.append(query)
        return {"status": "success", "data": {"result": [{"metric": {"model": "m1"}, "value": [1, "12"]}]}}

    monkeypatch.setattr(VictoriaMetricsAPI, "query_form", staticmethod(get_metrics))
    body = dict(window_request, filters={"customer_id": "c1", "virtual_key_id": ["a.b", "x|y"]}, group_by=["model"])
    client = APIClient()
    denied = client.post(WINDOW_URL, body, format="json", **_auth(tenants.b.token))
    assert denied.status_code == 400 and not queries, denied.json()
    response = client.post(WINDOW_URL, body, format="json", **_auth(tenants.a.token))
    assert response.status_code == 200, response.json()
    data = response.json()["data"]
    assert data["series"][0]["point"]["value"] == "12"
    assert data["unit"] == "count" and "query" not in data
    (query,) = queries
    assert "sum by (instance_id, model) (increase(requests_counter{" in query
    assert 'instance_id=~"gateway01"' in query and 'customer_id="c1"' in query
    assert r'virtual_key_id=~"a\\.b|x\\|y"' in query
    assert 'collect_type!="script"' in query and "[7d]" in query and "[1h]" not in query


@pytest.mark.parametrize(
    "invalid",
    [
        {"query": "up"},
        {"sql": "SELECT 1"},
        {"team": 1},
        {"window": "90d"},
        {"aggregation": "invalid"},
        {"group_by": ["instance_id"]},
        {"filters": {"unknown": "x"}},
        {"filters": {"model": []}},
        {"filters": {"model": ["a"] * 51}},
        {"filters": {"model": "a\nb"}},
    ],
)
def test_metric_window_rejects_unsafe_input(tenants, window_request, invalid, monkeypatch):
    calls = []
    monkeypatch.setattr(VictoriaMetricsAPI, "query_form", staticmethod(calls.append))
    response = APIClient().post(WINDOW_URL, {**window_request, **invalid}, format="json", **_auth(tenants.a.token))
    assert response.status_code == 400 and not calls, response.json()


def test_metric_window_permission_required(window_request):
    tenant = _make_tenant(team_name="mon-window-none", username="window-none", domain="none.test.com", grant=False)
    response = APIClient().post(WINDOW_URL, window_request, format="json", **_auth(tenant.token))
    assert response.status_code == 403 and response.json()["code"] == "PERM_MISSING"


@pytest.mark.parametrize("window", ["24h", "7d", "30d"])
def test_metric_window_counter_defaults_and_limit(tenants, window_request, monkeypatch, window):
    Metric.objects.filter(name=window_request["metric_name"]).update(query="input_tokens_total_counter{__$labels__}")
    monkeypatch.setattr(Metrics, "CARD_QUERY_MAX_SERIES", 1)
    queries = []

    def get_metrics(query):
        queries.append(query)
        return {"status": "success", "data": {"result": [{"value": [1, "10"]}, {"value": [1, "20"]}]}}

    monkeypatch.setattr(VictoriaMetricsAPI, "query_form", staticmethod(get_metrics))
    response = APIClient().post(WINDOW_URL, dict(window_request, window=window), format="json", **_auth(tenants.a.token))
    assert response.status_code == 200, response.json()
    data = response.json()["data"]
    assert data["truncated"] and len(data["series"]) == 1
    assert "sum by (instance_id) (increase(input_tokens_total_counter{" in queries[0]
    assert f"[{window}]" in queries[0]


@pytest.mark.parametrize("formula", ["cpu{__$labels__}", 'increase(x{__$labels__,model="fixed"}[1h])', "rate(x{__$labels__}[5m])"])
def test_metric_window_preserves_formula_boundaries(tenants, window_request, monkeypatch, formula):
    Metric.objects.filter(name=window_request["metric_name"]).update(query=formula)
    calls = []
    monkeypatch.setattr(VictoriaMetricsAPI, "query_form", staticmethod(calls.append))
    response = APIClient().post(WINDOW_URL, window_request, format="json", **_auth(tenants.a.token))
    assert response.status_code == 400 and not calls, response.json()


def test_metric_window_rejects_oversized_query_before_vm(tenants, window_request, monkeypatch):
    calls = []
    monkeypatch.setattr(VictoriaMetricsAPI, "query_form", staticmethod(calls.append))
    body = dict(window_request, filters={"model": [str(i) + "模" * 150 for i in range(50)]})
    response = APIClient().post(WINDOW_URL, body, format="json", **_auth(tenants.a.token))
    assert response.status_code == 400 and not calls
    assert "长度限制" in response.json()["message"]


def test_metric_window_upstream_error_does_not_return_zero(tenants, window_request, monkeypatch):
    monkeypatch.setattr(VictoriaMetricsAPI, "query_form", lambda self, query: {"status": "error", "error": "private upstream details"})
    response = APIClient().post(WINDOW_URL, window_request, format="json", **_auth(tenants.a.token))
    assert response.status_code == 400
    assert response.json()["message"] == "指标查询失败"


def test_metric_window_rate_range(tenants, window_request, monkeypatch):
    calls = []

    def fetch(query, start, end, step):
        calls.append((query, start, end, step))
        return {"status": "success", "data": {"result": [{"metric": {"model": "a", "__name__": "hidden"}, "values": [[1, "2"]]}] * 50}}

    monkeypatch.setattr(VictoriaMetricsAPI, "query_range", staticmethod(fetch))
    body = dict(window_request, query_type="range", step="5m", function="rate", group_by=["model"], filters={"customer_id": "c1"})
    client = APIClient()
    assert client.post(WINDOW_URL, body, format="json", **_auth(tenants.b.token)).status_code == 400 and not calls
    response = client.post(WINDOW_URL, body, format="json", **_auth(tenants.a.token))
    assert response.status_code == 200, response.json()
    data = response.json()["data"]
    query, start, end, step = calls[0]
    assert end - start == 604800 and step == data["step"] == data["lookback"] == "300s"
    assert 'customer_id="c1"' in query and "rate(requests_counter{" in query and "[300s]" in query
    assert data["series"][0] == {"labels": {"model": "a"}, "points": [{"timestamp": 1, "value": "2"}], "point": {"timestamp": 1, "value": "2"}}
    assert data["truncated"] and len(data["series"]) == 49 and data["unit"] == "count/s"


@pytest.mark.parametrize(
    "formula,options,fragment",
    [
        ("cpu_gauge{__$labels__}", {"function": "avg_over_time", "aggregation": "avg"}, "avg by (instance_id) (avg_over_time(cpu_gauge"),
        (
            "latency_bucket{__$labels__}",
            {"function": "histogram_quantile", "quantile": 0.95},
            "histogram_quantile(0.95, sum by (instance_id, le) (rate(latency_bucket",
        ),
        (
            "100 * sum(rate(errors_total{__$labels__}[5m])) / clamp_min(sum(rate(all_total{__$labels__}[5m])), 1e-9)",
            {"function": "template"},
            "100 * sum by (instance_id) (rate(errors_total",
        ),
    ],
)
def test_metric_window_custom_period(tenants, window_request, monkeypatch, formula, options, fragment):
    Metric.objects.filter(name=window_request["metric_name"]).update(query=formula)
    calls = []

    def fetch(query, time):
        calls.append((query, time))
        return {"status": "success", "data": {"result": []}}

    monkeypatch.setattr(VictoriaMetricsAPI, "query_form", staticmethod(fetch))
    window_request.pop("window")
    body = dict(window_request, start="2026-01-01T00:00:00Z", end="2026-01-01T01:00:00Z", filters={"model": "m"}, **options)
    response = APIClient().post(WINDOW_URL, body, format="json", **_auth(tenants.a.token))
    assert response.status_code == 200, response.json()
    query, until = calls[0]
    assert fragment in query and until == 1767229200
    assert query.count("[3600s]") == query.count('instance_id=~"gateway01"') == query.count('model="m"') == formula.count("__$labels__")
    assert response.json()["data"]["series"] == []


@pytest.mark.parametrize(
    "invalid",
    [
        {"start": "2026-01-01T00:00:00Z"},
        {"step": "1m"},
        {"query_type": "range", "step": "1s"},
        {"query_type": "range", "step": "2h,up"},
        {"function": "histogram_quantile", "quantile": 2},
        {"function": "histogram_quantile", "quantile": 0.9},
        {"quantile": 0.9},
        {"function": "avg_over_time"},
        {"function": "rate()"},
        {"query_type": "range", "lookback": "bad"},
    ],
)
def test_metric_window_rejects_invalid_combinations(tenants, window_request, monkeypatch, invalid):
    def fail(*args, **kwargs):
        pytest.fail("invalid query reached VM")

    monkeypatch.setattr(VictoriaMetricsAPI, "_do_request", fail)
    response = APIClient().post(WINDOW_URL, dict(window_request, **invalid), format="json", **_auth(tenants.a.token))
    assert response.status_code == 400, response.json()


@pytest.mark.parametrize("extra", ["up", "e3", "other_total{}", 'sum(rate(x{model="a"}[5m]))'])
def test_metric_window_template_requires_every_selector_to_be_scoped(tenants, window_request, monkeypatch, extra):
    Metric.objects.filter(name=window_request["metric_name"]).update(query=f"sum(rate(ok_total{{__$labels__}}[5m])) + {extra}")
    monkeypatch.setattr(VictoriaMetricsAPI, "query_form", lambda *a: pytest.fail("unscoped term reached VM"))
    response = APIClient().post(WINDOW_URL, dict(window_request, function="template"), format="json", **_auth(tenants.a.token))
    assert response.status_code == 400
