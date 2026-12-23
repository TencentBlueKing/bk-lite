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
        {"id": "uuid-1", "name": "web-a", "ip": "10.0.0.8"},
        {"id": "uuid-2", "name": "web-b"},
        {"id": "uuid-3", "name": "db-1"},
    ]
    assert "environment" not in result["items"][0]
    assert "machine_room" not in result["items"][0]


def test_search_uses_name_and_ip_only_when_the_model_has_ip():
    captured = []

    def fake_list(**kwargs):
        captured.append(kwargs)
        return (
            [
                {"inst_uuid": "uuid-1", "inst_name": "web-a", "ip_addr": "10.0.0.8"},
                {"inst_uuid": "uuid-9", "inst_name": "other", "ip_addr": "10.1.1.1"},
            ],
            2,
        )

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

    assert [item["id"] for item in result["items"]] == ["uuid-1", "uuid-9"]
    assert captured[0]["condition_logic"] == "OR"
    assert {item["field"] for item in captured[0]["condition_params"]} == {"inst_name", "ip_addr"}


def test_name_and_ip_search_pages_the_full_union():
    name_rows = [
        {"inst_uuid": f"name-{index}", "inst_name": f"host-{index}", "ip_addr": "10.0.0.1"}
        for index in range(250)
    ]
    ip_rows = [
        {"inst_uuid": f"ip-{index}", "inst_name": f"ip-host-{index}", "ip_addr": "10.9.9.9"}
        for index in range(30)
    ]

    def fake_list(**kwargs):
        source = name_rows + ip_rows
        page = kwargs["page"]
        page_size = kwargs["page_size"]
        start = (page - 1) * page_size
        return source[start:start + page_size], len(source)

    with (
        patch("apps.cmdb.nats.nats._build_nats_permission_map", return_value={1: {}}),
        patch("apps.cmdb.nats.nats._model_has_ip_addr", return_value=True),
        patch("apps.cmdb.nats.nats.InstanceManage.instance_list", side_effect=fake_list),
    ):
        first = get_cmdb_module_data(
            module=PERMISSION_INSTANCES,
            child_module="host",
            page=1,
            page_size=10,
            group_id=1,
            user_info={"user": "alice", "team": 1, "domain": "domain.com"},
            query="host",
        )
        last = get_cmdb_module_data(
            module=PERMISSION_INSTANCES,
            child_module="host",
            page=28,
            page_size=10,
            group_id=1,
            user_info={"user": "alice", "team": 1, "domain": "domain.com"},
            query="host",
        )

    assert first["count"] == 280
    assert len(first["items"]) == 10
    assert last["count"] == 280
    assert [item["id"] for item in last["items"]] == [f"ip-{index}" for index in range(20, 30)]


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

    assert result["items"] == [{"id": "uuid-2", "name": "web-b"}]
    assert [params[-1]["field"] for params in captured] == ["inst_name"]


def test_model_picker_keeps_one_classification_and_changes_page():
    models = [
        {"model_id": "ecs", "model_name": "ECS", "classification_id": "alibaba", "group": [1]},
        {"model_id": "rds", "model_name": "RDS", "classification_id": "alibaba", "group": [1, 2]},
        {"model_id": "oss", "model_name": "OSS", "classification_id": "alibaba", "group": [1]},
        {"model_id": "k8s", "model_name": "K8S Cluster", "classification_id": "k8s", "group": [1]},
        {"model_id": "other", "model_name": "Other", "classification_id": "alibaba", "group": [2]},
    ]
    user_info = {"user": "alice", "team": 1, "domain": "domain.com"}

    def permission_map(info, **_kwargs):
        if not info:
            return None
        team = int(info.get("team") or 1)
        return {team: {"inst_names": [], "permission_instances_map": {}}}

    with (
        patch("apps.cmdb.nats.nats._build_nats_permission_map", side_effect=permission_map),
        patch("apps.cmdb.nats.nats.ModelManage.search_model", return_value=models) as search_model,
    ):
        first = get_cmdb_module_data(PERMISSION_MODEL, "alibaba", 1, 2, 1, user_info=user_info)
        second = get_cmdb_module_data(PERMISSION_MODEL, "alibaba", 2, 2, 1, user_info=user_info)
        named = get_cmdb_module_data(PERMISSION_MODEL, "alibaba", 1, 10, 1, user_info=user_info, query="rds")
        past_end = get_cmdb_module_data(PERMISSION_MODEL, "alibaba", 4, 10, 1, user_info=user_info)
        other_org = get_cmdb_module_data(
            PERMISSION_MODEL,
            "alibaba",
            1,
            10,
            2,
            user_info={"user": "alice", "team": 2, "domain": "domain.com"},
        )
        denied = get_cmdb_module_data(PERMISSION_MODEL, "alibaba", 1, 10, 2, user_info=None)

    assert search_model.call_args.kwargs["classification_ids"] == ["alibaba"]
    assert search_model.call_args.kwargs["language"] == "en"
    assert search_model.call_args.kwargs["permissions_map"] == {2: {"inst_names": [], "permission_instances_map": {}}}
    assert first["count"] == 3
    assert [item["id"] for item in first["items"]] == ["ecs", "rds"]
    assert [item["id"] for item in second["items"]] == ["oss"]
    assert named == {"count": 1, "items": [{"id": "rds", "name": "RDS"}]}
    assert past_end["count"] == 3
    assert [item["id"] for item in past_end["items"]] == ["ecs", "rds", "oss"]
    assert [item["id"] for item in other_org["items"]] == ["rds", "other"]
    assert denied == {"count": 0, "items": []}


def test_picker_skips_instances_without_uuid_and_can_lookup_by_ids():
    rows = [
        {"inst_uuid": "uuid-1", "inst_name": "web-a"},
        {"inst_uuid": "uuid-2", "inst_name": "web-b"},
        {"inst_name": "missing-uuid"},
        {"inst_uuid": "", "inst_name": "blank-uuid"},
    ]

    def fake_list(**kwargs):
        selected = []
        for item in kwargs["params"]:
            if item.get("field") == "inst_uuid" and item.get("type") == "str[]":
                selected = item.get("value") or []
        source = [row for row in rows if not selected or row.get("inst_uuid") in selected]
        return source, len(source)

    with (
        patch("apps.cmdb.nats.nats._build_nats_permission_map", return_value={1: {}}),
        patch("apps.cmdb.nats.nats.InstanceManage.instance_list", side_effect=fake_list),
    ):
        listed = get_cmdb_module_data(
            module=PERMISSION_INSTANCES,
            child_module="host",
            page=1,
            page_size=10,
            group_id=1,
            user_info={"user": "alice", "team": 1, "domain": "domain.com"},
        )
        looked_up = get_cmdb_module_data(
            module=PERMISSION_INSTANCES,
            child_module="host",
            page=1,
            page_size=10,
            group_id=1,
            user_info={"user": "alice", "team": 1, "domain": "domain.com"},
            ids="uuid-1",
        )

    assert listed["items"] == [{"id": "uuid-1", "name": "web-a"}, {"id": "uuid-2", "name": "web-b"}]
    assert looked_up["items"] == [{"id": "uuid-1", "name": "web-a"}]
