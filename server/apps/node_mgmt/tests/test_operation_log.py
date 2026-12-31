"""节点页面写入口：恰好一条操作日志，查询入口不写。"""

import json
import uuid
from types import SimpleNamespace

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.node_mgmt.constants.database import CloudRegionConstants
from apps.node_mgmt.models.cloud_region import CloudRegion, SidecarEnv
from apps.node_mgmt.models.package import PackageVersion
from apps.node_mgmt.models.sidecar import ChildConfig, Collector, CollectorConfiguration, Node, NodeOrganization
from apps.node_mgmt.tests.test_current_team_data_scope import _patch_broad_permission
from apps.node_mgmt.tests.test_current_team_data_scope import _request as team_request
from apps.node_mgmt.views import child_config as child_view
from apps.node_mgmt.views import cloud_region as cloud_view
from apps.node_mgmt.views import collector as collector_view
from apps.node_mgmt.views import collector_configuration as config_view
from apps.node_mgmt.views import installer as installer_view
from apps.node_mgmt.views import node as node_view
from apps.node_mgmt.views import package as package_view
from apps.node_mgmt.views import sidecar_env as env_view
from apps.system_mgmt.models import Group
from apps.system_mgmt.models.operation_log import OperationLog

pytestmark = pytest.mark.django_db
factory = APIRequestFactory()

COMMAND_SENTINEL = "install-command-sentinel-9f3a"
SCRIPT_SENTINEL = "deploy-script-sentinel-9f3a"
PASSWORD_SENTINEL = "uninstall-password-sentinel-9f3a"
ENV_SENTINEL = "env-value-sentinel-9f3a"
CONTENT_SENTINEL = "child-content-sentinel-9f3a"
TEMPLATE_SENTINEL = "config-template-sentinel-9f3a"
PROXY_SENTINEL = "secret-proxy.example.com"
TOKEN_SENTINEL = "preview-token-sentinel-9f3a"
FILE_SENTINEL = b"package-bytes-sentinel-9f3a"


@pytest.fixture(autouse=True)
def current_team(db):
    Group.objects.get_or_create(id=1, defaults={"name": "Team 1", "parent_id": 0})


def _user_request(method, path, data=None):
    caller = getattr(factory, method)
    request = caller(path, data if data is not None else {}, format="json")
    user = SimpleNamespace(
        username="admin",
        domain="domain.com",
        locale="en",
        is_superuser=True,
        is_authenticated=True,
        group_list=[1],
        permission={"node": set()},
    )
    force_authenticate(request, user=user)
    request.user = user
    request.COOKIES["current_team"] = "1"
    return request


def _ok(response):
    if hasattr(response, "render"):
        response.render()
    assert 200 <= response.status_code < 300, response.content
    return response


def _region(name=None):
    last = CloudRegion.objects.order_by("-id").values_list("id", flat=True).first() or 0
    region_id = max(last + 1, CloudRegionConstants.DEFAULT_CLOUD_REGION_ID + 1)
    return CloudRegion.objects.create(id=region_id, name=name or f"region-{uuid.uuid4().hex[:8]}")


def _node(region, name="keep-node"):
    node = Node.objects.create(
        id=f"node-{uuid.uuid4().hex[:8]}",
        name=name,
        ip=f"10.4.{uuid.uuid4().int % 200}.{uuid.uuid4().int % 200}",
        operating_system="linux",
        collector_configuration_directory="/tmp",
        cloud_region=region,
        created_by="admin",
        updated_by="admin",
    )
    NodeOrganization.objects.create(node=node, organization=1)
    return node


def _collector(name="Telegraf"):
    return Collector.objects.create(
        id=f"col-{uuid.uuid4().hex[:8]}",
        name=name,
        service_type="svc",
        node_operating_system="linux",
        executable_path="/opt/telegraf",
        execute_parameters="--config %s",
        created_by="admin",
        updated_by="admin",
    )


def _configuration(region, collector, name="main"):
    return CollectorConfiguration.objects.create(
        name=f"{name}-{uuid.uuid4().hex[:6]}",
        collector=collector,
        cloud_region=region,
        config_template="plain",
        created_by="admin",
        updated_by="admin",
    )


