"""统一 OpenAPI 网关：节点只读目录双租户契约。"""

import json
import uuid
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.base.models import User, UserAPISecret
from apps.core.openapi.tests.contract_plugin import assert_response_contract
from apps.node_mgmt.models import CloudRegion, Collector, Node, NodeComponentVersion, NodeOrganization
from apps.node_mgmt.models.action import CollectorActionTask
from apps.node_mgmt.models.installer import CollectorTask, CollectorTaskNode, ControllerTask, ControllerTaskNode
from apps.node_mgmt.models.package import PackageVersion
from apps.node_mgmt.models.sidecar import CollectorDispatchHold
from apps.node_mgmt.openapi_serializers import NodeListQuerySerializer
from apps.node_mgmt.serializers.installer import ControllerInstallRequestSerializer
from apps.node_mgmt.services.installer import InstallerService
from apps.node_mgmt.services.node import NodeService
from apps.system_mgmt.models import Group, Menu, Role
from apps.system_mgmt.models import User as SystemUser
from apps.system_mgmt.models.operation_log import OperationLog

pytestmark = [pytest.mark.integration, pytest.mark.django_db]

REGIONS_URL = "/openapi/v1/node/cloud-regions"
NODES_URL = "/openapi/v1/node/nodes"
DETAIL_URL = "/openapi/v1/node/nodes/detail"
PACKAGES_URL = "/openapi/v1/node/packages"
INSTALL_URL = "/openapi/v1/node/controllers/install"
COMMAND_URL = "/openapi/v1/node/controllers/install-command"
TASKS_URL = "/openapi/v1/node/install-tasks"
COLLECTOR_INSTALL_URL = "/openapi/v1/node/collectors/install"
OPERATE_URL = "/openapi/v1/node/collectors/operate"
UNINSTALL_URL = "/openapi/v1/node/collectors/uninstall"
BIND_URL = "/openapi/v1/node/configurations/bind"


def _auth(token):
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


def _operation_logs():
    return list(OperationLog.objects.order_by("id"))


def _assert_one_log(summary):
    logs = _operation_logs()
    assert len(logs) == 1
    log = logs[0]
    assert log.app == "node"
    assert log.action_type == "execute"
    assert log.summary == summary
    assert log.outcome == "success"
    assert log.detail["entry"] == "openapi"
    return log


def _grant(system_user):
    names = [
        "cloud_region_list-View",
        "cloud_region_node-View",
        "cloud_region_node-Edit",
        "cloud_region_node-OperateCollector",
        "cloud_region_node-EditMainConfiguration",
    ]
    menu_ids = []
    for name in names:
        menu, _ = Menu.objects.get_or_create(
            name=name,
            app="node",
            defaults={"display_name": name, "url": "", "menu_type": "button"},
        )
        menu_ids.append(menu.id)
    role, _ = Role.objects.update_or_create(name="openapi-node-reader", app="node", defaults={"menu_list": menu_ids})
    system_user.role_list = [role.id]
    system_user.save(update_fields=["role_list"])


def _make_tenant(*, team_name, username, domain, grant=True):
    team = Group.objects.create(name=f"{team_name}-{uuid.uuid4().hex[:8]}")
    user = User.objects.create(username=f"{username}-{uuid.uuid4().hex[:8]}", domain=domain)
    system_user = SystemUser.objects.create(username=user.username, domain=user.domain, group_list=[team.id])
    if grant:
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
        a=_make_tenant(team_name="node-gw-a", username="node-gw-a", domain="a.test.com"),
        b=_make_tenant(team_name="node-gw-b", username="node-gw-b", domain="b.test.com"),
    )


def _region():
    return CloudRegion.objects.create(name=f"region-{uuid.uuid4().hex[:6]}", proxy_address="10.1.1.1:8080")


