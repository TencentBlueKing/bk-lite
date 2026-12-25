"""统一 OpenAPI 网关：监控策略管理双租户契约。"""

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
    MonitorPolicy,
    PolicyOrganization,
    PolicyTemplate,
)
from apps.monitor.services.policy_group import PolicyGroupService
from apps.system_mgmt.models import Group, Menu, Role
from apps.system_mgmt.models import User as SystemUser

pytestmark = [pytest.mark.integration, pytest.mark.django_db]

GROUPS_URL = "/openapi/v1/monitor/policy-admin/groups"
GROUP_URL = "/openapi/v1/monitor/policy-admin/group"
STANDALONE_LIST_URL = "/openapi/v1/monitor/policy-admin/standalone-policies"
STANDALONE_URL = "/openapi/v1/monitor/policy-admin/standalone-policy"
INSTANCE_URL = "/openapi/v1/monitor/policy-admin/instance-policy"
METRICS_URL = "/openapi/v1/monitor/policy-admin/condition-metrics"
PREVIEW_URL = "/openapi/v1/monitor/policy-admin/preview"
APPLY_URL = "/openapi/v1/monitor/policy-admin/apply"
_READ_MENUS = ("strategy_list-View",)
_WRITE_MENUS = ("strategy_list-View", "strategy_list-Add", "strategy_list-Edit", "strategy_list-Delete")
_LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "monitor-policy-admin-openapi",
    }
}


def _auth(token):
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


def _grant(system_user, names):
    menu_ids = []
    for name in names:
        menu, _ = Menu.objects.get_or_create(
            name=name,
            app="monitor",
            defaults={"display_name": name, "url": "", "menu_type": "button"},
        )
        menu_ids.append(menu.id)
    role, _ = Role.objects.update_or_create(
        name=f"openapi-policy-admin-{system_user.username}",
        app="monitor",
        defaults={"menu_list": menu_ids},
    )
    role.menu_list = menu_ids
    role.save(update_fields=["menu_list"])
    system_user.role_list = [role.id]
    system_user.save(update_fields=["role_list"])


def _make_tenant(*, team_name, username, domain, menus):
    team = Group.objects.create(name=f"{team_name}-{uuid.uuid4().hex[:8]}")
    user = User.objects.create(username=f"{username}-{uuid.uuid4().hex[:8]}", domain=domain)
    system_user = SystemUser.objects.create(
        username=user.username,
        domain=user.domain,
        display_name=user.username,
        email=f"{user.username}@example.com",
        password="x",
        group_list=[team.id],
    )
    _grant(system_user, menus)
    token = UserAPISecret.generate_api_secret()
    UserAPISecret.objects.create(
        username=user.username,
        domain=user.domain,
        api_secret=UserAPISecret.hash_api_secret(token),
        team=team.id,
    )
    return SimpleNamespace(team=team, user=user, token=token, system_user=system_user)


@pytest.fixture(autouse=True)
def policy_admin_runtime(mocker):
    mocker.patch(
        "apps.monitor.nats.monitor.SystemMgmt.get_authorized_groups_scoped",
        side_effect=lambda actor_context, include_children=False: {
            "result": True,
            "data": [actor_context["current_team"]],
            "is_superuser": False,
        },
    )
    mocker.patch("apps.monitor.nats.policy_admin.get_permissions_rules", return_value={"data": {}})
    mocker.patch("apps.monitor.nats.monitor.get_permissions_rules", return_value={"data": {}})
    with override_settings(CACHES=_LOCMEM):
        cache.clear()
        yield
        cache.clear()


@pytest.fixture
def tenants():
    return SimpleNamespace(
        a=_make_tenant(team_name="policy-admin-a", username="policy-admin-a", domain="a.test.com", menus=_WRITE_MENUS),
        b=_make_tenant(team_name="policy-admin-b", username="policy-admin-b", domain="b.test.com", menus=_WRITE_MENUS),
        viewer=_make_tenant(team_name="policy-admin-view", username="policy-admin-view", domain="v.test.com", menus=_READ_MENUS),
    )


def _object(name):
    return MonitorObject.objects.create(name=name, display_name=name, is_visible=True)


def _plugin(monitor_object, name):
    plugin = MonitorPlugin.objects.create(name=name, collector="Telegraf", collect_type="host")
    plugin.monitor_object.add(monitor_object)
    return plugin