def _absent(sentinel):
    text = " ".join(log.summary + json.dumps(log.detail, ensure_ascii=False) for log in OperationLog.objects.all())
    assert sentinel not in text


CASES = []


def case(action, summary):
    def wrap(fn):
        fn.action = action
        fn.summary = summary
        CASES.append(fn)
        return fn

    return wrap


@case("execute", "远程安装控制器")
def install_controller(monkeypatch):
    _patch_broad_permission(monkeypatch)
    monkeypatch.setattr(installer_view.InstallerService, "install_controller", lambda *args, **kwargs: 41)
    monkeypatch.setattr(installer_view.install_controller, "delay", lambda task_id: None)
    response = installer_view.InstallerViewSet.as_view({"post": "controller_install"})(
        team_request(
            {
                "cloud_region_id": 1,
                "work_node": "worker",
                "package_id": 1,
                "cpu_architecture": "x86_64",
                "nodes": [
                    {
                        "ip": "10.6.1.1",
                        "node_id": "new-install-node",
                        "node_name": "new-install-node",
                        "os": "linux",
                        "organizations": [1],
                        "port": 22,
                        "username": "root",
                        "password": PASSWORD_SENTINEL,
                    }
                ],
            },
            permissions=("cloud_region_node-Edit",),
        )
    )
    _ok(response)
    _absent(PASSWORD_SENTINEL)


@case("execute", "远程卸载控制器")
def uninstall_controller(monkeypatch):
    region = _region("uninstall-region")
    node = _node(region, "uninstall-node")
    _patch_broad_permission(monkeypatch)
    monkeypatch.setattr(installer_view.InstallerService, "uninstall_controller", lambda *args, **kwargs: 81)
    monkeypatch.setattr(installer_view.uninstall_controller, "delay", lambda task_id: None)
    response = installer_view.InstallerViewSet.as_view({"post": "controller_uninstall"})(
        team_request(
            {
                "cloud_region_id": region.id,
                "work_node": "worker",
                "nodes": [{"node_id": node.id, "os": "linux", "username": "root", "password": PASSWORD_SENTINEL}],
            },
            permissions=("cloud_region_node-Delete",),
        )
    )
    _ok(response)
    _absent(PASSWORD_SENTINEL)


class _TaskNodes:
    def __init__(self, rows):
        self.rows = rows

    def filter(self, **kwargs):
        wanted = {str(item) for item in kwargs["id__in"]}
        return _TaskNodes([row for row in self.rows if str(row.id) in wanted])

    def __iter__(self):
        return iter(self.rows)


@case("execute", "重试控制器安装")
def retry_controller(monkeypatch):
    _patch_broad_permission(monkeypatch)
    row = SimpleNamespace(id=101, node_id="", node_name="retry-node", ip="10.8.8.8", result={})
    monkeypatch.setattr(
        installer_view.InstallerService,
        "get_authorized_controller_task_node_queryset",
        lambda *args, **kwargs: _TaskNodes([row]),
    )
    monkeypatch.setattr(installer_view.retry_controller, "delay", lambda *args, **kwargs: None)
    response = installer_view.InstallerViewSet.as_view({"post": "controller_retry"})(
        team_request(
            {"task_id": 3, "task_node_ids": [101], "password": PASSWORD_SENTINEL},
            permissions=("cloud_region_node-Edit",),
        )
    )
    _ok(response)
    _absent(PASSWORD_SENTINEL)


@case("execute", "提交手动安装")
def manual_install(monkeypatch):
    _patch_broad_permission(monkeypatch)
    monkeypatch.setattr(installer_view.InstallPageService, "record_manual_install", lambda **kwargs: None)
    response = installer_view.InstallerViewSet.as_view({"post": "controller_manual_install"})(
        team_request(
            {
                "cloud_region_id": 1,
                "os": "linux",
                "cpu_architecture": "x86_64",
                "package_id": 1,
                "nodes": [
                    {
                        "ip": "10.6.2.1",
                        "node_id": "manual-node",
                        "node_name": "manual-node",
                        "organizations": [1],
                    }
                ],
            },
            permissions=("cloud_region_node-Edit",),
        )
    )
    _ok(response)


