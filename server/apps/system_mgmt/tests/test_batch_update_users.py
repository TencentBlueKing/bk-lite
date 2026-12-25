"""用户批量追加组织、角色和实例规则。"""

import json
import types

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.base.tests.factories import UserFactory
from apps.system_mgmt.models import Group, GroupDataRule, IntegrationInstance, Role, User, UserRule, UserSyncSource
from apps.system_mgmt.services.platform_roles import ensure_platform_auditor_role
from apps.system_mgmt.viewset.user_viewset import UserViewSet

pytestmark = pytest.mark.django_db
factory = APIRequestFactory()


def _body(resp):
    return json.loads(resp.content)


def _super_actor():
    user = UserFactory(domain="domain.com", is_superuser=True)
    user.group_list = [{"id": 1}]
    user.locale = "zh-Hans"
    return user


def _scoped_actor(group_ids, permissions=None):
    actor = types.SimpleNamespace(
        username="batch-operator",
        domain="domain.com",
        locale="zh-Hans",
        is_authenticated=True,
        is_superuser=False,
        is_auditor=False,
        permission={"system-manager": set({"user_group-Edit User"} if permissions is None else permissions)},
        group_list=[{"id": group_id} for group_id in group_ids],
        roles=(),
    )
    return actor


def _req(actor, data):
    request = factory.post("/x/", data=data, format="json")
    force_authenticate(request, user=actor)
    return UserViewSet.as_view({"post": "batch_update_users"})(request)


def _local_group(name):
    return Group.objects.create(name=name, parent_id=0, is_virtual=False)


def _local_user(username, groups, roles=None):
    return User.objects.create(
        username=username,
        display_name=username,
        email=f"{username}@example.com",
        password="x",
        domain="domain.com",
        group_list=list(groups),
        role_list=list(roles or []),
    )


def _rule(name, group, app="cmdb"):
    return GroupDataRule.objects.create(name=name, group_id=group.id, group_name=group.name, app=app, rules={})


def _assign_rule(user, rule):
    UserRule.objects.create(username=user.username, domain=user.domain, group_rule=rule)


def _rule_ids(user):
    return set(UserRule.objects.filter(username=user.username, domain=user.domain).values_list("group_rule_id", flat=True))


def _sync_source(suffix):
    instance = IntegrationInstance.objects.create(
        name=f"batch-sync-instance-{suffix}",
        provider_key="feishu",
        enabled=True,
        status="ready",
        capability_status={"user_sync": "ready"},
        config={},
    )
    return UserSyncSource.objects.create(
        name=f"batch-sync-source-{suffix}",
        integration_instance=instance,
        root_group_name=f"同步根-{suffix}",
        business_config={"root_department_id": "0"},
        field_mapping={"username": "user_id"},
    )


@pytest.fixture(autouse=True)
def _patch_externals(monkeypatch):
    monkeypatch.setattr("apps.system_mgmt.services.user_batch_update.log_operation", lambda *a, **k: None)
    monkeypatch.setattr("apps.system_mgmt.services.user_batch_update.clear_user_permission_cache", lambda *a, **k: None)
    Role.objects.get_or_create(name="admin", app="")
    ensure_platform_auditor_role()


def test_append_orgs_roles_rules_keeps_original_config():
    org_b = _local_group("batch-org-b")
    org_a = _local_group("batch-org-a")
    role_old = Role.objects.create(name="batch-role-old", app="cmdb")
    role_new = Role.objects.create(name="batch-role-new", app="cmdb")
    rule_old = _rule("batch-rule-old", org_b)
    rule_new = _rule("batch-rule-new", org_a)
    user = _local_user("batch-keep", [org_b.id], [role_old.id])
    _assign_rule(user, rule_old)

    resp = _req(
        _super_actor(),
        {"user_ids": [user.id], "group_ids": [org_a.id], "role_ids": [role_new.id], "rule_ids": [rule_new.id]},
    )
    body = _body(resp)
    user.refresh_from_db()

    assert resp.status_code == 200
    assert body["result"] is True
    assert body["data"]["success_ids"] == [user.id]
    assert set(user.group_list) == {org_a.id, org_b.id}
    assert set(user.role_list) == {role_old.id, role_new.id}
    assert _rule_ids(user) == {rule_old.id, rule_new.id}