def _node(region, *, name, organization=None):
    node = Node.objects.create(
        id=f"node-{uuid.uuid4().hex[:8]}",
        name=name,
        ip="10.0.0.8",
        operating_system="linux",
        collector_configuration_directory="/tmp",
        cloud_region=region,
    )
    if organization is not None:
        NodeOrganization.objects.create(node=node, organization=organization)
    return node


def test_node_list_schema_documents_page_bounds():
    fields = NodeListQuerySerializer().fields
    assert fields["page"].min_value == 1
    assert fields["page_size"].default == 20
    assert "team" not in fields
    assert "user" not in fields


def test_both_tenants_see_the_same_cloud_regions(tenants):
    region = _region()

    first = APIClient().get(REGIONS_URL, **_auth(tenants.a.token))
    second = APIClient().get(REGIONS_URL, **_auth(tenants.b.token))

    assert first.status_code == 200, first.json()
    assert second.status_code == 200, second.json()
    first_ids = {item["id"] for item in first.json()["data"]["items"]}
    second_ids = {item["id"] for item in second.json()["data"]["items"]}
    assert region.id in first_ids
    assert region.id in second_ids


def test_cloud_regions_omit_proxy_address(tenants):
    _region()

    response = APIClient().get(REGIONS_URL, **_auth(tenants.a.token))

    assert response.status_code == 200, response.json()
    assert all("proxy_address" not in item for item in response.json()["data"]["items"])


def test_cloud_regions_forged_team_is_rejected(tenants):
    response = APIClient().get(REGIONS_URL, {"team": str(tenants.b.team.id)}, **_auth(tenants.a.token))

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_api_tenant_can_list_own_nodes(tenants):
    region = _region()
    own = _node(region, name="own-node", organization=tenants.a.team.id)
    other = _node(region, name="other-node", organization=tenants.b.team.id)
    unassigned = _node(region, name="loose-node")
    Node.objects.filter(id=own.id).update(updated_at=timezone.now())
    Node.objects.filter(id=other.id).update(updated_at=timezone.now() - timedelta(minutes=5))

    response = APIClient().get(NODES_URL, **_auth(tenants.a.token))

    assert response.status_code == 200, response.json()
    items = {item["id"]: item for item in response.json()["data"]["items"]}
    assert own.id in items
    assert items[own.id]["online"] is True
    assert other.id not in items
    assert unassigned.id not in items


def test_api_tenant_cannot_list_other_org_nodes(tenants):
    region = _region()
    other = _node(region, name="hidden-node", organization=tenants.a.team.id)

    response = APIClient().get(NODES_URL, **_auth(tenants.b.token))

    assert response.status_code == 200, response.json()
    ids = {item["id"] for item in response.json()["data"]["items"]}
    assert other.id not in ids


def test_nodes_forged_team_is_rejected(tenants):
    response = APIClient().get(NODES_URL, {"team": str(tenants.b.team.id)}, **_auth(tenants.a.token))

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_api_tenant_can_read_own_node_detail(tenants):
    region = _region()
    node = _node(region, name="detail-node", organization=tenants.a.team.id)
    collector = Collector.objects.create(
        id=f"col-{uuid.uuid4().hex[:6]}",
        name="telegraf",
        service_type="svc",
        node_operating_system="linux",
        executable_path="/usr/bin/telegraf",
    )
    node.status = {"collectors": [{"collector_id": collector.id, "status": 0}]}
    node.save(update_fields=["status"])
    NodeComponentVersion.objects.create(node=node, component_type="controller", component_id="sidecar", version="1.2.3")

    response = APIClient().get(DETAIL_URL, {"node_id": node.id}, **_auth(tenants.a.token))

    assert response.status_code == 200, response.json()
    data = response.json()["data"]
    assert data["id"] == node.id
    assert data["collectors"] == [{"collector_id": collector.id, "collector_name": "telegraf", "status": 0}]
    assert data["controllers"] == [{"component_id": "sidecar", "version": "1.2.3", "upgradeable": False}]
    assert "collector_configuration_directory" not in data