@case("execute", "安装采集器")
def install_collector(monkeypatch):
    region = _region()
    node = _node(region)
    monkeypatch.setattr(installer_view, "authorize_node_ids", lambda request, node_ids: ([node], None))
    monkeypatch.setattr(installer_view.InstallerService, "install_collector", staticmethod(lambda package_id, nodes: 7))
    monkeypatch.setattr(installer_view.install_collector, "delay", lambda task_id: None)
    response = installer_view.InstallerViewSet.as_view({"post": "collector_install"})(
        _user_request("post", "/collector/install/", {"collector_package": 3, "nodes": [{"node_id": node.id}]})
    )
    _ok(response)


@case("execute", "卸载采集器")
def uninstall_collector(monkeypatch):
    region = _region()
    node = _node(region)
    monkeypatch.setattr(installer_view, "authorize_node_ids", lambda request, node_ids: ([node], None))
    monkeypatch.setattr(installer_view.InstallerService, "uninstall_collector", staticmethod(lambda collector_id, node_ids: 8))
    monkeypatch.setattr(installer_view.uninstall_collector, "delay", lambda task_id: None)
    response = installer_view.InstallerViewSet.as_view({"post": "collector_uninstall"})(
        _user_request("post", "/collector/uninstall/", {"collector_id": "telegraf", "node_ids": [node.id]})
    )
    _ok(response)


@case("execute", "生成控制器安装命令")
def get_install_command(monkeypatch):
    _patch_broad_permission(monkeypatch)
    monkeypatch.setattr(
        installer_view.InstallerService,
        "get_install_command",
        staticmethod(lambda *args, **kwargs: COMMAND_SENTINEL),
    )
    response = installer_view.InstallerViewSet.as_view({"post": "get_install_command"})(
        team_request(
            {
                "ip": "10.6.3.1",
                "node_id": "command-node",
                "node_name": "command-node",
                "os": "linux",
                "cpu_architecture": "x86_64",
                "package_id": 1,
                "cloud_region_id": 1,
                "organizations": [1],
            },
            permissions=("cloud_region_node-Edit",),
        )
    )
    _ok(response)
    assert COMMAND_SENTINEL in response.content.decode()
    _absent(COMMAND_SENTINEL)


@case("delete", "删除节点")
def delete_node(monkeypatch):
    node = _node(_region())
    monkeypatch.setattr(node_view, "authorize_node_ids", lambda request, node_ids: ([node], None))
    monkeypatch.setattr(node_view.NodeCollectionExitService, "apply", staticmethod(lambda *args, **kwargs: None))
    monkeypatch.setattr(node_view.ModulePushService, "best_effort_unlink_cmdb", staticmethod(lambda *args, **kwargs: None))
    response = node_view.NodeViewSet.as_view({"delete": "destroy"})(_user_request("delete", f"/node/{node.id}/"), pk=node.id)
    _ok(response)


@case("update", "编辑节点")
def update_node(monkeypatch):
    node = _node(_region(), "before")
    monkeypatch.setattr(node_view, "authorize_node_ids", lambda request, node_ids: ([node], None))
    monkeypatch.setattr(node_view, "authorize_target_organizations", lambda request, node, organizations: None)
    monkeypatch.setattr(node_view.sync_node_properties_to_sidecar, "delay", lambda **kwargs: None)
    response = node_view.NodeViewSet.as_view({"patch": "update_node"})(
        _user_request("patch", f"/node/{node.id}/update/", {"name": "after", "organizations": [1]}),
        pk=node.id,
    )
    _ok(response)


