"""批量安装命令的对外行为：命令、受理、重复、重试和进度。"""

import json
import logging
import os
import signal
import subprocess
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.core.utils import current_team_scope
from apps.node_mgmt.constants.controller import ControllerConstants
from apps.node_mgmt.constants.installer import InstallerConstants
from apps.node_mgmt.constants.node import NodeConstants
from apps.node_mgmt.models import CloudRegion, PackageVersion, SidecarEnv
from apps.node_mgmt.models.installer import ControllerBulkAttempt
from apps.node_mgmt.models.sidecar import Node
from apps.node_mgmt.services.bulk_install import BulkInstallService, render_bulk_bootstrap_script
from apps.node_mgmt.services.install_token import InstallTokenService
from apps.node_mgmt.services.installer import InstallerService
from apps.node_mgmt.services.module_push_contract import ingest_auth_kwargs
from apps.node_mgmt.services.sidecar import Sidecar
from apps.node_mgmt.views import installer as installer_view
from apps.node_mgmt.views.sidecar import OpenSidecarViewSet
from apps.system_mgmt.models import Group
from apps.system_mgmt.models.operation_log import OperationLog

pytestmark = pytest.mark.django_db

NATS_SENTINEL = "nats-password-sentinel"
CREATED_LOG = "bulk install batch created batch_id=%s max_success_count=%s"
REVOKED_LOG = "bulk install batch revoked batch_id=%s"
DISABLED_LOG = "bulk install batch disabled batch_id=%s"


class _ScopedSystemMgmt:
    def get_authorized_groups_scoped(self, actor_context, include_children=False):
        return {"result": True, "data": [actor_context["current_team"]]}

    def get_assignable_groups(self, actor_context):
        return {"result": True, "data": [actor_context["current_team"]]}


@pytest.fixture(autouse=True)
def _teams(db):
    Group.objects.get_or_create(id=1, defaults={"name": "bulk-team", "parent_id": 0})
    Group.objects.get_or_create(id=2, defaults={"name": "other-team", "parent_id": 0})


@pytest.fixture(autouse=True)
def _locmem_cache(settings):
    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "node-mgmt-bulk-install",
        }
    }
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def region(db):
    region = CloudRegion.objects.create(name="bulk-region")
    SidecarEnv.objects.create(
        cloud_region=region,
        key=NodeConstants.SERVER_URL_KEY,
        value="https://node.example",
        type="text",
    )
    SidecarEnv.objects.create(
        cloud_region=region,
        key=NodeConstants.NATS_INSTALLER_PASSWORD_KEY,
        value=NATS_SENTINEL,
        type="secret",
    )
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


@pytest.fixture(autouse=True)
def _system_mgmt(monkeypatch):
    monkeypatch.setattr(current_team_scope, "SystemMgmt", _ScopedSystemMgmt)


def _user(team="1"):
    return SimpleNamespace(
        username="alice",
        domain="domain.com",
        locale="zh",
        is_superuser=False,
        is_authenticated=True,
        group_list=[{"id": int(team), "name": "Team"}],
        permission={"node": {"cloud_region_node-Edit"}},
    )


def _auth(method, path, data=None, *, team="1"):
    factory = APIRequestFactory()
    request = getattr(factory, method)(path, data or {}, format="json")
    request.COOKIES["current_team"] = team
    request.COOKIES["include_children"] = "0"
    user = _user(team)
    force_authenticate(request, user=user)
    request.user = user
    return request


def _create_batch(region, package, **overrides):
    payload = {
        "cloud_region_id": region.id,
        "package_id": package.id,
        "max_success_count": 10,
        "expires_in_days": 1,
        "push_targets": [],
    }
    payload.update(overrides)
    view = installer_view.InstallerViewSet.as_view({"post": "controller_bulk_install"})
    response = view(_auth("post", "/node_mgmt/api/installer/controller/bulk_install/", payload))
    assert response.status_code == 200, response.content
    return json.loads(response.content)["data"]


def _enroll(token, ip="10.0.0.8", hostname="web-01", arch="x86_64", operating_system=None):
    payload = {"token": token, "node_ip": ip, "hostname": hostname, "cpu_architecture": arch}
    if operating_system is not None:
        payload["os"] = operating_system
    view = OpenSidecarViewSet.as_view({"post": "bulk_enroll"})
    request = APIRequestFactory().post(
        "/node_mgmt/open_api/installer/bulk_enroll",
        payload,
        format="json",
    )
    return view(request)


def _progress(batch_id, team="1"):
    view = installer_view.InstallerViewSet.as_view({"get": "controller_bulk_install_progress"})
    response = view(
        _auth("get", f"/node_mgmt/api/installer/controller/bulk_install/{batch_id}/", team=team),
        batch_id=batch_id,
    )
    return response


def _token(batch):
    import re

    match = re.search(r"(?:token=|--bulk-token )([0-9a-f-]+)", batch["command"])
    assert match, batch["command"]
    return match.group(1)


def _copy(batch_id, team="1"):
    view = installer_view.InstallerViewSet.as_view({"post": "controller_bulk_install_copy"})
    return view(
        _auth("post", f"/node_mgmt/api/installer/controller/bulk_install/{batch_id}/copy/", team=team),
        batch_id=batch_id,
    )


def _download(batch_id, team="1"):
    view = installer_view.InstallerViewSet.as_view({"get": "controller_bulk_bootstrap_download"})
    return view(
        _auth("get", f"/node_mgmt/api/installer/controller/bulk_install/{batch_id}/bootstrap/", team=team),
        batch_id=batch_id,
    )


def _windows_package(**overrides):
    fields = {
        "type": "controller",
        "os": "windows",
        "cpu_architecture": "x86_64",
        "object": "Controller",
        "version": "9.9.9",
        "name": "controller",
    }
    fields.update(overrides)
    return PackageVersion.objects.create(**fields)


def _bootstrap_present(monkeypatch, present=True):
    monkeypatch.setattr(BulkInstallService, "_windows_bootstrap_present", staticmethod(lambda: present))


def _response_bytes(response):
    if getattr(response, "streaming", False):
        return b"".join(response.streaming_content)
    return response.content


def _report(token, node_id, outcome="failed", **extra):
    payload = {"token": token, "node_id": node_id, "outcome": outcome, **extra}
    view = OpenSidecarViewSet.as_view({"post": "bulk_result"})
    request = APIRequestFactory().post("/node_mgmt/open_api/installer/bulk_result", payload, format="json")
    return view(request)


def test_bulk_command_carries_node_ip_parameter_and_hides_nats_secret(region, package):
    batch = _create_batch(region, package)
    view = OpenSidecarViewSet.as_view({"get": "bulk_bootstrap"})
    script = view(APIRequestFactory().get("/node_mgmt/open_api/installer/bulk_bootstrap", {"token": _token(batch)}))

    assert batch["command"].startswith("curl -fsSLk ")
    assert batch["command"].endswith(" | sudo bash -s -- --node_ip <主机IP>")
    assert "--node_ip" in batch["command"]
    assert _token(batch) in batch["command"]
    assert "bklite-controller-bootstrap.exe" not in batch["command"]
    assert NATS_SENTINEL not in batch["command"]
    assert script.status_code == 200
    body = script.content.decode()
    assert "--node_ip" in body
    assert NATS_SENTINEL not in body


def test_enroll_creates_manual_node_from_hostname_and_node_ip(region, package):
    batch = _create_batch(region, package)
    response = _enroll(_token(batch), ip="10.0.0.8", hostname="web-01", arch="x86_64")

    assert response.status_code == 200, response.content
    node = Node.objects.get(ip="10.0.0.8", cloud_region=region)
    assert node.name == "web-01"
    assert node.install_method == ControllerConstants.MANUAL
    assert node.operating_system == "linux"
    assert node.cpu_architecture == "x86_64"
    progress = json.loads(_progress(batch["batch_id"]).content)["data"]
    assert progress["items"][0]["status"] == "installing"
    assert progress["accepted_count"] == 1


