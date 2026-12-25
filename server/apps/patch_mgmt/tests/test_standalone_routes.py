"""补丁管理单装不能绕过节点类型和执行器检查。"""

from types import SimpleNamespace

import pytest
from django.apps.registry import Apps

from apps.patch_mgmt.constants import OSType, PatchTargetSource
from apps.patch_mgmt.services import target_execution_route as routes
from apps.patch_mgmt.services.target_node_context import is_container_target


@pytest.fixture(autouse=True)
def without_nodes(monkeypatch):
    monkeypatch.setattr(routes, "apps", Apps(installed_apps=()))


@pytest.mark.parametrize("source", [PatchTargetSource.MANUAL, PatchTargetSource.NODE_MGMT])
@pytest.mark.parametrize("os_type", [OSType.LINUX, OSType.WINDOWS])
def test_unavailable_routes_do_not_fall_back_to_direct_execution(source, os_type):
    target = {"source_type": source, "os_type": os_type, "node_id": "n1", "cloud_region_id": 1}
    with pytest.raises(routes.TargetExecutorUnavailable, match="节点管理"):
        routes.resolve_target_execution_route(target)


def test_unknown_node_cannot_pass_as_non_container():
    assert not is_container_target(SimpleNamespace(source_type=PatchTargetSource.MANUAL))
    target = SimpleNamespace(source_type=PatchTargetSource.NODE_MGMT, node_id="n1")
    with pytest.raises(routes.TargetExecutorUnavailable, match="节点管理"):
        is_container_target(target)