def test_same_grant_skips_existing_rule():
    org_a = _local_group("batch-same-org")
    rule = _rule("batch-same-rule", org_a)
    user = _local_user("batch-same", [org_a.id])
    _assign_rule(user, rule)

    resp = _req(_super_actor(), {"user_ids": [user.id], "group_ids": [org_a.id], "rule_ids": [rule.id]})
    user.refresh_from_db()

    assert _body(resp)["data"]["success_ids"] == [user.id]
    assert list(UserRule.objects.filter(username=user.username, group_rule=rule))
    assert UserRule.objects.filter(username=user.username).count() == 1
    assert user.group_list == [org_a.id]


def test_new_org_rule_does_not_conflict_with_old_org_rule():
    org_b = _local_group("batch-old-org")
    org_a = _local_group("batch-new-org")
    rule_b = _rule("batch-old-rule", org_b, app="cmdb")
    rule_a = _rule("batch-new-rule", org_a, app="cmdb")
    user = _local_user("batch-cross-org", [org_b.id])
    _assign_rule(user, rule_b)

    resp = _req(_super_actor(), {"user_ids": [user.id], "group_ids": [org_a.id], "rule_ids": [rule_a.id]})
    body = _body(resp)
    user.refresh_from_db()

    assert body["data"]["overwrite_required"] is False
    assert body["data"]["success_ids"] == [user.id]
    assert _rule_ids(user) == {rule_a.id, rule_b.id}


def test_conflict_without_overwrite_writes_nothing_for_remaining_users():
    org_a = _local_group("batch-conflict-org")
    rule_old = _rule("batch-conflict-old", org_a)
    rule_new = _rule("batch-conflict-new", org_a)
    conflict_user = _local_user("batch-conflict-user", [org_a.id])
    ready_user = _local_user("batch-ready-user", [org_a.id])
    _assign_rule(conflict_user, rule_old)

    resp = _req(
        _super_actor(),
        {"user_ids": [conflict_user.id, ready_user.id], "rule_ids": [rule_new.id], "overwrite_conflicts": False},
    )
    body = _body(resp)
    conflict_user.refresh_from_db()
    ready_user.refresh_from_db()

    assert body["data"]["overwrite_required"] is True
    assert body["data"]["success_ids"] == []
    assert body["data"]["pending_user_ids"] == [conflict_user.id, ready_user.id]
    assert body["data"]["conflicts"][0]["user_id"] == conflict_user.id
    assert body["data"]["conflicts"][0]["current_rule_id"] == rule_old.id
    assert body["data"]["conflicts"][0]["submitted_rule_id"] == rule_new.id
    assert _rule_ids(conflict_user) == {rule_old.id}
    assert _rule_ids(ready_user) == set()


def test_overwrite_replaces_only_conflicting_rule():
    org_a = _local_group("batch-ow-org-a")
    org_b = _local_group("batch-ow-org-b")
    rule_old = _rule("batch-ow-old", org_a)
    rule_new = _rule("batch-ow-new", org_a)
    rule_b = _rule("batch-ow-b", org_b)
    user = _local_user("batch-ow-user", [org_a.id, org_b.id])
    _assign_rule(user, rule_old)
    _assign_rule(user, rule_b)

    resp = _req(
        _super_actor(),
        {"user_ids": [user.id], "rule_ids": [rule_new.id], "overwrite_conflicts": True},
    )
    user.refresh_from_db()

    assert _body(resp)["data"]["success_ids"] == [user.id]
    assert _rule_ids(user) == {rule_new.id, rule_b.id}


def test_hard_fail_skips_only_that_user():
    allowed = _local_group("batch-hard-allowed")
    other = _local_group("batch-hard-other")
    role = Role.objects.create(name="batch-hard-role", app="cmdb")
    editable = _local_user("batch-hard-ok", [allowed.id])
    outsider = _local_user("batch-hard-out", [other.id])
    actor = _scoped_actor([allowed.id])

    resp = _req(actor, {"user_ids": [editable.id, outsider.id], "role_ids": [role.id]})
    body = _body(resp)
    editable.refresh_from_db()
    outsider.refresh_from_db()

    assert body["data"]["success_ids"] == [editable.id]
    assert body["data"]["failed"] == [{"id": outsider.id, "username": outsider.username, "reason": "no_permission"}]
    assert role.id in editable.role_list
    assert outsider.role_list == []