def test_existing_node_ip_is_duplicate_and_does_not_create_another(region, package):
    batch = _create_batch(region, package)
    assert _enroll(_token(batch)).status_code == 200
    before = Node.objects.filter(cloud_region=region, ip="10.0.0.8").count()

    duplicate = _enroll(_token(batch))

    assert duplicate.status_code == 400
    text = duplicate.content.decode()
    assert "重复" in text
    assert "10.0.0.8" in text
    assert "web-01" in text
    assert Node.objects.filter(cloud_region=region, ip="10.0.0.8").count() == before


def test_installing_placeholder_without_node_is_duplicate(region, package):
    batch = _create_batch(region, package)
    assert _enroll(_token(batch)).status_code == 200
    Node.objects.filter(cloud_region=region, ip="10.0.0.8").delete()

    duplicate = _enroll(_token(batch), hostname="other")

    assert duplicate.status_code == 400
    assert "重复" in duplicate.content.decode()
    assert "10.0.0.8" in duplicate.content.decode()
    assert Node.objects.filter(cloud_region=region, ip="10.0.0.8").count() == 0


def test_failed_install_releases_ip_for_another_attempt(region, package):
    batch = _create_batch(region, package)
    accepted = _enroll(_token(batch))
    node_id = accepted.content.decode().splitlines()[1]
    result = OpenSidecarViewSet.as_view({"post": "bulk_result"})(
        APIRequestFactory().post(
            "/node_mgmt/open_api/installer/bulk_result",
            {"token": _token(batch), "node_id": node_id, "outcome": "failed"},
            format="json",
        )
    )

    assert result.status_code == 200
    assert not Node.objects.filter(id=node_id).exists()
    retry = _enroll(_token(batch))
    assert retry.status_code == 200, retry.content
    assert Node.objects.filter(cloud_region=region, ip="10.0.0.8").count() == 1


def test_timed_out_install_can_be_accepted_again(region, package):
    batch = _create_batch(region, package)
    assert _enroll(_token(batch)).status_code == 200
    ControllerBulkAttempt.objects.filter(ip="10.0.0.8").update(
        created_at=timezone.now() - timedelta(seconds=InstallerConstants.BULK_INSTALL_TIMEOUT_SECONDS - 30)
    )

    still_installing = json.loads(_progress(batch["batch_id"]).content)["data"]
    assert still_installing["items"][0]["status"] == "installing"
    assert Node.objects.filter(cloud_region=region, ip="10.0.0.8").exists()

    ControllerBulkAttempt.objects.filter(ip="10.0.0.8").update(
        created_at=timezone.now() - timedelta(seconds=InstallerConstants.BULK_INSTALL_TIMEOUT_SECONDS + 30)
    )
    released = json.loads(_progress(batch["batch_id"]).content)["data"]

    assert InstallerConstants.BULK_INSTALL_TIMEOUT_SECONDS == 900
    assert InstallerConstants.CONTROLLER_INSTALL_TASK_TIMEOUT_SECONDS > InstallerConstants.BULK_INSTALL_TIMEOUT_SECONDS
    assert released["items"][0]["status"] == "timeout"
    assert not Node.objects.filter(cloud_region=region, ip="10.0.0.8").exists()
    retry = _enroll(_token(batch), hostname="web-02")
    assert retry.status_code == 200, retry.content
    assert Node.objects.get(cloud_region=region, ip="10.0.0.8").name == "web-02"
    retried = json.loads(_progress(batch["batch_id"]).content)["data"]
    assert [item["status"] for item in retried["items"]] == ["installing"]
    assert retried["items"][0]["attempt_count"] == 2
    assert retried["items"][0]["node_name"] == "web-02"


def test_full_batch_rejects_new_ip_but_existing_ip_stays_duplicate(region, package):
    batch = _create_batch(region, package, max_success_count=1)
    assert _enroll(_token(batch), ip="10.0.0.8", hostname="web-01").status_code == 200

    filled = _enroll(_token(batch), ip="10.0.0.9", hostname="web-02")
    duplicate = _enroll(_token(batch), ip="10.0.0.8", hostname="web-01")

    assert filled.status_code == 400
    assert "成功台数已满" in filled.content.decode()
    assert "重复" not in filled.content.decode()
    assert duplicate.status_code == 400
    assert "重复" in duplicate.content.decode()
    assert Node.objects.filter(cloud_region=region).count() == 1


def test_revoke_expired_and_failure_limit_reject_new_ips_and_keep_installed_nodes(region, package):
    batch = _create_batch(region, package, max_success_count=1)
    assert _enroll(_token(batch), ip="10.0.0.8", hostname="kept").status_code == 200
    revoke = installer_view.InstallerViewSet.as_view({"post": "controller_bulk_install_revoke"})(
        _auth("post", f"/node_mgmt/api/installer/controller/bulk_install/{batch['batch_id']}/revoke/"),
        batch_id=batch["batch_id"],
    )
    assert revoke.status_code == 200
    revoked = _enroll(_token(batch), ip="10.0.0.9", hostname="later")
    assert revoked.status_code == 400
    assert "已撤销" in revoked.content.decode()
    assert Node.objects.filter(name="kept").exists()

    expired = _create_batch(region, package)
    from apps.node_mgmt.models.installer import ControllerBulkBatch

    ControllerBulkBatch.objects.filter(id=expired["batch_id"]).update(expires_at=timezone.now() - timedelta(minutes=1))
    expired_response = _enroll(_token(expired), ip="10.0.1.1", hostname="late")
    assert expired_response.status_code == 400
    assert "已过期" in expired_response.content.decode()

    limited = _create_batch(region, package, max_success_count=1)
    for index in range(InstallerConstants.BULK_FAILURE_MULTIPLIER):
        failed = _enroll(_token(limited), ip=f"10.9.0.{index}", hostname="")
        assert failed.status_code == 400
        assert "读不到主机名" in failed.content.decode()
    disabled = _enroll(_token(limited), ip="10.9.0.20", hostname="after-limit")
    assert disabled.status_code == 400
    assert "已停用" in disabled.content.decode()
    assert Node.objects.filter(name="kept").exists()


def test_other_organization_cannot_read_or_revoke_the_batch(region, package):
    batch = _create_batch(region, package)
    progress = _progress(batch["batch_id"], team="2")
    revoke = installer_view.InstallerViewSet.as_view({"post": "controller_bulk_install_revoke"})(
        _auth("post", f"/node_mgmt/api/installer/controller/bulk_install/{batch['batch_id']}/revoke/", team="2"),
        batch_id=batch["batch_id"],
    )

    assert progress.status_code == 403
    assert revoke.status_code == 403
    assert _progress(batch["batch_id"]).status_code == 200


def test_missing_arm_package_fails_that_host_while_x86_can_enroll(region, package):
    batch = _create_batch(region, package)
    arm = _enroll(_token(batch), ip="10.2.0.1", hostname="arm-host", arch="arm64")
    x86 = _enroll(_token(batch), ip="10.2.0.2", hostname="x86-host", arch="x86_64")

    assert arm.status_code == 400
    assert "没有匹配的控制器版本" in arm.content.decode()
    assert x86.status_code == 200, x86.content
    assert not Node.objects.filter(ip="10.2.0.1").exists()
    assert Node.objects.filter(ip="10.2.0.2", cpu_architecture="x86_64").exists()


def _sidecar_heartbeat(region, node_id, ip):
    return SimpleNamespace(
        headers={},
        META={},
        data={
            "node_name": "pushed-host",
            "node_details": {
                "ip": ip,
                "operating_system": "Linux",
                "cpu_architecture": "x86_64",
                "collector_configuration_directory": "/opt/fusion-collectors",
                "metrics": {},
                "status": {"status": 0},
                "tags": [
                    f"zone:{region.id}",
                    "group:1",
                    f"{ControllerConstants.INSTALL_METHOD_TAG}:{ControllerConstants.MANUAL}",
                    f"{ControllerConstants.NODE_TYPE_TAG}:{ControllerConstants.NODE_TYPE_HOST}",
                ],
                "log_file_list": [],
            },
        },
    )


