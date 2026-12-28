"""采集任务数据权限：目录、选择器、列表、对象动作和旧规则兼容。"""

import json

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.base.models import User
from apps.cmdb.constants.constants import PERMISSION_TASK, CollectDriverTypes, CollectPluginTypes
from apps.cmdb.models.collect_model import CollectModels
from apps.cmdb.models.custom_collect_plugin import CustomCollectPlugin
from apps.cmdb.models.scan_model import ScanTask
from apps.cmdb.nats.nats import get_cmdb_module_data, get_cmdb_module_list
from apps.cmdb.services.collect_service import CollectModelService
from apps.cmdb.services.collect_task_permission import prepare_cmdb_rules_for_save, project_legacy_task_rules, remove_collect_task_from_rules
from apps.cmdb.views.collect import CollectModelViewSet
from apps.cmdb.views.scan import ScanTaskViewSet
from apps.system_mgmt.models import Group, GroupDataRule
from apps.system_mgmt.models import User as SystemUser
from apps.system_mgmt.models import UserRule
from apps.system_mgmt.nats.permissions import process_rule_data

pytestmark = pytest.mark.django_db

MENU = {
    "auto_collection-View",
    "auto_collection-Add",
    "auto_collection-Edit",
    "auto_collection-Delete",
    "auto_collection-Execute",
}


def _body(response):
    if hasattr(response, "render"):
        response.render()
        return json.loads(response.rendered_content)
    return json.loads(response.content)


def _user(username, group):
    user = User.objects.create_user(
        username=username,
        password="pass12345",
        domain="domain.com",
        locale="zh-Hans",
        group_list=[{"id": group.id, "name": group.name}],
        roles=[],
    )
    user.is_superuser = False
    user.permission = {"cmdb": set(MENU)}
    SystemUser.objects.create(
        username=username,
        display_name=username,
        email=f"{username}@example.com",
        password="pass12345",
        domain="domain.com",
        group_list=[group.id],
    )
    return user


def _bind_rule(user, group, rules, name):
    rule = GroupDataRule.objects.create(
        name=name,
        app="cmdb",
        group_id=group.id,
        group_name=group.name,
        rules=rules,
    )
    UserRule.objects.create(username=user.username, domain=user.domain, group_rule=rule)
    return rule


def _task(**kwargs):
    payload = {
        "cycle_value_type": "cycle",
        "team": kwargs.pop("team"),
        "is_visible": kwargs.pop("is_visible", True),
        "is_system": kwargs.pop("is_system", False),
    }
    payload.update(kwargs)
    return CollectModels.objects.create(**payload)


@pytest.fixture
def org_pair():
    group = Group.objects.create(name="collect-perm-org", parent_id=0)
    other = Group.objects.create(name="collect-perm-other", parent_id=0)
    return group, other


@pytest.fixture
def tasks(org_pair):
    group, other = org_pair
    team = [group.id]
    plugin = CustomCollectPlugin.objects.create(
        name="现场脚本",
        plugin_id="custom_site_script",
        model_id="host",
        os_type="linux",
        shell="bash",
        content="echo 1",
        content_checksum="sha256:test",
        team=team,
    )
    created = {
        "docker_a": _task(name="Docker A", task_type=CollectPluginTypes.MIDDLEWARE, model_id="docker", driver_type=CollectDriverTypes.JOB, team=team),
        "docker_b": _task(name="Docker B", task_type=CollectPluginTypes.MIDDLEWARE, model_id="docker", driver_type=CollectDriverTypes.JOB, team=team),
        "nginx_c": _task(name="Nginx C", task_type=CollectPluginTypes.MIDDLEWARE, model_id="nginx", driver_type=CollectDriverTypes.JOB, team=team),
        "k8s_d": _task(name="K8S D", task_type=CollectPluginTypes.K8S, model_id="k8s_cluster", driver_type=CollectDriverTypes.PROTOCOL, team=team),
        "vc_e": _task(name="vCenter E", task_type=CollectPluginTypes.VM, model_id="vmware_vc", driver_type=CollectDriverTypes.PROTOCOL, team=team),
        "host_f": _task(name="主机 F", task_type=CollectPluginTypes.HOST, model_id="host", driver_type=CollectDriverTypes.JOB, team=team),
        "ssh_g": _task(
            name="物理服务器 SSH G", task_type=CollectPluginTypes.HOST, model_id="physcial_server", driver_type=CollectDriverTypes.JOB, team=team
        ),
        "ipmi_h": _task(
            name="物理服务器 IPMI H",
            task_type=CollectPluginTypes.PROTOCOL,
            model_id="physcial_server",
            driver_type=CollectDriverTypes.PROTOCOL,
            params={},
            team=team,
        ),
        "custom_i": _task(
            name="自定义脚本 I",
            task_type=CollectPluginTypes.HOST,
            model_id="host",
            driver_type=CollectDriverTypes.JOB,
            params={"custom_plugin_pk": plugin.id},
            team=team,
        ),
        "ip_l": _task(name="IP 发现 L", task_type=CollectPluginTypes.IP, model_id="ip", driver_type=CollectDriverTypes.PROTOCOL, team=team),
        "hidden_j": _task(
            name="不可见 J", task_type=CollectPluginTypes.HOST, model_id="host", driver_type=CollectDriverTypes.JOB, team=team, is_visible=False
        ),
        "system_s": _task(
            name="系统任务 S", task_type=CollectPluginTypes.HOST, model_id="host", driver_type=CollectDriverTypes.JOB, team=team, is_system=True
        ),
        "other_k": _task(
            name="其他组织 K", task_type=CollectPluginTypes.MIDDLEWARE, model_id="docker", driver_type=CollectDriverTypes.JOB, team=[other.id]
        ),
        "plugin": plugin,
    }
    ScanTask.objects.create(name="扫描任务 M", team=team)
    return created


