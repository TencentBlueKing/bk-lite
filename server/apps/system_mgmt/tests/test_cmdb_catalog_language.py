"""系统管理 CMDB 资源目录把当前用户语言传给目录接口，且不再二次翻译已本地化名称。"""

import json
from unittest.mock import patch

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.system_mgmt.viewset.group_data_rule_viewset import GroupDataRuleViewSet

pytestmark = pytest.mark.unit


def test_get_app_module_passes_cmdb_locale_and_keeps_localized_names():
    captured = {}

    def fake_module_list(**kwargs):
        captured.update(kwargs)
        return [
            {
                "name": "model",
                "display_name": "Model",
                "children": [
                    {"name": "host_manage", "display_name": "逻辑主机"},
                    {"name": "custom_group", "display_name": "目录"},
                ],
            },
            {
                "name": "instances",
                "display_name": "Instance",
                "children": [
                    {
                        "name": "host_manage",
                        "display_name": "逻辑主机",
                        "children": [{"name": "host", "display_name": "主机"}],
                    }
                ],
            },
        ]

    request = APIRequestFactory().get(
        "/api/v1/system_mgmt/group_data_rule/get_app_module/",
        {"app": "cmdb"},
    )
    force_authenticate(request, user=type("User", (), {"locale": "zh-Hans", "is_superuser": True, "is_authenticated": True})())
    view = GroupDataRuleViewSet.as_view({"get": "get_app_module"})
    fake_client = type("C", (), {"get_module_list": staticmethod(fake_module_list)})()

    with patch.object(GroupDataRuleViewSet, "get_client", return_value=fake_client):
        response = view(request)

    payload = json.loads(response.content)
    assert response.status_code == 200
    assert payload["result"] is True
    assert captured == {"locale": "zh-Hans"}
    model_children = {child["name"]: child["display_name"] for child in payload["data"][0]["children"]}
    instance_models = {
        child["name"]: child["display_name"]
        for child in payload["data"][1]["children"][0]["children"]
    }
    assert model_children["host_manage"] == "逻辑主机"
    assert model_children["custom_group"] == "目录"
    assert instance_models["host"] == "主机"


def test_get_app_module_does_not_pass_locale_to_monitor_catalog():
    captured = {"called": False}

    def fake_module_list():
        captured["called"] = True
        return [{"name": "instance", "display_name": "Instance", "children": []}]

    request = APIRequestFactory().get(
        "/api/v1/system_mgmt/group_data_rule/get_app_module/",
        {"app": "monitor"},
    )
    force_authenticate(request, user=type("User", (), {"locale": "zh-Hans", "is_superuser": True, "is_authenticated": True})())
    view = GroupDataRuleViewSet.as_view({"get": "get_app_module"})
    fake_client = type("C", (), {"get_module_list": staticmethod(fake_module_list)})()

    with patch.object(GroupDataRuleViewSet, "get_client", return_value=fake_client):
        response = view(request)

    payload = json.loads(response.content)
    assert response.status_code == 200
    assert payload["result"] is True
    assert captured["called"] is True
    assert payload["data"][0]["display_name"] == "Instance"
