"""未安装节点管理时，节点目标不可转成手工目标绕过组织校验。"""

from types import SimpleNamespace

import pytest
from django.apps.registry import Apps

from apps.job_mgmt import nats_api
from apps.job_mgmt.services import file_distribution_runner
from apps.module_link import cloud_regions


@pytest.fixture(autouse=True)
def without_nodes(monkeypatch):
    registry = Apps(installed_apps=())
    for module in (nats_api, cloud_regions, file_distribution_runner):
        monkeypatch.setattr(module, "apps", registry)


def test_node_source_and_destination_fail_closed():
    assert nats_api._validate_openapi_target_scope("node", [{"node_id": "1"}], [1]) == "部分目标不存在或无权访问该组织的目标"
    assert nats_api._validate_openapi_source_scope("node", ["1"], [1], [1]) == "部分源目标不存在或无权访问该组织的源目标"
    assert cloud_regions.cloud_region_names() == {}
    with pytest.raises(ValueError, match="节点管理"):
        file_distribution_runner.FileDistributionRunner.get_cloud_region_name(1)


def test_manual_targets_still_check_ownership_and_duplicate_rules(mocker):
    mocker.patch.object(nats_api.Target.objects, "filter", return_value=[SimpleNamespace(team=[1])])
    target = {"target_id": 2}
    assert nats_api._validate_openapi_target_scope("manual", [target], [1]) is None
    assert nats_api._validate_openapi_target_scope("manual", [target, target], [1]) == "目标列表必须包含唯一的 target_id"
    assert nats_api._validate_openapi_target_scope("manual", [target], [2])
    assert nats_api._validate_openapi_source_scope("manual", [], [2, 2], [1]) is None
    assert nats_api._validate_openapi_source_scope("manual", [], [2], [2])
