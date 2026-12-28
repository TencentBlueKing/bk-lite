"""安装维护页的对外行为：可见范围、明细、重试、手动安装和批量命令调整。"""

import json
import logging
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.core.utils import current_team_scope
from apps.node_mgmt.constants.installer import InstallerConstants
from apps.node_mgmt.constants.node import NodeConstants
from apps.node_mgmt.models import CloudRegion, PackageVersion, SidecarEnv
from apps.node_mgmt.models.installer import (
    ControllerBulkAttempt,
    ControllerBulkBatch,
    ControllerManualInstall,
    ControllerManualInstallHost,
    ControllerTask,
    ControllerTaskNode,
)
from apps.node_mgmt.models.node_version import NodeComponentVersion
from apps.node_mgmt.models.sidecar import Node, NodeOrganization
from apps.node_mgmt.services.bulk_install import BulkInstallService
from apps.node_mgmt.services.install_page import ADJUSTED_LOG, EXPIRED_LOG, MANUAL_LOG, RETRY_LOG
from apps.node_mgmt.services.install_token import InstallTokenService
from apps.node_mgmt.services.installer import InstallerService
from apps.node_mgmt.tasks import installer as installer_tasks
from apps.node_mgmt.views import installer as installer_view
from apps.node_mgmt.views.sidecar import OpenSidecarViewSet
from apps.system_mgmt.models import Group
from apps.system_mgmt.models.operation_log import OperationLog

pytestmark = pytest.mark.django_db

SECRET = "secret-password-sentinel"
PRIVATE_KEY = "secret-private-key-sentinel"
PASSPHRASE = "secret-passphrase-sentinel"


class _ScopedSystemMgmt:
    def get_authorized_groups_scoped(self, actor_context, include_children=False):
        return {"result": True, "data": [actor_context["current_team"]]}

    def get_assignable_groups(self, actor_context):
        return {"result": True, "data": [1, 2]}


@pytest.fixture(autouse=True)
def _teams(db):
    Group.objects.get_or_create(id=1, defaults={"name": "install-page-team", "parent_id": 0})
    Group.objects.get_or_create(id=2, defaults={"name": "install-page-other", "parent_id": 0})


@pytest.fixture(autouse=True)
def _locmem_cache(settings):
    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "node-mgmt-install-page",
        }
    }
    cache.clear()
    yield
    cache.clear()


@pytest.fixture(autouse=True)
def _system_mgmt(monkeypatch):
    monkeypatch.setattr(current_team_scope, "SystemMgmt", _ScopedSystemMgmt)


@pytest.fixture
def region(db):
    region = CloudRegion.objects.create(name="install-page-region")
    SidecarEnv.objects.create(cloud_region=region, key=NodeConstants.SERVER_URL_KEY, value="https://node.example", type="text")
    return region


@pytest.fixture
def package(db):
    return PackageVersion.objects.create(
        type="controller",
        os="linux",
        cpu_architecture="x86_64",
        object="Controller",
        version="1.2.3",
        name="controller",
    )


def _user(team="1", permissions=("cloud_region_node-View", "cloud_region_node-Edit"), *, superuser=False):
    return SimpleNamespace(
        username="alice",
        domain="domain.com",
        locale="zh",
        is_superuser=superuser,
        is_authenticated=True,
        group_list=[{"id": int(team), "name": "Team"}],
        permission={"node": set(permissions)},
    )


def _auth(method, path, data=None, *, team="1", permissions=("cloud_region_node-View", "cloud_region_node-Edit"), superuser=False):
    request = getattr(APIRequestFactory(), method)(path, data or {}, format="json")
    request.COOKIES["current_team"] = str(team)
    request.COOKIES["include_children"] = "0"
    user = _user(team, permissions, superuser=superuser)
    force_authenticate(request, user=user)
    request.user = user
    return request


def _body(response):
    if not response.content:
        return {}
    return json.loads(response.content)


def _data(response):
    assert response.status_code == 200, response.content
    return _body(response)["data"]


def _clean(payload):
    text = payload if isinstance(payload, str) else json.dumps(payload, default=str)
    assert SECRET not in text
    assert PRIVATE_KEY not in text
    assert PASSPHRASE not in text
    forbidden = {"password", "private_key", "passphrase", "token", "command"}

    def walk(value):
        if isinstance(value, dict):
            assert not (forbidden & {str(key).lower() for key in value})
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    if not isinstance(payload, str):
        walk(payload)
    return text


def _remote(
    region,
    team="1",
    permissions=("cloud_region_node-View", "cloud_region_node-Edit"),
    superuser=False,
    **query,
):
    params = {"cloud_region_id": region.id, **query}
    view = installer_view.InstallerViewSet.as_view({"get": "install_page_remote_tasks"})
    return view(
        _auth(
            "get",
            "/node_mgmt/api/installer/controller/install_page/remote/",
            params,
            team=team,
            permissions=permissions,
            superuser=superuser,
        )
    )


def _remote_nodes(
    region,
    task_id,
    team="1",
    permissions=("cloud_region_node-View", "cloud_region_node-Edit"),
    superuser=False,
    **query,
):
    params = {"cloud_region_id": region.id, **query}
    view = installer_view.InstallerViewSet.as_view({"get": "install_page_remote_nodes"})
    return view(
        _auth(
            "get",
            f"/node_mgmt/api/installer/controller/install_page/remote/{task_id}/nodes/",
            params,
            team=team,
            permissions=permissions,
            superuser=superuser,
        ),
        task_id=task_id,
    )


