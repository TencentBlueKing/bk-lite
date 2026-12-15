"""group_filter_mixin 的 GroupPermissionMixin / GroupFilterMixin 单元测试。

直接调用 mixin 方法，断言真实分支与 DB 过滤效果；
request 用 SimpleNamespace + cookies dict 构造真实形态。
"""
import types

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.exceptions import PermissionDenied

from apps.system_mgmt.models import ErrorLog, Group, OperationLog, User, UserLoginLog
from apps.system_mgmt.utils.group_filter_mixin import GroupFilterMixin, GroupPermissionMixin
from apps.system_mgmt.viewset.error_log_viewset import ErrorLogViewSet
from apps.system_mgmt.viewset.operation_log_viewset import OperationLogViewSet
from apps.system_mgmt.viewset.user_login_log_viewset import UserLoginLogViewSet

pytestmark = pytest.mark.django_db


def _user(is_superuser=False, group_list=None):
    return types.SimpleNamespace(username="u", domain="domain.com", is_superuser=is_superuser, group_list=group_list or [])


# ---------------------------------------------------------------------------
# GroupPermissionMixin
# ---------------------------------------------------------------------------
def test_get_user_group_ids_superuser_returns_none():
    m = GroupPermissionMixin()
    assert m._get_user_group_ids(_user(is_superuser=True)) is None


def test_get_user_group_ids_normal():
    m = GroupPermissionMixin()
    user = _user(group_list=[{"id": 1}, {"id": 2}])
    assert m._get_user_group_ids(user) == {1, 2}


def test_validate_group_permission_superuser_ok():
    m = GroupPermissionMixin()
    ok, resp = m._validate_group_permission(_user(is_superuser=True), 99)
    assert ok is True and resp is None


def test_validate_group_permission_denied():
    m = GroupPermissionMixin()
    user = _user(group_list=[{"id": 1}])
    ok, resp = m._validate_group_permission(user, 2)
    assert ok is False
    assert resp.status_code == 403


def test_validate_group_permission_allowed():
    m = GroupPermissionMixin()
    user = _user(group_list=[{"id": 5}])
    ok, resp = m._validate_group_permission(user, 5)
    assert ok is True and resp is None


def test_validate_user_in_accessible_groups_superuser():
    m = GroupPermissionMixin()
    target = types.SimpleNamespace(group_list=[9])
    ok, resp = m._validate_user_in_accessible_groups(_user(is_superuser=True), target)
    assert ok is True and resp is None


def test_validate_user_in_accessible_groups_intersection():
    m = GroupPermissionMixin()
    current = _user(group_list=[{"id": 3}, {"id": 4}])
    target = types.SimpleNamespace(group_list=[4, 7])
    ok, resp = m._validate_user_in_accessible_groups(current, target)
    assert ok is True


def test_validate_user_in_accessible_groups_no_intersection():
    m = GroupPermissionMixin()
    current = _user(group_list=[{"id": 3}])
    target = types.SimpleNamespace(group_list=[8])
    ok, resp = m._validate_user_in_accessible_groups(current, target)
    assert ok is False
    assert resp.status_code == 403


def test_filter_by_accessible_groups_superuser_returns_all():
    m = GroupPermissionMixin()
    User.objects.create(username="x", password="p", display_name="x", email="x@x.com", group_list=[1])
    qs = User.objects.all()
    result = m._filter_by_accessible_groups(qs, _user(is_superuser=True))
    assert result.count() == qs.count()


def test_filter_by_accessible_groups_empty_groups_returns_none():
    m = GroupPermissionMixin()
    qs = User.objects.all()
    result = m._filter_by_accessible_groups(qs, _user(group_list=[]))
    assert result.count() == 0


def test_filter_by_accessible_groups_filters_by_membership():
    m = GroupPermissionMixin()
    User.objects.create(username="in", password="p", display_name="in", email="i@x.com", group_list=[10])
    User.objects.create(username="out", password="p", display_name="out", email="o@x.com", group_list=[99])
    qs = User.objects.all()
    result = m._filter_by_accessible_groups(qs, _user(group_list=[{"id": 10}]))
    names = set(result.values_list("username", flat=True))
    assert "in" in names and "out" not in names