def _metric(monitor_object, plugin):
    metric_group, _ = MetricGroup.objects.get_or_create(monitor_object=monitor_object, monitor_plugin=plugin, name="os")
    metric, _ = Metric.objects.get_or_create(
        monitor_object=monitor_object,
        monitor_plugin=plugin,
        name="cpu_usage_total",
        defaults={"metric_group": metric_group, "query": "cpu_usage_total", "unit": "percent", "display_name": "CPU"},
    )
    return metric


def _template(monitor_object, plugin, name):
    _metric(monitor_object, plugin)
    return PolicyTemplate.objects.create(
        key=f"builtin-{plugin.name}-{name}-{uuid.uuid4().hex[:6]}",
        scope_key="builtin",
        template_type=PolicyTemplate.TYPE_BUILTIN,
        organization=None,
        monitor_object=monitor_object,
        plugin=plugin,
        name=name,
        config={"metric_name": "cpu_usage_total", "threshold": [{"level": "warning", "value": 80, "method": ">="}]},
    )


def _instance(monitor_object, name, organization):
    instance = MonitorInstance.objects.create(id=name, name=name, monitor_object=monitor_object)
    MonitorInstanceOrganization.objects.create(monitor_instance=instance, organization=organization)
    return instance


def _standalone(monitor_object, name, organization, instance):
    policy = MonitorPolicy.objects.create(
        monitor_object=monitor_object,
        name=name,
        algorithm="avg",
        enable=True,
        alert_name=name,
        organizations=[organization],
        source={"type": "instance", "values": [instance.id]},
        query_condition={"type": "metric", "metric_id": 1},
        threshold=[{"method": ">", "value": 90, "level": "warning"}],
    )
    PolicyOrganization.objects.create(policy=policy, organization=organization)
    return policy


def _world(tenants):
    monitor_object = _object(f"PolicyHost-{uuid.uuid4().hex[:6]}")
    plugin = _plugin(monitor_object, f"PolicyPlugin-{uuid.uuid4().hex[:6]}")
    template = _template(monitor_object, plugin, "CPU")
    group_a = PolicyGroupService.create_from_templates(
        organization=tenants.a.team.id,
        monitor_object=monitor_object,
        name="A组",
        templates=[template],
    )
    group_b = PolicyGroupService.create_from_templates(
        organization=tenants.b.team.id,
        monitor_object=monitor_object,
        name="B组",
        templates=[template],
    )
    instance_a = _instance(monitor_object, f"host-a-{uuid.uuid4().hex[:6]}", tenants.a.team.id)
    instance_b = _instance(monitor_object, f"host-b-{uuid.uuid4().hex[:6]}", tenants.b.team.id)
    PolicyGroupService.join(instance=instance_a, group=group_a)
    PolicyGroupService.join(instance=instance_b, group=group_b)
    policy_a = _standalone(monitor_object, "A策略", tenants.a.team.id, instance_a)
    policy_b = _standalone(monitor_object, "B策略", tenants.b.team.id, instance_b)
    metric = _metric(monitor_object, plugin)
    return SimpleNamespace(
        object=monitor_object,
        plugin=plugin,
        metric=metric,
        group_a=group_a,
        group_b=group_b,
        instance_a=instance_a,
        instance_b=instance_b,
        policy_a=policy_a,
        policy_b=policy_b,
    )


def _create_payload(world, instance, name="手写CPU"):
    return {
        "name": name,
        "monitor_object_id": world.object.id,
        "query_condition": {"type": "metric", "metric_id": world.metric.id, "filter": []},
        "threshold": [{"level": "critical", "method": ">", "value": 80}],
        "algorithm": "avg_over_time",
        "schedule": {"type": "min", "value": 5},
        "period": {"type": "min", "value": 5},
        "source": {"type": "instance", "values": [instance.id]},
        "metric_unit": "percent",
        "calculation_unit": "percent",
        "threshold_unit": "percent",
    }


def test_api_tenant_can_list_own_policy_admin_groups(tenants):
    world = _world(tenants)
    response = APIClient().get(GROUPS_URL, **_auth(tenants.a.token))
    assert response.status_code == 200, response.json()
    ids = {item["id"] for item in response.json()["data"]["items"]}
    assert world.group_a.id in ids
    assert world.group_b.id not in ids


