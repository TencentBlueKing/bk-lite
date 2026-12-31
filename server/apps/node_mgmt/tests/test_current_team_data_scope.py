import json
from types import SimpleNamespace

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.core.utils import current_team_scope
from apps.node_mgmt.models.action import CollectorActionTask, CollectorActionTaskNode
from apps.node_mgmt.models.installer import (
    CollectorTask,
    CollectorTaskNode,
    ControllerManualInstall,
    ControllerManualInstallHost,
    ControllerTask,
    ControllerTaskNode,
)
from apps.node_mgmt.models.sidecar import CloudRegion, Collector, CollectorConfiguration, Node, NodeOrganization, SidecarApiToken
from apps.node_mgmt.services import node as node_service
from apps.node_mgmt.services.installer import InstallerService
from apps.node_mgmt.utils import permission as node_permission
from apps.node_mgmt.utils.task_result_schema import project_task_status_from_summary
from apps.node_mgmt.utils.token_auth import generate_node_token
from apps.node_mgmt.views import collector_configuration as collector_configuration_view
from apps.node_mgmt.views import installer as installer_view
from apps.node_mgmt.views import node as node_view
from apps.system_mgmt.models import Group


@pytest.fixture(autouse=True)
def active_test_groups(db):
    Group.objects.get_or_create(id=1, defaults={"name": "Team 1", "parent_id": 0})
    Group.objects.get_or_create(id=2, defaults={"name": "Team 2", "parent_id": 0})


class _ScopedSystemMgmt:
    data_team_ids = [1]
    assignable_team_ids = [1]

    def __init__(self, *args, **kwargs):
        pass

    def get_authorized_groups_scoped(self, actor_context, include_children=False):
        return {"result": True, "data": self.data_team_ids}

    def get_assignable_groups(self, actor_context):
        return {"result": True, "data": self.assignable_team_ids}


def _request(data=None, *, permissions=(), method="post"):
    request = getattr(APIRequestFactory(), method)("/node-mgmt/test", data or {}, format="json")
    request.COOKIES["current_team"] = "1"
    request.COOKIES["include_children"] = "0"
    user = SimpleNamespace(
        username="admin",
        domain="domain.com",
        locale="en",
        is_superuser=True,
        is_authenticated=True,
        group_list=[1, 2],
        permission={"node": set(permissions)},
    )
    force_authenticate(request, user=user)
    request.user = user
    return request


def _response_data(response):
    return json.loads(response.content)["data"]


def _region(name):
    return CloudRegion.objects.create(
        name=name,
        created_by="tester",
        updated_by="tester",
    )


def _node(region, node_id, organization):
    node = Node.objects.create(
        id=node_id,
        name=node_id,
        ip=f"10.0.0.{organization}",
        operating_system="linux",
        cpu_architecture="x86_64",
        collector_configuration_directory="/etc/collector",
        cloud_region=region,
        created_by="tester",
        updated_by="tester",
    )
    NodeOrganization.objects.create(node=node, organization=organization)
    return node


def _patch_broad_permission(monkeypatch):
    monkeypatch.setattr(node_permission, "SystemMgmt", _ScopedSystemMgmt)
    monkeypatch.setattr(current_team_scope, "SystemMgmt", _ScopedSystemMgmt)
    monkeypatch.setattr(
        node_permission,
        "get_node_data_permission",
        lambda *args, **kwargs: {"team": [1, 2], "instance": []},
    )


@pytest.mark.django_db
def test_superuser_node_queryset_excludes_sibling_team(monkeypatch):
    region = _region("node-current-team")
    current_node = _node(region, "node-current", 1)
    _node(region, "node-sibling", 2)
    _patch_broad_permission(monkeypatch)

    result_ids = set(node_permission.get_authorized_node_queryset(_request()).values_list("id", flat=True))

    assert result_ids == {current_node.id}


@pytest.mark.django_db
def test_node_service_superuser_scope_intersects_object_permission(monkeypatch):
    region = _region("node-service-current-team")
    current_node = _node(region, "service-node-current", 1)
    _node(region, "service-node-sibling", 2)
    monkeypatch.setattr(node_service, "SystemMgmt", _ScopedSystemMgmt)
    monkeypatch.setattr(
        node_service,
        "get_node_data_permission",
        lambda *args, **kwargs: {"team": [1, 2], "instance": []},
    )

    result = node_service.NodeService.get_authorized_nodes_by_ids(
        ["service-node-current", "service-node-sibling"],
        permission_data={
            "username": "admin",
            "domain": "domain.com",
            "current_team": 1,
            "include_children": False,
            "is_superuser": True,
        },
    )

    assert result == [
        {
            "id": current_node.id,
            "name": current_node.name,
            "ip": current_node.ip,
            "node_type": current_node.node_type,
            "organization_ids": [1],
        }
    ]


@pytest.mark.django_db
def test_execution_target_projection_adds_runtime_fields_without_changing_legacy_dto(monkeypatch):
    region = _region("node-execution-target")
    current_node = _node(region, "execution-target-current", 1)
    monkeypatch.setattr(node_service, "SystemMgmt", _ScopedSystemMgmt)
    monkeypatch.setattr(
        node_service,
        "get_node_data_permission",
        lambda *args, **kwargs: {"team": [1], "instance": []},
    )
    permission_data = {
        "username": "admin",
        "domain": "domain.com",
        "current_team": 1,
        "include_children": False,
        "is_superuser": True,
    }

    legacy = node_service.NodeService.get_authorized_nodes_by_ids([current_node.id], permission_data)
    execution_targets = node_service.NodeService.get_authorized_execution_targets_by_ids([current_node.id], permission_data)

    assert "operating_system" not in legacy[0]
    assert execution_targets[0]["operating_system"] == current_node.operating_system
    assert execution_targets[0]["cloud_region_id"] == current_node.cloud_region_id
    assert isinstance(execution_targets[0]["active"], bool)


@pytest.mark.django_db
def test_authorize_node_ids_rejects_sibling_team_even_with_broad_operate_permission(
    monkeypatch,
):
    region = _region("authorize-node-current-team")
    _node(region, "authorize-node-current", 1)
    sibling_node = _node(region, "authorize-node-sibling", 2)
    _patch_broad_permission(monkeypatch)

    nodes, response = node_permission.authorize_node_ids(
        _request(),
        [sibling_node.id],
        required_permission="Operate",
    )

    assert nodes is None
    assert response.status_code == 403


