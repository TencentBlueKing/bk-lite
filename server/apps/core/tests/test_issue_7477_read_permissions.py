"""Issue 7477：登录但没有菜单权限时，代理读接口在进入业务逻辑前返回 403。"""

from types import SimpleNamespace

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.monitor.views.monitor_metrics import MetricGroupViewSet, MetricViewSet
from apps.monitor.views.monitor_object import MonitorObjectTypeViewSet, MonitorObjectViewSet
from apps.monitor.views.plugin import MonitorPluginViewSet
from apps.monitor.views.system_mgmt import SystemMgmtView
from apps.node_mgmt.views.cloud_region import CloudRegionViewSet
from apps.node_mgmt.views.collector import CollectorViewSet
from apps.node_mgmt.views.collector_configuration import CollectorConfigurationViewSet
from apps.node_mgmt.views.controller import ControllerViewSet
from apps.system_mgmt.viewset.role_viewset import RoleViewSet
from apps.system_mgmt.viewset.system_settings_viewset import SystemSettingsViewSet

pytestmark = pytest.mark.unit

_MONITOR = "monitor"
_NODE = "node"
_SYSTEM = "system-manager"

READ_CASES = [
    pytest.param(MonitorObjectViewSet, "get", "list", {}, _MONITOR, "search-View", id="monitor-object-list"),
    pytest.param(MonitorObjectTypeViewSet, "get", "list", {}, _MONITOR, "object-View", id="monitor-object-type-list"),
    pytest.param(MonitorPluginViewSet, "get", "list", {}, _MONITOR, "integration_list-View", id="monitor-plugin-list"),
    pytest.param(MetricGroupViewSet, "get", "list", {}, _MONITOR, "integration_metric-View", id="metric-group-list"),
    pytest.param(MetricViewSet, "get", "list", {}, _MONITOR, "view_list-View", id="metric-list"),
    pytest.param(SystemMgmtView, "get", "get_user_all", {}, _MONITOR, "view_list-View", id="monitor-user-directory"),
    pytest.param(SystemMgmtView, "get", "search_channel_list", {}, _MONITOR, "strategy_list-View", id="monitor-channel-list"),
    pytest.param(CloudRegionViewSet, "get", "list", {}, _NODE, "cloud_region_list-View", id="cloud-region-list"),
    pytest.param(CloudRegionViewSet, "get", "retrieve", {"pk": "1"}, _NODE, "cloud_region_list-View", id="cloud-region-retrieve"),
    pytest.param(ControllerViewSet, "get", "list", {}, _NODE, "controller_list-View", id="controller-list"),
    pytest.param(CollectorViewSet, "get", "list", {}, _NODE, "collector_list-View", id="collector-list"),
    pytest.param(CollectorViewSet, "get", "retrieve", {"pk": "1"}, _NODE, "collector_list-View", id="collector-retrieve"),
    pytest.param(
        CollectorConfigurationViewSet,
        "get",
        "list",
        {},
        _NODE,
        "cloud_region_node-View",
        id="collector-config-list",
    ),
    pytest.param(RoleViewSet, "get", "list", {}, _SYSTEM, "application_role-View", id="role-list"),
    pytest.param(RoleViewSet, "get", "retrieve", {"pk": "1"}, _SYSTEM, "application_role-View", id="role-retrieve"),
    pytest.param(SystemSettingsViewSet, "get", "list", {}, _SYSTEM, "security_settings-View", id="settings-list"),
    pytest.param(SystemSettingsViewSet, "post", "create", {}, _SYSTEM, "security_settings-Edit", id="settings-create"),
    pytest.param(SystemSettingsViewSet, "put", "update", {"pk": "1"}, _SYSTEM, "security_settings-Edit", id="settings-update"),
    pytest.param(
        SystemSettingsViewSet,
        "delete",
        "destroy",
        {"pk": "1"},
        _SYSTEM,
        "security_settings-Edit",
        id="settings-delete",
    ),
]


def _invoke(view_class, method, action, path_kwargs, app_name, permissions):
    request_factory = APIRequestFactory()
    request = getattr(request_factory, method)("/", {}, format="json")
    user = SimpleNamespace(
        username="permission-user",
        domain="domain.com",
        locale="en",
        is_superuser=False,
        is_authenticated=True,
        permission={app_name: set(permissions)},
    )
    force_authenticate(request, user=user)
    view = view_class.as_view({method: action})
    try:
        response = view(request, **path_kwargs)
    except Exception:
        return None
    return response.status_code


@pytest.mark.parametrize(
    "view_class,method,action,path_kwargs,app_name,required_permission",
    READ_CASES,
)
def test_logged_in_user_without_menu_is_denied(view_class, method, action, path_kwargs, app_name, required_permission):
    assert _invoke(view_class, method, action, path_kwargs, app_name, set()) == 403
    assert _invoke(view_class, method, action, path_kwargs, app_name, {required_permission}) != 403