# ---------------------------------------------------------------------------
# GroupFilterMixin
# ---------------------------------------------------------------------------
class _BaseQS:
    """提供基础 queryset，作为 GroupFilterMixin super().get_queryset() 的目标。"""

    def get_queryset(self):
        return OperationLog.objects.all().order_by("-created_at")


class _DummyOpLogViewSet(GroupFilterMixin, _BaseQS):
    """最小宿主：GroupFilterMixin.get_queryset -> _BaseQS.get_queryset。"""

    def __init__(self, request):
        self.request = request


def _request(current_team="0", include_children="0", is_superuser=True, group_list=None):
    req = types.SimpleNamespace()
    req.user = _user(is_superuser=is_superuser, group_list=group_list)
    req.COOKIES = {"current_team": current_team, "include_children": include_children}
    req.META = {}
    return req


def test_parse_current_team_cookie_valid_and_invalid():
    m = GroupFilterMixin()
    m.request = _request(current_team="5")
    assert m._parse_current_team_cookie(m.request) == 5
    m.request = _request(current_team="notanint")
    assert m._parse_current_team_cookie(m.request) == 0


def test_validate_current_team_permission_zero_raises():
    m = GroupFilterMixin()
    req = _request(current_team="0")
    m.request = req
    with pytest.raises(PermissionDenied, match="无权访问该团队数据"):
        m._validate_current_team_permission(req)


def test_validate_current_team_permission_follows_user_locale():
    m = GroupFilterMixin()
    req = _request(current_team="0")
    req.user.locale = "en"
    with pytest.raises(PermissionDenied, match="You do not have permission to access this organization's data"):
        m._validate_current_team_permission(req)

    team = Group.objects.create(name="mixin-archived-locale", parent_id=0, is_delete=True)
    archived = _request(current_team=str(team.id), is_superuser=True)
    archived.user.locale = "en"
    with pytest.raises(PermissionDenied, match="The current organization is archived or does not exist"):
        m._validate_current_team_permission(archived)


def test_validate_current_team_permission_no_access_raises():
    m = GroupFilterMixin()
    req = _request(current_team="5", is_superuser=False, group_list=[{"id": 1}])
    with pytest.raises(PermissionDenied):
        m._validate_current_team_permission(req)


def test_validate_current_team_permission_superuser_ok():
    team = Group.objects.create(name="mixin-super-team", parent_id=0)
    m = GroupFilterMixin()
    req = _request(current_team=str(team.id), is_superuser=True)
    assert m._validate_current_team_permission(req) == team.id


def test_validate_current_team_permission_member_ok():
    team = Group.objects.create(name="mixin-member-team", parent_id=0)
    m = GroupFilterMixin()
    req = _request(current_team=str(team.id), is_superuser=False, group_list=[{"id": team.id}])
    assert m._validate_current_team_permission(req) == team.id


def _member(username, group_id, domain="domain.com"):
    return User.objects.create(
        username=username,
        password="p",
        display_name=username,
        email=f"{username}@x.com",
        domain=domain,
        group_list=[group_id],
    )


def _chain(prefix, length):
    parent_id = 0
    nodes = []
    for index in range(length):
        node = Group.objects.create(name=f"{prefix}-{index}", parent_id=parent_id)
        nodes.append(node)
        parent_id = node.id
    return nodes


def _evaluated_query_count(viewset):
    with CaptureQueriesContext(connection) as captured:
        list(viewset.get_queryset().values_list("id", flat=True))
    return len(captured)


def test_include_children_query_count_stays_constant_as_the_tree_grows():
    short_root = _chain("short", 2)[0]
    long_root = _chain("long", 7)[0]
    _member("short-user", short_root.id)
    _member("long-user", long_root.id)
    OperationLog.objects.create(username="short-user", domain="domain.com", source_ip="127.0.0.1", app="cmdb", action_type="create", summary="s")
    OperationLog.objects.create(username="long-user", domain="domain.com", source_ip="127.0.0.1", app="cmdb", action_type="create", summary="s")

    short_count = _evaluated_query_count(_DummyOpLogViewSet(_request(current_team=str(short_root.id), include_children="1")))
    long_count = _evaluated_query_count(_DummyOpLogViewSet(_request(current_team=str(long_root.id), include_children="1")))

    assert short_count == long_count
    assert short_count <= 8