def _manual(
    region,
    team="1",
    permissions=("cloud_region_node-View", "cloud_region_node-Edit"),
    superuser=False,
    **query,
):
    params = {"cloud_region_id": region.id, **query}
    view = installer_view.InstallerViewSet.as_view({"get": "install_page_manual_installs"})
    return view(
        _auth(
            "get",
            "/node_mgmt/api/installer/controller/install_page/manual/",
            params,
            team=team,
            permissions=permissions,
            superuser=superuser,
        )
    )


def _manual_hosts(region, record_id, team="1", **query):
    params = {"cloud_region_id": region.id, **query}
    view = installer_view.InstallerViewSet.as_view({"get": "install_page_manual_hosts"})
    return view(
        _auth("get", f"/node_mgmt/api/installer/controller/install_page/manual/{record_id}/hosts/", params, team=team),
        record_id=record_id,
    )


def _bulk(
    region,
    team="1",
    permissions=("cloud_region_node-View", "cloud_region_node-Edit"),
    superuser=False,
    **query,
):
    params = {"cloud_region_id": region.id, **query}
    view = installer_view.InstallerViewSet.as_view({"get": "install_page_bulk_batches"})
    return view(
        _auth(
            "get",
            "/node_mgmt/api/installer/controller/install_page/bulk/",
            params,
            team=team,
            permissions=permissions,
            superuser=superuser,
        )
    )


def _attempts(region, batch_id, team="1", **query):
    params = {"cloud_region_id": region.id, **query}
    view = installer_view.InstallerViewSet.as_view({"get": "install_page_bulk_attempts"})
    return view(
        _auth("get", f"/node_mgmt/api/installer/controller/install_page/bulk/{batch_id}/attempts/", params, team=team),
        batch_id=batch_id,
    )


def _task(region, *, organization_id=1, task_type="install", package_id=1):
    return ControllerTask.objects.create(
        cloud_region=region,
        type=task_type,
        status="waiting",
        package_version_id=package_id,
        organization_id=organization_id,
        created_by="bob",
    )


def _node(task, **overrides):
    fields = {
        "task": task,
        "ip": "10.1.1.1",
        "os": "linux",
        "port": 22,
        "username": "root",
        "password": SECRET,
        "private_key": PRIVATE_KEY,
        "passphrase": PASSPHRASE,
        "node_name": "host",
        "organizations": [1],
        "status": "error",
        "winrm_scheme": "https",
        "winrm_transport": "ntlm",
        "winrm_cert_validation": False,
        "result": {
            "password": SECRET,
            "private_key": PRIVATE_KEY,
            "token": "result-token-sentinel",
            "command": "result-command-sentinel",
            "steps": [{"action": "install", "status": "error", "message": "failed step"}],
            "failure": {"message": "boom"},
        },
    }
    fields.update(overrides)
    return ControllerTaskNode.objects.create(**fields)


def _package(**overrides):
    fields = {
        "type": "controller",
        "os": "linux",
        "cpu_architecture": "x86_64",
        "object": "Controller",
        "version": "2.0.0",
        "name": "controller",
    }
    fields.update(overrides)
    return PackageVersion.objects.create(**fields)


def _create_batch(region, package, team="1", **overrides):
    payload = {
        "cloud_region_id": region.id,
        "package_id": package.id,
        "max_success_count": 50,
        "expires_in_days": 10,
        "push_targets": [],
    }
    payload.update(overrides)
    view = installer_view.InstallerViewSet.as_view({"post": "controller_bulk_install"})
    response = view(_auth("post", "/node_mgmt/api/installer/controller/bulk_install/", payload, team=team))
    return _data(response)


def _copy(batch_id, team="1", permissions=("cloud_region_node-View", "cloud_region_node-Edit")):
    view = installer_view.InstallerViewSet.as_view({"post": "controller_bulk_install_copy"})
    return view(
        _auth("post", f"/node_mgmt/api/installer/controller/bulk_install/{batch_id}/copy/", team=team, permissions=permissions),
        batch_id=batch_id,
    )


def _revoke(batch_id, team="1"):
    view = installer_view.InstallerViewSet.as_view({"post": "controller_bulk_install_revoke"})
    return view(
        _auth("post", f"/node_mgmt/api/installer/controller/bulk_install/{batch_id}/revoke/", team=team),
        batch_id=batch_id,
    )


def _progress(batch_id, team="1"):
    view = installer_view.InstallerViewSet.as_view({"get": "controller_bulk_install_progress"})
    return view(
        _auth("get", f"/node_mgmt/api/installer/controller/bulk_install/{batch_id}/", team=team),
        batch_id=batch_id,
    )


def _adjust(region, batch_id, package_id, *, days=20, success=50, team="1", permissions=("cloud_region_node-View", "cloud_region_node-Edit")):
    view = installer_view.InstallerViewSet.as_view({"post": "install_page_bulk_adjust"})
    return view(
        _auth(
            "post",
            f"/node_mgmt/api/installer/controller/install_page/bulk/{batch_id}/adjust/",
            {
                "cloud_region_id": region.id,
                "expires_in_days": days,
                "max_success_count": success,
                "package_id": package_id,
            },
            team=team,
            permissions=permissions,
        ),
        batch_id=batch_id,
    )