def test_mixed_hard_fail_and_conflict_writes_remaining_only_after_overwrite():
    allowed = _local_group("batch-mix-allowed")
    other = _local_group("batch-mix-other")
    rule_old = _rule("batch-mix-old", allowed)
    rule_new = _rule("batch-mix-new", allowed)
    conflict_user = _local_user("batch-mix-conflict", [allowed.id])
    outsider = _local_user("batch-mix-out", [other.id])
    _assign_rule(conflict_user, rule_old)
    actor = _scoped_actor([allowed.id])

    first = _req(
        actor,
        {"user_ids": [outsider.id, conflict_user.id], "rule_ids": [rule_new.id], "overwrite_conflicts": False},
    )
    first_body = _body(first)
    conflict_user.refresh_from_db()

    assert first_body["data"]["overwrite_required"] is True
    assert first_body["data"]["success_ids"] == []
    assert first_body["data"]["failed"] == [{"id": outsider.id, "username": outsider.username, "reason": "no_permission"}]
    assert first_body["data"]["pending_user_ids"] == [conflict_user.id]
    assert _rule_ids(conflict_user) == {rule_old.id}

    second = _req(
        actor,
        {"user_ids": [outsider.id, conflict_user.id], "rule_ids": [rule_new.id], "overwrite_conflicts": True},
    )
    second_body = _body(second)
    conflict_user.refresh_from_db()
    outsider.refresh_from_db()

    assert second_body["data"]["success_ids"] == [conflict_user.id]
    assert second_body["data"]["failed"] == [{"id": outsider.id, "username": outsider.username, "reason": "no_permission"}]
    assert _rule_ids(conflict_user) == {rule_new.id}
    assert _rule_ids(outsider) == set()


def test_synced_user_can_append_local_org():
    source = _sync_source("append")
    synced_org = Group.objects.create(name="batch-synced-org", parent_id=0, sync_source=source)
    local_org = _local_group("batch-synced-local")
    user = User.objects.create(
        username="batch-synced-user",
        display_name="batch-synced-user",
        email="batch-synced-user@example.com",
        password="x",
        domain="domain.com",
        group_list=[synced_org.id],
        sync_source=source,
    )

    resp = _req(_super_actor(), {"user_ids": [user.id], "group_ids": [local_org.id]})
    user.refresh_from_db()

    assert _body(resp)["data"]["success_ids"] == [user.id]
    assert set(user.group_list) == {synced_org.id, local_org.id}


def test_local_user_cannot_append_synced_org():
    source = _sync_source("local-forbid")
    local_org = _local_group("batch-local-org")
    synced_org = Group.objects.create(name="batch-forbid-synced", parent_id=0, sync_source=source)
    user = _local_user("batch-local-user", [local_org.id])

    resp = _req(_super_actor(), {"user_ids": [user.id], "group_ids": [synced_org.id]})
    body = _body(resp)
    user.refresh_from_db()

    assert body["data"]["success_ids"] == []
    assert body["data"]["failed"] == [{"id": user.id, "username": user.username, "reason": "cannot_join_org"}]
    assert user.group_list == [local_org.id]


def test_unauthorized_target_user_fails():
    allowed = _local_group("batch-unauth-allowed")
    other = _local_group("batch-unauth-other")
    role = Role.objects.create(name="batch-unauth-role", app="cmdb")
    target = _local_user("batch-unauth-target", [other.id])
    actor = _scoped_actor([allowed.id])

    resp = _req(actor, {"user_ids": [target.id], "role_ids": [role.id]})
    target.refresh_from_db()

    assert _body(resp)["data"]["failed"] == [{"id": target.id, "username": target.username, "reason": "no_permission"}]
    assert target.role_list == []