def test_api_tenant_cannot_read_other_org_node_detail(tenants):
    region = _region()
    node = _node(region, name="secret-node", organization=tenants.a.team.id)

    response = APIClient().get(DETAIL_URL, {"node_id": node.id}, **_auth(tenants.b.token))

    assert response.status_code == 400
    assert response.json()["code"] == "BUSINESS_REJECTED"
    assert response.json()["message"] == "节点不存在"


def test_node_detail_forged_team_is_rejected(tenants):
    response = APIClient().get(
        DETAIL_URL,
        {"node_id": "node-1", "team": str(tenants.b.team.id)},
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"


def test_stale_heartbeat_is_offline(tenants):
    region = _region()
    node = _node(region, name="stale-node", organization=tenants.a.team.id)
    Node.objects.filter(id=node.id).update(updated_at=timezone.now() - timedelta(seconds=120))

    response = APIClient().get(NODES_URL, **_auth(tenants.a.token))

    assert response.status_code == 200, response.json()
    item = next(row for row in response.json()["data"]["items"] if row["id"] == node.id)
    assert item["online"] is False


def test_api_tenant_can_list_packages(tenants):
    package = PackageVersion.objects.create(
        type="controller",
        os="linux",
        object="fusion-collector",
        version=uuid.uuid4().hex[:8],
        name="controller",
    )

    response = APIClient().get(PACKAGES_URL, {"package_type": "controller"}, **_auth(tenants.a.token))

    assert response.status_code == 200, response.json()
    assert package.id in {item["id"] for item in response.json()["data"]["items"]}
    assert "sha256" not in response.json()["data"]["items"][0]


def test_api_tenant_cannot_install_controller_on_other_org_node(tenants, monkeypatch):
    region = _region()
    node = _node(region, name="other", organization=tenants.b.team.id)
    called = {"value": False}

    def _install(*args, **kwargs):
        called["value"] = True
        return 1

    monkeypatch.setattr(InstallerService, "install_controller", staticmethod(_install))
    response = APIClient().post(
        INSTALL_URL,
        {
            "cloud_region_id": region.id,
            "work_node": "work",
            "package_id": 1,
            "cpu_architecture": "x86_64",
            "nodes": [{"ip": "10.1.1.8", "node_id": node.id, "username": "root", "password": "secret-pass"}],
        },
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["message"] == "节点不存在"
    assert called["value"] is False
    assert "secret-pass" not in response.content.decode()
    assert _operation_logs() == []


def test_api_tenant_can_install_controller_for_own_node(tenants, monkeypatch):
    region = _region()
    node = _node(region, name="own", organization=tenants.a.team.id)

    def _valid(self, raise_exception=False):
        self._validated_data = {
            "cloud_region_id": region.id,
            "work_node": "work",
            "package_id": 1,
            "cpu_architecture": "x86_64",
            "nodes": [{"ip": "10.1.1.9", "node_id": node.id, "organizations": [tenants.a.team.id]}],
        }
        return True

    monkeypatch.setattr(ControllerInstallRequestSerializer, "is_valid", _valid)
    monkeypatch.setattr(InstallerService, "install_controller", staticmethod(lambda *args, **kwargs: 41))
    monkeypatch.setattr("apps.node_mgmt.tasks.installer.install_controller", SimpleNamespace(delay=lambda task_id: None))
    response = APIClient().post(
        INSTALL_URL,
        {
            "cloud_region_id": region.id,
            "work_node": "work",
            "package_id": 1,
            "cpu_architecture": "x86_64",
            "nodes": [{"ip": "10.1.1.9", "node_id": node.id, "username": "root", "password": "secret-pass"}],
        },
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 200, response.json()
    assert response.json()["data"] == {"task_id": 41}
    assert "secret-pass" not in response.content.decode()
    log = _assert_one_log("远程安装控制器")
    assert "secret-pass" not in log.summary
    assert "secret-pass" not in json.dumps(log.detail)


def test_install_command_forged_team_is_rejected(tenants):
    response = APIClient().post(
        COMMAND_URL,
        {
            "ip": "10.0.0.1",
            "node_id": "node-1",
            "os": "linux",
            "cpu_architecture": "x86_64",
            "package_id": 1,
            "cloud_region_id": 1,
            "team": 9,
        },
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["code"] == "SCHEMA_INVALID"
    assert _operation_logs() == []


def test_api_tenant_cannot_read_other_org_install_task(tenants):
    region = _region()
    node = _node(region, name="other", organization=tenants.b.team.id)
    task = ControllerTask.objects.create(cloud_region=region, type="install", status="waiting")
    ControllerTaskNode.objects.create(
        task=task,
        node_id=node.id,
        ip=node.ip,
        os="linux",
        organizations=[tenants.b.team.id],
        port=22,
        username="root",
        password="secret-pass",
    )

    query = {"task_type": "controller", "task_id": task.id}
    allowed = APIClient().get(TASKS_URL, query, **_auth(tenants.b.token))
    assert allowed.status_code == 200
    assert_response_contract("GET node/install-tasks", allowed.json()["data"])
    assert "secret-pass" not in allowed.content.decode()
    response = APIClient().get(TASKS_URL, {"task_type": "controller", "task_id": task.id}, **_auth(tenants.a.token))

    assert response.status_code == 400
    assert response.json()["message"] == "任务不存在"
    assert "secret-pass" not in response.content.decode()


def test_api_tenant_can_install_collector_on_own_node(tenants, monkeypatch):
    region = _region()
    node = _node(region, name="own", organization=tenants.a.team.id)
    monkeypatch.setattr(InstallerService, "install_collector", staticmethod(lambda package_id, nodes: 7))
    monkeypatch.setattr("apps.node_mgmt.tasks.installer.install_collector", SimpleNamespace(delay=lambda task_id: None))

    response = APIClient().post(
        COLLECTOR_INSTALL_URL,
        {"package_id": 3, "node_ids": [node.id]},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 200, response.json()
    assert response.json()["data"]["task_id"] == 7
    _assert_one_log("安装采集器")


@pytest.mark.parametrize("operation", ["start", "stop", "restart", "start_component", "stop_component"])
def test_api_tenant_cannot_operate_other_org_collector(tenants, monkeypatch, operation):
    region = _region()
    node = _node(region, name="other", organization=tenants.b.team.id)
    called = {"value": False}

    def _operate(*args, **kwargs):
        called["value"] = True
        return 1

    monkeypatch.setattr(NodeService, "batch_operate_node_collector", staticmethod(_operate))
    response = APIClient().post(
        OPERATE_URL,
        {"node_ids": [node.id], "collector_id": "telegraf", "operation": operation},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["message"] == "节点不存在"
    assert called["value"] is False
    assert _operation_logs() == []


def test_api_tenant_process_stop_does_not_hold_and_component_stop_does(tenants, monkeypatch):
    region = _region()
    node = _node(region, name="own", organization=tenants.a.team.id)
    collector = Collector.objects.create(
        id=f"col-{uuid.uuid4().hex[:6]}",
        name="Telegraf",
        service_type="svc",
        node_operating_system="linux",
        executable_path="/opt/fusion-collectors/bin/telegraf",
    )
    node.status = {"collectors": [{"collector_id": collector.id, "status": 0}]}
    node.save(update_fields=["status"])
    monkeypatch.setattr("apps.node_mgmt.services.node.timeout_collector_action_task.apply_async", lambda *args, **kwargs: None)

    paused = APIClient().post(
        OPERATE_URL,
        {"node_ids": [node.id], "collector_id": collector.id, "operation": "stop"},
        format="json",
        **_auth(tenants.a.token),
    )
    assert paused.status_code == 200, paused.json()
    pause_task = CollectorActionTask.objects.get(id=paused.json()["data"]["task_id"])
    assert pause_task.action == "stop"
    assert not CollectorDispatchHold.objects.filter(node=node, collector=collector).exists()

    stopped = APIClient().post(
        OPERATE_URL,
        {"node_ids": [node.id], "collector_id": collector.id, "operation": "stop_component"},
        format="json",
        **_auth(tenants.a.token),
    )
    assert stopped.status_code == 200, stopped.json()
    stop_task = CollectorActionTask.objects.get(id=stopped.json()["data"]["task_id"])
    assert stop_task.action == "stop_component"
    assert CollectorDispatchHold.objects.filter(node=node, collector=collector).exists()
    logs = _operation_logs()
    assert [log.summary for log in logs] == ["操作采集器", "操作采集器"]
    assert [log.detail["operation"] for log in logs] == ["stop", "stop_component"]
    assert all(log.app == "node" and log.action_type == "execute" and log.outcome == "success" for log in logs)


def test_api_tenant_can_uninstall_collector_on_own_node(tenants, monkeypatch):
    region = _region()
    node = _node(region, name="own", organization=tenants.a.team.id)
    delayed = {}

    def _delay(task_id):
        delayed["task_id"] = task_id

    monkeypatch.setattr("apps.node_mgmt.tasks.installer.uninstall_collector.delay", _delay)
    response = APIClient().post(
        UNINSTALL_URL,
        {"node_ids": [node.id], "collector_id": "telegraf-linux"},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 200, response.json()
    assert response.json()["data"]["task_id"] == delayed["task_id"]
    task = CollectorTask.objects.get(id=delayed["task_id"])
    assert task.type == "uninstall"
    assert task.collector_id == "telegraf-linux"
    assert CollectorTaskNode.objects.filter(task=task, node=node).exists()
    _assert_one_log("卸载采集器")


def test_api_tenant_cannot_uninstall_collector_on_other_org_node(tenants):
    region = _region()
    node = _node(region, name="other", organization=tenants.b.team.id)
    response = APIClient().post(
        UNINSTALL_URL,
        {"node_ids": [node.id], "collector_id": "telegraf-linux"},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 400
    assert response.json()["message"] == "节点不存在"
    assert not CollectorTask.objects.filter(type="uninstall").exists()
    assert _operation_logs() == []


def test_api_tenant_can_bind_configuration_on_own_node(tenants, monkeypatch):
    region = _region()
    node = _node(region, name="own", organization=tenants.a.team.id)
    seen = {}

    def _bind(node_ids, configuration_id):
        seen["node_ids"] = node_ids
        return True, "ok"

    monkeypatch.setattr(NodeService, "batch_binding_node_configuration", staticmethod(_bind))
    response = APIClient().post(
        BIND_URL,
        {"node_ids": [node.id], "collector_configuration_id": "cfg-1"},
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 200, response.json()
    assert seen["node_ids"] == [node.id]
    log = _assert_one_log("绑定采集配置")
    assert log.detail["collector_configuration_id"] == "cfg-1"


def test_install_command_logs_action_without_command_body(tenants, monkeypatch):
    region = _region()
    node = _node(region, name="own", organization=tenants.a.team.id)
    sentinel = "gateway-install-command-sentinel-9f3a"
    monkeypatch.setattr(InstallerService, "get_install_command", staticmethod(lambda *args, **kwargs: sentinel))

    response = APIClient().post(
        COMMAND_URL,
        {
            "ip": node.ip,
            "node_id": node.id,
            "os": "linux",
            "cpu_architecture": "x86_64",
            "package_id": 1,
            "cloud_region_id": region.id,
            "node_name": node.name,
        },
        format="json",
        **_auth(tenants.a.token),
    )

    assert response.status_code == 200, response.content
    assert sentinel in response.content.decode()
    log = _assert_one_log("生成控制器安装命令")
    assert sentinel not in log.summary
    assert sentinel not in json.dumps(log.detail)
    assert "command" not in log.detail