def test_push_waits_for_the_first_sidecar_report_and_keeps_the_node(region, package, monkeypatch):
    calls = []

    def _push(*args, **kwargs):
        calls.append(kwargs.get("targets") or args)
        raise RuntimeError("cmdb down")

    monkeypatch.setattr("apps.node_mgmt.services.module_push.ModulePushService.push_node", _push)
    batch = _create_batch(region, package, push_targets=["cmdb"])
    accepted = _enroll(_token(batch), ip="10.3.0.1", hostname="pushed")

    assert accepted.status_code == 200, accepted.content
    node = Node.objects.get(ip="10.3.0.1")
    assert calls == []

    Sidecar.update_node_client(_sidecar_heartbeat(region, node.id, "10.3.0.1"), node.id)

    assert Node.objects.filter(id=node.id).exists()
    assert calls

    calls.clear()
    plain = _create_batch(region, package, push_targets=[])
    plain_accepted = _enroll(_token(plain), ip="10.3.0.2", hostname="plain")
    assert plain_accepted.status_code == 200
    plain_node = Node.objects.get(ip="10.3.0.2")
    Sidecar.update_node_client(_sidecar_heartbeat(region, plain_node.id, "10.3.0.2"), plain_node.id)
    assert calls == []
    assert Node.objects.filter(id=plain_node.id).exists()


def test_push_uses_the_batch_after_the_cache_is_cleared(region, package, monkeypatch):
    calls = []

    def _push(*args, **kwargs):
        calls.append(kwargs)
        return {}

    monkeypatch.setattr("apps.node_mgmt.services.module_push.ModulePushService.push_node", _push)
    batch = _create_batch(region, package, push_targets=["cmdb", "monitor"])
    accepted = _enroll(_token(batch), ip="10.3.1.8", hostname="batch-push")

    assert accepted.status_code == 200, accepted.content
    node = Node.objects.get(ip="10.3.1.8")
    prefix = InstallerConstants.MODULE_PUSH_INTENT_CACHE_PREFIX
    assert cache.get(f"{prefix}:node:{node.id}") is None
    assert cache.get(f"{prefix}:ip:{node.cloud_region_id}:{node.ip}") is None

    cache.clear()
    Sidecar.update_node_client(_sidecar_heartbeat(region, node.id, node.ip), node.id)

    attempt = ControllerBulkAttempt.objects.select_related("batch").get(node_id=node.id)
    assert len(calls) == 1
    assert calls[0]["targets"] == ["cmdb", "monitor"]
    assert calls[0]["actor_scope"] == ingest_auth_kwargs(attempt.batch.actor_scope)
    assert calls[0]["actor_scope"]["operator"] == "alice"

    Sidecar.update_node_client(_sidecar_heartbeat(region, node.id, node.ip), node.id)
    assert len(calls) == 1


def test_batch_lifecycle_logs_keep_template_and_omit_secrets(region, package, caplog):
    caplog.set_level(logging.DEBUG, logger="node")
    batch = _create_batch(region, package)
    token = _token(batch)
    created = [record for record in caplog.records if record.msg == CREATED_LOG]
    assert created[-1].args == (batch["batch_id"], 10)
    assert created[-1].getMessage() == f"bulk install batch created batch_id={batch['batch_id']} max_success_count=10"

    revoke = installer_view.InstallerViewSet.as_view({"post": "controller_bulk_install_revoke"})(
        _auth("post", f"/node_mgmt/api/installer/controller/bulk_install/{batch['batch_id']}/revoke/"),
        batch_id=batch["batch_id"],
    )
    assert revoke.status_code == 200
    revoked = [record for record in caplog.records if record.msg == REVOKED_LOG]
    assert revoked[-1].args == (batch["batch_id"],)
    assert revoked[-1].getMessage() == f"bulk install batch revoked batch_id={batch['batch_id']}"

    limited = _create_batch(region, package, max_success_count=1)
    for index in range(InstallerConstants.BULK_FAILURE_MULTIPLIER):
        failed = _enroll(_token(limited), ip=f"10.8.0.{index}", hostname="")
        assert failed.status_code == 400
    disabled = [record for record in caplog.records if record.msg == DISABLED_LOG]
    assert disabled[-1].args == (limited["batch_id"],)
    assert disabled[-1].getMessage() == f"bulk install batch disabled batch_id={limited['batch_id']}"
    assert token not in caplog.text
    assert NATS_SENTINEL not in caplog.text


def test_progress_lists_only_the_newest_bounded_attempts(region, package, monkeypatch):
    monkeypatch.setattr(InstallerConstants, "BULK_PROGRESS_ITEM_LIMIT", 2)
    batch = _create_batch(region, package)
    assert _enroll(_token(batch), ip="10.4.0.1", hostname="one").status_code == 200
    assert _enroll(_token(batch), ip="10.4.0.2", hostname="two").status_code == 200
    assert _enroll(_token(batch), ip="10.4.0.3", hostname="three").status_code == 200

    progress = json.loads(_progress(batch["batch_id"]).content)["data"]

    assert progress["accepted_count"] == 3
    assert [item["ip"] for item in progress["items"]] == ["10.4.0.2", "10.4.0.3"]
    assert [item["attempt_count"] for item in progress["items"]] == [1, 1]
    assert [item["online"] for item in progress["items"]] == [False, False]


def test_progress_online_follows_the_node_heartbeat(region, package, monkeypatch):
    monkeypatch.setattr(Sidecar, "create_default_config", lambda *args, **kwargs: None)
    monkeypatch.setattr(Sidecar, "trigger_converge_tasks_if_needed", lambda *args, **kwargs: None)
    batch = _create_batch(region, package)
    token = _token(batch)

    waiting = _enroll(token, ip="10.5.1.1", hostname="waiting")
    assert waiting.status_code == 200, waiting.content
    waiting_id = waiting.content.decode().splitlines()[1]
    assert _report(token, waiting_id, outcome="success").status_code == 200
    before = json.loads(_progress(batch["batch_id"]).content)["data"]["items"]
    assert before[0]["status"] == "installed"
    assert before[0]["online"] is False

    node = Node.objects.get(ip="10.5.1.1")
    Sidecar.update_node_client(_sidecar_heartbeat(region, node.id, "10.5.1.1"), node.id)
    after = json.loads(_progress(batch["batch_id"]).content)["data"]["items"]
    assert after[0]["status"] == "installed"
    assert after[0]["online"] is True

    installing = _enroll(token, ip="10.5.1.2", hostname="still")
    assert installing.status_code == 200, installing.content
    quiet = {item["ip"]: item for item in json.loads(_progress(batch["batch_id"]).content)["data"]["items"]}
    assert quiet["10.5.1.2"]["status"] == "installing"
    assert quiet["10.5.1.2"]["online"] is False

    still = Node.objects.get(ip="10.5.1.2")
    Sidecar.update_node_client(_sidecar_heartbeat(region, still.id, "10.5.1.2"), still.id)
    woken = {item["ip"]: item for item in json.loads(_progress(batch["batch_id"]).content)["data"]["items"]}
    assert woken["10.5.1.2"]["status"] == "installing"
    assert woken["10.5.1.2"]["online"] is True

    duplicate = _enroll(token, ip="10.5.1.2", hostname="again")
    assert duplicate.status_code == 400
    collapsed = {item["ip"]: item for item in json.loads(_progress(batch["batch_id"]).content)["data"]["items"]}
    assert collapsed["10.5.1.1"]["online"] is True
    assert collapsed["10.5.1.2"]["status"] == "installing"
    assert collapsed["10.5.1.2"]["node_name"] == "still"
    assert collapsed["10.5.1.2"]["online"] is True
    assert collapsed["10.5.1.2"]["attempt_count"] == 2

    other = _create_batch(region, package)
    assert _enroll(_token(other), ip="10.5.1.1", hostname="elsewhere").status_code == 400
    only_duplicate = json.loads(_progress(other["batch_id"]).content)["data"]["items"]
    assert [(item["ip"], item["status"], item["online"]) for item in only_duplicate] == [("10.5.1.1", "duplicate", False)]