def test_api_tenant_cannot_list_other_org_policy_admin_groups(tenants):
    world = _world(tenants)
    response = APIClient().get(GROUPS_URL, **_auth(tenants.b.token))
    assert response.status_code == 200, response.json()
    ids = {item["id"] for item in response.json()["data"]["items"]}
    assert world.group_b.id in ids
    assert world.group_a.id not in ids


def test_policy_admin_groups_forged_team_is_rejected(tenants):
    response = APIClient().get(GROUPS_URL, {"team": str(tenants.b.team.id)}, **_auth(tenants.a.token))
    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_policy_admin_groups_reject_page_size_over_limit(tenants):
    response = APIClient().get(GROUPS_URL, {"page_size": 51}, **_auth(tenants.a.token))
    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_api_tenant_can_read_own_policy_admin_group(tenants):
    world = _world(tenants)
    response = APIClient().get(GROUP_URL, {"group_id": world.group_a.id}, **_auth(tenants.a.token))
    assert response.status_code == 200, response.json()
    assert response.json()["data"]["id"] == world.group_a.id
    assert response.json()["data"]["kind"] == "policy_group"


def test_api_tenant_cannot_read_other_org_policy_admin_group(tenants):
    world = _world(tenants)
    response = APIClient().get(GROUP_URL, {"group_id": world.group_a.id}, **_auth(tenants.b.token))
    assert response.status_code == 400
    assert response.json()["code"] == "BUSINESS_REJECTED"
    assert "策略组不存在" in response.json()["message"]


def test_policy_admin_group_forged_team_is_rejected(tenants):
    world = _world(tenants)
    response = APIClient().get(
        GROUP_URL,
        {"group_id": world.group_a.id, "team": str(tenants.b.team.id)},
        **_auth(tenants.a.token),
    )
    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_api_tenant_can_list_own_standalone_policies(tenants):
    world = _world(tenants)
    response = APIClient().get(STANDALONE_LIST_URL, **_auth(tenants.a.token))
    assert response.status_code == 200, response.json()
    ids = {item["id"] for item in response.json()["data"]["items"]}
    assert world.policy_a.id in ids
    assert world.policy_b.id not in ids
    group_rule_id = world.group_a.rules.get().policy_id
    assert group_rule_id not in ids


def test_api_tenant_cannot_list_other_org_standalone_policies(tenants):
    world = _world(tenants)
    response = APIClient().get(STANDALONE_LIST_URL, **_auth(tenants.b.token))
    assert response.status_code == 200, response.json()
    ids = {item["id"] for item in response.json()["data"]["items"]}
    assert world.policy_b.id in ids
    assert world.policy_a.id not in ids


def test_standalone_policies_forged_team_is_rejected(tenants):
    response = APIClient().get(STANDALONE_LIST_URL, {"team": str(tenants.b.team.id)}, **_auth(tenants.a.token))
    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_api_tenant_can_read_own_standalone_policy(tenants):
    world = _world(tenants)
    response = APIClient().get(STANDALONE_URL, {"policy_id": world.policy_a.id}, **_auth(tenants.a.token))
    assert response.status_code == 200, response.json()
    assert response.json()["data"]["id"] == world.policy_a.id
    assert response.json()["data"]["kind"] == "standalone"


def test_api_tenant_cannot_read_other_org_standalone_policy(tenants):
    world = _world(tenants)
    response = APIClient().get(STANDALONE_URL, {"policy_id": world.policy_a.id}, **_auth(tenants.b.token))
    assert response.status_code == 400
    assert response.json()["code"] == "BUSINESS_REJECTED"


def test_standalone_policy_forged_team_is_rejected(tenants):
    world = _world(tenants)
    response = APIClient().get(
        STANDALONE_URL,
        {"policy_id": world.policy_a.id, "team": str(tenants.b.team.id)},
        **_auth(tenants.a.token),
    )
    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_api_tenant_can_read_own_instance_policy(tenants):
    world = _world(tenants)
    response = APIClient().get(INSTANCE_URL, {"instance_id": world.instance_a.id}, **_auth(tenants.a.token))
    assert response.status_code == 200, response.json()
    assert response.json()["data"]["instance_id"] == world.instance_a.id
    assert response.json()["data"]["group_id"] == world.group_a.id


def test_api_tenant_cannot_read_other_org_instance_policy(tenants):
    world = _world(tenants)
    response = APIClient().get(INSTANCE_URL, {"instance_id": world.instance_a.id}, **_auth(tenants.b.token))
    assert response.status_code == 400
    assert response.json()["code"] == "BUSINESS_REJECTED"


