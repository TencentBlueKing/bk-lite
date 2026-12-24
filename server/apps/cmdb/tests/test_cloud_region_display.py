"""CMDB 查询期补齐云区域显示名。

对照 specs/changes/alert-cmdb-cloud-display/spec.md U1–U19、S6、S15。
"""

import logging
from unittest.mock import Mock

import pytest

from apps.cmdb.nats import nats as N

UUID = "63e4a531-b6bb-43cc-9eae-8eb8a09f795e"
UUID_B = "c28e467a-501d-426f-a3c3-6e560c7b33cb"
REGION_LIST = [{"id": 2, "name": "腾讯金融云"}, {"id": 3, "name": "广州"}]


def _host(**overrides):
    data = {
        "inst_uuid": UUID,
        "organization": [7],
        "ip_addr": "172.20.23.11",
        "inst_name": "prd-vsap-db1",
        "cloud": 2,
        "_id": 1,
        "_labels": [],
        "permission": {},
    }
    data.update(overrides)
    return data


@pytest.fixture
def region_list(monkeypatch):
    client = Mock()
    client.cloud_region_list.return_value = list(REGION_LIST)
    monkeypatch.setattr("apps.rpc.node_mgmt.NodeMgmt", lambda *args, **kwargs: client)
    return client


def _batch_by_model(monkeypatch, instances):
    monkeypatch.setattr(
        N.InstanceManage,
        "search_inst_batch",
        lambda model_id, inst_uuids=None, inst_names=None: {item["inst_uuid"]: item for item in instances},
    )


@pytest.mark.unit
def test_u1_host_cloud_int_gets_display_name(monkeypatch, region_list):
    _batch_by_model(monkeypatch, [_host(cloud=2)])

    result = N.search_instances_batch({"protocol_version": "2", "model_id": "host", "inst_uuids": [UUID], "organization_ids": [7]})

    assert result[UUID]["cloud"] == 2
    assert result[UUID]["cloud_display"] == "腾讯金融云"


@pytest.mark.unit
def test_u2_host_cloud_string_id_matches_region(monkeypatch, region_list):
    _batch_by_model(monkeypatch, [_host(cloud="2")])

    result = N.search_instances_batch({"protocol_version": "2", "model_id": "host", "inst_uuids": [UUID], "organization_ids": [7]})

    assert result[UUID]["cloud"] == "2"
    assert result[UUID]["cloud_display"] == "腾讯金融云"


@pytest.mark.unit
def test_u3_host_cloud_integral_float_matches_region(monkeypatch, region_list):
    _batch_by_model(monkeypatch, [_host(cloud=2.0)])

    result = N.search_instances_batch({"protocol_version": "2", "model_id": "host", "inst_uuids": [UUID], "organization_ids": [7]})

    assert result[UUID]["cloud_display"] == "腾讯金融云"


@pytest.mark.unit
def test_u4_subnet_cloud_id_gets_display_name(monkeypatch, region_list):
    subnet = {
        "inst_uuid": UUID,
        "organization": [7],
        "cloud_id": 2,
        "_id": 1,
        "_labels": [],
        "permission": {},
    }
    _batch_by_model(monkeypatch, [subnet])

    result = N.search_instances_batch({"protocol_version": "2", "model_id": "subnet", "inst_uuids": [UUID], "organization_ids": [7]})

    assert result[UUID]["cloud_id"] == 2
    assert result[UUID]["cloud_id_display"] == "腾讯金融云"
    assert "cloud_display" not in result[UUID]


@pytest.mark.unit
def test_u5_instance_without_cloud_fields_gets_no_display(monkeypatch, region_list):
    host = _host()
    host.pop("cloud")
    _batch_by_model(monkeypatch, [host])

    result = N.search_instances_batch({"protocol_version": "2", "model_id": "host", "inst_uuids": [UUID], "organization_ids": [7]})

    assert "cloud_display" not in result[UUID]
    assert "cloud_id_display" not in result[UUID]
    region_list.cloud_region_list.assert_not_called()


@pytest.mark.unit
@pytest.mark.parametrize("cloud", ["", None])
def test_u6_empty_cloud_does_not_write_display(monkeypatch, region_list, cloud):
    _batch_by_model(monkeypatch, [_host(cloud=cloud)])

    result = N.search_instances_batch({"protocol_version": "2", "model_id": "host", "inst_uuids": [UUID], "organization_ids": [7]})

    assert "cloud_display" not in result[UUID]


@pytest.mark.unit
def test_u7_unknown_region_id_falls_back_to_id_text(monkeypatch, region_list):
    _batch_by_model(monkeypatch, [_host(cloud=9)])

    result = N.search_instances_batch({"protocol_version": "2", "model_id": "host", "inst_uuids": [UUID], "organization_ids": [7]})

    assert result[UUID]["cloud"] == 9
    assert result[UUID]["cloud_display"] == "9"