@case("update", "批量修改节点组织: 2 个")
def batch_organizations(monkeypatch):
    region = _region()
    first = _node(region, "org-a")
    second = _node(region, "org-b")
    monkeypatch.setattr(node_view, "authorize_node_ids", lambda request, node_ids: ([first, second], None))
    monkeypatch.setattr(node_view, "authorize_target_organizations", lambda request, node, organizations: None)
    response = node_view.NodeViewSet.as_view({"post": "batch_update_organizations"})(
        _user_request("post", "/batch/", {"node_ids": [first.id, second.id], "organizations": [1]})
    )
    _ok(response)


@case("execute", "下发节点模块")
def module_push(monkeypatch):
    node = _node(_region())
    monkeypatch.setattr(node_view, "authorize_node_ids", lambda request, node_ids: ([node], None))
    monkeypatch.setattr(node_view.ModulePushService, "best_effort_push_node", staticmethod(lambda *args, **kwargs: {}))
    response = node_view.NodeViewSet.as_view({"post": "module_push"})(
        _user_request("post", f"/node/{node.id}/module_push/", {"targets": ["cmdb"]}),
        pk=node.id,
    )
    _ok(response)


@case("execute", "绑定采集配置")
def bind_configuration(monkeypatch):
    monkeypatch.setattr(node_view, "authorize_node_ids", lambda request, node_ids: (node_ids, None))
    monkeypatch.setattr(node_view, "authorize_mutable_collector_configuration_ids", lambda request, ids: (ids, None))
    monkeypatch.setattr(node_view.NodeService, "batch_binding_node_configuration", staticmethod(lambda node_ids, cfg_id: (True, "bound")))
    response = node_view.NodeViewSet.as_view({"post": "batch_binding_node_configuration"})(
        _user_request("post", "/bind/", {"node_ids": ["n1"], "collector_configuration_id": "cfg-1"})
    )
    _ok(response)


@case("execute", "操作采集器")
def operate_collector(monkeypatch):
    monkeypatch.setattr(node_view, "authorize_node_ids", lambda request, node_ids: (node_ids, None))
    monkeypatch.setattr(
        node_view.NodeService,
        "batch_operate_node_collector",
        staticmethod(lambda *args, **kwargs: "task-88"),
    )
    response = node_view.NodeViewSet.as_view({"post": "batch_operate_node_collector"})(
        _user_request("post", "/operate/", {"node_ids": ["n1"], "collector_id": "c1", "operation": "restart"})
    )
    _ok(response)
    assert OperationLog.objects.get().detail["operation"] == "restart"


@case("create", "新增采集配置")
def create_configuration(monkeypatch):
    region = _region()
    collector = _collector()
    response = config_view.CollectorConfigurationViewSet.as_view({"post": "create"})(
        _user_request(
            "post",
            "/config/",
            {
                "name": f"cfg-{uuid.uuid4().hex[:6]}",
                "config_template": TEMPLATE_SENTINEL,
                "collector_id": collector.id,
                "cloud_region_id": region.id,
            },
        )
    )
    _ok(response)
    _absent(TEMPLATE_SENTINEL)


@case("update", "编辑采集配置")
def update_configuration(monkeypatch):
    region = _region()
    config = _configuration(region, _collector())
    monkeypatch.setattr(
        config_view.CollectorConfigurationViewSet,
        "get_queryset",
        lambda self: CollectorConfiguration.objects.all(),
    )
    response = config_view.CollectorConfigurationViewSet.as_view({"patch": "partial_update"})(
        _user_request("patch", f"/config/{config.id}/", {"name": "renamed-config", "config_template": TEMPLATE_SENTINEL}),
        pk=config.id,
    )
    _ok(response)
    _absent(TEMPLATE_SENTINEL)


@case("delete", "删除采集配置")
def delete_configuration(monkeypatch):
    config = _configuration(_region(), _collector())
    monkeypatch.setattr(
        config_view.CollectorConfigurationViewSet,
        "get_queryset",
        lambda self: CollectorConfiguration.objects.all(),
    )
    response = config_view.CollectorConfigurationViewSet.as_view({"delete": "destroy"})(
        _user_request("delete", f"/config/{config.id}/"),
        pk=config.id,
    )
    _ok(response)