@pytest.mark.django_db
def test_controller_uninstall_rejects_sibling_team_before_task_creation(
    monkeypatch,
):
    region = _region("uninstall-node-current-team")
    sibling_node = _node(region, "uninstall-node-sibling", 2)
    _patch_broad_permission(monkeypatch)
    uninstalled = []
    delayed = []
    monkeypatch.setattr(
        installer_view.InstallerService,
        "uninstall_controller",
        lambda *args, **kwargs: uninstalled.append((args, kwargs)) or 1,
    )
    monkeypatch.setattr(
        installer_view.uninstall_controller,
        "delay",
        lambda *args, **kwargs: delayed.append((args, kwargs)),
    )

    response = installer_view.InstallerViewSet.as_view({"post": "controller_uninstall"})(
        _request(
            {
                "cloud_region_id": region.id,
                "work_node": "worker",
                "nodes": [
                    {
                        "node_id": sibling_node.id,
                        "ip": sibling_node.ip,
                        "node_name": sibling_node.name,
                        "os": "linux",
                        "organizations": [2],
                    }
                ],
            },
            permissions=("cloud_region_node-Delete",),
        )
    )

    assert response.status_code == 403
    assert uninstalled == []
    assert delayed == []


@pytest.mark.django_db
def test_controller_uninstall_binds_target_to_authorized_node_facts(monkeypatch):
    region = _region("uninstall-canonical-node")
    node = _node(region, "uninstall-canonical-node", 1)
    node.operating_system = "windows"
    node.save(update_fields=["operating_system"])
    _patch_broad_permission(monkeypatch)
    captured = {}
    monkeypatch.setattr(
        installer_view.InstallerService,
        "uninstall_controller",
        lambda *args, **kwargs: captured.update({"args": args, "kwargs": kwargs}) or 81,
    )
    monkeypatch.setattr(installer_view.uninstall_controller, "delay", lambda task_id: captured.update({"task_id": task_id}))

    response = installer_view.InstallerViewSet.as_view({"post": "controller_uninstall"})(
        _request(
            {
                "cloud_region_id": region.id,
                "work_node": "worker",
                "nodes": [
                    {
                        "node_id": node.id,
                        "ip": "192.0.2.99",
                        "os": "linux",
                        "port": 7443,
                        "username": "Administrator",
                        "password": "credential",
                    }
                ],
            },
            permissions=("cloud_region_node-Delete",),
        )
    )

    assert response.status_code == 200
    uninstall_node = captured["args"][2][0]
    assert uninstall_node["node_id"] == node.id
    assert uninstall_node["ip"] == node.ip
    assert uninstall_node["node_name"] == node.name
    assert uninstall_node["os"] == "windows"
    assert uninstall_node["organizations"] == [1]
    assert uninstall_node["port"] == 7443
    assert uninstall_node["winrm_scheme"] == "https"
    assert captured["task_id"] == 81


def test_get_node_permission_rejects_noncanonical_current_team(monkeypatch):
    class _UnexpectedSystemMgmt:
        def __init__(self, *args, **kwargs):
            raise AssertionError("非规范 current_team 不应发起范围 RPC")

    monkeypatch.setattr(node_permission, "SystemMgmt", _UnexpectedSystemMgmt)
    request = _request()
    request.COOKIES["current_team"] = "01"

    assert node_permission.get_node_permission(request) == {}


@pytest.mark.parametrize("authorized_groups", [[True], [1.0], [1, "02"]])
def test_get_node_permission_rejects_noncanonical_authorized_group_range(
    monkeypatch,
    authorized_groups,
):
    class _NoncanonicalScopedSystemMgmt:
        def __init__(self, *args, **kwargs):
            pass

        def get_authorized_groups_scoped(self, actor_context, include_children=False):
            return {"result": True, "data": authorized_groups}

    monkeypatch.setattr(
        node_permission,
        "SystemMgmt",
        _NoncanonicalScopedSystemMgmt,
    )
    monkeypatch.setattr(
        node_permission,
        "get_node_data_permission",
        lambda *args, **kwargs: pytest.fail("非规范授权组织范围不得进入对象权限查询"),
    )

    assert node_permission.get_node_permission(_request()) == {}


@pytest.mark.django_db
@pytest.mark.parametrize("permission_data", [None, {}])
def test_get_authorized_nodes_by_ids_without_permission_context_returns_nothing(
    permission_data,
):
    region = _region("node-service-empty-permission")
    _node(region, "service-node-empty-permission", 1)

    result = node_service.NodeService.get_authorized_nodes_by_ids(
        ["service-node-empty-permission"],
        permission_data=permission_data,
    )

    assert result == []


@pytest.mark.django_db
def test_shared_configuration_write_requires_all_impacted_orgs(monkeypatch):
    region = _region("shared-configuration")
    current_node = _node(region, "shared-node-current", 1)
    sibling_node = _node(region, "shared-node-sibling", 2)
    collector = Collector.objects.create(
        id="shared-collector",
        name="shared-collector",
        service_type="exec",
        node_operating_system="linux",
        executable_path="/bin/collector",
        execute_parameters="",
        created_by="tester",
        updated_by="tester",
    )
    shared_config = CollectorConfiguration.objects.create(
        id="shared-config",
        name="shared-config",
        collector=collector,
        config_template="template",
        cloud_region=region,
        created_by="admin",
        updated_by="admin",
    )
    shared_config.nodes.add(current_node, sibling_node)
    monkeypatch.setattr(current_team_scope, "SystemMgmt", _ScopedSystemMgmt)
    monkeypatch.setattr(
        node_permission,
        "get_authorized_collector_configuration_queryset",
        lambda request, permission=None: CollectorConfiguration.objects.filter(id=shared_config.id),
    )
    monkeypatch.setattr(
        node_permission,
        "get_authorized_node_queryset",
        lambda request, permission=None: Node.objects.filter(id__in=[current_node.id, sibling_node.id]),
    )

    writable = node_permission.get_mutable_collector_configuration_queryset(_request())

    assert not writable.filter(id=shared_config.id).exists()


