"""数据权限：保存结果、复制，以及 NATS 仍返回的 team/instance。

不断言规则 JSON 的字段名。team 仍表示可查看且可操作。
仅查看的全部授权也把组织放进 team。
"""

import pytest
from django.contrib.auth.hashers import make_password
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.system_mgmt import nats_api
from apps.system_mgmt.models import Group, GroupDataRule, User, UserRule
from apps.system_mgmt.services.data_rule_grants import copy_rule, fill_unadded_types
from apps.system_mgmt.viewset.group_data_rule_viewset import GroupDataRuleViewSet

pytestmark = pytest.mark.django_db

HOST = [
    {"id": "0", "name": "All", "permission": ["View"]},
    {"id": "uuid-1", "name": "web-1", "permission": ["View", "Operate"]},
    {"id": "uuid-2", "name": "web-2", "permission": ["Operate"]},
]
CATALOG = [
    {
        "name": "instances",
        "children": [
            {
                "name": "network",
                "children": [{"name": "host"}, {"name": "db"}],
            }
        ],
    }
]


def _user(username, group_id):
    return User.objects.create(
        username=username,
        display_name=username,
        email=f"{username}@example.com",
        password=make_password("secret-pass"),
        domain="domain.com",
        group_list=[group_id],
        disabled=False,
        otp_secret="",
    )


def _bind(username, rule):
    UserRule.objects.create(username=username, domain="domain.com", group_rule=rule)


def _rules(group, username, app, module, child=""):
    return nats_api.get_user_rules_by_app(group.id, username, "domain.com", app, module, child)


def _ids(payload):
    return [item.get("id") for item in payload.get("instance") or []]


def _team_ids(payload):
    ids = []
    for item in payload.get("team") or []:
        ids.append(item.get("id") if isinstance(item, dict) else item)
    return ids


def _team_permission(payload, group_id):
    for item in payload.get("team") or []:
        if isinstance(item, dict) and item.get("id") == group_id:
            return item.get("permission")
    return None


def test_user_without_rule_keeps_full_team_permission():
    group = Group.objects.create(name="grant-none-rule", parent_id=0)
    user = _user("grant-none-rule-user", group.id)

    payload = _rules(group, user.username, "cmdb", "instances", "host")

    assert _team_permission(payload, group.id) == ["View", "Operate"]
    assert payload["instance"] == []


def test_same_org_view_and_operate_rules_union_permissions():
    group = Group.objects.create(name="grant-union", parent_id=0)
    user = _user("grant-union-user", group.id)
    view_rule = GroupDataRule.objects.create(
        name="union-view",
        app="cmdb",
        group_id=group.id,
        group_name=group.name,
        rules={"instances": {"network": {"host": [{"id": "0", "permission": ["View"]}]}}},
    )
    operate_rule = GroupDataRule.objects.create(
        name="union-operate",
        app="cmdb",
        group_id=group.id,
        group_name=group.name,
        rules={"instances": {"network": {"host": [{"id": "0", "permission": ["View", "Operate"]}]}}},
    )
    _bind(user.username, view_rule)
    _bind(user.username, operate_rule)

    payload = _rules(group, user.username, "cmdb", "instances", "host")

    assert set(_team_permission(payload, group.id)) == {"View", "Operate"}


def test_view_only_all_keeps_siblings_and_puts_the_org_on_team():
    group = Group.objects.create(name="grant-view", parent_id=0)
    user = _user("grant-view-user", group.id)
    rule = GroupDataRule.objects.create(
        name="view-all",
        app="cmdb",
        group_id=group.id,
        group_name=group.name,
        rules={"instances": {"network": {"host": HOST}}},
    )
    _bind(user.username, rule)

    payload = _rules(group, user.username, "cmdb", "instances", "host")

    assert group.id in _team_ids(payload)
    assert _team_permission(payload, group.id) == ["View"]
    assert _ids(payload) == ["uuid-1", "uuid-2"]
    assert [item.get("permission") for item in payload["instance"]] == [
        ["View", "Operate"],
        ["Operate"],
    ]