def _enroll(token, ip, hostname="web-01", arch="x86_64", operating_system=None):
    payload = {"token": token, "node_ip": ip, "hostname": hostname, "cpu_architecture": arch}
    if operating_system is not None:
        payload["os"] = operating_system
    view = OpenSidecarViewSet.as_view({"post": "bulk_enroll"})
    return view(APIRequestFactory().post("/node_mgmt/open_api/installer/bulk_enroll", payload, format="json"))


def _token(batch):
    import re

    match = re.search(r"(?:token=|--bulk-token )([0-9a-f-]+)", batch["command"])
    assert match, batch["command"]
    return match.group(1)


def _log_record(caplog, template):
    matched = [record for record in caplog.records if record.msg == template]
    assert matched, [record.msg for record in caplog.records]
    return matched[-1]


def test_new_remote_tasks_belong_to_the_initiating_organization(region, package, monkeypatch):
    monkeypatch.setattr(installer_view.install_controller, "delay", lambda *args, **kwargs: None)
    monkeypatch.setattr(installer_view.uninstall_controller, "delay", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        installer_view,
        "authorize_node_ids",
        lambda request, node_ids, required_permission="Operate": (list(Node.objects.filter(id__in=node_ids)), None),
    )
    install = installer_view.InstallerViewSet.as_view({"post": "controller_install"})(
        _auth(
            "post",
            "/node_mgmt/api/installer/controller/install/",
            {
                "cloud_region_id": region.id,
                "organization_id": 2,
                "work_node": "worker",
                "package_id": package.id,
                "cpu_architecture": "x86_64",
                "nodes": [
                    {
                        "ip": "10.2.0.1",
                        "node_name": "one",
                        "os": "linux",
                        "organizations": [1, 2],
                        "port": 22,
                        "username": "root",
                        "password": SECRET,
                        "private_key": PRIVATE_KEY,
                    },
                    {
                        "ip": "10.2.0.2",
                        "node_name": "two",
                        "os": "linux",
                        "organizations": [1, 2],
                        "port": 22,
                        "username": "root",
                        "password": SECRET,
                    },
                ],
            },
        )
    )
    installed = _data(install)
    node = Node.objects.create(
        id="uninstall-host",
        name="uninstall-host",
        ip="10.2.0.3",
        operating_system="linux",
        collector_configuration_directory="/etc",
        cloud_region=region,
    )
    NodeOrganization.objects.create(node=node, organization=1)
    NodeOrganization.objects.create(node=node, organization=2)
    removed = installer_view.InstallerViewSet.as_view({"post": "controller_uninstall"})(
        _auth(
            "post",
            "/node_mgmt/api/installer/controller/uninstall/",
            {
                "cloud_region_id": region.id,
                "organization_id": 2,
                "work_node": "worker",
                "nodes": [{"node_id": node.id, "username": "root", "password": SECRET}],
            },
            permissions=("cloud_region_node-Delete",),
        )
    )
    assert removed.status_code == 200, removed.content

    own = _data(_remote(region, team="1"))
    assert {item["id"] for item in own["items"]} == {installed["task_id"], _body(removed)["data"]["task_id"]}
    assert {item["type"] for item in own["items"]} == {"install", "uninstall"}
    detail = _data(_remote_nodes(region, installed["task_id"], team="1"))
    assert {item["ip"] for item in detail["items"]} == {"10.2.0.1", "10.2.0.2"}
    assert detail["items"][0]["username"] == "root"
    assert detail["items"][0]["port"] == 22
    _clean(own)
    _clean(detail)
    assert _data(_remote(region, team="2"))["items"] == []
    assert {item["id"] for item in _data(_remote(region, team="1", superuser=True, permissions=()))["items"]} == {
        installed["task_id"],
        _body(removed)["data"]["task_id"],
    }
    assert _data(_remote(region, team="2", superuser=True, permissions=()))["items"] == []
    hidden = _remote_nodes(region, installed["task_id"], team="2")
    assert hidden.status_code == 403
    assert SECRET not in hidden.content.decode()


def test_legacy_tasks_only_show_canonical_snapshot_hosts(region, monkeypatch):
    legacy = _task(region, organization_id=None)
    _node(legacy, ip="10.3.0.1", organizations=[1], status="success", os="linux")
    _node(legacy, ip="10.3.0.2", organizations=[2], status="error", os="windows")
    _node(legacy, ip="10.3.0.6", organizations=[1], status="error", os="windows")
    empty = _task(region, organization_id=None)
    _node(empty, ip="10.3.0.3", organizations=[])
    original = ControllerTaskNode.normalized_organizations
    monkeypatch.setattr(ControllerTaskNode, "normalized_organizations", staticmethod(lambda organizations: organizations))
    try:
        bad = _task(region, organization_id=None)
        _node(bad, ip="10.3.0.4", organizations="nope")
        floated = _task(region, organization_id=None)
        _node(floated, ip="10.3.0.5", organizations=[True])
    finally:
        monkeypatch.setattr(ControllerTaskNode, "normalized_organizations", original)

    own = _data(_remote(region, team="1"))
    assert [item["id"] for item in own["items"]] == [legacy.id]
    assert own["items"][0]["success_count"] == 1
    assert own["items"][0]["failure_count"] == 1
    assert own["items"][0]["os"] == "linux,windows"
    detail = _data(_remote_nodes(region, legacy.id, team="1"))
    assert [item["ip"] for item in detail["items"]] == ["10.3.0.1", "10.3.0.6"]
    assert _data(_remote(region, team="1", ip="10.3.0.2"))["items"] == []
    assert _data(_remote(region, team="2", ip="10.3.0.2"))["items"][0]["id"] == legacy.id
    other_detail = _data(_remote_nodes(region, legacy.id, team="2"))
    assert [item["ip"] for item in other_detail["items"]] == ["10.3.0.2"]
    assert _data(_remote(region, team="1", superuser=True))["items"][0]["id"] == legacy.id
    assert _data(_remote(region, team="2", superuser=True))["items"][0]["os"] == "windows"


