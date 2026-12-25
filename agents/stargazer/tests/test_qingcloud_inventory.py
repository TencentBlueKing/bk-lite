from unittest.mock import Mock

import pytest

from common.cmp.cloud_apis.resource_apis import cw_qingcloud
from common.cmp.cloud_apis.resource_apis.cw_qingcloud_private import QingCloudPrivate


@pytest.fixture
def cloud(monkeypatch):
    monkeypatch.setattr(cw_qingcloud, "get_format_method", lambda *args, **opts: lambda row: row)
    return cw_qingcloud.QingCloud("", "", "pek3", "", Mock())


def test_zone_and_region_keep_ceased_rows_and_use_distinct_queries(cloud):
    rows = [{"status": "ceased", "region_id": "gd2"}, {"region_id": ""}, {}]
    cloud.conn.describe_zones.return_value = {"zone_set": rows}
    assert cloud.list_regions(project_id="p")["data"] == rows[:1]
    cloud.conn.describe_zones.assert_called_once_with()
    assert cloud.list_zones(project_id="p")["data"] == rows
    cloud.conn.describe_zones.assert_called_with(project_id="p")


def test_cluster_selection_skips_ceased_before_reading_app_info(cloud):
    redis = {"app_info": {"app_name": "Redis Cluster"}}
    mysql = {"app_info": {"app_name": "QingCloud MySQL Plus"}}
    cloud.conn.describe_clusters.return_value = {"cluster_set": [{"status": "ceased"}, redis, mysql, redis]}
    assert cloud.list_rediss()["data"] == [redis, redis]
    assert cloud.list_mariadbs()["data"] == [mysql]
    cloud.conn.describe_clusters.return_value = {"cluster_set": [{}]}
    with pytest.raises(KeyError, match="app_info"):
        cloud.list_rediss()


def test_vm_filters_and_format_context(cloud, monkeypatch):
    formatter = Mock(return_value=lambda row: row)
    monkeypatch.setattr(cw_qingcloud, "get_format_method", formatter)
    cloud.conn.describe_instances.return_value = {"instance_set": [{"status": "ceased"}, {"id": 1}]}
    assert cloud.list_vms(project_id="p", region_id="r")["data"] == [{"id": 1}]
    cloud.conn.describe_instances.assert_called_once_with([{"zone": "pek3"}, {"project_id": "p", "region_id": "r"}])
    formatter.assert_called_once_with(cw_qingcloud.CloudPlatform.QingCloud, "vm", project_id="p", region_id="r")


def test_private_vm_and_image_options():
    client = QingCloudPrivate("", "", "", "", "", "")
    client.getVhost = Mock()
    client.list_vms(ids=["a", "b"])
    client.getVhost.assert_called_once_with("DescribeInstances", "server", **{"instances.1": "a", "instances.2": "b"})
    client.list_images(provider="self")
    client.getVhost.assert_called_with("DescribeImages", "image", provider="system")