@case("delete", "批量删除采集配置: 2 个")
def bulk_delete_configuration(monkeypatch):
    region = _region()
    collector = _collector()
    first = _configuration(region, collector, "bulk-a")
    second = _configuration(region, collector, "bulk-b")
    monkeypatch.setattr(
        config_view,
        "authorize_mutable_collector_configuration_ids",
        lambda request, ids: ([first, second], None),
    )
    response = config_view.CollectorConfigurationViewSet.as_view({"post": "bulk_delete"})(
        _user_request("post", "/config/bulk_delete/", {"ids": [first.id, second.id]})
    )
    _ok(response)


@case("execute", "应用采集配置")
def apply_configuration(monkeypatch):
    monkeypatch.setattr(config_view, "authorize_node_ids", lambda request, node_ids: (node_ids, None))
    monkeypatch.setattr(config_view, "authorize_mutable_collector_configuration_ids", lambda request, ids: (ids, None))
    monkeypatch.setattr(config_view.CollectorConfigurationService, "apply_to_node", staticmethod(lambda node_id, config_id: (True, "ok")))
    response = config_view.CollectorConfigurationViewSet.as_view({"post": "apply_to_node"})(
        _user_request("post", "/apply/", [{"node_id": "n1", "collector_configuration_id": "cfg-1"}])
    )
    _ok(response)


@case("execute", "取消应用采集配置")
def cancel_configuration(monkeypatch):
    region = _region()
    node = _node(region)
    config = _configuration(region, _collector())
    config.nodes.add(node)
    monkeypatch.setattr(config_view, "authorize_node_ids", lambda request, node_ids: ([node], None))
    monkeypatch.setattr(config_view, "authorize_mutable_collector_configuration_ids", lambda request, ids: ([config], None))
    response = config_view.CollectorConfigurationViewSet.as_view({"post": "cancel_apply_to_node"})(
        _user_request("post", "/cancel/", {"node_id": node.id, "collector_configuration_id": config.id})
    )
    _ok(response)


@case("create", "新增采集器")
def create_collector(monkeypatch):
    response = collector_view.CollectorViewSet.as_view({"post": "create"})(
        _user_request(
            "post",
            "/collector/",
            {
                "id": f"col-{uuid.uuid4().hex[:8]}",
                "name": "new-collector",
                "service_type": "svc",
                "node_operating_system": "linux",
                "executable_path": "/opt/new",
                "execute_parameters": "--config %s",
            },
        )
    )
    _ok(response)


@case("update", "编辑采集器")
def update_collector(monkeypatch):
    collector = _collector("old-collector")
    response = collector_view.CollectorViewSet.as_view({"patch": "partial_update"})(
        _user_request("patch", f"/collector/{collector.id}/", {"name": "renamed-collector"}),
        pk=collector.id,
    )
    _ok(response)


@case("delete", "删除采集器")
def delete_collector(monkeypatch):
    collector = _collector()
    response = collector_view.CollectorViewSet.as_view({"delete": "destroy"})(
        _user_request("delete", f"/collector/{collector.id}/"),
        pk=collector.id,
    )
    _ok(response)


def _child(config):
    return ChildConfig.objects.create(
        collect_type="cpu",
        config_type="metrics",
        content="plain",
        collector_config=config,
        created_by="admin",
        updated_by="admin",
    )


@case("create", "新增子配置")
def create_child(monkeypatch):
    config = _configuration(_region(), _collector())
    monkeypatch.setattr(child_view, "authorize_mutable_collector_configuration_ids", lambda request, ids: ([config], None))
    response = child_view.ChildConfigViewSet.as_view({"post": "create"})(
        _user_request(
            "post",
            "/child/",
            {
                "collect_type": "cpu",
                "config_type": "metrics",
                "content": CONTENT_SENTINEL,
                "collector_config": config.id,
            },
        )
    )
    _ok(response)
    _absent(CONTENT_SENTINEL)


