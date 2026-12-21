"""权限选择器只返回实例身份、名称，以及实例自己的 IP。"""

from unittest.mock import patch

import pytest

from apps.cmdb.constants.constants import PERMISSION_INSTANCES, PERMISSION_MODEL
from apps.cmdb.nats.nats import get_cmdb_module_data

pytestmark = pytest.mark.unit


def _rows():
    return [
        {"inst_uuid": "uuid-1", "inst_name": "web-a", "ip_addr": "10.0.0.8"},
        {"inst_uuid": "uuid-2", "inst_name": "web-b"},
        {"inst_uuid": "uuid-3", "inst_name": "db-1", "ip_addr": ""},
    ]


def test_picker_returns_name_and_ip_only_when_present():
    with (
        patch("apps.cmdb.nats.nats._build_nats_permission_map", return_value={1: {}}),
        patch("apps.cmdb.nats.nats.InstanceManage.instance_list", return_value=(_rows(), 3)),
    ):
        result = get_cmdb_module_data(
            module=PERMISSION_INSTANCES,
            child_module="host",
            page=1,
            page_size=10,
            group_id=1,
            user_info={"user": "alice", "team": 1, "domain": "domain.com"},
        )

    assert result["count"] == 3
    assert result["items"] == [
        {"id": "web-a", "name": "web-a", "ip": "10.0.0.8"},
        {"id": "web-b", "name": "web-b"},
        {"id": "db-1", "name": "db-1"},
    ]
    assert "environment" not in result["items"][0]
    assert "machine_room" not in result["items"][0]


def test_search_uses_name_and_ip_only_when_the_model_has_ip():
    captured = []

    def fake_list(**kwargs):
        captured.append(kwargs["params"])
        field = kwargs["params"][-1]["field"]
        if field == "inst_name":
            return ([{"inst_uuid": "uuid-1", "inst_name": "web-a", "ip_addr": "10.0.0.8"}], 1)
        return ([{"inst_uuid": "uuid-9", "inst_name": "other", "ip_addr": "10.1.1.1"}], 1)

    with (
        patch("apps.cmdb.nats.nats._build_nats_permission_map", return_value={1: {}}),
        patch("apps.cmdb.nats.nats._model_has_ip_addr", return_value=True),
        patch("apps.cmdb.nats.nats.InstanceManage.instance_list", side_effect=fake_list),
    ):
        result = get_cmdb_module_data(
            module=PERMISSION_INSTANCES,
            child_module="host",
            page=1,
            page_size=10,
            group_id=1,
            user_info={"user": "alice", "team": 1, "domain": "domain.com"},
            query="10.0.0.8",
        )

    assert [item["id"] for item in result["items"]] == ["web-a", "other"]
    assert {params[-1]["field"] for params in captured} == {"inst_name", "ip_addr"}


def test_search_without_ip_attribute_uses_name_only():
    captured = []

    def fake_list(**kwargs):
        captured.append(kwargs["params"])
        return ([{"inst_uuid": "uuid-2", "inst_name": "web-b"}], 1)

    with (
        patch("apps.cmdb.nats.nats._build_nats_permission_map", return_value={1: {}}),
        patch("apps.cmdb.nats.nats._model_has_ip_addr", return_value=False),
        patch("apps.cmdb.nats.nats.InstanceManage.instance_list", side_effect=fake_list),
    ):
        result = get_cmdb_module_data(
            module=PERMISSION_INSTANCES,
            child_module="rack",
            page=1,
            page_size=10,
            group_id=1,
            user_info={"user": "alice", "team": 1, "domain": "domain.com"},
            query="web",
        )

    assert result["items"] == [{"id": "web-b", "name": "web-b"}]
    assert [params[-1]["field"] for params in captured] == ["inst_name"]


def test_model_picker_keeps_one_classification_and_changes_page():
    models = [
        {"model_id": "ecs", "model_name": "ECS", "classification_id": "alibaba", "group": [1]},
        {"model_id": "rds", "model_name": "RDS", "classification_id": "alibaba", "group": [1, 2]},
        {"model_id": "oss", "model_name": "OSS", "classification_id": "alibaba", "group": [1]},
        {"model_id": "k8s", "model_name": "K8S Cluster", "classification_id": "k8s", "group": [1]},
        {"model_id": "other", "model_name": "Other", "classification_id": "alibaba", "group": [2]},
    ]
    with patch("apps.cmdb.nats.nats.ModelManage.search_model", return_value=models):
        first = get_cmdb_module_data(PERMISSION_MODEL, "alibaba", 1, 2, 1)
        second = get_cmdb_module_data(PERMISSION_MODEL, "alibaba", 2, 2, 1)
        named = get_cmdb_module_data(PERMISSION_MODEL, "alibaba", 1, 10, 1, query="rds")
        past_end = get_cmdb_module_data(PERMISSION_MODEL, "alibaba", 4, 10, 1)
        other_org = get_cmdb_module_data(PERMISSION_MODEL, "alibaba", 1, 10, 2)

    assert first["count"] == 3
    assert [item["id"] for item in first["items"]] == ["ecs", "rds"]
    assert [item["id"] for item in second["items"]] == ["oss"]
    assert named == {"count": 1, "items": [{"id": "rds", "name": "RDS"}]}
    assert past_end["count"] == 3
    assert [item["id"] for item in past_end["items"]] == ["ecs", "rds", "oss"]
    assert [item["id"] for item in other_org["items"]] == ["rds", "other"]
