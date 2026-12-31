"""统一 OpenAPI 网关：日志分组与检索双租户契约。"""

import json
import uuid
from types import SimpleNamespace

import pytest
from rest_framework.test import APIClient

from apps.base.models import User, UserAPISecret
from apps.log.models import CollectInstance, CollectInstanceOrganization, CollectType
from apps.log.models.log_group import LogGroup, LogGroupOrganization
from apps.log.services.collect_type import CollectTypeService
from apps.log.services.k8s_collect import K8sLogCollectService
from apps.log.services.search import SearchService
from apps.node_mgmt.models import CloudRegion, Node, NodeOrganization
from apps.system_mgmt.models import Group, Menu, Role
from apps.system_mgmt.models import User as SystemUser
from apps.system_mgmt.models.operation_log import OperationLog

pytestmark = [pytest.mark.integration, pytest.mark.django_db]

GROUPS_URL = "/openapi/v1/log/groups"
SEARCH_URL = "/openapi/v1/log/search"
TYPES_URL = "/openapi/v1/log/collect-types"
INSTANCES_URL = "/openapi/v1/log/collect-instances"
CONFIG_URL = "/openapi/v1/log/collect-instances/config"
K8S_URL = "/openapi/v1/log/k8s-collectors"
K8S_COMMAND_URL = "/openapi/v1/log/k8s-collectors/install-command"
K8S_STATUS_URL = "/openapi/v1/log/k8s-collectors/status"


def _auth(token):
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


def _assert_gateway_log(action, summary):
    rows = list(OperationLog.objects.all())
    assert len(rows) == 1, [(row.summary, row.action_type) for row in rows]
    row = rows[0]
    assert row.app == "log"
    assert row.action_type == action
    assert row.summary == summary
    assert row.outcome == OperationLog.OUTCOME_SUCCESS
    assert row.detail["entry"] == "openapi"
    return row


def _assert_no_log():
    assert OperationLog.objects.count() == 0


def _grant(system_user):
    menu_ids = []
    for name in ("grouping-View", "search-View", "integration_list-View", "integration_configure-Add"):
        menu, _ = Menu.objects.get_or_create(
            name=name,
            app="log",
            defaults={"display_name": name, "url": "", "menu_type": "button"},
        )
        menu_ids.append(menu.id)
    role, _ = Role.objects.update_or_create(name="openapi-log-reader", app="log", defaults={"menu_list": menu_ids})
    system_user.role_list = [role.id]
    system_user.save(update_fields=["role_list"])


def _make_tenant(*, team_name, username, domain):
    team = Group.objects.create(name=f"{team_name}-{uuid.uuid4().hex[:8]}")
    user = User.objects.create(username=f"{username}-{uuid.uuid4().hex[:8]}", domain=domain)
    system_user = SystemUser.objects.create(username=user.username, domain=user.domain, group_list=[team.id])
    _grant(system_user)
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
        a=_make_tenant(team_name="log-gw-a", username="log-gw-a", domain="a.test.com"),
        b=_make_tenant(team_name="log-gw-b", username="log-gw-b", domain="b.test.com"),
    )


def _group(name, organization=None):
    group = LogGroup.objects.create(id=f"group-{uuid.uuid4().hex[:8]}", name=name)
    if organization is not None:
        LogGroupOrganization.objects.create(log_group=group, organization=organization)
    return group


def test_api_tenant_can_list_own_groups(tenants):
    own = _group("own-logs", tenants.a.team.id)
    other = _group("other-logs", tenants.b.team.id)
    unassigned = _group("loose-logs")

    response = APIClient().get(GROUPS_URL, **_auth(tenants.a.token))

    assert response.status_code == 200, response.json()
    ids = {item["id"] for item in response.json()["data"]["items"]}
    assert own.id in ids
    assert other.id not in ids
    assert unassigned.id not in ids
    assert "rule" not in response.json()["data"]["items"][0]