@case("update", "编辑子配置")
def update_child(monkeypatch):
    child = _child(_configuration(_region(), _collector()))
    monkeypatch.setattr(child_view.ChildConfigViewSet, "get_queryset", lambda self: ChildConfig.objects.all())
    response = child_view.ChildConfigViewSet.as_view({"patch": "partial_update"})(
        _user_request("patch", f"/child/{child.id}/", {"content": CONTENT_SENTINEL, "collect_type": "mem"}),
        pk=child.id,
    )
    _ok(response)
    _absent(CONTENT_SENTINEL)


@case("delete", "删除子配置")
def delete_child(monkeypatch):
    child = _child(_configuration(_region(), _collector()))
    monkeypatch.setattr(child_view.ChildConfigViewSet, "get_queryset", lambda self: ChildConfig.objects.all())
    monkeypatch.setattr(
        child_view,
        "authorize_mutable_child_config_ids",
        lambda request, ids: ([child], None),
    )
    response = child_view.ChildConfigViewSet.as_view({"delete": "destroy"})(
        _user_request("delete", f"/child/{child.id}/"),
        pk=child.id,
    )
    _ok(response)


@case("create", "新增环境变量")
def create_env(monkeypatch):
    region = _region()
    response = env_view.SidecarEnvViewSet.as_view({"post": "create"})(
        _user_request(
            "post",
            "/env/",
            {"key": "CUSTOM_FLAG", "value": ENV_SENTINEL, "type": "str", "description": "", "cloud_region_id": region.id},
        )
    )
    _ok(response)
    _absent(ENV_SENTINEL)


@case("update", "编辑环境变量")
def update_env(monkeypatch):
    region = _region()
    env = SidecarEnv.objects.create(key="CUSTOM_FLAG", value="old", type="str", cloud_region=region)
    response = env_view.SidecarEnvViewSet.as_view({"patch": "partial_update"})(
        _user_request("patch", f"/env/{env.id}/", {"value": ENV_SENTINEL}),
        pk=env.id,
    )
    _ok(response)
    _absent(ENV_SENTINEL)


@case("delete", "删除环境变量")
def delete_env(monkeypatch):
    env = SidecarEnv.objects.create(key="CUSTOM_FLAG", value=ENV_SENTINEL, type="str", cloud_region=_region())
    response = env_view.SidecarEnvViewSet.as_view({"delete": "destroy"})(_user_request("delete", f"/env/{env.id}/"), pk=env.id)
    _ok(response)
    _absent(ENV_SENTINEL)


@case("delete", "批量删除环境变量: 2 个")
def bulk_delete_env(monkeypatch):
    region = _region()
    first = SidecarEnv.objects.create(key="FLAG_A", value=ENV_SENTINEL, type="str", cloud_region=region)
    second = SidecarEnv.objects.create(key="FLAG_B", value=ENV_SENTINEL, type="str", cloud_region=region)
    response = env_view.SidecarEnvViewSet.as_view({"post": "bulk_delete"})(_user_request("post", "/env/bulk_delete/", {"ids": [first.id, second.id]}))
    _ok(response)
    _absent(ENV_SENTINEL)


def _package(**kwargs):
    defaults = {
        "type": "collector",
        "os": "linux",
        "object": "telegraf",
        "version": uuid.uuid4().hex[:8],
        "name": "telegraf.tar.gz",
        "status": PackageVersion.STATUS_READY,
    }
    defaults.update(kwargs)
    return PackageVersion.objects.create(**defaults)


@case("create", "新增安装包")
def create_package(monkeypatch):
    created = {}

    def _upload(uploaded, data, existing_package=None):
        created["package"] = _package(version=data["version"], name=data["name"], os=data["os"], type=data["type"], object=data["object"])
        return created["package"]

    monkeypatch.setattr(
        package_view.PackageService,
        "validate_package",
        staticmethod(lambda *args, **kwargs: (True, "", {"version": "1.2.3", "name_without_version": "fusion-collectors.tar.gz"})),
    )
    monkeypatch.setattr(package_view.PackageService, "upload_file", staticmethod(_upload))
    request = factory.post(
        "/package/",
        {
            "file": SimpleUploadedFile("fusion-collectors-1.2.3.tar.gz", FILE_SENTINEL),
            "type": "controller",
            "os": "linux",
            "object": "fusion-collectors",
        },
        format="multipart",
    )
    user = SimpleNamespace(username="admin", domain="domain.com", is_superuser=True, is_authenticated=True, locale="en")
    force_authenticate(request, user=user)
    request.user = user
    response = package_view.PackageMgmtView.as_view({"post": "create"})(request)
    _ok(response)
    _absent(FILE_SENTINEL.decode())


