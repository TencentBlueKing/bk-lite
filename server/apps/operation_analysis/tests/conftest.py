"""operation_analysis 测试共享 fixtures。"""

import pytest


@pytest.fixture(autouse=True)
def _disable_license_guard(settings):
    """关闭 license 守卫，让 HTTP 层测试穿过中间件。

    运营分析接口受 LicenseAppGuardMiddleware 拦截：测试环境无 license 时
    get_licensed_names() 为空会直接 403。LICENSE_MGMT_ENABLED=False 时短路放行，
    专注验证视图自身的组织可见性与功能权限；许可逻辑由 license_mgmt 自测覆盖。
    """
    settings.LICENSE_MGMT_ENABLED = False


_PERMISSION_RULE_PATCH_TARGETS = (
    "apps.core.utils.viewset_utils.get_permission_rules",
    "apps.core.utils.serializers.get_permission_rules",
    "apps.operation_analysis.services.data_permission.get_permission_rules",
    "apps.operation_analysis.services.import_export.authorization_service.get_permission_rules",
)


@pytest.fixture(autouse=True)
def _default_unrestricted_data_rules(monkeypatch):
    """测试默认等同未配置数据规则：当前组织整组织 View+Operate。

    运营分析测试用户通常只有 base.User，权限 RPC 查的是 system_mgmt.User；
    未配置规则时生产口径是整组织放行。需要收缩的用例再自行覆盖本桩。
    """

    def get_rules(user, current_team, app_name, permission_key, include_children=False):
        del app_name, permission_key
        try:
            team_id = int(current_team)
        except (TypeError, ValueError):
            return {"instance": [], "team": []}
        team_ids = [team_id]
        if include_children:
            from apps.core.utils.viewset_utils import GenericViewSetFun

            child_ids = GenericViewSetFun.extract_child_group_ids(getattr(user, "group_tree", []) or [], team_id)
            if child_ids:
                team_ids = child_ids
        return {"instance": [], "team": [{"id": item_id, "permission": ["View", "Operate"]} for item_id in team_ids]}

    for target in _PERMISSION_RULE_PATCH_TARGETS:
        monkeypatch.setattr(target, get_rules)