def _request(method, user, group, path="/x/", data=None, query=None):
    factory = APIRequestFactory()
    handler = getattr(factory, method)
    if query:
        path = path + "?" + "&".join(f"{key}={value}" for key, value in query.items())
    request = handler(path) if data is None else handler(path, data=data, format="json")
    request.COOKIES["current_team"] = str(group.id)
    force_authenticate(request, user=user)
    return request


def _list_ids(user, group, query=None):
    request = _request("get", user, group, query=query or {"page_size": 100})
    response = CollectModelViewSet.as_view({"get": "list"})(request)
    payload = _body(response)
    rows = payload.get("items") or payload.get("data") or payload.get("results") or payload
    if isinstance(rows, dict):
        rows = rows.get("items") or rows.get("results") or rows.get("data") or []
    return response.status_code, rows


def test_catalog_matches_collect_tree_and_picker_filters_by_collect_object(org_pair, tasks):
    group, _other = org_pair
    catalog = get_cmdb_module_list(locale="zh-CN", group_id=group.id)
    task_module = next(item for item in catalog if item["name"] == PERMISSION_TASK)
    groups = {child["name"]: child for child in task_module["children"]}
    assert "容器" == groups["k8s"]["display_name"]
    docker_ids = {child["name"] for child in groups["k8s"]["children"]}
    assert "docker" in docker_ids
    assert "nginx" not in docker_ids
    assert "custom_site_script" in {child["name"] for child in groups["custom_script"]["children"]}

    docker_picker = get_cmdb_module_data(PERMISSION_TASK, "docker", 1, 50, group.id)
    nginx_picker = get_cmdb_module_data(PERMISSION_TASK, "nginx", 1, 50, group.id)
    ipmi_picker = get_cmdb_module_data(PERMISSION_TASK, "physcial_server_ipmi", 1, 50, group.id)
    redfish_picker = get_cmdb_module_data(PERMISSION_TASK, "physcial_server_redfish", 1, 50, group.id)
    ssh_picker = get_cmdb_module_data(PERMISSION_TASK, "physcial_server", 1, 50, group.id)
    ip_picker = get_cmdb_module_data(PERMISSION_TASK, "ip_discovery", 1, 50, group.id)
    custom_picker = get_cmdb_module_data(PERMISSION_TASK, "custom_site_script", 1, 50, group.id)
    host_picker = get_cmdb_module_data(PERMISSION_TASK, "host", 1, 50, group.id)

    docker_names = {item["name"] for item in docker_picker["items"]}
    assert any(name.endswith("Docker A") for name in docker_names)
    assert any(name.endswith("Docker B") for name in docker_names)
    assert not any("Nginx" in name for name in docker_names)
    assert not any("其他组织" in name for name in docker_names)
    assert {item["id"] for item in nginx_picker["items"]} == {str(tasks["nginx_c"].id)}
    assert {item["id"] for item in ipmi_picker["items"]} == {str(tasks["ipmi_h"].id)}
    assert str(tasks["ipmi_h"].id) not in {item["id"] for item in redfish_picker["items"]}
    assert {item["id"] for item in ssh_picker["items"]} == {str(tasks["ssh_g"].id)}
    assert {item["id"] for item in ip_picker["items"]} == {str(tasks["ip_l"].id)}
    assert {item["id"] for item in custom_picker["items"]} == {str(tasks["custom_i"].id)}
    host_ids = {item["id"] for item in host_picker["items"]}
    assert str(tasks["host_f"].id) in host_ids
    assert str(tasks["custom_i"].id) not in host_ids
    assert str(tasks["hidden_j"].id) not in host_ids
    assert str(tasks["system_s"].id) not in host_ids