def test_instance_policy_forged_team_is_rejected(tenants):
    world = _world(tenants)
    response = APIClient().get(
        INSTANCE_URL,
        {"instance_id": world.instance_a.id, "team": str(tenants.b.team.id)},
        **_auth(tenants.a.token),
    )
    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


@pytest.mark.parametrize("url", [METRICS_URL, "/openapi/v1/monitor/condition-metrics"])
def test_condition_metrics_pagination_and_catalog_contract(tenants, url, mocker):
    mocker.patch("apps.core.openapi.renderer.get_external_catalog", return_value=[])
    obj = _object("host")
    plugin = _plugin(obj, "cpu")
    group = MetricGroup.objects.create(monitor_object=obj, monitor_plugin=plugin, name="os")
    client = APIClient()
    auth = _auth(tenants.a.token)
    catalog = client.get("/openapi/v1/_docs", **auth).json()["data"]["services"]
    endpoint = next(e for module in catalog if module["name"] == "monitor" for e in module["endpoints"] if url == "/openapi/v1/" + e["path"])
    query = {"monitor_object_id": obj.id}

    def fetch(**params):
        response = client.get(url, {**query, **params}, **auth)
        assert response.status_code == 200, response.json()
        return response.json()["data"]

    assert fetch(page=1) == {"count": 0, "items": [], "page": 1, "page_size": 20}
    first = _metric(obj, plugin)
    assert [item["id"] for item in fetch(page_size=1)["items"]] == [first.id]
    Metric.objects.bulk_create(
        [Metric(monitor_object=obj, monitor_plugin=plugin, metric_group=group, name=f"metric-{n}", query="private") for n in range(499)]
    )
    assert fetch(page=2, page_size=500)["items"] == []
    last = Metric.objects.create(monitor_object=obj, metric_group=group, name="last", dimensions=[{"name": "device", "description": "设备"}])
    legacy = fetch()
    one = fetch(page=1, page_size=501)
    two = fetch(page=2, page_size=500)
    assert legacy["items"] == one["items"]
    assert len(legacy["items"]) == one["page_size"] == 500
    assert len(fetch(page=1)["items"]) == 20
    assert one["count"] == two["count"] == 501
    assert [item["id"] for item in one["items"] + two["items"]] == list(
        Metric.objects.filter(monitor_object=obj).order_by("id").values_list("id", flat=True)
    )
    assert two["items"][0]["id"] == last.id
    assert two["items"][0]["dimensions"] == [{"name": "device", "label": "设备"}]
    assert not any("query" in item for item in one["items"])
    validator = Draft7Validator(endpoint["response_schema"])
    for data in (legacy, one, two):
        validator.validate({"result": True, "data": data})
    for bad in ({"page": 0}, {"page_size": -1}):
        assert client.get(url, {**query, **bad}, **auth).json()["code"] == "SCHEMA_INVALID"
    mocker.patch(
        "apps.monitor.nats.policy_admin.get_permissions_rules",
        side_effect=lambda user, team, *args, **kwargs: {"data": {str(obj.id): {"team": [], "instance": []}} if team == tenants.b.team.id else {}},
    )
    denied = client.get(url, {**query, "page": 2}, **_auth(tenants.b.token))
    assert denied.status_code == 400 and "data" not in denied.json()
    assert fetch(page=2)["count"] == 501


def test_api_tenant_can_list_own_condition_metrics(tenants):
    world = _world(tenants)
    response = APIClient().get(METRICS_URL, {"monitor_object_id": world.object.id}, **_auth(tenants.a.token))
    assert response.status_code == 200, response.json()
    names = {item["name"] for item in response.json()["data"]["items"]}
    assert "cpu_usage_total" in names
    assert all("query" not in item for item in response.json()["data"]["items"])


def test_api_tenant_cannot_list_hidden_object_condition_metrics(tenants, mocker):
    world = _world(tenants)
    mocker.patch("apps.monitor.nats.policy_admin._object_visible", return_value=False)
    response = APIClient().get(METRICS_URL, {"monitor_object_id": world.object.id}, **_auth(tenants.b.token))
    assert response.status_code == 400
    assert response.json()["code"] == "BUSINESS_REJECTED"