@pytest.mark.django_db
def test_shared_configuration_with_unassigned_node_is_not_mutable(monkeypatch):
    region = _region("shared-configuration-unassigned")
    assigned_node = _node(region, "shared-node-assigned", 1)
    unassigned_node = Node.objects.create(
        id="shared-node-unassigned",
        name="shared-node-unassigned",
        ip="10.0.1.2",
        operating_system="linux",
        cpu_architecture="x86_64",
        collector_configuration_directory="/etc/collector",
        cloud_region=region,
        created_by="tester",
        updated_by="tester",
    )
    collector = Collector.objects.create(
        id="shared-collector-unassigned",
        name="shared-collector-unassigned",
        service_type="exec",
        node_operating_system="linux",
        executable_path="/bin/collector",
        execute_parameters="",
        created_by="tester",
        updated_by="tester",
    )
    shared_config = CollectorConfiguration.objects.create(
        id="shared-config-unassigned",
        name="shared-config-unassigned",
        collector=collector,
        config_template="template",
        cloud_region=region,
        created_by="admin",
        updated_by="admin",
    )
    shared_config.nodes.add(assigned_node, unassigned_node)
    monkeypatch.setattr(current_team_scope, "SystemMgmt", _ScopedSystemMgmt)
    monkeypatch.setattr(
        node_permission,
        "get_authorized_collector_configuration_queryset",
        lambda request, permission=None: CollectorConfiguration.objects.filter(id=shared_config.id),
    )

    writable = node_permission.get_mutable_collector_configuration_queryset(_request())

    assert not writable.filter(id=shared_config.id).exists()


@pytest.mark.django_db
def test_shared_configuration_list_projects_nodes_to_current_team(monkeypatch):
    region = _region("shared-configuration-list-projection")
    current_node = _node(region, "shared-list-node-current", 1)
    sibling_node = _node(region, "shared-list-node-sibling", 2)
    collector = Collector.objects.create(
        id="shared-list-collector",
        name="shared-list-collector",
        service_type="exec",
        node_operating_system="linux",
        executable_path="/bin/collector",
        execute_parameters="",
        created_by="tester",
        updated_by="tester",
    )
    shared_config = CollectorConfiguration.objects.create(
        id="shared-list-config",
        name="shared-list-config",
        collector=collector,
        config_template="template",
        cloud_region=region,
        created_by="admin",
        updated_by="admin",
    )
    shared_config.nodes.add(current_node, sibling_node)
    for node in (current_node, sibling_node):
        node.status = {"collectors": [{"configuration_id": [shared_config.id]}]}
        node.save(update_fields=["status"])
    _patch_broad_permission(monkeypatch)

    response = collector_configuration_view.CollectorConfigurationViewSet.as_view({"get": "list"})(_request(method="get"))
    items = response.data.get("items", []) if isinstance(response.data, dict) else response.data
    serialized = next(item for item in items if item["id"] == shared_config.id)

    assert response.status_code == 200
    assert serialized["nodes"] == [current_node.id]
    assert sibling_node.id not in serialized["nodes"]


@pytest.mark.django_db
def test_shared_configuration_retrieve_projects_nodes_to_current_team(monkeypatch):
    region = _region("shared-configuration-detail-projection")
    current_node = _node(region, "shared-detail-node-current", 1)
    sibling_node = _node(region, "shared-detail-node-sibling", 2)
    collector = Collector.objects.create(
        id="shared-detail-collector",
        name="shared-detail-collector",
        service_type="exec",
        node_operating_system="linux",
        executable_path="/bin/collector",
        execute_parameters="",
        created_by="tester",
        updated_by="tester",
    )
    shared_config = CollectorConfiguration.objects.create(
        id="shared-detail-config",
        name="shared-detail-config",
        collector=collector,
        config_template="template",
        cloud_region=region,
        created_by="admin",
        updated_by="admin",
    )
    shared_config.nodes.add(current_node, sibling_node)
    _patch_broad_permission(monkeypatch)

    response = collector_configuration_view.CollectorConfigurationViewSet.as_view({"get": "retrieve"})(
        _request(method="get"),
        pk=shared_config.id,
    )

    assert response.status_code == 200
    assert response.data["nodes"] == [current_node.id]
    assert sibling_node.id not in response.data["nodes"]


def test_superuser_target_organizations_must_be_assignable(monkeypatch):
    monkeypatch.setattr(current_team_scope, "SystemMgmt", _ScopedSystemMgmt)

    response = node_permission.authorize_target_organizations(_request(), SimpleNamespace(), [2])

    assert response.status_code == 403


@pytest.mark.django_db
def test_controller_install_rejects_unassignable_organization_batch_without_side_effects(
    monkeypatch,
):
    monkeypatch.setattr(current_team_scope, "SystemMgmt", _ScopedSystemMgmt)
    installed = []
    delayed = []
    monkeypatch.setattr(
        installer_view.InstallerService,
        "install_controller",
        lambda *args, **kwargs: installed.append((args, kwargs)) or 1,
    )
    monkeypatch.setattr(
        installer_view.install_controller,
        "delay",
        lambda *args, **kwargs: delayed.append((args, kwargs)),
    )

    response = installer_view.InstallerViewSet.as_view({"post": "controller_install"})(
        _request(
            {
                "cloud_region_id": 1,
                "work_node": "worker",
                "package_id": 1,
                "cpu_architecture": "x86_64",
                "nodes": [
                    {
                        "ip": "10.0.3.1",
                        "node_name": "assignable",
                        "os": "linux",
                        "organizations": [1],
                        "port": 22,
                        "username": "root",
                    },
                    {
                        "ip": "10.0.3.2",
                        "node_name": "unassignable",
                        "os": "linux",
                        "organizations": [1, 2],
                        "port": 22,
                        "username": "root",
                    },
                ],
            },
            permissions=("cloud_region_node-Edit",),
        )
    )

    assert response.status_code == 403
    assert installed == []
    assert delayed == []