def test_get_queryset_filters_logs_by_team_users():
    # 当前组 team_id 内有用户 alice，日志按 username+domain 过滤
    team = Group.objects.create(name="Team", parent_id=0)
    User.objects.create(
        username="alice",
        password="p",
        display_name="A",
        email="a@x.com",
        domain="domain.com",
        group_list=[team.id],
    )
    OperationLog.objects.create(username="alice", domain="domain.com", source_ip="127.0.0.1", app="cmdb", action_type="create", summary="s1")
    OperationLog.objects.create(username="bob", domain="domain.com", source_ip="127.0.0.1", app="cmdb", action_type="create", summary="s2")

    viewset = _DummyOpLogViewSet(_request(current_team=str(team.id), is_superuser=True))
    qs = viewset.get_queryset()
    usernames = set(qs.values_list("username", flat=True))
    assert usernames == {"alice"}


def test_get_queryset_empty_team_returns_none():
    team = Group.objects.create(name="EmptyTeam", parent_id=0)
    OperationLog.objects.create(username="zzz", domain="domain.com", source_ip="127.0.0.1", app="cmdb", action_type="create", summary="x")
    viewset = _DummyOpLogViewSet(_request(current_team=str(team.id), is_superuser=True))
    qs = viewset.get_queryset()
    assert qs.count() == 0


def _log_view(view_cls, current_team, include_children="0", is_superuser=True, group_list=None):
    view = view_cls()
    view.request = _request(
        current_team=str(current_team),
        include_children=include_children,
        is_superuser=is_superuser,
        group_list=group_list if group_list is not None else [{"id": current_team}],
    )
    view.format_kwarg = None
    return view


def test_include_children_keeps_active_descendant_logs_and_drops_archived_branches():
    root, active_l2, active_l3, active_l4, _active_l5, _active_l6, active_leaf = _chain("keep", 7)
    archived_mid = Group.objects.create(name="keep-archived-mid", parent_id=active_l3.id, is_delete=True)
    hidden_under_archived = Group.objects.create(name="keep-hidden", parent_id=archived_mid.id)
    archived_leaf = Group.objects.create(name="keep-archived-leaf", parent_id=active_l4.id, is_delete=True)
    outside = Group.objects.create(name="keep-outside", parent_id=0)

    _member("root-user", root.id)
    _member("leaf-user", active_leaf.id)
    _member("hidden-user", hidden_under_archived.id)
    _member("archived-user", archived_leaf.id)
    _member("outside-user", outside.id)
    _member("other-domain", active_l2.id, domain="other.example")

    visible = {
        OperationLog: (
            _operation("root-user"),
            _operation("leaf-user"),
            _operation("other-domain", domain="other.example"),
        ),
        ErrorLog: (_error("root-user"), _error("leaf-user")),
        UserLoginLog: (_login("root-user"), _login("leaf-user")),
    }
    _operation("hidden-user")
    _operation("archived-user")
    _operation("outside-user")
    _operation("other-domain")
    _error("hidden-user")
    _error("outside-user")
    _login("hidden-user")
    _login("outside-user")

    for view_cls, model in (
        (OperationLogViewSet, OperationLog),
        (ErrorLogViewSet, ErrorLog),
        (UserLoginLogViewSet, UserLoginLog),
    ):
        rows = visible[model]
        on_ids = set(_log_view(view_cls, root.id, include_children="1").get_queryset().values_list("id", flat=True))
        off_ids = set(_log_view(view_cls, root.id, include_children="0").get_queryset().values_list("id", flat=True))
        assert on_ids == {row.id for row in rows}
        assert off_ids == {rows[0].id}

    member_ids = set(
        _log_view(OperationLogViewSet, root.id, include_children="1", is_superuser=False, group_list=[{"id": root.id}])
        .get_queryset()
        .values_list("id", flat=True)
    )
    assert member_ids == {row.id for row in visible[OperationLog]}


def test_get_queryset_rejects_team_outside_user_groups():
    team = Group.objects.create(name="closed", parent_id=0)
    viewset = _DummyOpLogViewSet(_request(current_team=str(team.id), is_superuser=False, group_list=[{"id": team.id + 1}]))
    with pytest.raises(PermissionDenied):
        viewset.get_queryset()


def _operation(username, domain="domain.com"):
    return OperationLog.objects.create(
        username=username,
        domain=domain,
        source_ip="127.0.0.1",
        app="cmdb",
        action_type="create",
        summary=username,
    )


