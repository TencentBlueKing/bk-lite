"""CMDB 模型和分类按语言展示，采集任务目录与采集页运行时树一致。"""

from unittest.mock import patch

import pytest

from apps.cmdb.constants.constants import PERMISSION_INSTANCES, PERMISSION_MODEL, PERMISSION_TASK
from apps.cmdb.nats.nats import get_cmdb_module_data, get_cmdb_module_list

pytestmark = pytest.mark.unit


CLASSIFICATIONS = [
    {"classification_id": "host_manage", "classification_name": "逻辑主机"},
    {"classification_id": "aliyun", "classification_name": "阿里云"},
    {"classification_id": "custom_group", "classification_name": "我的分组"},
]
MODELS = [
    {"model_id": "host", "model_name": "主机", "classification_id": "host_manage"},
    {"model_id": "ecs", "model_name": "云服务器", "classification_id": "aliyun"},
    {"model_id": "custom_model", "model_name": "自定义资产", "classification_id": "custom_group"},
]


def _catalog_by_name(catalog):
    return {item["name"]: item for item in catalog}


def test_cmdb_module_list_uses_requested_language_for_builtin_and_custom_names():
    captured = {}

    def fake_classifications(language="en", include_hidden=False):
        captured["classification_language"] = language
        if language == "zh-Hans":
            return CLASSIFICATIONS
        return [
            {"classification_id": "host_manage", "classification_name": "Host"},
            {"classification_id": "aliyun", "classification_name": "Alibaba Cloud"},
            {"classification_id": "custom_group", "classification_name": "我的分组"},
        ]

    def fake_models(language="en", **_kwargs):
        captured["model_language"] = language
        if language == "zh-Hans":
            return MODELS
        return [
            {"model_id": "host", "model_name": "Host", "classification_id": "host_manage"},
            {"model_id": "ecs", "model_name": "ECS", "classification_id": "aliyun"},
            {"model_id": "custom_model", "model_name": "自定义资产", "classification_id": "custom_group"},
        ]

    with (
        patch("apps.cmdb.nats.nats.ClassificationManage.search_model_classification", side_effect=fake_classifications),
        patch("apps.cmdb.nats.nats.ModelManage.search_model", side_effect=fake_models),
    ):
        zh_catalog = _catalog_by_name(get_cmdb_module_list(locale="zh-CN"))
        en_catalog = _catalog_by_name(get_cmdb_module_list(language="en"))
        omitted = _catalog_by_name(get_cmdb_module_list())

    assert captured["classification_language"] == "en"
    assert captured["model_language"] == "en"

    zh_models = {child["name"]: child["display_name"] for child in zh_catalog[PERMISSION_MODEL]["children"]}
    zh_instances = {child["name"]: child for child in zh_catalog[PERMISSION_INSTANCES]["children"]}
    zh_tasks = {child["name"]: child for child in zh_catalog[PERMISSION_TASK]["children"]}
    assert zh_models["host_manage"] == "逻辑主机"
    assert zh_models["aliyun"] == "阿里云"
    assert zh_models["custom_group"] == "我的分组"
    assert {child["name"]: child["display_name"] for child in zh_instances["host_manage"]["children"]}["host"] == "主机"
    assert {child["name"]: child["display_name"] for child in zh_instances["aliyun"]["children"]}["ecs"] == "云服务器"
    assert {child["name"]: child["display_name"] for child in zh_instances["custom_group"]["children"]}["custom_model"] == "自定义资产"
    assert zh_tasks["k8s"]["display_name"] == "容器"
    assert {child["name"]: child["display_name"] for child in zh_tasks["k8s"]["children"]}["docker"] == "Docker"
    assert "middleware" not in {child["name"] for child in zh_tasks["k8s"]["children"]}
    assert "VM采集" not in {child["display_name"] for child in zh_catalog[PERMISSION_TASK]["children"]}

    en_models = {child["name"]: child["display_name"] for child in en_catalog[PERMISSION_MODEL]["children"]}
    en_instances = {child["name"]: child for child in en_catalog[PERMISSION_INSTANCES]["children"]}
    en_tasks = {child["name"]: child for child in en_catalog[PERMISSION_TASK]["children"]}
    assert en_models["host_manage"] == "Host"
    assert en_models["aliyun"] == "Alibaba Cloud"
    assert en_models["custom_group"] == "我的分组"
    assert {child["name"]: child["display_name"] for child in en_instances["host_manage"]["children"]}["host"] == "Host"
    assert {child["name"]: child["display_name"] for child in en_instances["custom_group"]["children"]}["custom_model"] == "自定义资产"
    assert en_tasks["k8s"]["display_name"] != "K8S采集"
    assert {child["name"] for child in en_tasks["k8s"]["children"]} >= {"docker", "k8s_cluster"}

    omitted_models = {child["name"]: child["display_name"] for child in omitted[PERMISSION_MODEL]["children"]}
    assert omitted_models["host_manage"] == "Host"
    assert omitted[PERMISSION_MODEL]["children"][0]["name"] == "host_manage"
    assert omitted[PERMISSION_INSTANCES]["children"][0]["children"][0]["name"] == "host"


