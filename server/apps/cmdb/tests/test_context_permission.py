from types import SimpleNamespace

import pytest

from apps.cmdb.services import context_permission as permissions

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("user_info", [{}, {"user": "alice"}, {"team": 1}])
def test_missing_identity_has_no_permission(user_info, monkeypatch):
    monkeypatch.setattr(permissions.User.objects, "filter", lambda **kwargs: pytest.fail("unexpected user lookup"))
    assert permissions.build_permission_map(user_info) is None


def test_permission_map_uses_verified_user_and_scoped_rules(monkeypatch):
    user = SimpleNamespace(username="alice", domain="example.com", group_list=[{"id": 3}], role_list=[])
    lookups = []
    monkeypatch.setattr(
        permissions.User.objects,
        "filter",
        lambda **kwargs: lookups.append(kwargs) or SimpleNamespace(first=lambda: user),
    )
    team_calls = []
    monkeypatch.setattr(
        permissions,
        "get_authorized_team_ids",
        lambda real_user, team, include_children=False: team_calls.append((real_user, team, include_children)) or [3],
    )
    rule_calls = []
    monkeypatch.setattr(permissions, "get_permission_rules", lambda **kwargs: rule_calls.append(kwargs) or {"team": [3]})
    expected = {3: {"permission_instances_map": {}, "inst_names": []}}
    monkeypatch.setattr(
        permissions.CmdbRulesFormatUtil,
        "build_permission_rule_map",
        lambda **kwargs: expected if kwargs == {"user_teams": [3], "permission_rules": {"team": [3]}, "fallback_team_id": 1} else pytest.fail("wrong rules"),
    )

    result = permissions.build_permission_map({"user": "alice", "domain": "example.com", "team": "1", "include_children": True}, model_id="host")

    assert result is expected
    assert lookups == [{"username": "alice", "domain": "example.com"}]
    assert team_calls == [(user, 1, True)]
    assert rule_calls == [
        {
            "user": permissions.normalize_permission_user("alice", "example.com"),
            "current_team": 1,
            "app_name": "cmdb",
            "permission_key": "instances.host",
            "include_children": True,
        }
    ]


def test_unverified_user_and_empty_authorized_teams_fail_closed(monkeypatch):
    user = SimpleNamespace(username="alice", group_list=[], role_list=[])
    found = [None, user]
    monkeypatch.setattr(permissions.User.objects, "filter", lambda **kwargs: SimpleNamespace(first=lambda: found.pop(0)))
    monkeypatch.setattr(permissions, "get_authorized_team_ids", lambda *args, **kwargs: [])
    monkeypatch.setattr(permissions, "get_permission_rules", lambda **kwargs: pytest.fail("unexpected rule lookup"))
    context = {"user": "alice", "team": 1}
    assert permissions.build_permission_map(context) is None
    assert permissions.build_permission_map(context) is None


@pytest.mark.parametrize("role_name,expected", [("admin", [1, 2]), ("auditor", [])])
def test_only_admin_role_expands_to_requested_team(monkeypatch, role_name, expected):
    user = SimpleNamespace(group_list=[], role_list=[7])
    role = SimpleNamespace(app="", name=role_name)
    monkeypatch.setattr(permissions.Role.objects, "filter", lambda **kwargs: SimpleNamespace(only=lambda *fields: [role]))
    monkeypatch.setattr(permissions.GroupUtils, "get_group_with_descendants", lambda team: [team, 2])
    monkeypatch.setattr(permissions.GroupUtils, "get_user_authorized_child_groups", lambda **kwargs: [])
    assert permissions.get_authorized_team_ids(user, 1, include_children=True) == expected
