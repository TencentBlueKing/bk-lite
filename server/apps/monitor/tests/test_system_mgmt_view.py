"""issue #3140 回归测试：监控通知人列表必须按调用方授权范围收口，不返回全平台用户。

revert 准则：
- 若 view 的 get_user_all 改回不传 actor_context，test_view_passes_actor_context 必失败；
- 若 util 改回总是调 get_group_users（无作用域），test_util_routes_to_scoped 必失败。
"""

import types

from apps.monitor.utils import system_mgmt_api
from apps.monitor.views import system_mgmt as sm_view
from apps.system_mgmt.services import notification_recipients


def _reader():
    return types.SimpleNamespace(is_superuser=False, permission={"monitor": {"strategy_list-View"}})


def test_view_get_user_all_passes_actor_context(monkeypatch):
    captured = {}
    actor_context = {"current_team": 7, "username": "u", "include_children": False}
    monkeypatch.setattr(sm_view, "_build_actor_context", lambda request: actor_context)
    monkeypatch.setattr(
        sm_view.SystemMgmtUtils,
        "get_user_all",
        staticmethod(lambda actor_context=None, **kw: captured.update(actor_context=actor_context) or []),
    )
    monkeypatch.setattr(sm_view.WebUtils, "response_success", staticmethod(lambda data: data))

    request = types.SimpleNamespace(user=_reader(), COOKIES={"current_team": "7"}, GET={})
    sm_view.SystemMgmtView().get_user_all(request)

    # 视图必须把 actor_context 透传给 util（不再无作用域取全量）
    assert captured["actor_context"] == actor_context


def test_view_get_user_all_passes_include_children(monkeypatch):
    captured = {}
    actor_context = {"current_team": 7, "username": "u", "include_children": True}
    monkeypatch.setattr(sm_view, "_build_actor_context", lambda request: actor_context)
    monkeypatch.setattr(
        sm_view.SystemMgmtUtils,
        "get_user_all",
        staticmethod(
            lambda actor_context=None, include_children=False, **kw: captured.update(
                actor_context=actor_context,
                include_children=include_children,
            )
            or []
        ),
    )
    monkeypatch.setattr(sm_view.WebUtils, "response_success", staticmethod(lambda data: data))

    request = types.SimpleNamespace(user=_reader(), COOKIES={"current_team": "7", "include_children": "1"}, GET={})
    sm_view.SystemMgmtView().get_user_all(request)

    assert captured["actor_context"] == actor_context
    assert captured["include_children"] is True


def test_util_get_user_all_routes_to_scoped(monkeypatch):
    calls = []

    class _Client:
        def get_group_users(self, group=None, include_children=False):
            calls.append(("unscoped", group))
            return {"data": []}

        def get_group_users_scoped(self, actor_context, group=None, include_children=False):
            calls.append(("scoped", actor_context))
            return {"data": []}

    monkeypatch.setattr(system_mgmt_api, "SystemMgmt", _Client)

    # 带 actor_context → 走 scoped
    system_mgmt_api.SystemMgmtUtils.get_user_all(actor_context={"current_team": 7})
    # 无 actor_context → 走 unscoped（仅系统内部）
    system_mgmt_api.SystemMgmtUtils.get_user_all()

    assert calls[0][0] == "scoped"
    assert calls[0][1] == {"current_team": 7}
    assert calls[1][0] == "unscoped"


def test_view_get_user_all_routes_organization_ids(monkeypatch):
    captured = {}
    actor_context = {"current_team": 7, "username": "u", "include_children": False}
    monkeypatch.setattr(sm_view, "_build_actor_context", lambda request: actor_context)
    monkeypatch.setattr(
        sm_view,
        "get_users_by_organizations",
        staticmethod(
            lambda actor_context=None, organization_ids=None: captured.update(
                actor_context=actor_context,
                organization_ids=organization_ids,
            )
            or [{"id": 1, "username": "alice", "display_name": "Alice"}]
        ),
    )
    monkeypatch.setattr(sm_view.WebUtils, "response_success", staticmethod(lambda data: data))

    request = types.SimpleNamespace(
        user=_reader(),
        COOKIES={"current_team": "7"},
        GET={"organization_ids": "7,8"},
    )
    result = sm_view.SystemMgmtView().get_user_all(request)

    assert captured == {
        "actor_context": actor_context,
        "organization_ids": "7,8",
    }
    assert result == [{"id": 1, "username": "alice", "display_name": "Alice"}]


def test_get_users_by_organizations_intersects_assignable(monkeypatch, db):
    from apps.system_mgmt.models import User

    user_a = User.objects.create(
        username="org-a-user",
        display_name="A用户",
        email="a@example.com",
        password="x",
        group_list=[7],
    )
    User.objects.create(
        username="org-c-user",
        display_name="C用户",
        email="c@example.com",
        password="x",
        group_list=[9],
    )

    class _Client:
        def get_assignable_groups(self, actor_context):
            return {"result": True, "data": [7, 8]}

    monkeypatch.setattr(notification_recipients, "SystemMgmt", _Client)

    users = notification_recipients.get_users_by_organizations(
        actor_context={"username": "u", "domain": "domain.com"},
        organization_ids="7,9",
    )

    assert [item["id"] for item in users] == [user_a.id]


def test_unrelated_app_permission_cannot_read_recipients(monkeypatch):
    user = types.SimpleNamespace(is_superuser=False, permission={"log": {"strategy_list-View"}})
    request = types.SimpleNamespace(user=user, COOKIES={"current_team": "7"}, GET={"organization_ids": "7"})

    def unexpected_lookup(request):
        raise AssertionError("不应越过模块权限检查")

    monkeypatch.setattr(sm_view, "_build_actor_context", unexpected_lookup)

    response = sm_view.SystemMgmtView().get_user_all(request)

    assert response.status_code == 403