def test_groups_forged_team_is_rejected(tenants):
    response = APIClient().get(GROUPS_URL, {"team": str(tenants.b.team.id)}, **_auth(tenants.a.token))

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_search_naive_clock_uses_display_timezone(tenants, monkeypatch):
    group = _group("own-logs", tenants.a.team.id)
    captured = {}

    def _search(query, start, end, limit, log_groups=None, resolved_groups=None, *, page_offset=None):
        captured["start"] = start
        captured["end"] = end
        return []

    monkeypatch.setattr(SearchService, "search_logs", staticmethod(_search))

    response = APIClient().get(
        SEARCH_URL,
        {
            "log_group_id": group.id,
            "start": "2026-12-22 13:12:00",
            "end": "2026-12-22T14:12:00+08:00",
        },
        **_auth(tenants.a.token),
    )

    assert response.status_code == 200, response.json()
    assert captured["start"] == "2026-12-22T05:12:00.000Z"
    assert captured["end"] == "2026-12-22T06:12:00.000Z"

    response = APIClient().get(
        SEARCH_URL,
        {
            "log_group_id": group.id,
            "start": "2026-12-22T05:12:00Z",
            "end": "2026-12-22T06:12:00Z",
        },
        **_auth(tenants.a.token),
    )

    assert response.status_code == 200, response.json()
    assert captured["start"] == "2026-12-22T05:12:00.000Z"
    assert captured["end"] == "2026-12-22T06:12:00.000Z"


def test_api_tenant_can_search_own_group(tenants, monkeypatch):
    group = _group("own-logs", tenants.a.team.id)
    monkeypatch.setattr(
        SearchService,
        "search_logs",
        staticmethod(lambda *args, **kwargs: [{"_time": "2026-01-01T00:10:00Z", "message": "hello", "_msg": "secret-body"}]),
    )

    response = APIClient().get(
        SEARCH_URL,
        {
            "log_group_id": group.id,
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-01T00:30:00Z",
            "query": "message:hello",
        },
        **_auth(tenants.a.token),
    )

    assert response.status_code == 200, response.json()
    item = response.json()["data"]["items"][0]
    assert item["message"] == "hello"
    assert item["time"] == "2026-01-01T00:10:00Z"
    assert "_msg" not in item["fields"]


def test_api_tenant_cannot_search_other_org_group(tenants, monkeypatch):
    group = _group("other-logs", tenants.a.team.id)
    monkeypatch.setattr(
        SearchService,
        "search_logs",
        staticmethod(lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("searched"))),
    )

    response = APIClient().get(
        SEARCH_URL,
        {
            "log_group_id": group.id,
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-01T00:30:00Z",
        },
        **_auth(tenants.b.token),
    )

    assert response.status_code == 400
    assert response.json()["message"] == "日志分组不存在"