def test_remote_page_includes_empty_tasks_without_per_task_queries(region, package, django_assert_max_num_queries):
    for _ in range(12):
        _task(region, package_id=package.id)
    populated = _task(region, package_id=package.id)
    _node(populated, status="success")

    with django_assert_max_num_queries(7):
        page = _data(_remote(region))

    assert page["count"] == len(page["items"]) == 13
    assert page["items"][0]["success_count"] == 1
    for item in page["items"][1:]:
        assert item["success_count"] == item["failure_count"] == item["running_count"] == 0
        assert item["os"] == ""
        assert item["package_version"] == package.version
    _clean(page)


def test_remote_page_filters_retries_and_hides_credentials(region, package, caplog, monkeypatch):
    caplog.set_level(logging.INFO, logger="node")
    calls = []

    def _delay(*args, **kwargs):
        calls.append((args, kwargs))
        installer_tasks.retry_controller(*args, **kwargs)

    monkeypatch.setattr(installer_view.retry_controller, "delay", _delay)
    monkeypatch.setattr(installer_tasks, "_dispatch_or_finalize_controller_task", lambda task_id: None)
    older = _task(region, package_id=package.id)
    older_node = _node(older, ip="10.4.0.1")
    ControllerTask.objects.filter(id=older.id).update(created_at=timezone.now() - timedelta(days=1))
    newer = _task(region, package_id=package.id)
    _node(newer, ip="10.4.0.2", status="waiting")
    removed = _task(region, package_id=0, task_type="uninstall")
    _node(removed, ip="10.4.0.3", status="error")
    for index in range(19):
        extra = _task(region, package_id=package.id)
        _node(extra, ip=f"10.4.1.{index + 1}", status="success")
    ControllerTask.objects.exclude(id=newer.id).update(created_at=timezone.now() - timedelta(days=2))

    page = _data(_remote(region))
    assert page["count"] == 22
    assert page["page_size"] == 20
    assert len(page["items"]) == 20
    assert page["items"][0]["id"] == newer.id
    assert _data(_remote(region, page_size=100))["count"] == 22
    assert _remote(region, page_size=101).status_code == 400
    assert _remote(region, page=0).status_code == 400
    assert [item["id"] for item in _data(_remote(region, type="uninstall"))["items"]] == [removed.id]
    assert _data(_remote(region, type="uninstall"))["items"][0]["package_version"] == ""
    matched = _data(_remote(region, ip="10.4.0.1"))
    assert [item["id"] for item in matched["items"]] == [older.id]
    assert _data(_remote(region, team="2", ip="10.4.0.1"))["items"] == []
    detail = _data(_remote_nodes(region, older.id))
    row = detail["items"][0]
    assert row["username"] == "root"
    assert row["port"] == 22
    assert row["winrm_scheme"] == "https"
    assert row["winrm_transport"] == "ntlm"
    assert row["winrm_cert_validation"] is False
    assert row["result"]["steps"][0]["message"] == "failed step"
    _clean(page)
    _clean(detail)

    stored = older_node.password
    view = installer_view.InstallerViewSet.as_view({"post": "install_page_remote_retry"})
    response = view(
        _auth(
            "post",
            f"/node_mgmt/api/installer/controller/install_page/remote/{older.id}/retry/",
            {
                "cloud_region_id": region.id,
                "task_node_ids": [older_node.id],
                "password": "",
                "private_key": "",
                "passphrase": "",
                "username": "root",
                "port": 22,
            },
        ),
        task_id=older.id,
    )
    payload = _data(response)
    assert payload == {"task_id": older.id}
    assert ControllerTask.objects.count() == 22
    older_node.refresh_from_db()
    assert older_node.status == "waiting"
    assert older_node.password == stored
    assert calls[0][0][0] == older.id
    assert calls[0][1]["password"] == ""
    record = _log_record(caplog, RETRY_LOG)
    assert record.args == (older.id, 1)
    assert record.getMessage() == f"install page remote retry accepted task_id={older.id} node_count=1"
    log = OperationLog.objects.get(summary="重试远程安装")
    text = json.dumps(log.detail, default=str)
    assert SECRET not in text
    assert PRIVATE_KEY not in text
    assert SECRET not in caplog.text

    refused = view(
        _auth(
            "post",
            f"/node_mgmt/api/installer/controller/install_page/remote/{removed.id}/retry/",
            {"cloud_region_id": region.id, "task_node_ids": [removed.controllertasknode_set.first().id]},
        ),
        task_id=removed.id,
    )
    assert refused.status_code == 400
    assert _body(refused)["message"] == "卸载任务不能重试"

    recovery = _node(
        older,
        ip="10.4.0.9",
        result={"failure": {"type": "manual_recovery_required", "message": "repair"}},
    )
    before = len(calls)
    blocked = view(
        _auth(
            "post",
            f"/node_mgmt/api/installer/controller/install_page/remote/{older.id}/retry/",
            {"cloud_region_id": region.id, "task_node_ids": [recovery.id]},
        ),
        task_id=older.id,
    )
    assert blocked.status_code == 400
    assert _body(blocked)["message"] == "Manual recovery is required before this node can be retried"
    assert len(calls) == before
    viewer = view(
        _auth(
            "post",
            f"/node_mgmt/api/installer/controller/install_page/remote/{older.id}/retry/",
            {"cloud_region_id": region.id, "task_node_ids": [older_node.id]},
            permissions=("cloud_region_node-View",),
        ),
        task_id=older.id,
    )
    assert viewer.status_code == 403
    assert SECRET not in viewer.content.decode()