@pytest.mark.django_db
def test_controller_install_allows_assignment_to_authorized_sibling_organization(
    monkeypatch,
):
    monkeypatch.setattr(_ScopedSystemMgmt, "assignable_team_ids", [1, 2])
    monkeypatch.setattr(current_team_scope, "SystemMgmt", _ScopedSystemMgmt)
    installed = []
    delayed = []
    monkeypatch.setattr(
        installer_view.InstallerService,
        "install_controller",
        lambda *args, **kwargs: installed.append((args, kwargs)) or 1,
    )
    monkeypatch.setattr(
        installer_view.install_controller,
        "delay",
        lambda *args, **kwargs: delayed.append((args, kwargs)),
    )

    response = installer_view.InstallerViewSet.as_view({"post": "controller_install"})(
        _request(
            {
                "cloud_region_id": 1,
                "work_node": "worker",
                "package_id": 1,
                "cpu_architecture": "x86_64",
                "nodes": [
                    {
                        "ip": "10.0.3.3",
                        "node_name": "authorized-sibling",
                        "os": "linux",
                        "organizations": [1, 2],
                        "port": 22,
                        "username": "root",
                    }
                ],
            },
            permissions=("cloud_region_node-Edit",),
        )
    )

    assert response.status_code == 200
    assert installed[0][0][3][0]["organizations"] == [1, 2]
    assert delayed == [((1,), {})]


def test_controller_manual_install_rejects_empty_organizations(monkeypatch):
    monkeypatch.setattr(current_team_scope, "SystemMgmt", _ScopedSystemMgmt)

    response = installer_view.InstallerViewSet.as_view({"post": "controller_manual_install"})(
        _request(
            {
                "cloud_region_id": 1,
                "os": "linux",
                "cpu_architecture": "x86_64",
                "package_id": 1,
                "nodes": [
                    {
                        "ip": "10.0.4.1",
                        "node_id": "manual-node",
                        "organizations": [],
                    }
                ],
            },
            permissions=("cloud_region_node-Edit",),
        )
    )

    assert response.status_code == 400


@pytest.mark.django_db
def test_get_install_command_rejects_unassignable_organization_before_token(
    monkeypatch,
):
    monkeypatch.setattr(current_team_scope, "SystemMgmt", _ScopedSystemMgmt)
    generated = []
    monkeypatch.setattr(
        installer_view.InstallerService,
        "get_install_command",
        lambda *args, **kwargs: generated.append((args, kwargs)) or "command",
    )

    response = installer_view.InstallerViewSet.as_view({"post": "get_install_command"})(
        _request(
            {
                "ip": "10.0.5.1",
                "node_id": "manual-token-node",
                "os": "linux",
                "cpu_architecture": "x86_64",
                "package_id": 1,
                "cloud_region_id": 1,
                "organizations": [1, 2],
            },
            permissions=("cloud_region_node-Edit",),
        )
    )

    assert response.status_code == 403
    assert generated == []


def _installer_payload(action, organizations, *, node_id="strict-install-node"):
    node = {
        "ip": "10.0.6.1",
        "node_id": node_id,
        "node_name": node_id,
        "os": "linux",
        "cpu_architecture": "x86_64",
        "organizations": organizations,
        "port": 22,
        "username": "root",
    }
    if action == "controller_install":
        return {
            "cloud_region_id": 1,
            "work_node": "worker",
            "package_id": 1,
            "cpu_architecture": "x86_64",
            "nodes": [node],
        }
    if action == "controller_manual_install":
        return {
            "cloud_region_id": 1,
            "os": "linux",
            "cpu_architecture": "x86_64",
            "package_id": 1,
            "nodes": [node],
        }
    return {
        "ip": node["ip"],
        "node_id": node["node_id"],
        "node_name": node["node_name"],
        "os": node["os"],
        "cpu_architecture": node["cpu_architecture"],
        "package_id": 1,
        "cloud_region_id": 1,
        "organizations": organizations,
    }


@pytest.mark.django_db
@pytest.mark.parametrize(
    "action",
    ["controller_install", "controller_manual_install", "get_install_command"],
)
def test_installer_endpoints_reject_organizations_without_current_team(monkeypatch, action):
    monkeypatch.setattr(_ScopedSystemMgmt, "assignable_team_ids", [1, 2])
    monkeypatch.setattr(current_team_scope, "SystemMgmt", _ScopedSystemMgmt)
    business_calls = []
    monkeypatch.setattr(
        installer_view.InstallerService,
        "install_controller",
        lambda *args, **kwargs: business_calls.append((args, kwargs)) or 1,
    )
    monkeypatch.setattr(
        installer_view.InstallerService,
        "get_install_command",
        lambda *args, **kwargs: business_calls.append((args, kwargs)) or "command",
    )
    monkeypatch.setattr(installer_view.install_controller, "delay", lambda *args, **kwargs: None)

    response = installer_view.InstallerViewSet.as_view({"post": action})(
        _request(
            _installer_payload(action, [2], node_id="missing-current-org-node"),
            permissions=("cloud_region_node-Edit",),
        )
    )

    assert response.status_code == 403
    assert json.loads(response.content)["message"] == installer_view.CURRENT_ORGANIZATION_REQUIRED
    assert business_calls == []


@pytest.mark.django_db
@pytest.mark.parametrize(
    "action",
    ["controller_install", "controller_manual_install", "get_install_command"],
)
@pytest.mark.parametrize(
    "organizations",
    [[True], [1.0], ["01"], [0], [-1], [""], []],
)
def test_installer_endpoints_reject_noncanonical_organizations_before_business_logic(
    monkeypatch,
    action,
    organizations,
):
    monkeypatch.setattr(current_team_scope, "SystemMgmt", _ScopedSystemMgmt)
    business_calls = []
    monkeypatch.setattr(
        installer_view.InstallerService,
        "install_controller",
        lambda *args, **kwargs: business_calls.append((args, kwargs)) or 1,
    )
    monkeypatch.setattr(
        installer_view.InstallerService,
        "get_install_command",
        lambda *args, **kwargs: business_calls.append((args, kwargs)) or "command",
    )
    monkeypatch.setattr(installer_view.install_controller, "delay", lambda *args, **kwargs: None)

    response = installer_view.InstallerViewSet.as_view({"post": action})(
        _request(
            _installer_payload(
                action,
                organizations,
                node_id="" if action == "controller_install" else "strict-install-node",
            ),
            permissions=("cloud_region_node-Edit",),
        )
    )

    assert response.status_code == 400
    assert business_calls == []