def test_failed_result_message_uses_fixed_stage_templates(region, package):
    batch = _create_batch(region, package, max_success_count=50)
    token = _token(batch)
    cases = [
        ({"stage": "download", "exit_code": 9, "message": "不要采用这段自由文本"}, "下载安装脚本失败"),
        ({"stage": "install", "exit_code": 7}, "安装器执行失败（退出码 7）"),
        ({"stage": "install", "exit_code": "12"}, "安装器执行失败（退出码 12）"),
        ({"stage": "install", "exit_code": 0}, "安装器执行失败（退出码 0）"),
        ({"stage": "install", "exit_code": 255}, "安装器执行失败（退出码 255）"),
        ({"stage": "install"}, "安装器执行失败"),
        ({"stage": "install", "exit_code": 256}, "安装器执行失败"),
        ({"stage": "install", "exit_code": -1}, "安装器执行失败"),
        ({"stage": "install", "exit_code": 1.5}, "安装器执行失败"),
        ({"stage": "install", "exit_code": True}, "安装器执行失败"),
        ({"stage": "install", "exit_code": "7; injected"}, "安装器执行失败"),
        ({"stage": "install", "exit_code": ""}, "安装器执行失败"),
        ({"stage": "interrupted", "exit_code": "nope"}, "安装被中断"),
        ({}, "安装失败"),
        ({"stage": "unknown", "exit_code": 4}, "安装失败"),
        ({"stage": "下载安装脚本失败", "exit_code": "客户端原文"}, "安装失败"),
    ]
    for index, (extra, message) in enumerate(cases, start=1):
        accepted = _enroll(token, ip=f"10.7.0.{index}", hostname=f"host-{index}")
        assert accepted.status_code == 200, accepted.content
        node_id = accepted.content.decode().splitlines()[1]
        result = _report(token, node_id, **extra)
        assert result.status_code == 200, result.content

    progress = json.loads(_progress(batch["batch_id"]).content)["data"]
    by_ip = {item["ip"]: item for item in progress["items"]}
    assert progress["failure_count"] == len(cases)
    for index, (_, message) in enumerate(cases, start=1):
        item = by_ip[f"10.7.0.{index}"]
        assert item["status"] == "failed"
        assert item["message"] == message
        assert item["online"] is False
        assert "自由文本" not in item["message"]
        assert "injected" not in item["message"]
        assert "客户端原文" not in item["message"]


def test_failed_result_records_allowlisted_step_and_error_type(region, package):
    batch = _create_batch(region, package)
    token = _token(batch)
    accepted = _enroll(token, ip="10.7.3.1", hostname="clock-host")
    assert accepted.status_code == 200, accepted.content
    node_id = accepted.content.decode().splitlines()[1]
    result = _report(
        token,
        node_id,
        stage="install",
        exit_code=1,
        step="clock_check",
        error_type="clock_skew",
        message="不要采用这段自由文本",
    )
    assert result.status_code == 200, result.content

    item = json.loads(_progress(batch["batch_id"]).content)["data"]["items"][0]
    assert item["status"] == "failed"
    assert item["message"] == "校验节点时间失败：节点与 Server 的时钟偏差超过允许阈值（退出码 1）"
    assert "自由文本" not in item["message"]
    assert Node.objects.filter(id=node_id).exists() is False

    rejected = _enroll(token, ip="10.7.3.2", hostname="hostile")
    assert rejected.status_code == 200, rejected.content
    rejected_id = rejected.content.decode().splitlines()[1]
    hostile = _report(
        token,
        rejected_id,
        stage="install",
        exit_code=1,
        step="clock_check;injected",
        error_type=["disk"],
    )
    assert hostile.status_code == 200, hostile.content
    by_ip = {item["ip"]: item for item in json.loads(_progress(batch["batch_id"]).content)["data"]["items"]}
    hostile_item = by_ip["10.7.3.2"]
    assert hostile_item["status"] == "failed"
    assert hostile_item["message"] == "安装器执行失败（退出码 1）"
    assert "injected" not in hostile_item["message"]


def test_success_result_ignores_stage_and_exit_code(region, package):
    batch = _create_batch(region, package)
    token = _token(batch)
    accepted = _enroll(token, ip="10.7.2.1", hostname="ok")
    assert accepted.status_code == 200, accepted.content
    node_id = accepted.content.decode().splitlines()[1]
    result = _report(token, node_id, outcome="success", stage="download", exit_code=9, message="自由文本")
    assert result.status_code == 200, result.content

    item = json.loads(_progress(batch["batch_id"]).content)["data"]["items"][0]
    assert item["status"] == "installed"
    assert item["message"] == ""
    assert item["online"] is False


def test_progress_collapses_same_ip_retries_to_the_latest_attempt(region, package):
    batch = _create_batch(region, package)
    token = _token(batch)
    accepted = _enroll(token, ip="10.0.0.8", hostname="web-01")
    assert accepted.status_code == 200, accepted.content
    node_id = accepted.content.decode().splitlines()[1]
    assert _report(token, node_id, stage="install", exit_code=3).status_code == 200
    retry = _enroll(token, ip="10.0.0.8", hostname="web-02")
    assert retry.status_code == 200, retry.content

    progress = json.loads(_progress(batch["batch_id"]).content)["data"]
    assert progress["accepted_count"] == 1
    assert progress["failure_count"] == 1
    assert len(progress["items"]) == 1
    item = progress["items"][0]
    assert item["ip"] == "10.0.0.8"
    assert item["attempt_count"] == 2
    assert item["status"] == "installing"
    assert item["node_name"] == "web-02"
    assert item["message"] == ""
    assert item["online"] is False


def test_progress_groups_blank_ip_rejections_as_one_row(region, package):
    batch = _create_batch(region, package)
    token = _token(batch)
    assert _enroll(token, ip="", hostname="first").status_code == 400
    assert _enroll(token, ip="", hostname="second").status_code == 400

    progress = json.loads(_progress(batch["batch_id"]).content)["data"]
    assert progress["accepted_count"] == 0
    assert progress["failure_count"] == 2
    assert len(progress["items"]) == 1
    assert progress["items"][0]["ip"] == ""
    assert progress["items"][0]["attempt_count"] == 2
    assert progress["items"][0]["node_name"] == "second"
    assert progress["items"][0]["online"] is False