def test_manual_install_records_hosts_and_computes_status_without_tokens(region, caplog):
    caplog.set_level(logging.INFO, logger="node")
    view = installer_view.InstallerViewSet.as_view({"post": "controller_manual_install"})

    def submit(ip, node_id):
        return view(
            _auth(
                "post",
                "/node_mgmt/api/installer/controller/manual_install/",
                {
                    "cloud_region_id": region.id,
                    "os": "linux",
                    "cpu_architecture": "x86_64",
                    "package_id": 1,
                    "nodes": [
                        {
                            "ip": ip,
                            "node_id": node_id,
                            "node_name": node_id or "manual-host",
                            "organizations": [1],
                        }
                    ],
                },
            )
        )

    first = _data(submit("10.5.0.1", "manual-node-1"))
    second = _data(submit("10.5.0.1", "manual-node-2"))
    assert isinstance(first, list)
    assert set(first[0]) == {
        "cloud_region_id",
        "os",
        "cpu_architecture",
        "package_id",
        "ip",
        "node_id",
        "node_name",
        "organizations",
    }
    assert first[0]["node_id"] == "manual-node-1"
    assert ControllerManualInstall.objects.count() == 2
    listed = _data(_manual(region))
    assert listed["count"] == 2
    assert listed["items"][0]["id"] != listed["items"][1]["id"]
    record = _log_record(caplog, MANUAL_LOG)
    assert record.args[1] == 1
    assert record.getMessage() == f"install page manual install recorded record_id={record.args[0]} host_count=1"
    assert SECRET not in caplog.text
    fresh = next(item for item in listed["items"] if item["waiting_count"] == 1)
    hosts = _data(_manual_hosts(region, fresh["id"]))
    assert hosts["items"][0]["status"] == "waiting"
    waiting_id = hosts["items"][0]["id"]
    host = ControllerManualInstallHost.objects.get(id=waiting_id)
    ControllerManualInstall.objects.filter(id=host.record_id).update(created_at=timezone.now() - timedelta(minutes=20))
    assert _data(_manual_hosts(region, host.record_id))["items"][0]["status"] == "waiting"
    ControllerManualInstall.objects.filter(id=host.record_id).update(created_at=timezone.now() - timedelta(minutes=31))
    assert _data(_manual_hosts(region, host.record_id))["items"][0]["status"] == "incomplete"
    Node.objects.create(
        id="manual-node-2",
        name="arrived",
        ip="10.5.0.2",
        operating_system="linux",
        collector_configuration_directory="/etc",
        cloud_region=region,
    )
    installed = next(item for item in _data(_manual(region))["items"] if item["installed_count"] == 1)
    assert _data(_manual_hosts(region, installed["id"]))["items"][0]["status"] == "installed"
    assert _data(_manual(region, ip="10.5.0.1"))["count"] == 2
    assert _data(_manual(region, team="2", ip="10.5.0.1"))["items"] == []
    _clean(listed)
    assert "token" not in json.dumps(first)
    assert second[0]["node_id"] == "manual-node-2"


def test_bulk_list_expires_active_batches_without_the_wizard_payload(region, package, caplog, monkeypatch):
    caplog.set_level(logging.INFO, logger="node")
    batch = _create_batch(region, package)
    ControllerBulkBatch.objects.filter(id=batch["batch_id"]).update(expires_at=timezone.now() - timedelta(minutes=1))
    attempt = ControllerBulkAttempt.objects.create(
        batch_id=batch["batch_id"],
        ip="10.6.0.1",
        node_name="running-host",
        status=InstallerConstants.BULK_ATTEMPT_INSTALLING,
    )
    ControllerBulkAttempt.objects.filter(id=attempt.id).update(created_at=timezone.now() - timedelta(hours=2))
    revoked = _create_batch(region, package, expires_in_days=1)
    assert _revoke(revoked["batch_id"]).status_code == 200
    ControllerBulkBatch.objects.filter(id=revoked["batch_id"]).update(expires_at=timezone.now() - timedelta(days=1))

    def _forbidden(*args, **kwargs):
        raise AssertionError("maintenance list must not build the wizard payload")

    monkeypatch.setattr(BulkInstallService, "progress", staticmethod(_forbidden))
    monkeypatch.setattr(BulkInstallService, "_batch_payload", staticmethod(_forbidden))
    monkeypatch.setattr(BulkInstallService, "_refresh_batch", staticmethod(_forbidden))
    listed = _data(_bulk(region))
    by_id = {item["id"]: item for item in listed["items"]}
    assert by_id[batch["batch_id"]]["status"] == "expired"
    assert by_id[revoked["batch_id"]]["status"] == "revoked"
    _clean(listed)
    detail = _data(_attempts(region, batch["batch_id"]))
    assert detail["items"][0]["status"] == "installing"
    assert detail["count"] == 1
    _clean(detail)
    record = _log_record(caplog, EXPIRED_LOG)
    assert record.args == (1,)
    assert record.getMessage() == "install page marked expired bulk batches count=1"
    assert batch["command"] not in caplog.text