def test_named_view_grant_limits_list_detail_and_actions(org_pair, tasks):
    group, _other = org_pair
    user = _user("named-view", group)
    docker_a = tasks["docker_a"]
    docker_b = tasks["docker_b"]
    _bind_rule(
        user,
        group,
        {"task": {"k8s": {"docker": [{"id": str(docker_a.id), "name": docker_a.name, "permission": ["View"]}]}}},
        "named-view-rule",
    )

    status_code, rows = _list_ids(user, group)
    assert status_code == 200
    ids = {row["id"] for row in rows}
    assert ids == {docker_a.id}
    assert rows[0]["permissions"] == ["View"]

    retrieve = CollectModelViewSet.as_view({"get": "retrieve"})(_request("get", user, group), pk=docker_a.id)
    assert retrieve.status_code == 200
    denied_b = CollectModelViewSet.as_view({"get": "retrieve"})(_request("get", user, group), pk=docker_b.id)
    assert denied_b.status_code in {403, 404}

    for action_name, method in (
        ("update", "put"),
        ("partial_update", "patch"),
        ("destroy", "delete"),
        ("set_enabled", "post"),
        ("exec_task", "post"),
        ("collect_now", "post"),
        ("access_check", "post"),
    ):
        response = CollectModelViewSet.as_view({method: action_name})(
            _request(method, user, group, data={"enabled": False, "name": docker_a.name}),
            pk=docker_a.id,
        )
        assert response.status_code in {403, 400} or _body(response).get("result") is False

    names = CollectModelViewSet.as_view({"get": "collect_task_names"})(_request("get", user, group))
    name_ids = {item["id"] for item in _body(names)["data"]}
    assert name_ids == {docker_a.id}

    overview = CollectModelViewSet.as_view({"get": "task_overview"})(_request("get", user, group))
    assert _body(overview)["data"]["total"] == 1


def test_named_operate_and_object_all_and_union(org_pair, tasks):
    group, _other = org_pair
    docker_a = tasks["docker_a"]
    docker_b = tasks["docker_b"]
    nginx_c = tasks["nginx_c"]

    operate_user = _user("named-operate", group)
    _bind_rule(
        operate_user,
        group,
        {"task": {"k8s": {"docker": [{"id": str(docker_a.id), "permission": ["View", "Operate"]}]}}},
        "named-operate-rule",
    )
    _status, rows = _list_ids(operate_user, group)
    assert {row["id"] for row in rows} == {docker_a.id}
    assert "Operate" in rows[0]["permissions"]
    enabled = CollectModelViewSet.as_view({"post": "set_enabled"})(
        _request("post", operate_user, group, data={"enabled": False}),
        pk=docker_a.id,
    )
    assert enabled.status_code == 200

    all_user = _user("docker-all", group)
    _bind_rule(
        all_user,
        group,
        {
            "task": {
                "k8s": {"docker": [{"id": "0", "permission": ["View", "Operate"]}]},
                "middleware": {"nginx": [{"id": "-1", "permission": []}]},
            }
        },
        "docker-all-rule",
    )
    _status, rows = _list_ids(all_user, group)
    ids = {row["id"] for row in rows}
    assert docker_a.id in ids and docker_b.id in ids
    assert nginx_c.id not in ids

    union_user = _user("union-user", group)
    _bind_rule(
        union_user,
        group,
        {"task": {"k8s": {"docker": [{"id": str(docker_a.id), "permission": ["View"]}]}}},
        "union-view",
    )
    _bind_rule(
        union_user,
        group,
        {"task": {"k8s": {"docker": [{"id": str(docker_a.id), "permission": ["View", "Operate"]}]}}},
        "union-operate",
    )
    _status, rows = _list_ids(union_user, group)
    assert rows[0]["permissions"] == ["View", "Operate"] or set(rows[0]["permissions"]) == {"View", "Operate"}

    mixed_user = _user("all-view-named-operate", group)
    _bind_rule(
        mixed_user,
        group,
        {
            "task": {
                "k8s": {
                    "docker": [
                        {"id": "0", "permission": ["View"]},
                        {"id": str(docker_a.id), "permission": ["View", "Operate"]},
                    ]
                }
            }
        },
        "all-view-named-operate",
    )
    _status, rows = _list_ids(mixed_user, group)
    mixed_row = next(row for row in rows if row["id"] == docker_a.id)
    assert "Operate" in mixed_row["permissions"]
    enabled = CollectModelViewSet.as_view({"post": "set_enabled"})(
        _request("post", mixed_user, group, data={"enabled": False}),
        pk=docker_a.id,
    )
    assert enabled.status_code == 200