@pytest.mark.django_db
@pytest.mark.parametrize(
    "action",
    ["controller_install", "controller_manual_install", "get_install_command"],
)
def test_installer_endpoints_accept_canonical_numeric_string_organization(monkeypatch, action):
    CloudRegion.objects.get_or_create(id=1, defaults={"name": "manual-scope-region"})
    monkeypatch.setattr(current_team_scope, "SystemMgmt", _ScopedSystemMgmt)
    business_calls = []
    monkeypatch.setattr(
        installer_view.InstallerService,
        "install_controller",
        lambda *args, **kwargs: business_calls.append((args, kwargs)) or 1,
    )
    monkeypatch.setattr(
        installer_view.InstallerService,
        "get_install_command",
        lambda *args, **kwargs: business_calls.append((args, kwargs)) or "command",
    )
    monkeypatch.setattr(installer_view.install_controller, "delay", lambda *args, **kwargs: None)

    response = installer_view.InstallerViewSet.as_view({"post": action})(
        _request(
            _installer_payload(
                action,
                ["1"],
                node_id="" if action == "controller_install" else "strict-install-node",
            ),
            permissions=("cloud_region_node-Edit",),
        )
    )

    assert response.status_code == 200
    if action == "controller_manual_install":
        assert _response_data(response)[0]["organizations"] == [1]
    else:
        assert business_calls


def _patch_install_command_side_effect(monkeypatch, generated_tokens):
    def fake_get_install_command(user, ip, node_id, *args, **kwargs):
        generated_tokens.append(node_id)
        generate_node_token(node_id, ip, user)
        return "command"

    monkeypatch.setattr(
        installer_view.InstallerService,
        "get_install_command",
        fake_get_install_command,
    )


@pytest.mark.django_db
def test_get_install_command_rejects_existing_sibling_node_before_token_side_effect(
    monkeypatch,
):
    region = _region("install-token-sibling")
    sibling_node = _node(region, "install-token-node-sibling", 2)
    SidecarApiToken.objects.create(node_id=sibling_node.id, token="original-token")
    _patch_broad_permission(monkeypatch)
    generated_tokens = []
    _patch_install_command_side_effect(monkeypatch, generated_tokens)

    response = installer_view.InstallerViewSet.as_view({"post": "get_install_command"})(
        _request(
            _installer_payload("get_install_command", [1], node_id=sibling_node.id),
            permissions=("cloud_region_node-Edit",),
        )
    )

    assert response.status_code == 403
    assert generated_tokens == []
    assert SidecarApiToken.objects.get(node_id=sibling_node.id).token == "original-token"


@pytest.mark.django_db
def test_get_install_command_allows_existing_current_team_node(monkeypatch):
    region = _region("install-token-current")
    current_node = _node(region, "install-token-node-current", 1)
    _patch_broad_permission(monkeypatch)
    generated_tokens = []
    _patch_install_command_side_effect(monkeypatch, generated_tokens)

    response = installer_view.InstallerViewSet.as_view({"post": "get_install_command"})(
        _request(
            _installer_payload("get_install_command", [1], node_id=current_node.id),
            permissions=("cloud_region_node-Edit",),
        )
    )

    assert response.status_code == 200
    assert generated_tokens == [current_node.id]
    assert SidecarApiToken.objects.filter(node_id=current_node.id).exists()


@pytest.mark.django_db
def test_get_install_command_allows_new_node_id(monkeypatch):
    _patch_broad_permission(monkeypatch)
    generated_tokens = []
    _patch_install_command_side_effect(monkeypatch, generated_tokens)

    response = installer_view.InstallerViewSet.as_view({"post": "get_install_command"})(
        _request(
            _installer_payload("get_install_command", [1], node_id="install-token-node-new"),
            permissions=("cloud_region_node-Edit",),
        )
    )

    assert response.status_code == 200
    assert generated_tokens == ["install-token-node-new"]
    assert SidecarApiToken.objects.filter(node_id="install-token-node-new").exists()


@pytest.mark.django_db
def test_controller_install_allows_new_node_id_before_node_registration(monkeypatch):
    _patch_broad_permission(monkeypatch)
    installed = []
    delayed = []
    monkeypatch.setattr(
        installer_view.InstallerService,
        "install_controller",
        lambda *args, **kwargs: installed.append((args, kwargs)) or 1,
    )
    monkeypatch.setattr(
        installer_view.install_controller,
        "delay",
        lambda *args, **kwargs: delayed.append((args, kwargs)),
    )

    response = installer_view.InstallerViewSet.as_view({"post": "controller_install"})(
        _request(
            _installer_payload(
                "controller_install",
                [1],
                node_id="auto-install-node-new",
            ),
            permissions=("cloud_region_node-Edit",),
        )
    )

    assert response.status_code == 200
    assert installed
    assert delayed == [((1,), {})]


@pytest.mark.django_db
def test_controller_manual_install_rejects_existing_sibling_node_without_recording(monkeypatch):
    region = _region("manual-install-sibling")
    sibling_node = _node(region, "manual-install-node-sibling", 2)
    _patch_broad_permission(monkeypatch)
    payload = _installer_payload("controller_manual_install", [1], node_id=sibling_node.id)
    payload["cloud_region_id"] = region.id

    response = installer_view.InstallerViewSet.as_view({"post": "controller_manual_install"})(
        _request(payload, permissions=("cloud_region_node-Edit",))
    )

    assert response.status_code == 403
    assert not ControllerManualInstall.objects.exists()
    assert not ControllerManualInstallHost.objects.exists()


@pytest.mark.django_db
def test_manual_install_status_rejects_existing_sibling_node_before_service(monkeypatch):
    region = _region("manual-status-sibling")
    sibling_node = _node(region, "manual-status-node-sibling", 2)
    _patch_broad_permission(monkeypatch)
    service_calls = []
    monkeypatch.setattr(
        installer_view.InstallerService,
        "get_manual_install_status",
        lambda node_ids: service_calls.append(node_ids) or [],
    )

    response = installer_view.InstallerViewSet.as_view({"post": "controller_manual_install_status"})(
        _request(
            {"node_ids": [sibling_node.id]},
            permissions=("cloud_region_node-Edit",),
        )
    )

    assert response.status_code == 403
    assert service_calls == []