def test_maintenance_detail_pages_past_the_wizard_limit(region, package):
    batch = _create_batch(region, package, max_success_count=1000, expires_in_days=30)
    now = timezone.now()
    ControllerBulkAttempt.objects.bulk_create(
        [
            ControllerBulkAttempt(
                batch_id=batch["batch_id"],
                ip=f"10.20.{index // 200}.{index % 200 + 1}",
                node_name=f"host-{index}",
                status=InstallerConstants.BULK_ATTEMPT_INSTALLING,
                created_at=now,
                updated_at=now,
            )
            for index in range(201)
        ]
    )
    progress = _data(_progress(batch["batch_id"]))
    assert len(progress["items"]) == 200
    assert "--node_ip" in progress["command"]
    progress_ips = {item["ip"] for item in progress["items"]}
    detail = _data(_attempts(region, batch["batch_id"], page=1, page_size=100))
    assert detail["count"] == 201
    assert "10.20.0.1" in {item["ip"] for item in detail["items"]}
    assert "10.20.0.1" not in progress_ips
    last_page = _data(_attempts(region, batch["batch_id"], page=3, page_size=100))
    assert len(last_page["items"]) == 1
    assert "command" not in json.dumps(detail)
    assert batch["command"] not in json.dumps(last_page)


def test_adjust_changes_expiry_version_and_keeps_the_issued_command(region, package, caplog):
    caplog.set_level(logging.INFO, logger="node")
    replacement = _package(version="2.2.2")
    batch = _create_batch(region, package, expires_in_days=10, max_success_count=50)
    command = _data(_copy(batch["batch_id"]))["command"]
    token = _token(batch)
    first = _enroll(token, "10.7.0.1", "first-host")
    assert first.status_code == 200, first.content
    old_install_token = first.content.decode().splitlines()[0]
    assert int(InstallTokenService.inspect_token_data(old_install_token)["package_id"]) == package.id
    for index in range(10):
        accepted = _enroll(token, f"10.7.1.{index + 1}", f"host-{index}")
        assert accepted.status_code == 200, accepted.content

    adjusted = _data(_adjust(region, batch["batch_id"], replacement.id, days=20, success=50))
    assert adjusted["status"] == "active"
    assert adjusted["max_success_count"] == 50
    assert adjusted["package_version_id"] == replacement.id
    assert "token" not in adjusted
    assert "command" not in adjusted
    created = datetime.fromisoformat(_data(_bulk(region))["items"][0]["created_at"])
    assert datetime.fromisoformat(adjusted["expires_at"]) - created == timedelta(days=20)
    copied = _data(_copy(batch["batch_id"]))
    assert copied["command"] == command
    assert int(InstallTokenService.inspect_token_data(old_install_token)["package_id"]) == package.id
    nxt = _enroll(token, "10.7.2.1", "next-host")
    assert nxt.status_code == 200, nxt.content
    assert int(InstallTokenService.inspect_token_data(nxt.content.decode().splitlines()[0])["package_id"]) == replacement.id
    lowered = _data(_adjust(region, batch["batch_id"], replacement.id, days=20, success=10))
    assert lowered["max_success_count"] == 10
    full = _enroll(token, "10.7.2.2", "overflow-host")
    assert full.status_code == 400
    assert "成功台数已满" in full.content.decode()
    assert _data(_bulk(region))["items"][0]["accepted_count"] == 12
    record = _log_record(caplog, ADJUSTED_LOG)
    assert record.args == (batch["batch_id"],)
    assert record.getMessage() == f"install page bulk batch adjusted batch_id={batch['batch_id']}"
    log = OperationLog.objects.filter(summary="调整批量安装命令").latest("id")
    text = json.dumps(log.detail, default=str)
    assert token not in text
    assert command not in text
    assert token not in caplog.text

    existing = Node.objects.create(
        id="already-installed",
        name="keep-me",
        ip="10.7.9.9",
        operating_system="linux",
        collector_configuration_directory="/etc",
        cloud_region=region,
    )
    duplicate = _enroll(token, existing.ip, "other-name")
    assert duplicate.status_code == 400
    assert "重复" in duplicate.content.decode()
    existing.refresh_from_db()
    assert existing.name == "keep-me"


def test_adjust_restores_or_expires_from_the_original_creation_time(region, package):
    replacement = _package(version="3.3.3")
    expired = _create_batch(region, package, expires_in_days=1)
    created = timezone.now() - timedelta(days=5)
    ControllerBulkBatch.objects.filter(id=expired["batch_id"]).update(
        created_at=created,
        expires_at=created,
        status=InstallerConstants.BULK_STATUS_EXPIRED,
    )
    restored = _data(_adjust(region, expired["batch_id"], replacement.id, days=20, success=10))
    assert restored["status"] == "active"
    restored_row = next(item for item in _data(_bulk(region))["items"] if item["id"] == expired["batch_id"])
    assert datetime.fromisoformat(restored["expires_at"]) - datetime.fromisoformat(restored_row["created_at"]) == timedelta(days=20)

    past = _create_batch(region, package, expires_in_days=30)
    ControllerBulkBatch.objects.filter(id=past["batch_id"]).update(created_at=timezone.now() - timedelta(days=30))
    aged = _data(_adjust(region, past["batch_id"], replacement.id, days=10, success=10))
    assert aged["status"] == "expired"
    aged_row = next(item for item in _data(_bulk(region))["items"] if item["id"] == past["batch_id"])
    assert aged_row["status"] == "expired"


