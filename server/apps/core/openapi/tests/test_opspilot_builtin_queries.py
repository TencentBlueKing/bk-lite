"""OpsPilot 内置查询的目录交集和双租户组织口径。"""

import uuid
from unittest.mock import patch

import pytest

from apps.cmdb.open_api.services import serialize_instance
from apps.core.openapi.opspilot_builtin_scope import CATALOG_ENDPOINT, opspilot_builtin_scope
from apps.core.openapi.testing import acting_headers, bearer, create_api_tenant, create_system_tenant
from apps.opspilot.harness.tool_search import EndpointIndex
from apps.system_mgmt.models import Group, Menu, Role
from apps.system_mgmt.models import User as SystemUser

pytestmark = [pytest.mark.django_db]

CATALOG_URL = "/openapi/v1/system-mgmt/openapi-catalog"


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
        name=f"openapi-{app}-{system_user.username}",
        app=app,
        defaults={"menu_list": menu_ids},
    )
    system_user.role_list = [role.id]
    system_user.save(update_fields=["role_list"])


def _tenant(app, names):
    team = Group.objects.create(name=f"{app}-{uuid.uuid4().hex[:8]}")
    user, token = create_api_tenant(team.id, username=f"{app}-{uuid.uuid4().hex[:8]}")
    system_user = SystemUser.objects.get(username=user.username, domain=user.domain)
    _grant(system_user, app, names)
    return team, token


def _groups(permission_map):
    return sorted(str(key) for key in (permission_map or {}))


def test_catalog_returns_permission_intersection_without_itself(client):
    team = Group.objects.create(name=f"cat-{uuid.uuid4().hex[:8]}")
    user, token = create_system_tenant(team.id)
    headers = acting_headers(token, user, team.id)
    denied = client.get(CATALOG_URL, {"user": user.username}, **headers)
    assert denied.status_code == 400

    empty = client.get(CATALOG_URL, **headers)
    assert empty.status_code == 200
    payload = empty.json()["data"]
    assert payload["endpoints"] == []
    assert "organization" not in payload
    assert "team" not in payload

    admin_team = Group.objects.create(name=f"cat-admin-{uuid.uuid4().hex[:8]}")
    admin_user, admin_token = create_system_tenant(admin_team.id, system_id=f"catalog-{uuid.uuid4().hex[:8]}")
    admin_role, _ = Role.objects.get_or_create(name="admin", app="", defaults={"menu_list": []})
    SystemUser.objects.filter(username=admin_user.username, domain=admin_user.domain).update(role_list=[admin_role.id])
    allowed = client.get(CATALOG_URL, **acting_headers(admin_token, admin_user, admin_team.id))
    assert allowed.status_code == 200
    rows = allowed.json()["data"]["endpoints"]
    paths = {f"{row['method']} {row['path']}" for row in rows}
    assert CATALOG_ENDPOINT not in paths
    assert "GET monitor/metrics/history" in paths
    assert "GET monitor/metrics/trend" not in paths
    assert "GET cmdb/instances" in paths
    assert rows
    assert {"method", "path", "summary", "request_schema"} <= set(rows[0])
    search = next(row for row in rows if row["path"] == "log/search")
    assert ':="' in search["request_schema"]["properties"]["query"]["description"]


def test_builtin_trace_queries_require_acting_users_menu(client):
    team = Group.objects.create(name=f"apm-{uuid.uuid4().hex[:8]}")
    user, token = create_system_tenant(team.id, scope=opspilot_builtin_scope())
    headers = acting_headers(token, user, team.id)
    assert client.get(CATALOG_URL, **headers).json()["data"]["endpoints"] == []
    assert client.get("/openapi/v1/apm/traces/detail", {"trace_id": "a" * 32}, **headers).status_code == 403
    _grant(SystemUser.objects.get(username=user.username, domain=user.domain), "apm", ["traces-View"])
    rows = client.get(CATALOG_URL, **headers).json()["data"]["endpoints"]
    assert {(row["method"], row["path"]) for row in rows} == {("GET", "apm/traces"), ("GET", "apm/traces/detail")}
    index = EndpointIndex({}, rows)
    assert "GET apm/traces" in index.search("分布式追踪")
    assert index.search("链路详情")[:1] == ["GET apm/traces/detail"]
    assert "GET apm/traces/detail" in index.search("span")