@pytest.mark.django_db
def test_manual_install_status_rejects_mixed_sibling_and_new_node_batch(monkeypatch):
    region = _region("manual-status-mixed")
    sibling_node = _node(region, "manual-status-mixed-sibling", 2)
    _patch_broad_permission(monkeypatch)
    service_calls = []
    monkeypatch.setattr(
        installer_view.InstallerService,
        "get_manual_install_status",
        lambda node_ids: service_calls.append(node_ids) or [],
    )

    response = installer_view.InstallerViewSet.as_view({"post": "controller_manual_install_status"})(
        _request(
            {"node_ids": [sibling_node.id, "manual-status-not-registered"]},
            permissions=("cloud_region_node-Edit",),
        )
    )

    assert response.status_code == 403
    assert service_calls == []


@pytest.mark.django_db
def test_manual_install_status_allows_authorized_existing_and_new_node_batch(monkeypatch):
    region = _region("manual-status-authorized")
    current_node = _node(region, "manual-status-current", 1)
    new_node_id = "manual-status-not-registered"
    _patch_broad_permission(monkeypatch)
    service_calls = []

    def fake_status(node_ids):
        service_calls.append(node_ids)
        return [
            {"node_id": current_node.id, "status": "installed"},
            {"node_id": new_node_id, "status": "waiting"},
        ]

    monkeypatch.setattr(
        installer_view.InstallerService,
        "get_manual_install_status",
        fake_status,
    )

    response = installer_view.InstallerViewSet.as_view({"post": "controller_manual_install_status"})(
        _request(
            {"node_ids": [current_node.id, new_node_id]},
            permissions=("cloud_region_node-Edit",),
        )
    )

    assert response.status_code == 200
    assert service_calls == [[current_node.id, new_node_id]]
    assert _response_data(response)[1] == {
        "node_id": new_node_id,
        "status": "waiting",
    }


@pytest.mark.parametrize("node_ids", ["node-1", [True], [1], [""], ["  "]])
def test_manual_install_status_rejects_malformed_node_id_batch_before_service(monkeypatch, node_ids):
    service_calls = []
    monkeypatch.setattr(
        installer_view.InstallerService,
        "get_manual_install_status",
        lambda values: service_calls.append(values) or [],
    )

    response = installer_view.InstallerViewSet.as_view({"post": "controller_manual_install_status"})(
        _request(
            {"node_ids": node_ids},
            permissions=("cloud_region_node-Edit",),
        )
    )

    assert response.status_code == 400
    assert service_calls == []


@pytest.mark.django_db
def test_collector_task_summary_counts_only_current_team_nodes(monkeypatch):
    region = _region("collector-task-current-team")
    current_node = _node(region, "collector-task-current", 1)
    sibling_node = _node(region, "collector-task-sibling", 2)
    task = CollectorTask.objects.create(
        type="install",
        status="running",
        package_version_id=1,
    )
    CollectorTaskNode.objects.create(
        task=task,
        node=current_node,
        status="success",
        result={},
    )
    CollectorTaskNode.objects.create(
        task=task,
        node=sibling_node,
        status="error",
        result={},
    )
    _patch_broad_permission(monkeypatch)

    response = installer_view.InstallerViewSet.as_view({"post": "collector_install_nodes"})(
        _request(permissions=("cloud_region_node-OperateCollector",)),
        task_id=str(task.id),
    )
    data = _response_data(response)

    assert {item["node_id"] for item in data["items"]} == {current_node.id}
    assert data["summary"]["total"] == 1
    assert data["summary"]["success"] == 1


@pytest.mark.django_db
def test_collector_install_task_status_is_projected_from_current_team_nodes(monkeypatch):
    region = _region("collector-install-status-projection")
    current_node = _node(region, "collector-install-status-current", 1)
    sibling_node = _node(region, "collector-install-status-sibling", 2)
    task = CollectorTask.objects.create(
        type="install",
        status="error",
        package_version_id=1,
    )
    CollectorTaskNode.objects.create(task=task, node=current_node, status="success", result={})
    CollectorTaskNode.objects.create(task=task, node=sibling_node, status="error", result={})
    _patch_broad_permission(monkeypatch)

    response = installer_view.InstallerViewSet.as_view({"post": "collector_install_nodes"})(
        _request(permissions=("cloud_region_node-OperateCollector",)),
        task_id=str(task.id),
    )
    data = _response_data(response)

    assert data["status"] == "finished"
    assert data["summary"]["success"] == 1
    assert data["summary"]["error"] == 0


@pytest.mark.django_db
@pytest.mark.parametrize("operation", ["install", "action"])
def test_collector_task_page_summarizes_authorized_nodes_before_status_filter(monkeypatch, django_assert_max_num_queries, operation):
    _patch_broad_permission(monkeypatch)
    if operation == "install":
        task = CollectorTask.objects.create(type="install", status="waiting", package_version_id=1)
        task_nodes = CollectorTaskNode.objects
        view = installer_view.InstallerViewSet.as_view({"post": "collector_install_nodes"})
    else:
        collector = Collector.objects.create(id="telegraf", name="Telegraf", service_type="exec", node_operating_system="linux")
        task = CollectorActionTask.objects.create(collector=collector, action="start")
        task_nodes = CollectorActionTaskNode.objects
        view = node_view.NodeViewSet.as_view({"post": "collector_action_nodes"})

    for name, team, status in [("queued", 1, "waiting"), ("timeout", 1, "error"), ("cancelled", 1, "error"), ("hidden", 2, "success")]:
        node = _node(_region(name), name, team)
        task_nodes.create(task=task, node=node, status=status, result={"overall_status": name})

    request = _request({"page": 2, "page_size": 1, "status": ["error"]}, permissions=("cloud_region_node-OperateCollector",))
    with django_assert_max_num_queries(6):
        data = _response_data(view(request, task_id=str(task.id)))

    assert data["count"] == 2
    assert [item["node_id"] for item in data["items"]] == ["cancelled"]
    assert data["status"] == "running"
    assert data["summary"] == {"total": 3, "waiting": 1, "running": 0, "success": 0, "error": 2, "timeout": 1, "cancelled": 1}