@pytest.mark.unit
def test_u8_region_list_error_falls_back_and_keeps_query_success(monkeypatch, caplog):
    sentinel = "SECRET_REGION_LIST_BODY"
    client = Mock()
    client.cloud_region_list.side_effect = RuntimeError(sentinel)
    monkeypatch.setattr("apps.rpc.node_mgmt.NodeMgmt", lambda *args, **kwargs: client)
    _batch_by_model(monkeypatch, [_host(cloud=2)])

    with caplog.at_level(logging.WARNING, logger="cmdb"):
        result = N.search_instances_batch({"protocol_version": "2", "model_id": "host", "inst_uuids": [UUID], "organization_ids": [7]})

    records = [record for record in caplog.records if record.msg.startswith("event=cloud_region_list_failed")]
    assert result[UUID]["cloud"] == 2
    assert result[UUID]["cloud_display"] == "2"
    assert len(records) == 1
    record = records[0]
    assert record.msg == "event=cloud_region_list_failed failed_stage=load_cloud_region_name_map error_type=%s"
    assert record.args == ("RuntimeError",)
    assert record.getMessage() == "event=cloud_region_list_failed failed_stage=load_cloud_region_name_map error_type=RuntimeError"
    assert record.exc_info is None
    assert sentinel not in caplog.text


@pytest.mark.unit
def test_u9_empty_region_list_falls_back_to_id_text(monkeypatch):
    client = Mock()
    client.cloud_region_list.return_value = []
    monkeypatch.setattr("apps.rpc.node_mgmt.NodeMgmt", lambda *args, **kwargs: client)
    _batch_by_model(monkeypatch, [_host(cloud=2)])

    result = N.search_instances_batch({"protocol_version": "2", "model_id": "host", "inst_uuids": [UUID], "organization_ids": [7]})

    assert result[UUID]["cloud_display"] == "2"


@pytest.mark.unit
def test_u10_batch_loads_region_list_once(monkeypatch, region_list):
    _batch_by_model(
        monkeypatch,
        [_host(cloud=2), _host(inst_uuid=UUID_B, cloud=3, inst_name="host-b")],
    )

    result = N.search_instances_batch({"protocol_version": "2", "model_id": "host", "inst_uuids": [UUID, UUID_B], "organization_ids": [7]})

    assert result[UUID]["cloud_display"] == "腾讯金融云"
    assert result[UUID_B]["cloud_display"] == "广州"
    region_list.cloud_region_list.assert_called_once_with()


@pytest.mark.unit
def test_u11_leftover_cloud_name_is_not_the_display_contract(monkeypatch, region_list):
    _batch_by_model(monkeypatch, [_host(cloud=2, cloud_name="旧名")])

    result = N.search_instances_batch({"protocol_version": "2", "model_id": "host", "inst_uuids": [UUID], "organization_ids": [7]})

    assert result[UUID]["cloud_name"] == "旧名"
    assert result[UUID]["cloud_display"] == "腾讯金融云"


@pytest.mark.unit
def test_u12_search_instances_attaches_display_name(monkeypatch, region_list):
    monkeypatch.setattr(
        N.InstanceManage,
        "search_inst",
        lambda model_id, inst_name=None, inst_uuid=None: ([_host()], 1),
    )

    result = N.search_instances({"protocol_version": "2", "model_id": "host", "inst_uuid": UUID, "organization_ids": [7]})

    assert result["cloud"] == 2
    assert result["cloud_display"] == "腾讯金融云"


@pytest.mark.unit
def test_u13_batch_by_uuid_attaches_display_name(monkeypatch, region_list):
    monkeypatch.setattr(
        N.InstanceManage,
        "query_entity_by_uuids",
        lambda inst_uuids, *, fields=None: [_host()],
    )

    result = N.search_instances_batch({"protocol_version": "2", "inst_uuids": [UUID], "organization_ids": [7]})

    assert result[UUID]["cloud_display"] == "腾讯金融云"


@pytest.mark.unit
def test_u14_batch_by_monitor_id_attaches_display_name(monkeypatch, region_list):
    monkeypatch.setattr(
        N.InstanceManage,
        "search_inst_by_monitor_ids",
        lambda monitor_ids: {"0001": [_host(monitor_id="0001")]},
    )

    result = N.search_instances_batch({"protocol_version": "2", "monitor_ids": ["0001"], "organization_ids": [7]})

    assert result["0001"]["cloud_display"] == "腾讯金融云"


