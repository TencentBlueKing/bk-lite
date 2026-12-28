from types import SimpleNamespace
from unittest.mock import Mock

from plugins.inputs.aliyun import aliyun_info


def test_rds_missing_fields_keep_engine_specific_defaults():
    mysql = aliyun_info.Aliyun.format_aliyun_mysql([{}])[0]
    pgsql = aliyun_info.Aliyun.format_aliyun_pgsql([{}])[0]
    assert (mysql["cpu"], mysql["charge_type"]) == (None, None)
    assert (pgsql["cpu"], pgsql["charge_type"]) == ("", "")
    assert mysql == dict(pgsql, cpu=None, charge_type=None)


def test_mongo_paging_resets_per_instance_type(monkeypatch):
    cloud = aliyun_info.Aliyun.__new__(aliyun_info.Aliyun)
    cloud.RegionId = "cn-test"
    cloud._overlay_service_tags = Mock()
    pages = []
    monkeypatch.setattr(aliyun_info.TeaCore, "to_map", lambda body: body)

    def fetch(request, runtime):
        pages.append((request.dbinstance_type, request.page_number, request.page_size))
        rows = [{"type": request.dbinstance_type}] if request.page_number == 1 else []
        return SimpleNamespace(body={"DBInstances": {"DBInstance": rows}, "TotalCount": 1})

    cloud.dds_client = SimpleNamespace(describe_dbinstances_with_options=fetch)
    result = cloud.list_mongodb()
    kinds = ("sharding", "replicate", "serverless")
    assert pages == [(kind, page, 100) for kind in kinds for page in (1, 2)]
    assert result["data"] == [{"type": kind} for kind in kinds]
    cloud._overlay_service_tags.assert_called_once_with(result["data"], "mongodb", "DBInstanceId")


def test_clb_stops_at_total_count(monkeypatch):
    cloud = aliyun_info.Aliyun.__new__(aliyun_info.Aliyun)
    cloud.RegionId = "cn-test"
    cloud._overlay_service_tags = Mock()
    monkeypatch.setattr(aliyun_info.TeaCore, "to_map", lambda body: body)
    first = {"LoadBalancers": {"LoadBalancer": [{"id": "a"}]}, "TotalCount": 1}
    fetch = Mock(side_effect=[SimpleNamespace(body=first)])
    cloud.slb_client = SimpleNamespace(describe_load_balancers_with_options=fetch)
    assert cloud.list_clb()["data"] == [{"id": "a"}]
    fetch.assert_called_once()