@pytest.mark.django_db
def test_collector_action_task_status_is_projected_from_current_team_nodes(monkeypatch):
    region = _region("collector-action-status-projection")
    current_node = _node(region, "collector-action-status-current", 1)
    sibling_node = _node(region, "collector-action-status-sibling", 2)
    collector = Collector.objects.create(
        id="collector-action-status",
        name="collector-action-status",
        service_type="exec",
        node_operating_system="linux",
        executable_path="/bin/collector",
        execute_parameters="",
        created_by="tester",
        updated_by="tester",
    )
    task = CollectorActionTask.objects.create(
        collector=collector,
        cloud_region=region,
        action="start",
        status="error",
        total_count=2,
    )
    CollectorActionTaskNode.objects.create(task=task, node=current_node, status="success", result={})
    CollectorActionTaskNode.objects.create(task=task, node=sibling_node, status="error", result={})
    _patch_broad_permission(monkeypatch)

    response = node_view.NodeViewSet.as_view({"post": "collector_action_nodes"})(
        _request(),
        task_id=str(task.id),
    )
    data = _response_data(response)

    assert data["status"] == "finished"
    assert data["summary"]["success"] == 1
    assert data["summary"]["error"] == 0


@pytest.mark.parametrize(
    ("summary", "expected"),
    [
        ({"total": 0}, "waiting"),
        ({"total": 2, "waiting": 2}, "waiting"),
        ({"total": 2, "waiting": 1, "success": 1}, "running"),
        ({"total": 2, "running": 1, "error": 1}, "running"),
        ({"total": 1, "success": 1}, "finished"),
    ],
)
def test_project_task_status_uses_only_projected_summary(summary, expected):
    assert project_task_status_from_summary(summary) == expected


@pytest.mark.django_db
def test_controller_task_nodes_follow_current_node_org_and_legacy_snapshot(
    monkeypatch,
):
    region = _region("controller-task-current-team")
    current_node = _node(region, "controller-task-current", 1)
    sibling_node = _node(region, "controller-task-sibling", 2)
    task = ControllerTask.objects.create(
        cloud_region=region,
        type="install",
        status="running",
        work_node="worker",
        package_version_id=1,
        created_by="other-user",
        updated_by="other-user",
    )

    def create_task_node(node_id, ip, organizations):
        return ControllerTaskNode.objects.create(
            task=task,
            node_id=node_id,
            ip=ip,
            node_name=node_id or f"legacy-{ip}",
            os="linux",
            organizations=organizations,
            port=22,
            username="root",
            password="",
            status="waiting",
        )

    linked_current = create_task_node(current_node.id, current_node.ip, [2])
    create_task_node(sibling_node.id, sibling_node.ip, [1])
    legacy_current = create_task_node("", "10.0.1.1", [1])
    create_task_node("", "10.0.1.2", [2])
    monkeypatch.setattr(current_team_scope, "SystemMgmt", _ScopedSystemMgmt)
    monkeypatch.setattr(
        installer_view,
        "get_authorized_node_queryset",
        lambda request: Node.objects.filter(id=current_node.id),
    )

    response = installer_view.InstallerViewSet.as_view({"post": "controller_install_nodes"})(
        _request(permissions=("cloud_region_node-Edit",)),
        task_id=str(task.id),
    )
    data = _response_data(response)

    assert [item["task_node_id"] for item in data] == [
        linked_current.id,
        legacy_current.id,
    ]


@pytest.mark.django_db
def test_controller_uninstall_task_snapshot_remains_visible_after_node_deleted(
    monkeypatch,
):
    region = _region("controller-uninstall-task-snapshot")
    node = _node(region, "controller-uninstall-task-node", 1)
    task = ControllerTask.objects.create(
        cloud_region=region,
        type="uninstall",
        status="running",
        work_node="worker",
        created_by="admin",
        updated_by="admin",
        domain="domain.com",
        updated_by_domain="domain.com",
    )
    task_node = ControllerTaskNode.objects.create(
        task=task,
        node_id=node.id,
        ip=node.ip,
        node_name=node.name,
        os="windows",
        organizations=[1],
        port=5986,
        username="Administrator",
        password="",
        status="running",
        result={
            "steps": [
                {
                    "action": "credential_check",
                    "status": "success",
                    "message": "Check credential configuration (password)",
                },
                {
                    "action": "stop_run",
                    "status": "running",
                    "message": "Stop controller service",
                },
            ]
        },
    )
    node.delete()
    monkeypatch.setattr(current_team_scope, "SystemMgmt", _ScopedSystemMgmt)
    monkeypatch.setattr(
        installer_view,
        "get_authorized_node_queryset",
        lambda request: Node.objects.none(),
    )

    response = installer_view.InstallerViewSet.as_view({"post": "controller_install_nodes"})(
        _request(permissions=("cloud_region_node-Edit",)),
        task_id=str(task.id),
    )
    data = _response_data(response)

    assert len(data) == 1
    assert data[0]["task_node_id"] == task_node.id
    assert data[0]["status"] == "running"
    assert data[0]["result"]["steps"][-1]["action"] == "stop_run"


@pytest.mark.django_db
def test_deleted_controller_task_snapshot_stays_within_original_team():
    region = _region("controller-deleted-snapshot-team-scope")
    node = _node(region, "controller-deleted-snapshot-sibling", 2)
    task = ControllerTask.objects.create(
        cloud_region=region,
        type="uninstall",
        status="running",
        work_node="worker",
        created_by="admin",
        updated_by="admin",
    )
    ControllerTaskNode.objects.create(
        task=task,
        node_id=node.id,
        ip=node.ip,
        node_name=node.name,
        os="windows",
        organizations=[2],
        port=5986,
        username="Administrator",
        password="",
        status="running",
    )
    node.delete()

    task_nodes = InstallerService.get_authorized_controller_task_nodes(
        task.id,
        authorized_nodes=Node.objects.none(),
        scope=SimpleNamespace(data_team_ids=frozenset({1})),
    )

    assert task_nodes == []