@pytest.mark.unit
def test_u15_other_org_host_is_still_dropped(monkeypatch, region_list):
    monkeypatch.setattr(
        N.InstanceManage,
        "query_entity_by_uuids",
        lambda inst_uuids, *, fields=None: [_host(organization=[2])],
    )

    result = N.search_instances_batch({"protocol_version": "2", "inst_uuids": [UUID], "organization_ids": [7]})

    assert result == {}
    region_list.cloud_region_list.assert_not_called()


@pytest.mark.unit
def test_u16_query_does_not_write_display_back_to_source_record(monkeypatch, region_list):
    source = _host(cloud=2)
    _batch_by_model(monkeypatch, [source])
    update = Mock()
    monkeypatch.setattr(N.InstanceManage, "instance_update_by_uuid", update)

    result = N.search_instances_batch({"protocol_version": "2", "model_id": "host", "inst_uuids": [UUID], "organization_ids": [7]})

    assert source["cloud"] == 2
    assert "cloud_display" not in source
    assert result[UUID]["cloud"] == 2
    update.assert_not_called()


@pytest.mark.unit
def test_u17_renamed_region_is_visible_on_next_query(monkeypatch):
    client = Mock()
    client.cloud_region_list.side_effect = [
        [{"id": 2, "name": "腾讯金融云"}],
        [{"id": 2, "name": "金融云"}],
    ]
    monkeypatch.setattr("apps.rpc.node_mgmt.NodeMgmt", lambda *args, **kwargs: client)
    _batch_by_model(monkeypatch, [_host(cloud=2)])
    params = {"protocol_version": "2", "model_id": "host", "inst_uuids": [UUID], "organization_ids": [7]}

    first = N.search_instances_batch(params)
    second = N.search_instances_batch(params)

    assert first[UUID]["cloud_display"] == "腾讯金融云"
    assert second[UUID]["cloud_display"] == "金融云"


@pytest.mark.unit
def test_u18_list_and_create_do_not_attach_display_name(monkeypatch, region_list):
    monkeypatch.setattr(
        N.InstanceManage,
        "instance_list",
        lambda **kwargs: ([_host()], 1),
    )
    monkeypatch.setattr(N, "_format_asset_instances_response", lambda model_id, instances: instances)
    listed = N.list_instances({"protocol_version": "2", "organization_ids": [7], "model_id": "host", "format": False})

    monkeypatch.setattr(
        N.InstanceManage,
        "instance_create",
        lambda **kwargs: _host(),
    )
    created = N.create_instance(
        {
            "protocol_version": "2",
            "model_id": "host",
            "instance_info": {"organization": [7], "cloud": 2},
            "operator": "admin",
            "allowed_org_ids": [7],
        }
    )
    monkeypatch.setattr(
        N.ModelManage,
        "search_model",
        lambda classification_ids=None, include_hidden=False: [{"model_id": "host", "cloud": 2, "_id": 1}],
    )
    models = N.search_models({})

    assert "cloud_display" not in listed["items"][0]
    assert created["cloud"] == 2
    assert "cloud_display" not in created
    assert all("cloud_display" not in item for item in models)
    region_list.cloud_region_list.assert_not_called()


@pytest.mark.unit
def test_u19_cloud_region_options_contract_unchanged(monkeypatch, region_list):
    result = N.get_cloud_region_options()

    assert result == {"result": True, "data": [{"id": 2, "name": "腾讯金融云"}, {"id": 3, "name": "广州"}], "message": ""}


@pytest.mark.unit
def test_s6_region_list_failure_still_returns_host(monkeypatch):
    client = Mock()
    client.cloud_region_list.side_effect = RuntimeError("node down")
    monkeypatch.setattr("apps.rpc.node_mgmt.NodeMgmt", lambda *args, **kwargs: client)
    _batch_by_model(monkeypatch, [_host(cloud=2)])

    result = N.search_instances_batch({"protocol_version": "2", "model_id": "host", "inst_uuids": [UUID], "organization_ids": [7]})

    assert result[UUID]["ip_addr"] == "172.20.23.11"
    assert result[UUID]["cloud_display"] == "2"


@pytest.mark.unit
def test_s15_subnet_query_returns_cloud_id_display(monkeypatch, region_list):
    subnet = {
        "inst_uuid": UUID,
        "organization": [7],
        "cloud_id": 2,
        "_id": 8,
        "_labels": [],
        "permission": {},
    }
    _batch_by_model(monkeypatch, [subnet])

    result = N.search_instances_batch({"protocol_version": "2", "model_id": "subnet", "inst_uuids": [UUID], "organization_ids": [7]})

    assert result[UUID]["cloud_id_display"] == "腾讯金融云"