def test_adjust_rejects_invalid_packages_viewers_and_closed_batches(region, package, monkeypatch):
    calls = {"count": 0}

    def _present():
        calls["count"] += 1
        return True

    monkeypatch.setattr(BulkInstallService, "_windows_bootstrap_present", staticmethod(_present))
    windows = _package(os="windows", version="9.9.9")
    other_windows = _package(os="windows", version="9.9.8")
    arm_windows = _package(os="windows", cpu_architecture="arm64", version="9.9.7")
    linux = package
    before = calls["count"]
    batch = _create_batch(region, windows, max_success_count=10, expires_in_days=10)
    assert calls["count"] == before + 1
    listed = _data(_bulk(region))
    assert listed["items"][0]["os"] == "windows"
    _clean(listed)
    copied = _data(_copy(batch["batch_id"]))
    assert copied["command"].startswith("bklite-controller-bootstrap.exe ")
    assert "--node_ip" in copied["command"]
    assert "--require-https" in copied["command"]
    assert "--skip-tls" in copied["command"]
    assert copied["download"]["filename"] == "bklite-controller-bootstrap.exe"
    assert "token" not in copied["download"]["url"]
    assert _token(batch) not in copied["download"]["url"]
    kept = copied["command"]
    changed = _data(_adjust(region, batch["batch_id"], other_windows.id, days=10, success=10))
    assert changed["package_version_id"] == other_windows.id
    assert calls["count"] == before + 1
    assert _data(_copy(batch["batch_id"]))["command"] == kept
    assert _adjust(region, batch["batch_id"], linux.id, days=10, success=10).status_code == 400
    assert _adjust(region, batch["batch_id"], arm_windows.id, days=10, success=10).status_code == 400
    assert _adjust(region, batch["batch_id"], other_windows.id, days=1096, success=10).status_code == 400
    assert _adjust(region, batch["batch_id"], other_windows.id, days=10, success=25).status_code == 400
    viewer = _adjust(
        region,
        batch["batch_id"],
        other_windows.id,
        permissions=("cloud_region_node-View",),
    )
    assert viewer.status_code == 403
    assert _token(batch) not in viewer.content.decode()

    linux_batch = _create_batch(region, linux, expires_in_days=10)
    linux_copy = _data(_copy(linux_batch["batch_id"]))
    assert linux_copy["command"].startswith("curl -fsSLk ")
    assert "--node_ip" in linux_copy["command"]
    other_team = _copy(linux_batch["batch_id"], team="2")
    assert other_team.status_code == 403
    assert _token(linux_batch) not in other_team.content.decode()
    viewer_copy = _copy(linux_batch["batch_id"], permissions=("cloud_region_node-View",))
    assert viewer_copy.status_code == 403
    assert "curl" not in viewer_copy.content.decode()

    assert _revoke(batch["batch_id"]).status_code == 200
    revoked_copy = _data(_copy(batch["batch_id"]))
    assert revoked_copy["command"] == ""
    assert revoked_copy["download"]["filename"] == "bklite-controller-bootstrap.exe"
    assert _adjust(region, batch["batch_id"], other_windows.id, days=10, success=10).status_code == 400
    ControllerBulkBatch.objects.filter(id=linux_batch["batch_id"]).update(status=InstallerConstants.BULK_STATUS_DISABLED)
    assert _adjust(region, linux_batch["batch_id"], linux.id, days=10, success=10).status_code == 400
    assert _data(_bulk(region, ip="10.6.0.8"))["items"] == []


def test_exact_ip_does_not_cross_organizations_or_partial_addresses(region, package, monkeypatch):
    monkeypatch.setattr(BulkInstallService, "_windows_bootstrap_present", staticmethod(lambda: True))
    batch = _create_batch(region, package)
    other = _create_batch(region, package, team="2")
    now = timezone.now()
    ControllerBulkAttempt.objects.bulk_create(
        [
            ControllerBulkAttempt(
                batch_id=batch["batch_id"],
                ip="10.1.1.1",
                status=InstallerConstants.BULK_ATTEMPT_INSTALLED,
                created_at=now,
                updated_at=now,
            ),
            ControllerBulkAttempt(
                batch_id=other["batch_id"],
                ip="10.1.1.1",
                status=InstallerConstants.BULK_ATTEMPT_INSTALLED,
                created_at=now,
                updated_at=now,
            ),
            ControllerBulkAttempt(
                batch_id=batch["batch_id"],
                ip="10.1.1.10",
                status=InstallerConstants.BULK_ATTEMPT_INSTALLED,
                created_at=now,
                updated_at=now,
            ),
        ]
    )
    found = _data(_bulk(region, ip="10.1.1.1"))
    assert [item["id"] for item in found["items"]] == [batch["batch_id"]]
    assert _data(_bulk(region, ip="10.1.1."))["items"] == []
    assert [item["id"] for item in _data(_bulk(region, team="2", ip="10.1.1.1"))["items"]] == [other["batch_id"]]


def _host_node(region, node_id, ip, operating_system="linux"):
    return Node.objects.create(
        id=node_id,
        name=node_id,
        ip=ip,
        operating_system=operating_system,
        collector_configuration_directory="/etc",
        cloud_region=region,
    )