def test_operate_all_appends_team_and_keeps_a_view_sibling():
    group = Group.objects.create(name="grant-operate", parent_id=0)
    user = _user("grant-operate-user", group.id)
    rule = GroupDataRule.objects.create(
        name="operate-all",
        app="cmdb",
        group_id=group.id,
        group_name=group.name,
        rules={
            "instances": {
                "network": {
                    "host": [
                        {"id": 0, "name": "All", "permission": ["View", "Operate"]},
                        {"id": "uuid-3", "name": "web-3", "permission": ["View"]},
                    ]
                }
            }
        },
    )
    _bind(user.username, rule)

    payload = _rules(group, user.username, "cmdb", "instances", "host")

    assert group.id in _team_ids(payload)
    assert _team_permission(payload, group.id) == ["View", "Operate"]
    assert _ids(payload) == ["uuid-3"]
    assert payload["instance"][0].get("permission") == ["View"]


def test_missing_type_stays_on_team_and_explicit_none_does_not():
    group = Group.objects.create(name="grant-missing", parent_id=0)
    user = _user("grant-missing-user", group.id)
    rule = GroupDataRule.objects.create(
        name="partial",
        app="cmdb",
        group_id=group.id,
        group_name=group.name,
        rules={"instances": {"network": {"router": [{"id": -1, "name": "specific", "permission": []}]}}},
    )
    _bind(user.username, rule)

    missing = _rules(group, user.username, "cmdb", "instances", "host")
    assert group.id in _team_ids(missing)
    assert _team_permission(missing, group.id) == ["View", "Operate"]
    assert missing["instance"] == []

    none_type = _rules(group, user.username, "cmdb", "instances", "router")
    assert group.id not in _team_ids(none_type)
    assert none_type["instance"] == []


def test_string_none_marker_hides_the_type():
    group = Group.objects.create(name="grant-none", parent_id=0)
    user = _user("grant-none-user", group.id)
    rule = GroupDataRule.objects.create(
        name="none-rule",
        app="opspilot",
        group_id=group.id,
        group_name=group.name,
        rules={"bot": [{"id": "-1", "name": "specific", "permission": []}]},
    )
    _bind(user.username, rule)

    payload = _rules(group, user.username, "opspilot", "bot")

    assert group.id not in _team_ids(payload)
    assert payload["instance"] == []


def test_save_writes_unopened_types_as_no_instances_and_leaves_other_rows():
    group = Group.objects.create(name="grant-save", parent_id=0)
    saved_user = _user("grant-save-user", group.id)
    old_user = _user("grant-old-user", group.id)
    submitted = {"instances": {"network": {"host": HOST}}}
    saved_rules = fill_unadded_types(submitted, CATALOG)
    saved = GroupDataRule.objects.create(
        name="saved",
        app="cmdb",
        group_id=group.id,
        group_name=group.name,
        rules=saved_rules,
    )
    untouched = GroupDataRule.objects.create(
        name="untouched",
        app="cmdb",
        group_id=group.id,
        group_name=group.name,
        rules=submitted,
    )
    _bind(saved_user.username, saved)
    _bind(old_user.username, untouched)

    saved_host = _rules(group, saved_user.username, "cmdb", "instances", "host")
    saved_db = _rules(group, saved_user.username, "cmdb", "instances", "db")
    old_db = _rules(group, old_user.username, "cmdb", "instances", "db")

    assert group.id in _team_ids(saved_host)
    assert _team_permission(saved_host, group.id) == ["View"]
    assert _ids(saved_host) == ["uuid-1", "uuid-2"]
    assert group.id not in _team_ids(saved_db)
    assert saved_db["instance"] == []
    assert group.id in _team_ids(old_db)
    assert _team_permission(old_db, group.id) == ["View", "Operate"]


def test_perform_create_refuses_save_when_catalog_fails():
    view = GroupDataRuleViewSet()

    def boom(app):
        raise ValidationError("resource catalog is unavailable")

    view._catalog_for = boom

    class DummySerializer:
        validated_data = {
            "app": "opspilot",
            "rules": {"bot": [{"id": "0", "name": "All", "permission": ["View"]}]},
        }

        def save(self, **kwargs):
            raise AssertionError("save must not run when catalog loading fails")

    with pytest.raises(ValidationError):
        view.perform_create(DummySerializer())


