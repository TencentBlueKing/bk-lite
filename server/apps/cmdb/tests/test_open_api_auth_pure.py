from types import SimpleNamespace
from unittest.mock import patch

import pytest

from apps.cmdb.open_api.auth import CMDBOpenAPIContext
from apps.cmdb.open_api.errors import CMDBOpenAPIError


def _request(*, api_pass=True, groups=None, permissions=None, is_superuser=False, roles=None):
    user = SimpleNamespace(
        username="api-user",
        domain="domain.com",
        group_list=groups or [{"id": 7}],
        roles=list(roles if roles is not None else ["cmdb-reader"]),
        permission={"cmdb": set(permissions or [])},
        is_superuser=is_superuser,
        locale="zh-CN",
    )
    return SimpleNamespace(api_pass=api_pass, user=user, COOKIES={"include_children": "1"})


def test_context_rejects_non_api_secret_request():
    with pytest.raises(CMDBOpenAPIError) as exc:
        CMDBOpenAPIContext.from_request(_request(api_pass=False))
    assert exc.value.status_code == 403
    assert exc.value.code == "cmdb.auth.api_secret_required"


def test_context_uses_only_secret_bound_team_and_ignores_child_cookie():
    context = CMDBOpenAPIContext.from_request(_request(groups=[{"id": 7}]))
    assert context.team_id == 7
    assert context.user_groups == [{"id": 7}]


def test_from_gateway_rejects_empty_team_ids():
    with pytest.raises(CMDBOpenAPIError) as exc:
        CMDBOpenAPIContext.from_gateway(user_info={"user": "u", "domain": "d.com"}, team_ids=[])
    assert exc.value.code == "cmdb.auth.invalid_team"
    assert exc.value.status_code == 400


@patch("apps.cmdb.open_api.auth.get_permission_rules")
def test_permission_map_is_fail_closed_and_never_includes_children(mock_rules):
    mock_rules.return_value = {}
    context = CMDBOpenAPIContext.from_request(_request())
    result = context.permission_map("host", "instances")
    assert set(result) == {7}
    assert result[7]["inst_names"]
    mock_rules.assert_called_once_with(
        user=context.user,
        current_team=7,
        app_name="cmdb",
        permission_key="instances.host",
        include_children=False,
    )


def test_require_feature_checks_cmdb_permission_key():
    ctx = CMDBOpenAPIContext.from_request(_request(permissions={"model_management-View"}))
    ctx.require_feature("model_management-View")
    with pytest.raises(CMDBOpenAPIError) as exc:
        ctx.require_feature("asset_info-View")
    assert exc.value.code == "cmdb.permission.denied"


def test_require_feature_superuser_bypass():
    ctx = CMDBOpenAPIContext.from_request(_request(permissions=set(), is_superuser=True))
    ctx.require_feature("asset_info-Delete")


def test_require_feature_cmdb_admin_bypasses_empty_menus():
    ctx = CMDBOpenAPIContext.from_request(
        _request(permissions=set(), roles=["cmdb--admin"]),
    )
    ctx.require_feature("model_management-View")
    ctx.require_feature("asset_info-View")


def test_require_feature_other_app_admin_still_denied():
    ctx = CMDBOpenAPIContext.from_request(
        _request(permissions=set(), roles=["alarm--admin"]),
    )
    with pytest.raises(CMDBOpenAPIError) as exc:
        ctx.require_feature("model_management-View")
    assert exc.value.code == "cmdb.permission.denied"


@pytest.mark.parametrize("teams", [[None, "invalid"], [999]])
def test_gateway_rejects_missing_active_teams_before_loading_user(teams):
    with (
        patch("apps.system_mgmt.utils.group_utils.GroupUtils.active_queryset") as groups,
        patch("apps.base.models.User.objects.get") as lookup,
        pytest.raises(CMDBOpenAPIError) as error,
    ):
        groups.return_value.values_list.return_value = [team for team in teams if team in (1, 2)]
        CMDBOpenAPIContext.from_gateway(user_info={"user": "viewer"}, team_ids=teams)
    assert (error.value.code, error.value.status_code) == ("cmdb.auth.invalid_team", 400)
    lookup.assert_not_called()


def test_gateway_preserves_active_team_order_but_loads_only_acting_team_permissions():
    user = SimpleNamespace()
    with (
        patch("apps.system_mgmt.utils.group_utils.GroupUtils.active_queryset") as groups,
        patch("apps.base.models.User.objects.get", return_value=user),
        patch("apps.core.backends.APISecretAuthBackend._populate_user_permissions") as populate,
    ):
        groups.return_value.values_list.return_value = [1, 2]
        context = CMDBOpenAPIContext.from_gateway(
            user_info={"user": "viewer", "include_children": True}, team_ids=[999, "2", 1, 2]
        )
    groups.assert_called_once_with(id__in=[999, 2, 1])
    populate.assert_called_once_with(user, 2)
    assert context.team_id == user._api_secret_team == 2
    assert context.org_ids == (2, 1)
    assert context.include_children is True
    assert context.user_groups == user.group_list == [{"id": 2}, {"id": 1}]
