from types import SimpleNamespace

import pytest

from apps.alerts.open_api.auth import AlertsOpenAPIContext
from apps.alerts.open_api.errors import AlertsOpenAPIError


def _request(*, api_pass=True, groups=None, permissions=None, is_superuser=False, roles=None):
    user = SimpleNamespace(
        username="api-user",
        group_list=groups if groups is not None else [{"id": 7}],
        permission={"alarm": set(permissions or [])},
        is_superuser=is_superuser,
        roles=list(roles or []),
        locale="zh-CN",
    )
    return SimpleNamespace(api_pass=api_pass, user=user)


def test_context_rejects_non_api_secret():
    with pytest.raises(AlertsOpenAPIError) as exc:
        AlertsOpenAPIContext.from_request(_request(api_pass=False))
    assert exc.value.code == "alerts.auth.api_secret_required"
    assert exc.value.status_code == 403


def test_context_rejects_non_single_team():
    with pytest.raises(AlertsOpenAPIError) as exc:
        AlertsOpenAPIContext.from_request(_request(groups=[{"id": 1}, {"id": 2}]))
    assert exc.value.code == "alerts.auth.invalid_team"


def test_context_parses_single_team():
    ctx = AlertsOpenAPIContext.from_request(_request(groups=[{"id": 7}]))
    assert ctx.team_id == 7
    assert ctx.username == "api-user"


def test_require_feature_checks_alarm_permission_key():
    ctx = AlertsOpenAPIContext.from_request(_request(permissions={"Alarms-View"}))
    ctx.require_feature("Alarms-View")
    with pytest.raises(AlertsOpenAPIError) as exc:
        ctx.require_feature("Alarms-Edit")
    assert exc.value.code == "alerts.permission.denied"


def test_require_feature_superuser_bypass():
    ctx = AlertsOpenAPIContext.from_request(_request(permissions=set(), is_superuser=True))
    ctx.require_feature("Alarms-Edit")


def test_require_feature_alarm_admin_bypasses_empty_menus():
    ctx = AlertsOpenAPIContext.from_request(
        _request(permissions=set(), roles=["alarm--admin"]),
    )
    ctx.require_feature("Alarms-View")
    ctx.require_feature("Alarms-Edit")


def test_require_feature_other_app_admin_still_denied():
    ctx = AlertsOpenAPIContext.from_request(
        _request(permissions=set(), roles=["cmdb--admin"]),
    )
    with pytest.raises(AlertsOpenAPIError) as exc:
        ctx.require_feature("Alarms-View")
    assert exc.value.code == "alerts.permission.denied"


def test_gateway_uses_only_the_active_team_for_permission_snapshot(monkeypatch):
    from apps.base.models import User
    from apps.core.backends import APISecretAuthBackend
    from apps.system_mgmt.utils.group_utils import GroupUtils

    user = _request(groups=[1, 2]).user
    calls = []

    def load_permissions(self, actor, team):
        calls.append((actor._api_secret_team_scope, actor._api_secret_team, team))

    def active(**filters):
        assert set(filters["id__in"]) == {7, 99}
        return SimpleNamespace(values_list=lambda key, flat: [7])

    monkeypatch.setattr(GroupUtils, "active_queryset", active)
    monkeypatch.setattr(User.objects, "get", lambda **kw: user)
    monkeypatch.setattr(APISecretAuthBackend, "_populate_user_permissions", load_permissions)
    ctx = AlertsOpenAPIContext.from_gateway(user_info={"user": "api-user"}, team_ids=["7", 7, 99, "invalid"])
    assert calls == [(True, 7, 7)]
    assert ctx.user is user and ctx.team_id == 7
    assert ctx.user.group_list == [{"id": 7}]