def test_bootstrap_script_rejects_an_address_that_is_not_local(tmp_path):
    script = render_bulk_bootstrap_script(
        enroll_url="https://node.example/enroll",
        result_url="https://node.example/result",
        linux_bootstrap_url_prefix="https://node.example/bootstrap?token=",
        batch_token="batch-token",
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    curl_log = tmp_path / "curl.log"
    (bin_dir / "ip").write_text("#!/bin/sh\necho '2: eth0 inet 10.1.1.1/24'\n", encoding="utf-8")
    (bin_dir / "curl").write_text(
        '#!/bin/sh\nprintf called >> "$CURL_LOG"\nexit 1\n',
        encoding="utf-8",
    )
    (bin_dir / "ip").chmod(0o755)
    (bin_dir / "curl").chmod(0o755)
    script_path = tmp_path / "bootstrap.sh"
    script_path.write_text(script, encoding="utf-8")

    result = subprocess.run(
        ["/bin/sh", str(script_path), "--node_ip", "10.0.0.8"],
        env={"PATH": f"{bin_dir}:/usr/bin:/bin", "CURL_LOG": str(curl_log)},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode != 0
    assert "本机网卡上没有这个地址" in result.stderr
    assert not curl_log.exists()


def test_bootstrap_script_accepts_an_ifconfig_address_when_ip_is_absent(tmp_path):
    script = render_bulk_bootstrap_script(
        enroll_url="https://node.example/enroll",
        result_url="https://node.example/result",
        linux_bootstrap_url_prefix="https://node.example/bootstrap?token=",
        batch_token="batch-token",
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    curl_log = tmp_path / "curl.log"
    (bin_dir / "ifconfig").write_text(
        "#!/bin/sh\nprintf '%s\\n' 'en0: flags=8863' '\\tinet 10.0.0.8 netmask 0xffffff00'\n",
        encoding="utf-8",
    )
    (bin_dir / "curl").write_text(
        '#!/bin/sh\nprintf called >> "$CURL_LOG"\nexit 1\n',
        encoding="utf-8",
    )
    (bin_dir / "ifconfig").chmod(0o755)
    (bin_dir / "curl").chmod(0o755)
    script_path = tmp_path / "bootstrap.sh"
    script_path.write_text(script, encoding="utf-8")

    result = subprocess.run(
        ["/bin/sh", str(script_path), "--node_ip", "10.0.0.8"],
        env={"PATH": f"{bin_dir}:/usr/bin:/bin", "CURL_LOG": str(curl_log)},
        text=True,
        capture_output=True,
        check=False,
    )

    assert "本机网卡上没有这个地址" not in result.stderr
    assert curl_log.read_text(encoding="utf-8") == "called"


def test_bootstrap_script_reports_failure_when_the_installer_download_fails(tmp_path):
    script = render_bulk_bootstrap_script(
        enroll_url="https://node.example/enroll",
        result_url="https://node.example/result",
        linux_bootstrap_url_prefix="https://node.example/bootstrap?token=",
        batch_token="batch-token",
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    curl_log = tmp_path / "curl.log"
    (bin_dir / "ip").write_text("#!/bin/sh\necho '2: eth0 inet 10.0.0.8/24'\n", encoding="utf-8")
    (bin_dir / "hostname").write_text("#!/bin/sh\necho web-01\n", encoding="utf-8")
    (bin_dir / "curl").write_text(
        """#!/bin/sh
printf '%s\\n' "$*" >> "$CURL_LOG"
count=$(wc -l < "$CURL_LOG")
if [ "$count" -eq 1 ]; then
  prev=""
  for arg in "$@"; do
    if [ "$prev" = "-o" ]; then
      printf 'install-token\\nnode-id\\n' > "$arg"
    fi
    prev="$arg"
  done
  printf '200'
  exit 0
fi
if [ "$count" -eq 2 ]; then
  exit 1
fi
exit 0
""",
        encoding="utf-8",
    )
    for name in ("ip", "hostname", "curl"):
        (bin_dir / name).chmod(0o755)
    script_path = tmp_path / "bootstrap.sh"
    script_path.write_text(script, encoding="utf-8")

    result = subprocess.run(
        ["/bin/sh", str(script_path), "--node_ip", "10.0.0.8"],
        env={"PATH": f"{bin_dir}:/usr/bin:/bin", "CURL_LOG": str(curl_log)},
        text=True,
        capture_output=True,
        check=False,
    )

    logged = curl_log.read_text(encoding="utf-8")
    enroll_lines = [line for line in logged.splitlines() if "/enroll" in line]
    assert any("os=linux" in line for line in enroll_lines)
    result_lines = [line for line in logged.splitlines() if "/result" in line]
    assert result.returncode != 0
    assert len(result_lines) == 1
    fields = result_lines[0].split()
    assert "outcome=failed" in fields
    assert "stage=download" in fields
    assert "exit_code=1" in fields


def test_bulk_first_heartbeat_creates_default_config_once(region, package, monkeypatch):
    calls = []

    def _record(node, node_types):
        calls.append((node.id, list(node_types)))

    monkeypatch.setattr(Sidecar, "create_default_config", _record)
    monkeypatch.setattr(Sidecar, "trigger_converge_tasks_if_needed", lambda *args, **kwargs: None)
    batch = _create_batch(region, package)
    accepted = _enroll(_token(batch), ip="10.5.0.1", hostname="cfg-host")
    assert accepted.status_code == 200, accepted.content
    node = Node.objects.get(ip="10.5.0.1")
    assert not node.status

    Sidecar.update_node_client(_sidecar_heartbeat(region, node.id, "10.5.0.1"), node.id)

    node.refresh_from_db()
    assert node.status
    assert calls == [(node.id, [ControllerConstants.NODE_TYPE_HOST])]

    Sidecar.update_node_client(_sidecar_heartbeat(region, node.id, "10.5.0.1"), node.id)
    assert calls == [(node.id, [ControllerConstants.NODE_TYPE_HOST])]


def test_reported_heartbeat_timeout_keeps_the_node_and_marks_installed(region, package, monkeypatch):
    monkeypatch.setattr(Sidecar, "create_default_config", lambda *args, **kwargs: None)
    monkeypatch.setattr(Sidecar, "trigger_converge_tasks_if_needed", lambda *args, **kwargs: None)
    batch = _create_batch(region, package)
    assert _enroll(_token(batch), ip="10.6.0.1", hostname="alive").status_code == 200
    node = Node.objects.get(ip="10.6.0.1")
    Sidecar.update_node_client(_sidecar_heartbeat(region, node.id, "10.6.0.1"), node.id)
    node.refresh_from_db()
    assert node.status

    ControllerBulkAttempt.objects.filter(node_id=node.id).update(
        created_at=timezone.now() - timedelta(seconds=InstallerConstants.BULK_INSTALL_TIMEOUT_SECONDS + 30)
    )
    progress = json.loads(_progress(batch["batch_id"]).content)["data"]
    item = next(row for row in progress["items"] if row["ip"] == "10.6.0.1")

    assert item["status"] == "installed"
    assert item["message"] == ""
    assert Node.objects.filter(id=node.id).exists()
    duplicate = _enroll(_token(batch), ip="10.6.0.1", hostname="again")
    assert duplicate.status_code == 400
    assert "重复" in duplicate.content.decode()
    assert Node.objects.filter(id=node.id).exists()


def test_bulk_command_defaults_to_one_day(region, package):
    view = installer_view.InstallerViewSet.as_view({"post": "controller_bulk_install"})
    response = view(
        _auth(
            "post",
            "/node_mgmt/api/installer/controller/bulk_install/",
            {
                "cloud_region_id": region.id,
                "package_id": package.id,
                "max_success_count": 10,
            },
        )
    )

    assert response.status_code == 200, response.content
    expires_at = datetime.fromisoformat(json.loads(response.content)["data"]["expires_at"])
    remaining = expires_at - timezone.now()
    assert timedelta(hours=23, minutes=59) < remaining < timedelta(hours=24, minutes=1)
    assert InstallerConstants.BULK_MIN_EXPIRE_DAYS == 1
    assert InstallerConstants.BULK_DEFAULT_EXPIRE_DAYS == 1
    assert InstallerConstants.BULK_MAX_EXPIRE_DAYS == 1095


def _remaining(payload):
    expires_at = datetime.fromisoformat(payload["expires_at"])
    if expires_at.tzinfo is None:
        expires_at = timezone.make_aware(expires_at)
    return expires_at - timezone.now()


def test_bulk_command_accepts_up_to_three_years_and_rejects_longer(region, package):
    created = _create_batch(region, package, expires_in_days=1095)
    remaining = _remaining(created)
    assert timedelta(days=1095) - timedelta(minutes=1) < remaining < timedelta(days=1095) + timedelta(minutes=1)

    for illegal in (0, 1096, 1.5):
        response = installer_view.InstallerViewSet.as_view({"post": "controller_bulk_install"})(
            _auth(
                "post",
                "/node_mgmt/api/installer/controller/bulk_install/",
                {
                    "cloud_region_id": region.id,
                    "package_id": package.id,
                    "max_success_count": 10,
                    "expires_in_days": illegal,
                },
            )
        )
        assert response.status_code == 400, response.content


def test_bulk_command_ignores_an_hour_field_and_still_defaults_to_one_day(region, package):
    view = installer_view.InstallerViewSet.as_view({"post": "controller_bulk_install"})
    response = view(
        _auth(
            "post",
            "/node_mgmt/api/installer/controller/bulk_install/",
            {
                "cloud_region_id": region.id,
                "package_id": package.id,
                "max_success_count": 10,
                "expires_in_hours": 1,
            },
        )
    )

    assert response.status_code == 200, response.content
    remaining = _remaining(json.loads(response.content)["data"])
    assert timedelta(hours=23, minutes=59) < remaining < timedelta(hours=24, minutes=1)


def _write_exec(path, content):
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


_CURL_FAKE = """#!/bin/sh
printf '%s\\n' "$*" >> "$CURL_LOG"
case "$*" in
  *"/enroll"*)
    prev=""
    for arg in "$@"; do
      if [ "$prev" = "-o" ]; then
        printf 'install-token\\nnode-id\\n' > "$arg"
      fi
      prev="$arg"
    done
    printf '200'
    exit 0
    ;;
  *"bootstrap?token="*)
    prev=""
    for arg in "$@"; do
      if [ "$prev" = "-o" ]; then
        if [ "${INSTALLER_MODE:-exit}" = "sleep" ]; then
          printf '#!/bin/sh\\nsleep 60\\n' > "$arg"
        else
          printf '#!/bin/sh\\n' > "$arg"
          printf 'if [ -n "${BKLITE_BULK_DIAG:-}" ] && [ -n "${DIAG_STEP:-}" ]; then\\n' >> "$arg"
          printf '  printf "step=%%s\\n" "$DIAG_STEP" > "$BKLITE_BULK_DIAG"\\n' >> "$arg"
          printf '  if [ -n "${DIAG_ERROR:-}" ]; then printf "error_type=%%s\\n" "$DIAG_ERROR" >> "$BKLITE_BULK_DIAG"; fi\\n' >> "$arg"
          printf 'fi\\nexit %s\\n' "${INSTALLER_RC:-0}" >> "$arg"
        fi
      fi
      prev="$arg"
    done
    exit 0
    ;;
  *"/result"*)
    n=0
    if [ -f "$RESULT_COUNT" ]; then
      n=$(cat "$RESULT_COUNT")
    fi
    n=$((n + 1))
    printf '%s' "$n" > "$RESULT_COUNT"
    if [ "$n" -le "${RESULT_FAILS:-0}" ]; then
      exit 1
    fi
    exit 0
    ;;
esac
exit 1
"""


def _result_lines(logged):
    return [line for line in logged.splitlines() if "/result" in line]


def _assert_report_curl_timeouts(logged):
    result_lines = _result_lines(logged)
    assert result_lines
    for line in result_lines:
        fields = line.split()
        assert fields[fields.index("--connect-timeout") + 1] == "5"
        assert fields[fields.index("--max-time") + 1] == "15"
    for line in logged.splitlines():
        if "/result" in line:
            continue
        assert "--connect-timeout" not in line.split()
        assert "--max-time" not in line.split()


def _prepare_bootstrap(root, extra_env=None, *, sleep_override=False):
    root.mkdir(parents=True, exist_ok=True)
    script = render_bulk_bootstrap_script(
        enroll_url="https://node.example/enroll",
        result_url="https://node.example/result",
        linux_bootstrap_url_prefix="https://node.example/bootstrap?token=",
        batch_token="batch-token",
    )
    bin_dir = root / "bin"
    bin_dir.mkdir()
    curl_log = root / "curl.log"
    _write_exec(bin_dir / "ip", "#!/bin/sh\necho '2: eth0 inet 10.0.0.8/24'\n")
    _write_exec(bin_dir / "curl", _CURL_FAKE)
    if sleep_override:
        _write_exec(bin_dir / "sleep", "#!/bin/sh\nexit 0\n")
    script_path = root / "bootstrap.sh"
    script_path.write_text(script, encoding="utf-8")
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "CURL_LOG": str(curl_log),
        "RESULT_COUNT": str(root / "result.count"),
    }
    if extra_env:
        env.update(extra_env)
    return script_path, env, curl_log


def _run_bootstrap(root, extra_env=None, *, sleep_override=False):
    script_path, env, curl_log = _prepare_bootstrap(root, extra_env, sleep_override=sleep_override)
    result = subprocess.run(
        ["/bin/sh", str(script_path), "--node_ip", "10.0.0.8"],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    logged = curl_log.read_text(encoding="utf-8") if curl_log.exists() else ""
    return result, logged


def test_bootstrap_script_retries_result_report_without_changing_exit_code(tmp_path):
    once, once_log = _run_bootstrap(tmp_path / "once", sleep_override=True)
    once_lines = _result_lines(once_log)
    assert once.returncode == 0, once.stderr
    assert len(once_lines) == 1
    once_fields = once_lines[0].split()
    assert "outcome=success" in once_fields
    assert "stage=install" in once_fields
    assert "exit_code=0" in once_fields
    assert "outcome=failed" not in once_log
    _assert_report_curl_timeouts(once_log)

    retried, retried_log = _run_bootstrap(tmp_path / "retry", {"RESULT_FAILS": "1"}, sleep_override=True)
    retried_lines = _result_lines(retried_log)
    assert retried.returncode == 0, retried.stderr
    assert len(retried_lines) == 2
    assert all("outcome=success" in line for line in retried_lines)
    _assert_report_curl_timeouts(retried_log)

    failed, failed_log = _run_bootstrap(
        tmp_path / "giveup",
        {"RESULT_FAILS": "4", "INSTALLER_RC": "3"},
        sleep_override=True,
    )
    failed_lines = _result_lines(failed_log)
    assert failed.returncode == 3, failed.stderr
    assert len(failed_lines) == 4
    assert all("outcome=failed" in line.split() for line in failed_lines)
    assert all("stage=install" in line.split() for line in failed_lines)
    assert all("exit_code=3" in line.split() for line in failed_lines)
    _assert_report_curl_timeouts(failed_log)

    detailed, detailed_log = _run_bootstrap(
        tmp_path / "detail",
        {"INSTALLER_RC": "1", "DIAG_STEP": "clock_check", "DIAG_ERROR": "clock_skew"},
        sleep_override=True,
    )
    detailed_fields = _result_lines(detailed_log)[0].split()
    assert detailed.returncode == 1, detailed.stderr
    assert "step=clock_check" in detailed_fields
    assert "error_type=clock_skew" in detailed_fields
    assert "stage=install" in detailed_fields

    hostile, hostile_log = _run_bootstrap(
        tmp_path / "hostile",
        {"INSTALLER_RC": "1", "DIAG_STEP": "clock_check;injected", "DIAG_ERROR": "disk space"},
        sleep_override=True,
    )
    hostile_fields = _result_lines(hostile_log)[0].split()
    assert hostile.returncode == 1, hostile.stderr
    assert "stage=install" in hostile_fields
    assert "exit_code=1" in hostile_fields
    assert all(not field.startswith("step=") for field in hostile_fields)
    assert all(not field.startswith("error_type=") for field in hostile_fields)
    assert "injected" not in hostile_log


@pytest.mark.parametrize("stop_signal", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_bootstrap_script_reports_failure_once_when_interrupted(tmp_path, stop_signal):
    script_path, env, curl_log = _prepare_bootstrap(tmp_path, {"INSTALLER_MODE": "sleep"})
    proc = subprocess.Popen(
        ["/bin/sh", str(script_path), "--node_ip", "10.0.0.8"],
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        deadline = time.time() + 5
        while time.time() < deadline:
            if curl_log.exists() and "bootstrap?token=" in curl_log.read_text(encoding="utf-8"):
                break
            if proc.poll() is not None:
                break
            time.sleep(0.05)
        assert proc.poll() is None
        os.killpg(proc.pid, stop_signal)
        proc.communicate(timeout=10)
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=5)

    logged = curl_log.read_text(encoding="utf-8")
    lines = _result_lines(logged)
    assert proc.returncode != 0
    assert len(lines) == 1
    fields = lines[0].split()
    assert "outcome=failed" in fields
    assert "stage=interrupted" in fields
    assert "exit_code=0" in fields
    assert "outcome=success" not in logged


def _operation_log_text():
    rows = [
        {
            "username": log.username,
            "app": log.app,
            "action_type": log.action_type,
            "summary": log.summary,
            "target_type": log.target_type,
            "target_id": log.target_id,
            "target_name": log.target_name,
            "detail": log.detail,
            "outcome": log.outcome,
            "failure_reason": log.failure_reason,
            "display": str(log),
        }
        for log in OperationLog.objects.order_by("id")
    ]
    return json.dumps(rows, ensure_ascii=False)


def test_windows_enroll_creates_one_manual_node_and_rejects_the_same_ip(region, monkeypatch):
    _bootstrap_present(monkeypatch)
    package = _windows_package()
    batch = _create_batch(region, package)
    token = _token(batch)
    accepted = _enroll(token, ip="10.8.0.8", hostname="win-01", arch="x86_64", operating_system="windows")

    assert accepted.status_code == 200, accepted.content
    install_token, node_id = accepted.content.decode().splitlines()[:2]
    token_data = InstallTokenService.inspect_token_data(install_token)
    node = Node.objects.get(id=node_id)
    assert node.name == "win-01"
    assert node.ip == "10.8.0.8"
    assert node.operating_system == "windows"
    assert node.install_method == ControllerConstants.MANUAL
    assert node.collector_configuration_directory == r"C:\fusion-collectors"
    assert token_data["os"] == "windows"
    assert token_data["install_mode"] == "manual"
    assert Node.objects.filter(cloud_region=region, ip="10.8.0.8").count() == 1

    duplicate = _enroll(token, ip="10.8.0.8", hostname="win-01", operating_system="windows")
    assert duplicate.status_code == 400
    assert "重复" in duplicate.content.decode()
    assert Node.objects.filter(cloud_region=region, ip="10.8.0.8").count() == 1


def test_windows_revoke_rejects_a_new_ip_and_keeps_the_installed_node(region, monkeypatch):
    _bootstrap_present(monkeypatch)
    batch = _create_batch(region, _windows_package())
    token = _token(batch)
    assert _enroll(token, ip="10.8.1.1", hostname="kept-win", operating_system="windows").status_code == 200

    revoke = installer_view.InstallerViewSet.as_view({"post": "controller_bulk_install_revoke"})(
        _auth("post", f"/node_mgmt/api/installer/controller/bulk_install/{batch['batch_id']}/revoke/"),
        batch_id=batch["batch_id"],
    )
    assert revoke.status_code == 200
    rejected = _enroll(token, ip="10.8.1.2", hostname="later-win", operating_system="windows")

    assert rejected.status_code == 400
    assert "已撤销" in rejected.content.decode()
    assert Node.objects.filter(name="kept-win", operating_system="windows").exists()
    assert not Node.objects.filter(ip="10.8.1.2").exists()


def test_other_organization_cannot_copy_or_download_a_windows_batch(region, monkeypatch):
    _bootstrap_present(monkeypatch)
    monkeypatch.setattr(InstallerService, "download_windows_bootstrap", staticmethod(lambda: (b"bootstrap-bytes", "name")))
    batch = _create_batch(region, _windows_package())

    assert _copy(batch["batch_id"], team="2").status_code == 403
    assert _download(batch["batch_id"], team="2").status_code == 403
    assert _progress(batch["batch_id"], team="2").status_code == 403

    copied = json.loads(_copy(batch["batch_id"]).content)["data"]
    downloaded = _download(batch["batch_id"])
    assert copied["command"] == batch["command"]
    assert _token(batch) not in copied["download"]["url"]
    assert downloaded.status_code == 200
    assert _response_bytes(downloaded) == b"bootstrap-bytes"
    assert "bklite-controller-bootstrap.exe" in downloaded["Content-Disposition"]
    assert "bklite-controller-installer.exe" not in downloaded["Content-Disposition"]


def test_windows_command_shape_hides_nats_and_keeps_linux_command(region, package, monkeypatch):
    _bootstrap_present(monkeypatch)
    SidecarEnv.objects.filter(cloud_region=region, key=NodeConstants.SERVER_URL_KEY).update(value="https://node.example/")
    windows = _create_batch(region, _windows_package())
    linux = _create_batch(region, package)
    token = _token(windows)

    assert windows["command"] == (
        'bklite-controller-bootstrap.exe --server "https://node.example" ' f'--bulk-token {token} --node_ip "<主机IP>" --require-https --skip-tls'
    )
    assert NATS_SENTINEL not in windows["command"]
    assert windows["download"]["filename"] == "bklite-controller-bootstrap.exe"
    assert token not in windows["download"]["url"]
    assert linux["command"].startswith("curl -fsSLk ")
    assert linux["command"].endswith(" | sudo bash -s -- --node_ip <主机IP>")
    assert "download" not in linux


def test_windows_batch_requires_x86_64_package_and_bootstrap_object(region, monkeypatch):
    _bootstrap_present(monkeypatch, present=False)
    missing_bootstrap = installer_view.InstallerViewSet.as_view({"post": "controller_bulk_install"})(
        _auth(
            "post",
            "/node_mgmt/api/installer/controller/bulk_install/",
            {
                "cloud_region_id": region.id,
                "package_id": _windows_package().id,
                "max_success_count": 10,
                "expires_in_days": 1,
            },
        )
    )
    assert missing_bootstrap.status_code == 400
    assert json.loads(missing_bootstrap.content)["message"] == "没有匹配的引导程序"
    assert not Node.objects.filter(cloud_region=region).exists()

    _bootstrap_present(monkeypatch, present=True)
    missing_package = installer_view.InstallerViewSet.as_view({"post": "controller_bulk_install"})(
        _auth(
            "post",
            "/node_mgmt/api/installer/controller/bulk_install/",
            {
                "cloud_region_id": region.id,
                "package_id": _windows_package(cpu_architecture="arm64", version="8.8.8").id,
                "max_success_count": 10,
                "expires_in_days": 1,
            },
        )
    )
    assert missing_package.status_code == 400
    assert json.loads(missing_package.content)["message"] == "没有匹配的控制器版本"


def test_windows_empty_architecture_package_can_enroll_x86_64(region, monkeypatch):
    _bootstrap_present(monkeypatch)
    batch = _create_batch(region, _windows_package(cpu_architecture="", version="7.7.7"))
    accepted = _enroll(_token(batch), ip="10.8.2.1", hostname="fallback", arch="x86_64", operating_system="windows")

    assert accepted.status_code == 200, accepted.content
    node = Node.objects.get(ip="10.8.2.1")
    assert node.cpu_architecture == "x86_64"
    assert node.operating_system == "windows"
    arm = _enroll(_token(batch), ip="10.8.2.2", hostname="arm", arch="arm64", operating_system="windows")
    assert arm.status_code == 400
    assert "没有匹配的控制器版本" in arm.content.decode()
    assert not Node.objects.filter(ip="10.8.2.2").exists()


def test_windows_batch_rejects_linux_or_missing_os_without_creating_a_node(region, package, monkeypatch):
    _bootstrap_present(monkeypatch)
    windows = _create_batch(region, _windows_package(version="6.6.6"))
    for operating_system in (None, "linux", ""):
        rejected = _enroll(
            _token(windows),
            ip="10.8.3.1",
            hostname="wrong-os",
            operating_system=operating_system,
        )
        assert rejected.status_code == 400, rejected.content
        assert "没有匹配的控制器版本" in rejected.content.decode()
    assert not Node.objects.filter(ip="10.8.3.1").exists()

    linux = _create_batch(region, package)
    legacy = _enroll(_token(linux), ip="10.8.3.2", hostname="legacy")
    explicit = _enroll(_token(linux), ip="10.8.3.3", hostname="explicit", operating_system="linux")
    crossed = _enroll(_token(linux), ip="10.8.3.4", hostname="crossed", operating_system="windows")
    assert legacy.status_code == 200, legacy.content
    assert explicit.status_code == 200, explicit.content
    assert crossed.status_code == 400
    assert "没有匹配的控制器版本" in crossed.content.decode()
    assert Node.objects.filter(ip="10.8.3.2", operating_system="linux").exists()
    assert Node.objects.filter(ip="10.8.3.3", operating_system="linux").exists()
    assert not Node.objects.filter(ip="10.8.3.4").exists()


def test_windows_download_stage_message_differs_from_linux(region, package, monkeypatch):
    _bootstrap_present(monkeypatch)
    windows = _create_batch(region, _windows_package(version="5.5.5"))
    accepted = _enroll(_token(windows), ip="10.8.4.1", hostname="win-download", operating_system="windows")
    node_id = accepted.content.decode().splitlines()[1]
    assert _report(_token(windows), node_id, stage="download", exit_code=9).status_code == 200
    item = json.loads(_progress(windows["batch_id"]).content)["data"]["items"][0]
    assert item["message"] == "下载控制器包失败"
    assert "自由文本" not in item["message"]

    linux = _create_batch(region, package, max_success_count=5)
    linux_accepted = _enroll(_token(linux), ip="10.8.4.2", hostname="linux-download")
    linux_node_id = linux_accepted.content.decode().splitlines()[1]
    assert _report(_token(linux), linux_node_id, stage="download", exit_code=9).status_code == 200
    linux_item = json.loads(_progress(linux["batch_id"]).content)["data"]["items"][0]
    assert linux_item["message"] == "下载安装脚本失败"


def test_bulk_actions_write_operation_logs_without_command_or_secrets(region, package, monkeypatch):
    _bootstrap_present(monkeypatch)
    monkeypatch.setattr(InstallerService, "download_windows_bootstrap", staticmethod(lambda: (b"bootstrap-bytes", "name")))
    windows = _create_batch(region, _windows_package(version="4.4.4"))
    linux = _create_batch(region, package)
    assert _copy(windows["batch_id"]).status_code == 200
    assert _copy(linux["batch_id"]).status_code == 200
    revoke = installer_view.InstallerViewSet.as_view({"post": "controller_bulk_install_revoke"})(
        _auth("post", f"/node_mgmt/api/installer/controller/bulk_install/{windows['batch_id']}/revoke/"),
        batch_id=windows["batch_id"],
    )
    assert revoke.status_code == 200

    logs = list(OperationLog.objects.order_by("id"))
    assert [(log.action_type, log.app, log.username) for log in logs] == [
        ("create", "node", "alice"),
        ("create", "node", "alice"),
        ("execute", "node", "alice"),
        ("execute", "node", "alice"),
        ("update", "node", "alice"),
    ]
    assert logs[0].detail["batch_id"] == windows["batch_id"]
    assert logs[0].detail["cloud_region_id"] == region.id
    assert logs[0].detail["os"] == "windows"
    assert logs[1].detail["os"] == "linux"
    text = _operation_log_text()
    assert windows["command"] not in text
    assert linux["command"] not in text
    assert _token(windows) not in text
    assert _token(linux) not in text
    assert NATS_SENTINEL not in text
    assert "bootstrap-bytes" not in text


def test_operation_log_failure_does_not_change_bulk_results(region, package, monkeypatch):
    def _broken(*args, **kwargs):
        raise RuntimeError("log down")

    monkeypatch.setattr("apps.system_mgmt.utils.operation_log_utils.persist_operation_log", _broken)
    batch = _create_batch(region, package)
    copied = _copy(batch["batch_id"])
    revoke = installer_view.InstallerViewSet.as_view({"post": "controller_bulk_install_revoke"})(
        _auth("post", f"/node_mgmt/api/installer/controller/bulk_install/{batch['batch_id']}/revoke/"),
        batch_id=batch["batch_id"],
    )

    assert copied.status_code == 200, copied.content
    assert _token(batch) in json.loads(copied.content)["data"]["command"]
    assert revoke.status_code == 200, revoke.content
    assert json.loads(revoke.content)["data"]["status"] == "revoked"
    assert OperationLog.objects.count() == 0


def test_revoked_or_expired_copy_omits_the_command_body(region, monkeypatch):
    _bootstrap_present(monkeypatch)
    batch = _create_batch(region, _windows_package(version="3.3.3"))
    token = _token(batch)
    installer_view.InstallerViewSet.as_view({"post": "controller_bulk_install_revoke"})(
        _auth("post", f"/node_mgmt/api/installer/controller/bulk_install/{batch['batch_id']}/revoke/"),
        batch_id=batch["batch_id"],
    )
    copied = json.loads(_copy(batch["batch_id"]).content)["data"]
    assert copied["command"] == ""
    assert token not in json.dumps(copied)
    assert copied["download"]["filename"] == "bklite-controller-bootstrap.exe"

    expired = _create_batch(region, _windows_package(version="3.3.4"))
    from apps.node_mgmt.models.installer import ControllerBulkBatch

    ControllerBulkBatch.objects.filter(id=expired["batch_id"]).update(expires_at=timezone.now() - timedelta(minutes=1))
    expired_copy = json.loads(_copy(expired["batch_id"]).content)["data"]
    assert expired_copy["command"] == ""
    assert _token(expired) not in json.dumps(expired_copy)


def test_windows_bootstrap_checks_and_downloads_the_latest_object_key(monkeypatch):
    seen = {}

    class _Store:
        async def get_info(self, key):
            seen["info"] = key
            return SimpleNamespace(name=key, size=3)

    class _Jet:
        def __init__(self, *args, **kwargs):
            self.object_store = _Store()
            self.nc = None

        async def connect(self):
            return None

        async def close(self):
            return None

    async def _download(key):
        seen["download"] = key
        return b"exe", "name"

    monkeypatch.setattr("apps.node_mgmt.services.bulk_install.JetStreamService", _Jet)
    monkeypatch.setattr("apps.node_mgmt.services.installer.download_file_by_s3", _download)

    assert BulkInstallService._windows_bootstrap_present() is True
    payload, _description = InstallerService.download_windows_bootstrap()

    assert seen["info"] == "installer/windows/x86_64/bklite-controller-bootstrap.exe"
    assert seen["download"] == "installer/windows/x86_64/bklite-controller-bootstrap.exe"
    assert payload == b"exe"
    assert InstallerConstants.WINDOWS_INSTALLER_FILENAME == "bklite-controller-installer.exe"
    assert installer_view.InstallerViewSet.windows_download.url_path == "windows/download"


def test_linux_enroll_with_os_still_uses_the_linux_directory(region, package):
    accepted = _enroll(_token(_create_batch(region, package)), ip="10.8.5.1", hostname="linux-os", operating_system="linux")
    assert accepted.status_code == 200, accepted.content
    node = Node.objects.get(ip="10.8.5.1")
    assert node.operating_system == "linux"
    assert node.collector_configuration_directory == "/opt/fusion-collectors"
    assert node.install_method == ControllerConstants.MANUAL