def test_condition_metrics_forged_team_is_rejected(tenants):
    world = _world(tenants)
    response = APIClient().get(
        METRICS_URL,
        {"monitor_object_id": world.object.id, "team": str(tenants.b.team.id)},
        **_auth(tenants.a.token),
    )
    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_api_tenant_can_preview_own_policy_change(tenants):
    world = _world(tenants)
    before = MonitorPolicy.objects.count()
    response = APIClient().post(
        PREVIEW_URL,
        {"action": "create_standalone", "payload": _create_payload(world, world.instance_a)},
        format="json",
        **_auth(tenants.a.token),
    )
    assert response.status_code == 200, response.json()
    data = response.json()["data"]
    assert data["confirm_token"]
    assert data["action"] == "create_standalone"
    assert "手写CPU" in data["summary"]
    assert MonitorPolicy.objects.count() == before


def test_api_tenant_cannot_preview_other_org_policy_change(tenants):
    world = _world(tenants)
    response = APIClient().post(
        PREVIEW_URL,
        {"action": "update_standalone", "payload": {"policy_id": world.policy_a.id, "enable": False}},
        format="json",
        **_auth(tenants.b.token),
    )
    assert response.status_code == 400
    assert response.json()["code"] == "BUSINESS_REJECTED"


def test_preview_forged_team_is_rejected(tenants):
    world = _world(tenants)
    response = APIClient().post(
        PREVIEW_URL,
        {
            "action": "create_standalone",
            "payload": _create_payload(world, world.instance_a),
            "team": tenants.b.team.id,
        },
        format="json",
        **_auth(tenants.a.token),
    )
    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_viewer_cannot_preview_policy_change(tenants):
    world = _world(tenants)
    response = APIClient().post(
        PREVIEW_URL,
        {"action": "create_standalone", "payload": _create_payload(world, world.instance_a)},
        format="json",
        **_auth(tenants.viewer.token),
    )
    assert response.status_code == 403
    assert response.json()["code"] == "PERM_MISSING"


def test_api_tenant_can_apply_own_policy_change(tenants):
    world = _world(tenants)
    payload = _create_payload(world, world.instance_a)
    preview = APIClient().post(
        PREVIEW_URL,
        {"action": "create_standalone", "payload": payload},
        format="json",
        **_auth(tenants.a.token),
    )
    assert preview.status_code == 200, preview.json()
    applied = APIClient().post(
        APPLY_URL,
        {
            "action": "create_standalone",
            "payload": payload,
            "confirm_token": preview.json()["data"]["confirm_token"],
        },
        format="json",
        **_auth(tenants.a.token),
    )
    assert applied.status_code == 200, applied.json()
    created = MonitorPolicy.objects.get(id=applied.json()["data"]["id"])
    assert created.name == "手写CPU"
    assert tenants.a.team.id in (created.organizations or [])
    assert tenants.b.team.id not in (created.organizations or [])


def test_api_tenant_cannot_apply_other_org_policy_change(tenants):
    world = _world(tenants)
    payload = {"policy_id": world.policy_a.id, "enable": False}
    preview = APIClient().post(
        PREVIEW_URL,
        {"action": "update_standalone", "payload": payload},
        format="json",
        **_auth(tenants.a.token),
    )
    assert preview.status_code == 200, preview.json()
    stolen = APIClient().post(
        APPLY_URL,
        {
            "action": "update_standalone",
            "payload": payload,
            "confirm_token": preview.json()["data"]["confirm_token"],
        },
        format="json",
        **_auth(tenants.b.token),
    )
    assert stolen.status_code == 400
    assert stolen.json()["code"] == "BUSINESS_REJECTED"
    world.policy_a.refresh_from_db()
    assert world.policy_a.enable is True


def test_apply_without_confirm_token_is_rejected(tenants):
    world = _world(tenants)
    response = APIClient().post(
        APPLY_URL,
        {"action": "create_standalone", "payload": _create_payload(world, world.instance_a)},
        format="json",
        **_auth(tenants.a.token),
    )
    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_apply_forged_team_is_rejected(tenants):
    world = _world(tenants)
    response = APIClient().post(
        APPLY_URL,
        {
            "action": "create_standalone",
            "payload": _create_payload(world, world.instance_a),
            "confirm_token": "token",
            "team": tenants.b.team.id,
        },
        format="json",
        **_auth(tenants.a.token),
    )
    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"