@pytest.mark.django_db
def test_deleted_controller_task_snapshot_rejects_other_task_owner():
    region = _region("controller-deleted-snapshot-owner")
    node = _node(region, "controller-deleted-snapshot-owned-node", 1)
    task = ControllerTask.objects.create(
        cloud_region=region,
        type="uninstall",
        status="running",
        work_node="worker",
        created_by="other-user",
        updated_by="other-user",
        domain="domain.com",
        updated_by_domain="domain.com",
    )
    ControllerTaskNode.objects.create(
        task=task,
        node_id=node.id,
        ip=node.ip,
        node_name=node.name,
        os="windows",
        organizations=[1],
        port=5986,
        username="Administrator",
        password="",
        status="success",
    )
    node.delete()

    data = InstallerService.install_controller_nodes(
        task.id,
        authorized_nodes=Node.objects.none(),
        scope=SimpleNamespace(
            data_team_ids=frozenset({1}),
            username="admin",
            domain="domain.com",
            is_superuser=False,
        ),
    )

    assert data == []


@pytest.mark.django_db
def test_deleted_legacy_snapshot_without_team_is_visible_to_owner_and_superuser():
    region = _region("controller-deleted-legacy-snapshot")
    node = _node(region, "controller-deleted-legacy-node", 1)
    task = ControllerTask.objects.create(
        cloud_region=region,
        type="uninstall",
        status="running",
        work_node="worker",
        created_by="admin",
        updated_by="admin",
        domain="domain.com",
        updated_by_domain="domain.com",
    )
    task_node = ControllerTaskNode.objects.create(
        task=task,
        node_id=node.id,
        ip=node.ip,
        node_name="",
        os="windows",
        organizations=[],
        port=5986,
        username="Administrator",
        password="",
        status="success",
    )
    node.delete()
    base_scope = {
        "data_team_ids": frozenset({1}),
        "username": "admin",
        "domain": "domain.com",
    }

    owner_data = InstallerService.install_controller_nodes(
        task.id,
        authorized_nodes=Node.objects.none(),
        scope=SimpleNamespace(**base_scope, is_superuser=False),
    )
    outsider_data = InstallerService.install_controller_nodes(
        task.id,
        authorized_nodes=Node.objects.none(),
        scope=SimpleNamespace(
            data_team_ids=frozenset({1}),
            username="other",
            domain="domain.com",
            is_superuser=False,
        ),
    )
    superuser_data = InstallerService.install_controller_nodes(
        task.id,
        authorized_nodes=Node.objects.none(),
        scope=SimpleNamespace(**base_scope, is_superuser=True),
    )

    assert [item["task_node_id"] for item in owner_data] == [task_node.id]
    assert outsider_data == []
    assert [item["task_node_id"] for item in superuser_data] == [task_node.id]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "organizations",
    [[True], [1.0], ["01"], [1, None], [1, ""], [1, "invalid"]],
)
def test_legacy_controller_task_snapshot_rejects_any_noncanonical_organization(
    organizations,
):
    region = _region("controller-task-invalid-snapshot")
    task = ControllerTask.objects.create(
        cloud_region=region,
        type="install",
        status="running",
        work_node="worker",
        package_version_id=1,
        created_by="admin",
        updated_by="admin",
    )
    ControllerTaskNode.objects.create(
        task=task,
        node_id="",
        ip="10.0.2.1",
        node_name="legacy-invalid",
        os="linux",
        organizations=organizations,
        port=22,
        username="root",
        password="",
        status="waiting",
    )

    task_nodes = InstallerService.get_authorized_controller_task_nodes(
        task.id,
        authorized_nodes=Node.objects.none(),
        scope=SimpleNamespace(data_team_ids=frozenset({1})),
    )

    assert task_nodes == []


@pytest.mark.django_db
def test_bulk_created_controller_task_snapshot_rejects_noncanonical_organization():
    region = _region("controller-task-invalid-bulk-snapshot")
    task = ControllerTask.objects.create(
        cloud_region=region,
        type="install",
        status="running",
        work_node="worker",
        package_version_id=1,
        created_by="admin",
        updated_by="admin",
    )
    ControllerTaskNode.objects.bulk_create(
        [
            ControllerTaskNode(
                task=task,
                node_id="",
                ip="10.0.2.2",
                node_name="legacy-invalid-bulk",
                os="linux",
                organizations=[1.0],
                port=22,
                username="root",
                password="",
                status="waiting",
            )
        ]
    )

    task_node = ControllerTaskNode.objects.get(task=task, ip="10.0.2.2")
    assert task_node.organizations == []

    ControllerTaskNode.objects.filter(pk=task_node.pk).update(organizations=[1.0])
    task_node.refresh_from_db()
    assert task_node.organizations == []

    task_node.organizations = [1.0]
    ControllerTaskNode.objects.bulk_update([task_node], ["organizations"])
    task_node.refresh_from_db()
    assert task_node.organizations == []


@pytest.mark.django_db
def test_controller_retry_rejects_task_node_outside_current_team(monkeypatch):
    region = _region("controller-retry-current-team")
    current_node = _node(region, "controller-retry-current", 1)
    sibling_node = _node(region, "controller-retry-sibling", 2)
    task = ControllerTask.objects.create(
        cloud_region=region,
        type="install",
        status="error",
        work_node="worker",
        package_version_id=1,
        created_by="admin",
        updated_by="admin",
    )
    sibling_task_node = ControllerTaskNode.objects.create(
        task=task,
        node_id=sibling_node.id,
        ip=sibling_node.ip,
        node_name=sibling_node.name,
        os="linux",
        organizations=[1],
        port=22,
        username="root",
        password="",
        status="error",
    )
    monkeypatch.setattr(current_team_scope, "SystemMgmt", _ScopedSystemMgmt)
    monkeypatch.setattr(
        installer_view,
        "get_authorized_node_queryset",
        lambda request: Node.objects.filter(id=current_node.id),
    )
    delayed = []
    monkeypatch.setattr(
        installer_view.retry_controller,
        "delay",
        lambda *args, **kwargs: delayed.append((args, kwargs)),
    )

    response = installer_view.InstallerViewSet.as_view({"post": "controller_retry"})(
        _request(
            {
                "task_id": task.id,
                "task_node_ids": [sibling_task_node.id],
            },
            permissions=("cloud_region_node-Edit",),
        )
    )

    assert response.status_code == 403
    assert delayed == []