def test_identity_fields_rejected_and_identity_unchanged():
    org = _local_group("batch-identity-org")
    admin_role = Role.objects.get(name="admin", app="")
    user = _local_user("batch-identity-user", [org.id], [admin_role.id])
    user_role_list = list(user.role_list)

    rejected = _req(_super_actor(), {"user_ids": [user.id], "group_ids": [org.id], "is_superuser": True})
    user.refresh_from_db()
    assert rejected.status_code == 400
    assert user.role_list == user_role_list

    role_rejected = _req(_super_actor(), {"user_ids": [user.id], "role_ids": [admin_role.id]})
    user.refresh_from_db()
    assert role_rejected.status_code == 400
    assert user.role_list == user_role_list


def test_leftover_rule_after_leaving_org_counts_as_conflict():
    org_a = _local_group("batch-left-a")
    org_b = _local_group("batch-left-b")
    leftover = _rule("batch-left-old", org_a)
    submitted = _rule("batch-left-new", org_a)
    user = _local_user("batch-left-user", [org_b.id])
    _assign_rule(user, leftover)

    resp = _req(_super_actor(), {"user_ids": [user.id], "group_ids": [org_a.id], "rule_ids": [submitted.id]})
    body = _body(resp)
    user.refresh_from_db()

    assert body["data"]["overwrite_required"] is True
    assert body["data"]["conflicts"][0]["current_rule_id"] == leftover.id
    assert user.group_list == [org_b.id]
    assert _rule_ids(user) == {leftover.id}


def test_invalid_input_and_missing_permission():
    org = _local_group("batch-invalid-org")
    user = _local_user("batch-invalid-user", [org.id])
    empty = _req(_super_actor(), {"user_ids": [], "group_ids": [org.id]})
    assert empty.status_code == 400

    actor = _scoped_actor([org.id], permissions=set())
    forbidden = _req(actor, {"user_ids": [user.id], "group_ids": [org.id]})
    assert forbidden.status_code == 403


def test_batch_update_logs_bounded_summary(caplog):
    org_b = _local_group("batch-log-b")
    org_a = _local_group("batch-log-a")
    user = _local_user("batch-log-user", [org_b.id])
    with caplog.at_level("INFO", logger="system-manager"):
        resp = _req(_super_actor(), {"user_ids": [user.id], "group_ids": [org_a.id]})
    assert _body(resp)["data"]["success_ids"] == [user.id]
    records = [record for record in caplog.records if "event=batch_update_users_completed" in record.getMessage()]
    assert records
    message = records[-1].getMessage()
    assert "success=1" in message
    assert "batch-log-user" not in message
    assert str({"user_ids": [user.id]}) not in message


def test_scoped_actor_cannot_grant_rule_on_unmanaged_org():
    org_a = _local_group("batch-grant-a")
    org_b = _local_group("batch-grant-b")
    rule_b = _rule("batch-grant-b-rule", org_b)
    user = _local_user("batch-grant-user", [org_a.id, org_b.id])
    actor = _scoped_actor([org_a.id])

    resp = _req(actor, {"user_ids": [user.id], "rule_ids": [rule_b.id]})
    body = _body(resp)
    user.refresh_from_db()

    assert resp.status_code == 200
    assert body["data"]["success_ids"] == []
    assert body["data"]["failed"] == [{"id": user.id, "username": user.username, "reason": "grant_scope_insufficient"}]
    assert _rule_ids(user) == set()
    assert user.group_list == [org_a.id, org_b.id]


def test_scoped_actor_can_grant_rule_on_managed_org():
    org_a = _local_group("batch-grant-ok-a")
    org_b = _local_group("batch-grant-ok-b")
    rule_b = _rule("batch-grant-ok-b-rule", org_b)
    user = _local_user("batch-grant-ok-user", [org_a.id, org_b.id])
    actor = _scoped_actor([org_b.id])

    resp = _req(actor, {"user_ids": [user.id], "rule_ids": [rule_b.id]})
    body = _body(resp)
    user.refresh_from_db()

    assert resp.status_code == 200
    assert body["data"]["success_ids"] == [user.id]
    assert body["data"]["failed"] == []
    assert _rule_ids(user) == {rule_b.id}