def test_empty_rule_fails_closed_and_no_rule_keeps_org_scope(org_pair, tasks):
    group, _other = org_pair
    empty_user = _user("empty-rule", group)
    _bind_rule(empty_user, group, {"task": {"k8s": {"docker": [{"id": "-1", "permission": []}]}}}, "empty-rule")
    _status, rows = _list_ids(empty_user, group)
    assert rows == []

    open_user = _user("no-rule", group)
    _status, rows = _list_ids(open_user, group)
    ids = {row["id"] for row in rows}
    assert tasks["docker_a"].id in ids
    assert tasks["nginx_c"].id in ids
    assert tasks["other_k"].id not in ids
    assert tasks["system_s"].id not in ids

    admin_user = _user("admin-user", group)
    admin_user.is_superuser = True
    _status, rows = _list_ids(admin_user, group)
    admin_ids = {row["id"] for row in rows}
    assert tasks["docker_a"].id in admin_ids
    assert tasks["nginx_c"].id in admin_ids
    assert tasks["other_k"].id not in admin_ids


def test_legacy_host_rule_and_projection(org_pair, tasks):
    group, _other = org_pair
    user = _user("legacy-host", group)
    host_f = tasks["host_f"]
    ssh_g = tasks["ssh_g"]
    docker_a = tasks["docker_a"]
    rule = _bind_rule(
        user,
        group,
        {"task": {"host": [{"id": str(host_f.id), "name": host_f.name, "permission": ["View"]}]}},
        "legacy-host-rule",
    )
    _status, rows = _list_ids(user, group)
    assert {row["id"] for row in rows} == {host_f.id}

    projected = project_legacy_task_rules(rule.rules, group_id=group.id)
    assert "host" not in projected["task"] or not isinstance(projected["task"].get("host"), list)
    host_leaf = projected["task"]["host_manage"]["host"]
    assert any(str(item["id"]) == str(host_f.id) for item in host_leaf)

    all_user = _user("legacy-all-host", group)
    _bind_rule(
        all_user,
        group,
        {"task": {"host": [{"id": "0", "permission": ["View", "Operate"]}]}},
        "legacy-all-host",
    )
    _status, rows = _list_ids(all_user, group)
    ids = {row["id"] for row in rows}
    assert host_f.id in ids and ssh_g.id in ids
    assert docker_a.id not in ids

    mixed_user = _user("legacy-and-new", group)
    _bind_rule(
        mixed_user,
        group,
        {
            "task": {
                "host": [{"id": str(host_f.id), "permission": ["View"]}],
                "host_manage": {"host": [{"id": str(host_f.id), "permission": ["View", "Operate"]}]},
            }
        },
        "legacy-and-new",
    )
    _status, rows = _list_ids(mixed_user, group)
    assert {row["id"] for row in rows} == {host_f.id}
    assert "Operate" in rows[0]["permissions"]


