from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from apps.cmdb.collection.round_metadata import resolve_stargazer_namespace
from apps.cmdb.services.collect_service import CollectModelService
from apps.cmdb.services.node_mgmt_sync_service import NodeMgmtSyncService
from apps.cmdb.services.stargazer_collect_trigger import _stargazer_namespace
from apps.monitor.services.qcloud_regions import _resolve_stargazer_cloud_name


def test_collect_region_lookup_prefers_zone_name():
    node_mgmt = MagicMock()
    node_mgmt.cloud_region_list.return_value = [
        {"id": 1, "name": "腾讯团体云", "zone_name": "default"},
        {"id": 12, "name": "gz-display", "zone_name": "gz"},
    ]

    with patch("apps.cmdb.services.collect_service.NodeMgmt", return_value=node_mgmt):
        assert CollectModelService._get_cloud_region_name(1) == "default"
        assert CollectModelService._get_cloud_region_name(12) == "gz"


def test_stargazer_namespace_uses_zone_name_when_display_name_changed():
    task = SimpleNamespace(
        pk=1,
        access_point=[{"cloud": 1, "cloud_name": "腾讯团体云"}],
        params={},
        instances=[],
    )
    node_mgmt = MagicMock()
    node_mgmt.cloud_region_list.return_value = [{"id": 1, "name": "腾讯团体云", "zone_name": "default"}]

    with patch("apps.cmdb.services.collect_service.NodeMgmt", return_value=node_mgmt):
        assert _stargazer_namespace(task) == "default_stargazer"
        assert resolve_stargazer_namespace(task) == "default_stargazer"


def test_qcloud_resolver_uses_zone_name_for_renamed_default_region():
    node_mgmt = MagicMock()
    node_mgmt.cloud_region_list.return_value = [{"id": 1, "name": "腾讯团体云", "zone_name": "default"}]

    with patch("apps.monitor.services.qcloud_regions.NodeMgmt", return_value=node_mgmt):
        assert _resolve_stargazer_cloud_name(1) == "default"
        assert _resolve_stargazer_cloud_name() == "default"


def test_sync_zone_map_keeps_runtime_identity_after_rename(mocker):
    rpc = mocker.MagicMock()
    rpc.cloud_region_list.return_value = [{"id": 1, "name": "腾讯团体云", "zone_name": "default"}]
    mocker.patch.object(NodeMgmtSyncService, "_node_mgmt_client", return_value=rpc)

    assert NodeMgmtSyncService._cloud_region_name_map() == {1: "腾讯团体云"}
    assert NodeMgmtSyncService._cloud_region_zone_map() == {1: "default"}