@case("delete", "删除安装包")
def delete_package(monkeypatch):
    package = _package()
    monkeypatch.setattr(package_view.PackageService, "delete_file", staticmethod(lambda obj: None))
    response = package_view.PackageMgmtView.as_view({"delete": "destroy"})(_user_request("delete", f"/package/{package.id}/"), pk=package.id)
    _ok(response)


@case("execute", "应用安装包发布")
def apply_release(monkeypatch):
    monkeypatch.setattr(package_view.CollectorReleaseService, "apply", staticmethod(lambda token, confirms, actor_context=None: {"ok": True}))
    response = package_view.PackageMgmtView.as_view({"post": "release_apply"})(
        _user_request("post", "/release/apply/", {"token": TOKEN_SENTINEL, "confirms": []})
    )
    _ok(response)
    _absent(TOKEN_SENTINEL)


@case("execute", "丢弃安装包发布")
def discard_release(monkeypatch):
    monkeypatch.setattr(package_view.CollectorReleaseService, "discard_staging", staticmethod(lambda token: {"ok": True}))
    response = package_view.PackageMgmtView.as_view({"post": "release_discard"})(
        _user_request("post", "/release/discard/", {"token": TOKEN_SENTINEL})
    )
    _ok(response)
    _absent(TOKEN_SENTINEL)


@case("execute", "恢复安装包发布")
def restore_release(monkeypatch):
    monkeypatch.setattr(package_view.CollectorReleaseService, "restore_builtin", staticmethod(lambda collector, actor_context=None: {"ok": True}))
    response = package_view.PackageMgmtView.as_view({"post": "release_restore"})(
        _user_request("post", "/release/restore/", {"collector": "telegraf"})
    )
    _ok(response)


@case("create", "新增云区域")
def create_region(monkeypatch):
    monkeypatch.setattr(cloud_view.RegionService, "init_env_vars", staticmethod(lambda cloud_region_id: 0))
    response = cloud_view.CloudRegionViewSet.as_view({"post": "create"})(
        _user_request("post", "/region/", {"name": f"created-{uuid.uuid4().hex[:8]}"})
    )
    _ok(response)


@case("update", "编辑云区域")
def update_region(monkeypatch):
    region = _region()
    response = cloud_view.CloudRegionViewSet.as_view({"patch": "partial_update"})(
        _user_request("patch", f"/region/{region.id}/", {"name": f"edited-{uuid.uuid4().hex[:8]}"}),
        pk=region.id,
    )
    _ok(response)


@case("delete", "删除云区域")
def delete_region(monkeypatch):
    region = _region()
    response = cloud_view.CloudRegionViewSet.as_view({"delete": "destroy"})(_user_request("delete", f"/region/{region.id}/"), pk=region.id)
    _ok(response)


@case("execute", "暂存代理地址")
def stage_proxy(monkeypatch):
    region = _region()
    response = cloud_view.CloudRegionViewSet.as_view({"post": "stage_proxy_address"})(
        _user_request("post", f"/region/{region.id}/stage/", {"proxy_address": PROXY_SENTINEL}),
        pk=region.id,
    )
    _ok(response)
    _absent(PROXY_SENTINEL)


@case("execute", "激活代理地址")
def activate_proxy(monkeypatch):
    region = _region()
    monkeypatch.setattr(cloud_view.RegionService, "activate_pending_proxy_address", staticmethod(lambda cloud_region_id, confirmed: region))
    response = cloud_view.CloudRegionViewSet.as_view({"post": "activate_proxy_address"})(
        _user_request("post", f"/region/{region.id}/activate/", {"confirmed": True}),
        pk=region.id,
    )
    _ok(response)


