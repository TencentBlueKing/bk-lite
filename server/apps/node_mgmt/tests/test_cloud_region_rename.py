from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.core.exceptions.base_app_exception import BaseAppException
from apps.node_mgmt.constants.cloudregion_service import CloudRegionServiceConstants
from apps.node_mgmt.constants.database import CloudRegionConstants
from apps.node_mgmt.models.cloud_region import CloudRegion
from apps.node_mgmt.nats import node as n
from apps.node_mgmt.serializers.cloud_region import CloudRegionSerializer
from apps.node_mgmt.services.cloudregion import RegionService
from apps.node_mgmt.tasks.services import cloud_service_check_health as health
from apps.node_mgmt.views.cloud_region import CloudRegionViewSet


def _auth_request(method, path, data=None):
    factory = APIRequestFactory()
    request = getattr(factory, method)(path, data or {}, format="json")
    force_authenticate(
        request,
        user=SimpleNamespace(
            is_superuser=True,
            is_authenticated=True,
            locale="zh-Hans",
            username="tester",
            domain="domain.com",
        ),
    )
    return request


@pytest.mark.django_db
def test_default_region_can_rename_without_changing_runtime_identity():
    region, _ = CloudRegion.objects.update_or_create(
        id=CloudRegionConstants.DEFAULT_CLOUD_REGION_ID,
        defaults={"name": "default", "zone_name": "default", "introduction": "default cloud region!"},
    )
    request = _auth_request(
        "put",
        f"/node_mgmt/api/cloud_region/{region.id}/",
        {"name": "腾讯团体云", "introduction": "直连区域", "proxy_address": region.proxy_address},
    )
    response = CloudRegionViewSet.as_view({"put": "update"})(request, pk=str(region.id))

    assert response.status_code == 200
    region.refresh_from_db()
    assert region.name == "腾讯团体云"
    assert region.introduction == "直连区域"
    assert region.zone_name == "default"
    assert region.is_default is True
    payload = CloudRegionSerializer(region).data
    assert payload["is_default"] is True
    assert payload["zone_name"] == "default"
    assert payload["deployment_state"] == "system_managed"


@pytest.mark.django_db
def test_renamed_default_region_still_cannot_be_deleted_or_change_proxy():
    region, _ = CloudRegion.objects.update_or_create(
        id=CloudRegionConstants.DEFAULT_CLOUD_REGION_ID,
        defaults={"name": "腾讯团体云", "zone_name": "default"},
    )
    delete_request = _auth_request("delete", f"/node_mgmt/api/cloud_region/{region.id}/")
    with pytest.raises(BaseAppException, match="默认云区域"):
        CloudRegionViewSet.as_view({"delete": "destroy"})(delete_request, pk=str(region.id))

    update_request = _auth_request(
        "put",
        f"/node_mgmt/api/cloud_region/{region.id}/",
        {"name": "腾讯团体云", "introduction": "keep", "proxy_address": "proxy.example.com"},
    )
    with pytest.raises(BaseAppException, match="默认云区域"):
        CloudRegionViewSet.as_view({"put": "update"})(update_request, pk=str(region.id))

    with pytest.raises(BaseAppException, match="默认云区域"):
        RegionService.stage_proxy_address(region.id, "proxy.example.com")


@pytest.mark.django_db
def test_custom_region_rename_keeps_zone_name():
    region = CloudRegion.objects.create(
        id=CloudRegionConstants.DEFAULT_CLOUD_REGION_ID + 100,
        name="edge-a",
        introduction="custom",
    )
    request = _auth_request(
        "put",
        f"/node_mgmt/api/cloud_region/{region.id}/",
        {"name": "edge-b", "introduction": "custom", "proxy_address": ""},
    )
    response = CloudRegionViewSet.as_view({"put": "update"})(request, pk=str(region.id))

    assert response.status_code == 200
    region.refresh_from_db()
    assert region.name == "edge-b"
    assert region.zone_name == "edge-a"
    assert region.is_default is False


@pytest.mark.django_db
def test_create_region_named_default_fails_after_default_rename():
    CloudRegion.objects.update_or_create(
        id=CloudRegionConstants.DEFAULT_CLOUD_REGION_ID,
        defaults={"name": "腾讯团体云", "zone_name": "default"},
    )
    serializer = CloudRegionSerializer(data={"name": "default", "introduction": "dup"})
    assert serializer.is_valid() is False
    assert "name" in serializer.errors


@pytest.mark.django_db
def test_cloud_region_list_returns_display_name_and_zone_name():
    CloudRegion.objects.update_or_create(
        id=CloudRegionConstants.DEFAULT_CLOUD_REGION_ID,
        defaults={"name": "腾讯团体云", "zone_name": "default"},
    )
    rows = n.cloud_region_list()
    default_row = next(item for item in rows if item["id"] == CloudRegionConstants.DEFAULT_CLOUD_REGION_ID)
    assert default_row["name"] == "腾讯团体云"
    assert default_row["zone_name"] == "default"


def test_health_check_uses_zone_name_after_rename(monkeypatch):
    captured = {}

    def fake_stargazer(instance_id):
        captured["stargazer"] = instance_id
        client = MagicMock()
        client.health_check.return_value = {"status": "ok"}
        return client

    def fake_executor(instance_id):
        captured["executor"] = instance_id
        client = MagicMock()
        client.health_check.return_value = {"status": "ok"}
        return client

    monkeypatch.setattr(health, "Stargazer", fake_stargazer)
    monkeypatch.setattr(health, "Executor", fake_executor)
    region = SimpleNamespace(name="腾讯团体云", zone_name="default")

    status, _ = health.check_stargazer_health(region)
    executor_status, _ = health.check_nats_executor_health(region)

    assert status == CloudRegionServiceConstants.NORMAL
    assert executor_status == CloudRegionServiceConstants.NORMAL
    assert captured["stargazer"] == "default_stargazer"
    assert captured["executor"] == "default"