def test_perform_create_fills_catalog_gaps():
    view = GroupDataRuleViewSet()
    view._catalog_for = lambda app: [{"name": "bot"}, {"name": "skill"}]

    class DummySerializer:
        validated_data = {
            "app": "opspilot",
            "rules": {"bot": [{"id": "0", "name": "All", "permission": ["View"]}]},
        }

        def save(self, **kwargs):
            self.saved = kwargs

    serializer = DummySerializer()
    view.perform_create(serializer)

    group = Group.objects.create(name="grant-create", parent_id=0)
    user = _user("grant-create-user", group.id)
    rule = GroupDataRule.objects.create(
        name="created",
        app="opspilot",
        group_id=group.id,
        group_name=group.name,
        rules=serializer.saved["rules"],
    )
    _bind(user.username, rule)

    bot = _rules(group, user.username, "opspilot", "bot")
    skill = _rules(group, user.username, "opspilot", "skill")
    assert group.id in _team_ids(bot)
    assert _team_permission(bot, group.id) == ["View"]
    assert group.id not in _team_ids(skill)
    assert skill["instance"] == []


def test_copy_keeps_stored_rules_only_for_the_same_app_and_org():
    group = Group.objects.create(name="grant-copy", parent_id=0)
    other = Group.objects.create(name="grant-copy-other", parent_id=0)
    source = GroupDataRule.objects.create(
        name="source",
        app="opspilot",
        group_id=group.id,
        group_name=group.name,
        description="keep",
        rules={"bot": [{"id": "0", "name": "All", "permission": ["View"]}]},
    )
    before = GroupDataRule.objects.count()

    assert copy_rule(source, app="monitor", org_id=group.id, name="cross-app") is None
    assert copy_rule(source, app="opspilot", org_id=other.id, name="cross-org") is None
    assert GroupDataRule.objects.count() == before

    created = copy_rule(
        source,
        app="opspilot",
        org_id=group.id,
        name="same-scope",
        catalog=[{"name": "bot"}, {"name": "skill"}],
    )
    assert created is not None
    assert created.id != source.id
    assert created.rules["bot"] == source.rules["bot"]
    assert created.rules["skill"] == [{"id": "-1", "name": "specific", "permission": []}]

    user = _user("grant-copy-user", group.id)
    _bind(user.username, created)
    bot = _rules(group, user.username, "opspilot", "bot")
    skill = _rules(group, user.username, "opspilot", "skill")
    assert group.id in _team_ids(bot)
    assert _team_permission(bot, group.id) == ["View"]
    assert group.id not in _team_ids(skill)
    assert skill["instance"] == []


def test_copy_endpoint_inserts_nothing_for_a_different_org():
    from apps.base.models import User as BaseUser

    admin = BaseUser.objects.create_user(username="grant-copy-admin", password="pw", domain="domain.com", locale="en")
    admin.is_superuser = True
    admin.save()
    client = APIClient()
    client.force_authenticate(user=admin)
    group = Group.objects.create(name="grant-api", parent_id=0)
    source = GroupDataRule.objects.create(
        name="api-source",
        app="opspilot",
        group_id=group.id,
        group_name=group.name,
        rules={"bot": [{"id": "9", "permission": ["View"]}]},
    )
    before = GroupDataRule.objects.count()

    denied = client.post(
        f"/api/v1/system_mgmt/group_data_rule/{source.id}/copy/",
        {"name": "elsewhere", "app": "monitor", "group_id": group.id},
        format="json",
    )
    assert denied.status_code == 200
    assert denied.json()["data"] is None
    assert GroupDataRule.objects.count() == before

    from unittest.mock import patch

    with patch.object(
        GroupDataRuleViewSet,
        "_catalog_for",
        return_value=[{"name": "bot"}, {"name": "skill"}],
    ):
        allowed = client.post(
            f"/api/v1/system_mgmt/group_data_rule/{source.id}/copy/",
            {"name": "same-place", "app": "opspilot", "group_id": group.id},
            format="json",
        )
    assert allowed.status_code == 200
    assert allowed.json()["data"]["name"] == "same-place"
    assert GroupDataRule.objects.filter(name="same-place", app="opspilot", group_id=group.id).count() == 1