def test_legacy_middleware_and_k8s_projection_and_save(org_pair, tasks):
    group, _other = org_pair
    docker_a = tasks["docker_a"]
    projected = project_legacy_task_rules(
        {"task": {"middleware": [{"id": str(docker_a.id), "name": docker_a.name, "permission": ["View"]}]}},
        group_id=group.id,
    )
    docker_leaf = projected["task"]["k8s"]["docker"]
    assert any(str(item["id"]) == str(docker_a.id) for item in docker_leaf)
    assert "nginx" not in projected["task"].get("middleware", {})

    nginx_projected = project_legacy_task_rules(
        {"task": {"middleware": [{"id": str(tasks["nginx_c"].id), "name": tasks["nginx_c"].name, "permission": ["View"]}]}},
        group_id=group.id,
    )
    assert isinstance(nginx_projected["task"]["middleware"], dict)
    assert any(str(item["id"]) == str(tasks["nginx_c"].id) for item in nginx_projected["task"]["middleware"]["nginx"])

    k8s_projected = project_legacy_task_rules(
        {"task": {"k8s": [{"id": "0", "permission": ["View", "Operate"]}]}},
        group_id=group.id,
    )
    assert isinstance(k8s_projected["task"]["k8s"], dict)
    assert k8s_projected["task"]["k8s"]["k8s_cluster"][0]["id"] == "0"

    catalog = get_cmdb_module_list(locale="zh-CN", group_id=group.id)
    saved = prepare_cmdb_rules_for_save(
        {"task": {"middleware": [{"id": str(docker_a.id), "permission": ["View"]}]}},
        {"task": {"middleware": [{"id": str(docker_a.id), "permission": ["View"]}]}},
        group.id,
        catalog,
    )
    assert isinstance(saved["task"]["k8s"], dict)
    assert any(str(item["id"]) == str(docker_a.id) for item in saved["task"]["k8s"]["docker"])
    assert not isinstance(saved["task"].get("middleware"), list)

    saved_user = _user("saved-legacy", group)
    _bind_rule(saved_user, group, saved, "saved-legacy-rule")
    _status, rows = _list_ids(saved_user, group)
    assert {row["id"] for row in rows} == {docker_a.id}


def test_create_requires_object_all_operate_and_delete_cleans_nested_id(org_pair, tasks):
    group, _other = org_pair
    docker_a = tasks["docker_a"]
    named_user = _user("named-create", group)
    _bind_rule(
        named_user,
        group,
        {"task": {"k8s": {"docker": [{"id": str(docker_a.id), "permission": ["View", "Operate"]}]}}},
        "named-create-rule",
    )
    denied = CollectModelViewSet.as_view({"post": "create"})(
        _request(
            "post",
            named_user,
            group,
            data={
                "name": "Docker New",
                "task_type": CollectPluginTypes.MIDDLEWARE,
                "model_id": "docker",
                "driver_type": CollectDriverTypes.JOB,
                "cycle_value_type": "cycle",
                "team": [group.id],
            },
        )
    )
    assert denied.status_code in {400, 403} or _body(denied).get("result") is False

    all_user = _user("all-create", group)
    _bind_rule(
        all_user,
        group,
        {"task": {"k8s": {"docker": [{"id": "0", "permission": ["View", "Operate"]}]}}},
        "all-create-rule",
    )
    from unittest.mock import patch

    with patch("apps.cmdb.services.collect_service.NodeMgmt"), patch(
        "apps.cmdb.services.collect_service.CeleryUtils.create_or_update_periodic_task"
    ), patch("apps.cmdb.services.collect_service.CeleryUtils.delete_periodic_task"), patch(
        "apps.cmdb.services.collect_service.create_change_record"
    ), patch.object(
        CollectModelService,
        "schedule_first_collection_if_needed",
        return_value=None,
    ):
        created = CollectModelViewSet.as_view({"post": "create"})(
            _request(
                "post",
                all_user,
                group,
                data={
                    "name": "Docker All New",
                    "task_type": CollectPluginTypes.MIDDLEWARE,
                    "model_id": "docker",
                    "driver_type": CollectDriverTypes.JOB,
                    "cycle_value_type": "cycle",
                    "timeout": 60,
                    "input_method": 0,
                    "team": [group.id],
                    "scan_cycle": {"value_type": "cycle", "value": "30"},
                    "access_point": [{"id": "node-1", "cloud": 1}],
                    "ip_range": "10.0.0.18",
                    "credential": [{"username": "docker-user", "password": "secret-value", "port": 22}],
                    "params": {},
                },
            )
        )
    created_body = _body(created)
    assert created.status_code == 200 or created_body.get("result") is True
    created_id = created_body.get("data")
    _status, rows = _list_ids(all_user, group)
    assert created_id in {row["id"] for row in rows}

    rule = GroupDataRule.objects.create(
        name="cleanup-rule",
        app="cmdb",
        group_id=group.id,
        group_name=group.name,
        rules={
            "task": {
                "host": [{"id": str(tasks["host_f"].id), "permission": ["View"]}],
                "k8s": {"docker": [{"id": str(docker_a.id), "permission": ["View"]}]},
            }
        },
    )
    remove_collect_task_from_rules([group.id], docker_a.id)
    rule.refresh_from_db()
    docker_rows = rule.rules["task"]["k8s"]["docker"]
    assert all(str(item.get("id")) != str(docker_a.id) for item in docker_rows)
    remove_collect_task_from_rules([group.id], tasks["host_f"].id)
    rule.refresh_from_db()
    host_rows = rule.rules["task"]["host"]
    assert all(str(item.get("id")) != str(tasks["host_f"].id) for item in host_rows)