@case("execute", "取消代理地址")
def cancel_proxy(monkeypatch):
    region = _region()
    response = cloud_view.CloudRegionViewSet.as_view({"post": "cancel_proxy_address"})(
        _user_request("post", f"/region/{region.id}/cancel/", {}),
        pk=region.id,
    )
    _ok(response)


@case("execute", "生成云区域部署命令")
def deploy_command(monkeypatch):
    region = _region()
    monkeypatch.setattr(cloud_view.RegionService, "get_deploy_script", staticmethod(lambda data: SCRIPT_SENTINEL))
    response = cloud_view.CloudRegionViewSet.as_view({"post": "deploy_command"})(
        _user_request("post", "/deploy_command/", {"cloud_region_id": region.id})
    )
    _ok(response)
    assert SCRIPT_SENTINEL in response.content.decode()
    log = OperationLog.objects.get()
    assert log.detail == {"cloud_region_id": region.id}
    _absent(SCRIPT_SENTINEL)


@pytest.mark.parametrize("action", CASES, ids=lambda fn: fn.__name__)
def test_page_entry_writes_one_operation_log(monkeypatch, action):
    action(monkeypatch)
    logs = list(OperationLog.objects.all())
    assert len(logs) == 1
    log = logs[0]
    assert (log.app, log.action_type, log.summary, log.outcome) == ("node", action.action, action.summary, OperationLog.OUTCOME_SUCCESS)


@pytest.mark.parametrize(
    "call",
    ["enum", "manual_status", "package_list"],
)
def test_read_endpoints_write_no_operation_log(monkeypatch, call):
    if call == "enum":
        response = node_view.NodeViewSet.as_view({"get": "enum"})(_user_request("get", "/enum/"))
    elif call == "manual_status":
        monkeypatch.setattr(installer_view.InstallerService, "get_manual_install_status", staticmethod(lambda node_ids: []))
        response = installer_view.InstallerViewSet.as_view({"post": "controller_manual_install_status"})(
            _user_request("post", "/manual-status/", {"node_ids": ["missing-node"]})
        )
    else:
        response = package_view.PackageMgmtView.as_view({"get": "list"})(_user_request("get", "/package/"))
    _ok(response)
    assert OperationLog.objects.count() == 0


def test_install_page_retry_keeps_original_summary_and_one_row(monkeypatch):
    _patch_broad_permission(monkeypatch)
    task = SimpleNamespace(id=9, cloud_region_id=1)
    selected = SimpleNamespace(id=101)
    monkeypatch.setattr(installer_view.InstallPageService, "get_visible_remote_task", lambda *args, **kwargs: task)
    monkeypatch.setattr(installer_view.InstallPageService, "visible_remote_nodes", lambda *args, **kwargs: [selected])
    monkeypatch.setattr(installer_view.InstallPageService, "assert_retryable", lambda *args, **kwargs: None)
    monkeypatch.setattr(installer_view.retry_controller, "delay", lambda *args, **kwargs: None)
    response = installer_view.InstallerViewSet.as_view({"post": "install_page_remote_retry"})(
        team_request(
            {"task_node_ids": [101], "cloud_region_id": 1, "password": PASSWORD_SENTINEL},
            permissions=("cloud_region_node-Edit",),
        ),
        task_id="9",
    )
    _ok(response)
    logs = list(OperationLog.objects.all())
    assert len(logs) == 1
    assert logs[0].summary == "重试远程安装"
    assert logs[0].action_type == OperationLog.ACTION_EXECUTE
    assert logs[0].outcome == OperationLog.OUTCOME_SUCCESS
    _absent(PASSWORD_SENTINEL)


def test_partial_update_writes_one_row_for_shared_update(monkeypatch):
    collector = _collector()
    response = collector_view.CollectorViewSet.as_view({"patch": "partial_update"})(
        _user_request("patch", f"/collector/{collector.id}/", {"introduction": "note"}),
        pk=collector.id,
    )
    _ok(response)
    assert OperationLog.objects.count() == 1