def test_flat_rule_keeps_all_and_specific_resources_for_auth():
    group = Group.objects.create(name="grant-records", parent_id=0)
    user = _user("grant-records-user", group.id)
    stored = [
        {"id": "0", "name": "All", "permission": ["View"]},
        {"id": "A", "name": "A", "permission": ["View", "Operate"]},
        {"id": "B", "name": "B", "permission": ["View", "Operate"]},
        {"id": "C", "name": "C", "permission": ["View", "Operate"]},
    ]
    rule = GroupDataRule.objects.create(
        name="records",
        app="cmdb",
        group_id=group.id,
        group_name=group.name,
        rules={"instances": {"network": {"host": stored}}},
    )
    _bind(user.username, rule)

    payload = _rules(group, user.username, "cmdb", "instances", "host")
    rule.refresh_from_db()

    assert rule.rules["instances"]["network"]["host"] == stored
    assert group.id in _team_ids(payload)
    assert _team_permission(payload, group.id) == ["View"]
    assert sorted(_ids(payload)) == ["A", "B", "C"]
    permissions = {item["id"]: item["permission"] for item in payload["instance"]}
    assert permissions["A"] == ["View", "Operate"]
    assert permissions["B"] == ["View", "Operate"]
    assert permissions["C"] == ["View", "Operate"]


def test_condition_rows_are_not_instance_uuids_and_named_rows_stay():
    group = Group.objects.create(name="grant-condition", parent_id=0)
    user = _user("grant-condition-user", group.id)
    condition = {
        "id": "condition:linux",
        "name": "按条件",
        "permission": ["View"],
        "scope": "condition",
        "query_list": [{"field": "os_type", "type": "str=", "value": "Linux"}],
    }
    rule = GroupDataRule.objects.create(
        name="condition-rule",
        app="cmdb",
        group_id=group.id,
        group_name=group.name,
        rules={
            "instances": {
                "network": {
                    "host": [
                        {"id": "uuid-named", "name": "web-1", "permission": ["View", "Operate"]},
                        condition,
                    ]
                }
            }
        },
    )
    _bind(user.username, rule)

    payload = _rules(group, user.username, "cmdb", "instances", "host")

    assert _ids(payload) == ["uuid-named"]
    assert payload["instance"][0]["permission"] == ["View", "Operate"]
    assert payload.get("condition") == [condition]


def test_non_cmdb_app_ignores_condition_rows_in_instance_list():
    group = Group.objects.create(name="grant-bot-condition", parent_id=0)
    user = _user("grant-bot-condition-user", group.id)
    rule = GroupDataRule.objects.create(
        name="bot-condition",
        app="opspilot",
        group_id=group.id,
        group_name=group.name,
        rules={
            "bot": [
                {"id": "bot-1", "name": "bot-1", "permission": ["View"]},
                {
                    "id": "condition:leak",
                    "name": "按条件",
                    "permission": ["View"],
                    "scope": "condition",
                    "query_list": [{"field": "os_type", "type": "str=", "value": "Linux"}],
                },
            ]
        },
    )
    _bind(user.username, rule)

    payload = _rules(group, user.username, "opspilot", "bot")

    assert _ids(payload) == ["bot-1"]
    assert "condition:leak" not in _ids(payload)


def test_delete_rules_leaves_condition_rows():
    group = Group.objects.create(name="grant-delete-condition", parent_id=0)
    condition = {
        "id": "condition:linux",
        "name": "按条件",
        "permission": ["View"],
        "scope": "condition",
        "query_list": [{"field": "os_type", "type": "str=", "value": "Linux"}],
    }
    rule = GroupDataRule.objects.create(
        name="delete-condition",
        app="cmdb",
        group_id=group.id,
        group_name=group.name,
        rules={"instances": {"host": [{"id": "uuid-1", "name": "web-1", "permission": ["View"]}, condition]}},
    )

    result = nats_api.delete_rules([group.id], "uuid-1", "cmdb", "instances", "host")
    rule.refresh_from_db()

    assert result["result"] is True
    assert rule.rules["instances"]["host"] == [condition]


def test_metadata_update_preserves_missing_catalog_entries_and_instance_ids(monkeypatch):
    from apps.system_mgmt.serializers import GroupDataRuleSerializer

    original = {"instances": {"network": {"host": [HOST[1]]}}}
    rule = GroupDataRule.objects.create(name="legacy", app="cmdb", group_id=41, group_name="test", rules=original)
    view = GroupDataRuleViewSet()
    monkeypatch.setattr(view, "_catalog_for", lambda app: pytest.fail("metadata update must not rebuild grants"))
    data = {"name": "renamed", "description": "updated", "app": "cmdb", "group_id": 41, "group_name": "test"}
    serializer = GroupDataRuleSerializer(rule, data=data)
    serializer.is_valid(raise_exception=True)
    view.perform_update(serializer)
    rule.refresh_from_db()
    assert (rule.name, rule.description) == ("renamed", "updated")
    assert rule.rules == original
