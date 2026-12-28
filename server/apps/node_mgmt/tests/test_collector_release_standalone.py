"""节点单装保留本地版本，联动发布不能跳过监控插件。"""

import json
from types import SimpleNamespace

import pytest
from django.apps.registry import Apps

from apps.node_mgmt.constants.package import PackageConstants
from apps.node_mgmt.models.package import PackageVersion
from apps.node_mgmt.services.collector_release import service
from apps.node_mgmt.services.collector_release.errors import PLUGIN_IMPORT_FAILED
from apps.node_mgmt.views import package


@pytest.fixture(autouse=True)
def without_monitor(monkeypatch):
    registry = Apps(installed_apps=())
    monkeypatch.setattr(service, "apps", registry)
    monkeypatch.setattr(package, "apps", registry)


@pytest.mark.django_db
def test_local_versions_without_monitor(django_assert_num_queries):
    PackageVersion.objects.create(type=PackageConstants.TYPE_COLLECTOR, os="linux", object="probe", version="1.2.3", name="probe")
    rows = [{"name": "probe", "node_operating_system": "linux", "cpu_architecture": "x86_64"}]
    with django_assert_num_queries(1):
        item = service.CollectorReleaseService.annotate_collectors(rows)[0]
    assert item["latest_package_version"] == "1.2.3"
    assert item["covered_architectures"] == ["linux/x86_64"]
    assert item["pack_version"] == ""


@pytest.mark.parametrize("action", ["preview", "apply", "restore"])
def test_release_requires_monitor_before_staging_or_lock(mocker, action):
    view = package.PackageMgmtView()
    request = SimpleNamespace(META={}, FILES={"file": object()}, data={"token": "stage", "collector": "probe"})
    check = mocker.patch.object(view, "_require_write_permission")
    lock = mocker.patch.object(service.CollectorReleaseService, "_acquire_import_lock")
    response = getattr(view, f"release_{action}")(request)
    check.assert_called_once_with(request, PackageConstants.TYPE_COLLECTOR, "create")
    lock.assert_not_called()
    payload = json.loads(response.content)
    if action == "preview":
        assert payload["result"] and payload["data"]["has_errors"] and not payload["data"]["token"]
        assert payload["data"]["issues"][0]["code"] == PLUGIN_IMPORT_FAILED
    else:
        assert not payload["result"] and payload["data"]["code"] == PLUGIN_IMPORT_FAILED
        assert "监控模块" in payload["message"]