def _error(username, domain="domain.com"):
    return ErrorLog.objects.create(username=username, domain=domain, app="cmdb", module="tree", error_message=username)


def _login(username, domain="domain.com"):
    return UserLoginLog.objects.create(username=username, domain=domain, source_ip="127.0.0.1", status=UserLoginLog.STATUS_SUCCESS)


def test_get_queryset_include_children():
    parent = Group.objects.create(name="PT", parent_id=0)
    child = Group.objects.create(name="CT", parent_id=parent.id)
    User.objects.create(
        username="kid",
        password="p",
        display_name="K",
        email="k@x.com",
        domain="domain.com",
        group_list=[child.id],
    )
    OperationLog.objects.create(username="kid", domain="domain.com", source_ip="127.0.0.1", app="cmdb", action_type="create", summary="s")
    viewset = _DummyOpLogViewSet(_request(current_team=str(parent.id), include_children="1", is_superuser=True))
    qs = viewset.get_queryset()
    assert set(qs.values_list("username", flat=True)) == {"kid"}


def _login_log(username, status, domain="domain.com"):
    return UserLoginLog.objects.create(username=username, domain=domain, source_ip="127.0.0.1", status=status)


def _login_view(current_team, is_superuser):
    view = UserLoginLogViewSet()
    view.request = _request(current_team=str(current_team), is_superuser=is_superuser, group_list=[{"id": current_team}])
    view.format_kwarg = None
    return view


def test_default_root_superuser_includes_unmatched_failed_login_logs():
    default, _created = Group.objects.get_or_create(name="Default", parent_id=0, defaults={"is_builtin": True})
    if not default.is_builtin:
        default.is_builtin = True
        default.save(update_fields=["is_builtin"])
    other = Group.objects.create(name="Other", parent_id=0)
    User.objects.create(username="alice", password="p", display_name="A", email="a@x.com", domain="domain.com", group_list=[default.id])
    User.objects.create(username="bob", password="p", display_name="B", email="b@x.com", domain="domain.com", group_list=[other.id])
    _login_log("alice", UserLoginLog.STATUS_SUCCESS)
    _login_log("alice", UserLoginLog.STATUS_FAILED)
    _login_log("ghost", UserLoginLog.STATUS_FAILED)
    _login_log("ghost", UserLoginLog.STATUS_SUCCESS)
    _login_log("bob", UserLoginLog.STATUS_FAILED)

    view = _login_view(default.id, True)
    assert view._include_unassigned_failed_logins() is True
    from django.db import connection

    if connection.vendor == "sqlite":
        return

    usernames = set(view.get_queryset().values_list("username", "status"))

    assert usernames == {
        ("alice", UserLoginLog.STATUS_SUCCESS),
        ("alice", UserLoginLog.STATUS_FAILED),
        ("ghost", UserLoginLog.STATUS_FAILED),
    }


def test_unmatched_failed_login_logs_stay_out_of_other_teams_and_non_superusers():
    default, _created = Group.objects.get_or_create(name="Default", parent_id=0, defaults={"is_builtin": True})
    if not default.is_builtin:
        default.is_builtin = True
        default.save(update_fields=["is_builtin"])
    other = Group.objects.create(name="Other", parent_id=0)
    nested = Group.objects.create(name="Default", parent_id=other.id)
    User.objects.create(username="alice", password="p", display_name="A", email="a@x.com", domain="domain.com", group_list=[default.id])
    _login_log("alice", UserLoginLog.STATUS_FAILED)
    _login_log("ghost", UserLoginLog.STATUS_FAILED)

    assert _login_view(other.id, True)._include_unassigned_failed_logins() is False
    assert _login_view(nested.id, True)._include_unassigned_failed_logins() is False
    assert _login_view(default.id, False)._include_unassigned_failed_logins() is False
    from django.db import connection

    if connection.vendor == "sqlite":
        return

    other_names = set(_login_view(other.id, True).get_queryset().values_list("username", flat=True))
    nested_names = set(_login_view(nested.id, True).get_queryset().values_list("username", flat=True))
    member_names = set(_login_view(default.id, False).get_queryset().values_list("username", flat=True))

    assert other_names == set()
    assert nested_names == set()
    assert member_names == {"alice"}