def test_scan_list_ignores_collect_task_named_grants(org_pair, tasks):
    group, _other = org_pair
    user = _user("scan-user", group)
    _bind_rule(
        user,
        group,
        {"task": {"k8s": {"docker": [{"id": str(tasks["docker_a"].id), "permission": ["View"]}]}}},
        "scan-rule",
    )
    request = _request("get", user, group, query={"page_size": 50})
    response = ScanTaskViewSet.as_view({"get": "list"})(request)
    payload = _body(response)
    rows = payload.get("items") or payload.get("data") or payload.get("results") or payload
    if isinstance(rows, dict):
        rows = rows.get("items") or rows.get("results") or rows.get("data") or []
    names = {row["name"] for row in rows}
    assert "扫描任务 M" in names
    assert process_rule_data({"k8s": {"docker": []}})[0] == ["View", "Operate"]


def test_collect_task_names_maps_ip_and_custom_plugin(org_pair, tasks):
    group, _other = org_pair
    user = _user("names-user", group)
    response = CollectModelViewSet.as_view({"get": "collect_task_names"})(_request("get", user, group))
    rows = {item["id"]: item for item in _body(response)["data"]}
    assert rows[tasks["ip_l"].id]["plugin"] == "ip_discovery"
    assert rows[tasks["custom_i"].id]["plugin"] == "custom_site_script"
    assert rows[tasks["ipmi_h"].id]["plugin"] == "physcial_server_ipmi"


def test_k8s_tolerations_require_operate_grant(org_pair, tasks, monkeypatch):
    from apps.cmdb.views.k8s_setup import K8sSetupViewSet

    group, _other = org_pair
    cluster_id = "p398-cluster"
    original = [{"key": "dedicated", "effect": "NoSchedule", "value": "db"}]
    written = [{"key": "workload", "effect": "NoExecute"}]
    task = _task(
        name="K8S tolerate",
        task_type=CollectPluginTypes.K8S,
        model_id="k8s_cluster",
        driver_type=CollectDriverTypes.PROTOCOL,
        team=[group.id],
        params={"collector_cluster_id": cluster_id, "tolerations": original},
    )

    class _CloudRegion:
        def get_cloud_region_public_config(self, cloud_region_id):
            return {"NODE_SERVER_URL": "https://cloud-region.example"}

    monkeypatch.setattr("apps.rpc.node_mgmt.NodeMgmt", lambda: _CloudRegion())
    monkeypatch.setattr(
        "apps.cmdb.services.k8s_setup.InfraService.generate_install_token",
        lambda *args, **kwargs: "scoped-test-token",
    )

    def _install(user):
        request = _request(
            "post",
            user,
            group,
            data={"collector_cluster_id": cluster_id, "cloud_region_id": 9, "tolerations": written},
        )
        return K8sSetupViewSet.as_view({"post": "install_command"})(request)

    view_user = _user("k8s-view", group)
    view_user.permission = {"cmdb": set(MENU) | {"auto_collection-Execute"}}
    _bind_rule(
        view_user,
        group,
        {"task": {"k8s": {"k8s_cluster": [{"id": str(task.id), "permission": ["View"]}]}}},
        "k8s-view-rule",
    )
    assert _install(view_user).status_code == 200
    task.refresh_from_db()
    assert task.params["tolerations"] == original

    operate_user = _user("k8s-operate", group)
    operate_user.permission = {"cmdb": set(MENU) | {"auto_collection-Execute"}}
    _bind_rule(
        operate_user,
        group,
        {"task": {"k8s": {"k8s_cluster": [{"id": str(task.id), "permission": ["View", "Operate"]}]}}},
        "k8s-operate-rule",
    )
    assert _install(operate_user).status_code == 200
    task.refresh_from_db()
    assert task.params["tolerations"] == written