def test_cmdb_model_picker_searches_localized_display_name_without_changing_scope():
    captured = {}

    def fake_search(language="en", permissions_map=None, classification_ids=None, **_kwargs):
        captured["language"] = language
        captured["permissions_map"] = permissions_map
        captured["classification_ids"] = classification_ids
        host_name = "主机" if language == "zh-Hans" else "Host"
        ecs_name = "云服务器" if language == "zh-Hans" else "ECS"
        return [
            {"model_id": "host", "model_name": host_name, "classification_id": "host_manage", "group": [1]},
            {"model_id": "ecs", "model_name": ecs_name, "classification_id": "aliyun", "group": [1]},
            {"model_id": "custom_model", "model_name": "自定义资产", "classification_id": "host_manage", "group": [1]},
            {"model_id": "other_org", "model_name": "主机备份", "classification_id": "host_manage", "group": [2]},
        ]

    user_info = {"user": "alice", "team": 1, "domain": "domain.com", "locale": "zh-CN"}
    with (
        patch("apps.cmdb.nats.nats._build_nats_model_picker_permission_map", return_value={1: {"inst_names": [], "permission_instances_map": {}}}),
        patch("apps.cmdb.nats.nats.ModelManage.search_model", side_effect=fake_search),
    ):
        by_zh_name = get_cmdb_module_data(PERMISSION_MODEL, "host_manage", 1, 10, 1, user_info=user_info, query="主机")
        by_custom = get_cmdb_module_data(PERMISSION_MODEL, "host_manage", 1, 10, 1, user_info=user_info, query="自定义")
        by_en_name = get_cmdb_module_data(
            PERMISSION_MODEL,
            "host_manage",
            1,
            10,
            1,
            user_info={"user": "alice", "team": 1, "domain": "domain.com", "locale": "en"},
            query="Host",
        )
        omitted_locale = get_cmdb_module_data(
            PERMISSION_MODEL,
            "host_manage",
            1,
            10,
            1,
            user_info={"user": "alice", "team": 1, "domain": "domain.com"},
            query="Host",
        )

    assert captured["language"] == "en"
    assert captured["classification_ids"] == ["host_manage"]
    assert captured["permissions_map"] == {1: {"inst_names": [], "permission_instances_map": {}}}
    assert by_zh_name == {"count": 1, "items": [{"id": "host", "name": "主机"}]}
    assert by_custom == {"count": 1, "items": [{"id": "custom_model", "name": "自定义资产"}]}
    assert by_en_name == {"count": 1, "items": [{"id": "host", "name": "Host"}]}
    assert omitted_locale == {"count": 1, "items": [{"id": "host", "name": "Host"}]}