def test_builtin_cmdb_queries_keep_each_tenant_org(client):
    team_a, token_a = _tenant("cmdb", ["search-View", "asset_info-View"])
    team_b, token_b = _tenant("cmdb", ["search-View", "asset_info-View"])
    calls = {
        "/openapi/v1/cmdb/fulltext-search": {"search": "host"},
        "/openapi/v1/cmdb/fulltext-search/stats": {"search": "host"},
        "/openapi/v1/cmdb/fulltext-search/by-model": {"search": "host", "model_id": "host"},
        "/openapi/v1/cmdb/topo/lite": {"inst_uuid": "11111111-1111-4111-8111-111111111111"},
        "/openapi/v1/cmdb/topo/expand": {"inst_uuid": "11111111-1111-4111-8111-111111111111"},
    }

    observed = []
    row = {"inst_uuid": "11111111-1111-4111-8111-111111111111", "model_id": "host", "inst_name": "host"}

    def _scoped(search, permission_map, creator="", case_sensitive=False, **paging):
        observed.append(_groups(permission_map))
        if paging:
            return {**paging, "count": 1, "items": [row]}
        return [row]

    def _stats(search, permission_map, creator="", case_sensitive=False):
        observed.append(_groups(permission_map))
        return {"total": 1, "model_stats": [{"model_id": "host", "count": 1}]}

    def _by_model(search, model_id, permission_map, creator="", page=1, page_size=20, case_sensitive=False, include_count=True):
        observed.append(_groups(permission_map))
        return {"model_id": model_id, "page": page, "page_size": page_size, "total": 1, "data": [row]}

    def _topo(*args, **kwargs):
        observed.append(_groups(kwargs.get("permission_map")))
        return {"src_result": row, "dst_result": {}}

    with (
        patch("apps.cmdb.openapi_api.InstanceManage.fulltext_search", side_effect=_scoped),
        patch("apps.cmdb.openapi_api.InstanceManage.fulltext_search_stats", side_effect=_stats),
        patch("apps.cmdb.openapi_api.InstanceManage.fulltext_search_by_model", side_effect=_by_model),
        patch("apps.cmdb.openapi_api.InstanceManage.topo_search_lite_by_uuid", side_effect=_topo),
        patch("apps.cmdb.openapi_api.InstanceManage.topo_search_expand_by_uuid", side_effect=_topo),
    ):
        for path, query in calls.items():
            own = client.get(path, query, **bearer(token_a))
            other = client.get(
                path,
                query,
                **bearer(token_a),
                HTTP_X_BKLITE_ACTING_TEAM=str(team_b.id),
            )
            cross = client.get(path, query, **bearer(token_b))
            assert own.status_code == 200, own.content
            assert other.status_code == 200, other.content
            assert cross.status_code == 200, cross.content
            groups_a, forged, groups_b = observed[-3:]
            assert str(team_a.id) in groups_a and str(team_b.id) not in groups_a
            assert forged == groups_a
            assert str(team_b.id) in groups_b and str(team_a.id) not in groups_b
            if "fulltext-search" in path:
                data = client.get(path, {**query, "page_size": 1}, **bearer(token_a)).json()["data"]
                assert data["count"] == data["page_size"] == data["page"] == len(data["items"]) == 1
                assert observed[-1] == groups_a


def test_builtin_monitor_queries_keep_each_tenant_org(client):
    team_a, token_a = _tenant("monitor", ["view_list-View"])
    team_b, token_b = _tenant("monitor", ["view_list-View"])
    calls = {
        "/openapi/v1/monitor/hosts/snapshot": {"instance_ids": "1"},
        "/openapi/v1/monitor/hosts/top": {
            "metric_type": "cpu",
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-01T01:00:00Z",
        },
        "/openapi/v1/monitor/instances/metrics": {"monitor_obj_id": "1", "instance_id": "1"},
        "/openapi/v1/monitor/policy-alerts/active": {},
        "/openapi/v1/monitor/policy-alerts/segments": {
            "monitor_obj_id": "1",
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-01T01:00:00Z",
        },
    }

    observed = []
    page = {"count": 0, "items": [], "page": 1, "page_size": 20}
    snapshot = dict.fromkeys(("avg_cpu", "avg_disk", "avg_memory", "max_cpu", "max_cpu_host", "max_memory", "max_memory_host"))
    snapshot.update(host_count=0, cpu_host_count=0, memory_host_count=0, disk_host_count=0)

    def scoped(data):
        def query(*args, **kwargs):
            observed.append(kwargs["user_info"]["team"])
            return {"result": True, "message": "", "data": data}

        return query

    with (
        patch("apps.monitor.openapi_api.get_host_resource_snapshot", side_effect=scoped(snapshot)),
        patch("apps.monitor.openapi_api.get_host_resource_top_by_time", side_effect=scoped([])),
        patch("apps.monitor.openapi_api.monitor_instance_metrics", side_effect=scoped(dict(page, instance_id="1", monitor_obj_id="1"))),
        patch("apps.monitor.openapi_api.query_latest_active_alerts", side_effect=scoped(dict(page, max_level=None, instance_summaries=[]))),
        patch("apps.monitor.openapi_api.query_monitor_alert_segments", side_effect=scoped(page)),
    ):
        for path, query in calls.items():
            own = client.get(path, query, **bearer(token_a))
            forged = client.get(path, query, **bearer(token_a), HTTP_X_BKLITE_ACTING_TEAM=str(team_b.id))
            cross = client.get(path, query, **bearer(token_b))
            assert own.status_code == 200, own.content
            assert forged.status_code == 200, forged.content
            assert cross.status_code == 200, cross.content
            assert observed[-3:] == [team_a.id, team_a.id, team_b.id]


def test_metric_range_rejects_both_instance_forms(client):
    _team, token = _tenant("monitor", ["view_list-View"])
    both = client.get(
        "/openapi/v1/monitor/metrics/range",
        {
            "instance_id": "1",
            "instance_ids": "2",
            "metric_id": "1",
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-01T01:00:00Z",
        },
        **bearer(token),
    )
    missing = client.get(
        "/openapi/v1/monitor/metrics/range",
        {
            "metric_id": "1",
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-01T01:00:00Z",
        },
        **bearer(token),
    )
    assert both.status_code == 400
    assert "不能同时" in both.json()["message"]
    assert missing.status_code == 400
    assert "至少提供一个" in missing.json()["message"]


def test_serialize_instance_keeps_monitor_id_only_when_present():
    assert "monitor_id" not in serialize_instance({"inst_name": "host"})
    assert "monitor_id" not in serialize_instance({"inst_name": "host", "monitor_id": ""})
    assert serialize_instance({"inst_name": "host", "monitor_id": 12})["monitor_id"] == "12"