def test_new_uninstall_snapshots_controller_version_and_lists_filter_by_delivery(region, package):
    windows = _package(os="windows", cpu_architecture="arm64", version="9.9.9", name="controller-windows")
    remembered = _host_node(region, "filter-uninstall-a", "10.9.0.1")
    unknown = _host_node(region, "filter-uninstall-b", "10.9.0.2", operating_system="windows")
    NodeComponentVersion.objects.create(node=remembered, component_type="controller", component_id="sidecar", version="1.0.0")
    NodeComponentVersion.objects.create(node=remembered, component_type="controller", component_id="extra", version="2.0.0")
    NodeComponentVersion.objects.create(node=unknown, component_type="controller", component_id="sidecar", version="unknown")
    removed_id = InstallerService.uninstall_controller(
        region.id,
        "worker",
        [
            {
                "node_id": remembered.id,
                "ip": remembered.ip,
                "node_name": remembered.name,
                "os": "linux",
                "organizations": [1],
                "port": 22,
                "username": "root",
                "password": "",
            },
            {
                "node_id": unknown.id,
                "ip": unknown.ip,
                "node_name": unknown.name,
                "os": "windows",
                "organizations": [1],
                "port": 5985,
                "username": "administrator",
                "password": "",
            },
        ],
        created_by="alice",
        organization_id=1,
    )
    stored = {node.ip: node.controller_version for node in ControllerTaskNode.objects.filter(task_id=removed_id)}
    assert stored == {"10.9.0.1": "1.0.0,2.0.0", "10.9.0.2": ""}
    listed = _data(_remote(region, type="uninstall"))
    assert listed["items"][0]["package_version"] == "1.0.0,2.0.0"
    assert [item["id"] for item in _data(_remote(region, package_version="1.0.0"))["items"]] == [removed_id]
    assert _data(_remote(region, package_version="1.0.0", ip="10.9.0.2"))["items"] == []
    assert [item["id"] for item in _data(_remote(region, os="windows"))["items"]] == [removed_id]

    installed = _task(region, package_id=package.id)
    _node(installed, ip="10.9.1.1", os="linux")
    assert [item["id"] for item in _data(_remote(region, package_version="1.2.3"))["items"]] == [installed.id]
    assert _data(_remote(region, package_version="1.2.3", ip="10.9.0.1"))["items"] == []
    assert [item["id"] for item in _data(_remote(region, os="linux", package_version="1.0.0"))["items"]] == [removed_id]

    yesterday = timezone.now() - timedelta(days=1)
    ControllerTask.objects.filter(id=installed.id).update(created_at=yesterday)
    assert _data(_remote(region, created_from=(yesterday + timedelta(hours=1)).isoformat()))["count"] == 1
    assert _remote(region, os="macos").status_code == 400
    assert _remote(region, created_from=timezone.now().isoformat(), created_to=yesterday.isoformat()).status_code == 400

    linux_manual = ControllerManualInstall.objects.create(
        cloud_region=region,
        organization_id=1,
        package_version_id=package.id,
        os="linux",
        cpu_architecture="x86_64",
        created_by="alice",
    )
    ControllerManualInstallHost.objects.create(record=linux_manual, ip="10.9.2.1", node_name="linux-host")
    windows_manual = ControllerManualInstall.objects.create(
        cloud_region=region,
        organization_id=1,
        package_version_id=windows.id,
        os="windows",
        cpu_architecture="arm64",
        created_by="alice",
    )
    ControllerManualInstallHost.objects.create(record=windows_manual, ip="10.9.2.2", node_name="windows-host")
    assert [item["id"] for item in _data(_manual(region, os="linux", cpu_architecture="x86_64", package_version="1.2.3"))["items"]] == [
        linux_manual.id
    ]
    assert [item["id"] for item in _data(_manual(region, ip="10.9.2.2"))["items"]] == [windows_manual.id]
    assert _manual(region, cpu_architecture="ppc").status_code == 400

    linux_batch = ControllerBulkBatch.objects.create(
        token="filter-linux-batch",
        cloud_region=region,
        organization_id=1,
        package_version_id=package.id,
        max_success_count=10,
        expires_at=timezone.now() + timedelta(days=1),
        status="active",
        created_by="alice",
    )
    ControllerBulkAttempt.objects.create(batch=linux_batch, ip="10.9.3.1", status="installing")
    windows_batch = ControllerBulkBatch.objects.create(
        token="filter-windows-batch",
        cloud_region=region,
        organization_id=1,
        package_version_id=windows.id,
        max_success_count=10,
        expires_at=timezone.now() + timedelta(days=30),
        status="revoked",
        created_by="alice",
    )
    assert [item["id"] for item in _data(_bulk(region, os="linux", package_version="1.2.3", status="active"))["items"]] == [linux_batch.id]
    assert [item["id"] for item in _data(_bulk(region, ip="10.9.3.1"))["items"]] == [linux_batch.id]
    assert _data(_bulk(region, ip="10.9.3.9"))["items"] == []
    assert [item["id"] for item in _data(_bulk(region, os="windows", status="revoked"))["items"]] == [windows_batch.id]
    soon = (timezone.now() + timedelta(days=2)).isoformat()
    assert [item["id"] for item in _data(_bulk(region, expires_to=soon))["items"]] == [linux_batch.id]
    assert _bulk(region, status="paused").status_code == 400