def test_search_rejects_window_over_one_hour(tenants):
    response = APIClient().get(
        SEARCH_URL,
        {
            "log_group_id": "group-1",
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-01T02:00:00Z",
        },
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["message"] == "查询时间范围不能超过 1 小时"


def test_search_truncates_long_message(tenants, monkeypatch):
    group = _group("own-logs", tenants.a.team.id)
    monkeypatch.setattr(
        SearchService,
        "search_logs",
        staticmethod(lambda *args, **kwargs: [{"message": "x" * 3000}]),
    )

    response = APIClient().get(
        SEARCH_URL,
        {
            "log_group_id": group.id,
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-01T00:10:00Z",
        },
        **_auth(tenants.a.token),
    )

    assert response.status_code == 200, response.json()
    item = response.json()["data"]["items"][0]
    assert len(item["message"]) == 2048
    assert item["truncated"] is True


def _collect_type(name="file"):
    return CollectType.objects.create(name=name, collector="vector", attrs=[{"name": "path"}])


def _log_node(organization):
    region = CloudRegion.objects.create(name=f"region-{uuid.uuid4().hex[:6]}")
    node = Node.objects.create(
        id=f"node-{uuid.uuid4().hex[:8]}",
        name="node",
        ip="10.0.0.9",
        operating_system="linux",
        collector_configuration_directory="/tmp",
        cloud_region=region,
    )
    NodeOrganization.objects.create(node=node, organization=organization)
    return node


def test_api_tenant_can_list_collect_types(tenants):
    collect_type = _collect_type()

    response = APIClient().get(TYPES_URL, **_auth(tenants.a.token))

    assert response.status_code == 200, response.json()
    item = next(row for row in response.json()["data"]["items"] if row["id"] == collect_type.id)
    assert item["fields"] == [{"name": "path"}]
    _assert_no_log()


def test_api_tenant_can_create_collect_instance_on_own_node(tenants, monkeypatch):
    collect_type = _collect_type()
    node = _log_node(tenants.a.team.id)
    seen = {}

    def _create(data):
        seen["group_ids"] = data["instances"][0]["group_ids"]

    monkeypatch.setattr(CollectTypeService, "batch_create_collect_configs", staticmethod(_create))
    response = APIClient().post(
        INSTANCES_URL,
        {
            "collect_type_id": collect_type.id,
            "instances": [{"instance_id": "log-1", "instance_name": "app", "node_ids": [node.id]}],
            "configs": [{"content": "log-config-sentinel-9f3a"}],
        },
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 200, response.json()
    assert seen["group_ids"] == [tenants.a.team.id]
    row = _assert_gateway_log("create", "新建日志采集实例")
    rendered = json.dumps(row.detail, ensure_ascii=False)
    assert "log-config-sentinel-9f3a" not in row.summary
    assert "log-config-sentinel-9f3a" not in rendered


def test_api_tenant_cannot_create_collect_instance_on_other_org_node(tenants, monkeypatch):
    collect_type = _collect_type()
    node = _log_node(tenants.b.team.id)
    called = {"value": False}

    def _create(data):
        called["value"] = True

    monkeypatch.setattr(CollectTypeService, "batch_create_collect_configs", staticmethod(_create))
    response = APIClient().post(
        INSTANCES_URL,
        {
            "collect_type_id": collect_type.id,
            "instances": [{"instance_id": "log-1", "instance_name": "app", "node_ids": [node.id]}],
        },
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["message"] == "节点不存在"
    assert called["value"] is False
    _assert_no_log()


def test_api_tenant_cannot_update_other_org_collect_config(tenants, monkeypatch):
    collect_type = _collect_type()
    instance = CollectInstance.objects.create(id=f"log-{uuid.uuid4().hex[:6]}", name="other", collect_type=collect_type)
    CollectInstanceOrganization.objects.create(collect_instance=instance, organization=tenants.b.team.id)
    called = {"value": False}

    def _update(*args, **kwargs):
        called["value"] = True

    monkeypatch.setattr(CollectTypeService, "update_instance_config_v2", staticmethod(_update))
    response = APIClient().put(
        CONFIG_URL,
        {"instance_id": instance.id, "collect_type_id": collect_type.id, "child": {"id": "cfg", "content": {}}},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["message"] == "采集实例不存在"
    assert called["value"] is False
    _assert_no_log()


def test_api_tenant_can_delete_own_collect_instance(tenants):
    collect_type = _collect_type()
    instance = CollectInstance.objects.create(id=f"log-{uuid.uuid4().hex[:6]}", name="own", collect_type=collect_type)
    CollectInstanceOrganization.objects.create(collect_instance=instance, organization=tenants.a.team.id)

    response = APIClient().delete(INSTANCES_URL, {"instance_ids": [instance.id]}, format="json", **_auth(tenants.a.token))

    assert response.status_code == 200, response.json()
    assert not CollectInstance.objects.filter(id=instance.id).exists()
    _assert_gateway_log("delete", "移除日志采集实例")


def test_api_tenant_can_create_log_k8s_collector(tenants):
    collect_type = _collect_type("kubernetes")

    response = APIClient().post(
        K8S_URL,
        {"collect_type_id": collect_type.id, "name": f"cluster-{uuid.uuid4().hex[:6]}"},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 200, response.json()
    instance_id = response.json()["data"]["instance_id"]
    assert CollectInstanceOrganization.objects.filter(collect_instance_id=instance_id, organization=tenants.a.team.id).exists()
    row = _assert_gateway_log("create", "新建日志 Kubernetes 采集实例")
    assert "install_command" not in row.detail


def test_api_tenant_cannot_read_other_org_k8s_status(tenants, monkeypatch):
    collect_type = _collect_type("kubernetes")
    instance = CollectInstance.objects.create(id=f"k8s-{uuid.uuid4().hex[:6]}", name="other", collect_type=collect_type)
    CollectInstanceOrganization.objects.create(collect_instance=instance, organization=tenants.b.team.id)
    called = {"value": False}

    def _status(instance_id):
        called["value"] = True
        return True

    monkeypatch.setattr(K8sLogCollectService, "check_collect_status", staticmethod(_status))
    response = APIClient().get(K8S_STATUS_URL, {"instance_id": instance.id}, **_auth(tenants.a.token))

    assert response.status_code == 400
    assert response.json()["message"] == "采集实例不存在"
    assert called["value"] is False
    _assert_no_log()


def test_api_tenant_cannot_save_other_org_k8s_setting(tenants, monkeypatch):
    collect_type = _collect_type("kubernetes")
    instance = CollectInstance.objects.create(id=f"k8s-{uuid.uuid4().hex[:6]}", name="other", collect_type=collect_type)
    CollectInstanceOrganization.objects.create(collect_instance=instance, organization=tenants.b.team.id)
    called = {"value": False}

    def _save(instance_id, data):
        called["value"] = True
        return {}

    monkeypatch.setattr(K8sLogCollectService, "save_setting", classmethod(lambda cls, instance_id, data: _save(instance_id, data)))
    response = APIClient().put(
        "/openapi/v1/log/k8s-collectors/setting",
        {"instance_id": instance.id, "runtime_profile": "standard"},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["message"] == "采集实例不存在"
    assert called["value"] is False


def test_k8s_command_forged_team_is_rejected(tenants):
    response = APIClient().post(
        K8S_COMMAND_URL,
        {"instance_id": "x", "cloud_region_id": 1, "team": 9},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"
    _assert_no_log()


COMMAND_SENTINEL = "log-install-command-sentinel-9f3a"


def test_k8s_install_command_logs_action_without_command_body(tenants, monkeypatch):
    collect_type = _collect_type("kubernetes")
    instance = CollectInstance.objects.create(id=f"k8s-{uuid.uuid4().hex[:6]}", name="own", collect_type=collect_type)
    CollectInstanceOrganization.objects.create(collect_instance=instance, organization=tenants.a.team.id)
    monkeypatch.setattr(K8sLogCollectService, "generate_install_command", staticmethod(lambda *args, **kwargs: COMMAND_SENTINEL))
    response = APIClient().post(
        K8S_COMMAND_URL,
        {"instance_id": instance.id, "cloud_region_id": 1},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 200, response.json()
    assert response.json()["data"]["install_command"] == COMMAND_SENTINEL
    row = _assert_gateway_log("execute", "生成日志采集安装命令")
    rendered = json.dumps(row.detail, ensure_ascii=False)
    assert COMMAND_SENTINEL not in row.summary
    assert COMMAND_SENTINEL not in rendered
    assert "install_command" not in row.detail


def test_search_pages_bound_to_query_and_organization(tenants, monkeypatch):
    from apps.log.utils.query_log import VictoriaMetricsAPI

    group = _group("shared", tenants.a.team.id)
    LogGroupOrganization.objects.create(log_group=group, organization=tenants.b.team.id)
    params = {"log_group_id": group.id, "start": "2026-01-01T00:00:00Z", "end": "2026-01-01T00:30:00Z", "limit": 2}
    calls = []
    rows = [{"_time": "2026-01-01T00:10:00Z", "_msg": message} for message in ("A", "B", "C")]

    def read(_self, query, start, end, limit):
        calls.append((query, limit))
        return rows[2:] if "offset 2" in query else rows[:limit]

    monkeypatch.setattr(VictoriaMetricsAPI, "query", read)
    client = APIClient()
    auth = _auth(tenants.a.token)
    first = client.get(SEARCH_URL, params, **auth)
    assert first.status_code == 200, first.json()
    data = first.json()["data"]
    cursor = data["next_cursor"]
    assert cursor and data["has_more"] and [item["message"] for item in data["items"]] == ["A", "B"]
    assert calls[0][1] == 3 and "sort by (_time desc, _stream_id, _msg" in calls[0][0]
    second_params = {**params, "cursor": cursor}
    for overrides in ({"cursor": cursor + "x"}, {"query": "ERROR"}, {"end": "2026-01-01T00:25:00Z"}):
        assert client.get(SEARCH_URL, {**second_params, **overrides}, **auth).status_code == 400
    assert client.get(SEARCH_URL, second_params, **_auth(tenants.b.token)).status_code == 400
    assert len(calls) == 1
    second = client.get(SEARCH_URL, second_params, **auth).json()["data"]
    assert not second["has_more"] and second["next_cursor"] is None
    assert [item["message"] for item in second["items"]] == ["C"]
    rows.insert(0, {"_msg": "newer"})
    assert client.get(SEARCH_URL, second_params, **auth).status_code == 400
    LogGroupOrganization.objects.filter(log_group=group, organization=tenants.a.team.id).delete()
    assert client.get(SEARCH_URL, second_params, **auth).status_code == 400
    assert len(calls) == 3


def test_k8s_setting_status_and_config_responses(tenants, monkeypatch):
    collect_type = _collect_type("kubernetes")
    instance = CollectInstance.objects.create(id="kube-1", name="cluster", collect_type=collect_type)
    CollectInstanceOrganization.objects.create(collect_instance=instance, organization=tenants.a.team.id)
    auth = _auth(tenants.a.token)
    client = APIClient()
    saved = client.put(
        K8S_URL + "/setting",
        {"instance_id": instance.id, "runtime_profile": "standard", "namespace_patterns": "prod-*"},
        format="json",
        **auth,
    )
    assert saved.status_code == 200, saved.json()
    assert saved.json()["data"]["namespace_patterns"] == ["prod-*"]
    monkeypatch.setattr(K8sLogCollectService, "check_collect_status", staticmethod(lambda instance_id: False))
    assert client.get(K8S_STATUS_URL, {"instance_id": instance.id}, **auth).json()["data"] == {"status": "pending"}
    monkeypatch.setattr(CollectTypeService, "update_instance_config_v2", staticmethod(lambda *args: None))
    updated = client.put(
        CONFIG_URL, {"instance_id": instance.id, "collect_type_id": collect_type.id, "child": {"content": {}}}, format="json", **auth
    )
    assert updated.json()["data"] == {"instance_id": instance.id}


def test_all_log_gateway_contracts_publish_descriptions_and_examples():
    from jsonschema import Draft7Validator

    from apps.core.openapi.registry import default_registry
    from scripts.check_openapi import contract

    for method, url in (
        ("GET", GROUPS_URL),
        ("GET", SEARCH_URL),
        ("GET", TYPES_URL),
        ("POST", INSTANCES_URL),
        ("PUT", CONFIG_URL),
        ("DELETE", INSTANCES_URL),
        ("POST", K8S_URL),
        ("PUT", K8S_URL + "/setting"),
        ("POST", K8S_COMMAND_URL),
        ("GET", K8S_STATUS_URL),
    ):
        endpoint = default_registry.find("log", url.removeprefix("/openapi/v1/log/"), method)
        definition = contract(endpoint)
        assert not definition["issues"], (method, url, definition["issues"])
        for schema in (definition["request"], definition["response"]["properties"]["data"]):
            Draft7Validator(schema).validate(schema["examples"][0])


def test_log_search_catalog_explains_order_and_per_event_truncation():
    from apps.core.openapi.registry import default_registry

    summary = default_registry.find("log", SEARCH_URL.removeprefix("/openapi/v1/log/"), "GET").summary
    assert "时间降序" in summary and "truncated" in summary


def test_log_cursor_expires_and_never_promises_a_page_over_budget(tenants, monkeypatch):
    from apps.log import openapi_service

    group = _group("log-orders", tenants.a.team.id)
    params = {"log_group_id": group.id, "start": "2026-01-01T00:00:00Z", "end": "2026-01-01T00:30:00Z", "limit": 1}
    auth = _auth(tenants.a.token)
    client = APIClient()
    seen = []

    def page(*args, **kwargs):
        seen.append(kwargs["page_offset"])
        return [{"message": "A"}, {"message": "B"}]

    monkeypatch.setattr(SearchService, "search_logs", staticmethod(page))
    cursor = client.get(SEARCH_URL, params, **auth).json()["data"]["next_cursor"]
    monkeypatch.setattr(openapi_service, "CURSOR_TTL_SECONDS", -1)
    assert client.get(SEARCH_URL, {**params, "cursor": cursor}, **auth).status_code == 400
    assert seen == [0]
    monkeypatch.setattr(openapi_service, "MAX_SEARCH_ROWS", 1)
    response = client.get(SEARCH_URL, params, **auth)
    assert response.status_code == 400 and "缩短" in response.json()["message"]


def test_distinct_counts_span_pages_of_authorized_records_only(tenants, monkeypatch):
    from apps.log.openapi_service import VictoriaLogsConstants

    group = _group("warehouse", tenants.a.team.id)
    params = {"log_group_id": group.id, "start": "2026-01-01T00:00:00Z", "end": "2026-01-01T00:30:00Z", "distinct_by": "sku"}
    rows = [{"sku": "ax"}, {"sku": "by"}, {"sku": "ax"}, {}, {"sku": "cz"}, {"sku": None}]
    offsets = []

    def read(query, start, end, limit, log_groups, resolved_groups, *, page_offset):
        offsets.append(page_offset)
        assert log_groups == [group.id]
        return rows[page_offset : page_offset + limit]

    monkeypatch.setattr(VictoriaLogsConstants, "QUERY_LIMIT_MAX", 3)
    monkeypatch.setattr(SearchService, "search_logs", staticmethod(read))
    client = APIClient()
    denied = client.get(SEARCH_URL, params, **_auth(tenants.b.token))
    assert not denied.json()["result"] and not offsets
    data = client.get(SEARCH_URL, params, **_auth(tenants.a.token)).json()["data"]
    assert data["aggregation"] == {"field": "sku", "rows": 6, "unique": 3, "missing": 2, "complete": True}
    assert offsets == [0, 2, 4] and data["items"] == []
    assert "ax" not in str(data)

    monkeypatch.setattr("apps.log.openapi_service.MAX_SEARCH_ROWS", 3)
    partial = client.get(SEARCH_URL, params, **_auth(tenants.a.token)).json()["data"]
    assert partial["aggregation"] == {"field": "sku", "rows": 3, "unique": 2, "missing": 0, "complete": False}


def test_window_aggregation_does_not_mix_changed_pages(tenants, monkeypatch):
    from apps.log.openapi_service import VictoriaLogsConstants

    group = _group("bins", tenants.a.team.id)
    params = {"log_group_id": group.id, "start": "2026-01-01T00:00:00Z", "end": "2026-01-01T00:30:00Z", "distinct_by": "aisle"}
    client = APIClient()
    auth = _auth(tenants.a.token)
    monkeypatch.setattr(VictoriaLogsConstants, "QUERY_LIMIT_MAX", 2)
    monkeypatch.setattr(SearchService, "search_logs", staticmethod(lambda *args, **kwargs: [{"aisle": "east"}, {"aisle": "west"}]))
    assert client.get(SEARCH_URL, params, **auth).status_code == 400
    assert client.get(SEARCH_URL, {**params, "cursor": "old"}, **auth).status_code == 400
    monkeypatch.setattr(SearchService, "search_logs", staticmethod(lambda *args, **kwargs: []))
    data = client.get(SEARCH_URL, params, **auth).json()["data"]
    assert data["aggregation"] == {"field": "aisle", "rows": 0, "unique": 0, "missing": 0, "complete": True}
