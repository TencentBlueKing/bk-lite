"""资产实例数量按数据权限过滤。

对照 specs/changes/cmdb-asset-instance-count-permission/spec.md。
不断言内部辅助函数名。计数、列表总数和统计入口必须看到同一授权范围。
本文件不复用 test_instance_views 里把权限映射一律放行的 mock。
"""

import json

import pytest
from django.contrib.auth.hashers import make_password
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.base.models import User as AuthUser
from apps.cmdb.nats import nats as N
from apps.cmdb.views.instance import InstanceViewSet
from apps.system_mgmt.models import Group, GroupDataRule, User, UserRule
from apps.system_mgmt.nats.permissions import get_user_rules_by_app, get_user_rules_by_module

pytestmark = pytest.mark.django_db

HOST_A = "11111111-1111-4111-8111-111111111111"
HOST_B = "22222222-2222-4222-8222-222222222222"
HOST_C = "33333333-3333-4333-8333-333333333333"
HOST_D = "44444444-4444-4444-8444-444444444444"
HOST_E = "55555555-5555-4555-8555-555555555555"
HOST_F = "66666666-6666-4666-8666-666666666666"
HOST_G = "77777777-7777-4777-8777-777777777777"
HOST_LINUX_1 = "88888888-8888-4888-8888-888888888888"
HOST_LINUX_2 = "99999999-9999-4999-8999-999999999999"
HOST_WIN = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
HOST_OTHER = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
MYSQL_1 = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
SWITCH_1 = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"

NONE_LEAF = [{"id": "-1", "name": "specific", "permission": []}]
ALL_LEAF = [{"id": "0", "name": "All", "permission": ["View"]}]


def _named(*uuids):
    return [{"id": uuid, "name": uuid, "permission": ["View"]} for uuid in uuids]


def _condition_linux():
    return {
        "id": "condition:linux",
        "name": "按条件",
        "permission": ["View"],
        "scope": "condition",
        "query_list": [{"field": "os_type", "type": "str=", "value": "Linux"}],
    }


class _PermissionGraph:
    def __init__(self, instances):
        self.instances = list(instances)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def query_entity(self, label=None, params=None, page=None, format_permission_dict=None, **kwargs):
        rows = self._filter(
            params or [],
            format_permission_dict or {},
            format_permission_by_model=kwargs.get("format_permission_by_model"),
            fallback_format_permission_dict=kwargs.get("fallback_format_permission_dict"),
        )
        if page:
            start = int(page.get("skip") or 0)
            limit = int(page.get("limit") or len(rows))
            return rows[start : start + limit], len(rows)
        return rows, len(rows)

    def entity_count(
        self,
        label=None,
        group_by_attr="model_id",
        params=None,
        format_permission_dict=None,
        format_permission_by_model=None,
        fallback_format_permission_dict=None,
        **kwargs,
    ):
        counts = {}
        for row in self._filter(
            params or [],
            format_permission_dict or {},
            format_permission_by_model=format_permission_by_model,
            fallback_format_permission_dict=fallback_format_permission_dict,
        ):
            key = row.get(group_by_attr)
            counts[key] = counts.get(key, 0) + 1
        return counts

    def _filter(self, params, format_permission_dict, format_permission_by_model=None, fallback_format_permission_dict=None):
        rows = [row for row in self.instances if self._match_params(row, params)]
        permitted = []
        for row in rows:
            row_permission = format_permission_dict
            if format_permission_by_model is not None:
                model_id = str(row.get("model_id") or "")
                if model_id in format_permission_by_model:
                    row_permission = format_permission_by_model[model_id]
                else:
                    row_permission = fallback_format_permission_dict or {}
            if not row_permission or self._allowed(row, row_permission):
                permitted.append(row)
        return permitted

    def _allowed(self, row, format_permission_dict):
        org_ids = {int(item) for item in (row.get("organization") or [])}
        for organization_id, clauses in format_permission_dict.items():
            if int(organization_id) not in org_ids:
                continue
            if not clauses:
                return True
            if any(self._match_clause(row, clause) for clause in clauses):
                return True
        return False

    def _match_params(self, row, params):
        return all(self._match_clause(row, item) for item in params or [])

    def _match_clause(self, row, clause):
        if not isinstance(clause, dict):
            return False
        if clause.get("type") == "group":
            items = clause.get("query_list") or []
            if str(clause.get("op") or "AND").upper() == "OR":
                return any(self._match_clause(row, item) for item in items)
            return all(self._match_clause(row, item) for item in items)
        field = clause.get("field")
        expected = clause.get("value")
        actual = row.get(field)
        query_type = clause.get("type")
        if query_type == "str[]":
            return actual in set(expected or [])
        if query_type in {"str=", "bool"}:
            return actual == expected
        if query_type == "list[]":
            actual_list = actual if isinstance(actual, list) else [actual]
            return bool(set(actual_list) & set(expected or []))
        return actual == expected


def _instances(org_id, other_org_id, creator):
    def host(uuid, name, os_type, organization, owner="admin"):
        return {
            "inst_uuid": uuid,
            "inst_name": name,
            "model_id": "host",
            "os_type": os_type,
            "organization": [organization],
            "_creator": owner,
        }

    return [
        host(HOST_A, "host-a", "Windows", org_id),
        host(HOST_B, "host-b", "Windows", org_id),
        host(HOST_C, "host-c", "Windows", org_id),
        host(HOST_D, "host-d", "Windows", org_id),
        host(HOST_E, "host-e", "Windows", org_id),
        host(HOST_F, "host-f", "Windows", org_id),
        host(HOST_G, "host-g", "Windows", org_id, owner=creator),
        host(HOST_LINUX_1, "host-linux-1", "Linux", org_id),
        host(HOST_LINUX_2, "host-linux-2", "Linux", org_id),
        host(HOST_WIN, "host-win", "Windows", org_id),
        host(HOST_OTHER, "host-other", "Windows", other_org_id),
        {
            "inst_uuid": MYSQL_1,
            "inst_name": "mysql-1",
            "model_id": "mysql",
            "organization": [org_id],
            "_creator": "admin",
        },
        {
            "inst_uuid": SWITCH_1,
            "inst_name": "switch-1",
            "model_id": "switch",
            "organization": [org_id],
            "_creator": "admin",
        },
    ]


@pytest.fixture
def orgs():
    current = Group.objects.create(name="count-perm-org", parent_id=0)
    other = Group.objects.create(name="count-perm-other", parent_id=0)
    return current, other


@pytest.fixture
def graph(monkeypatch, orgs):
    current, other = orgs
    fake = _PermissionGraph(_instances(current.id, other.id, "u1-named"))
    monkeypatch.setattr("apps.cmdb.services.instance.GraphClient", lambda *a, **k: fake)
    monkeypatch.setattr(
        "apps.cmdb.views.instance.ModelManage.search_model_info",
        lambda model_id: {"model_id": model_id, "model_name": model_id, "is_visible": True},
    )
    monkeypatch.setattr("apps.cmdb.views.instance.ModelManage.search_model_attr", lambda model_id: [])
    return fake


def _set_creator(graph, username):
    for row in graph.instances:
        if row.get("inst_uuid") == HOST_G:
            row["_creator"] = username


def _auth_user(username, group, *, superuser=False, permissions=None, roles=None):
    user = AuthUser.objects.create_user(
        username=username,
        password="testpass123",
        domain="domain.com",
        group_list=[{"id": group.id, "name": group.name}],
        roles=list(roles or []),
    )
    user.is_superuser = superuser
    user.permission = {"cmdb": set(permissions or {"asset_info-View"})}
    user.save()
    return user


def _profile(username, group):
    return User.objects.create(
        username=username,
        display_name=username,
        email=f"{username}@example.com",
        password=make_password("secret-pass"),
        domain="domain.com",
        group_list=[group.id],
        disabled=False,
        otp_secret="",
    )


def _bind_rule(username, group, name, host_leaf, mysql_leaf=None, switch_leaf=None):
    rule = GroupDataRule.objects.create(
        name=name,
        app="cmdb",
        group_id=group.id,
        group_name=group.name,
        rules={
            "instances": {
                "host_manage": {"host": host_leaf},
                "database": {"mysql": mysql_leaf if mysql_leaf is not None else NONE_LEAF},
                "network_device": {"switch": switch_leaf if switch_leaf is not None else NONE_LEAF},
            }
        },
    )
    UserRule.objects.create(username=username, domain="domain.com", group_rule=rule)
    return rule


def _req(method, user, team, data=None):
    factory = APIRequestFactory()
    fn = getattr(factory, method)
    request = fn("/x/") if data is None else fn("/x/", data=data, format="json")
    request.COOKIES["current_team"] = str(team)
    request.COOKIES["include_children"] = "0"
    force_authenticate(request, user=user)
    return request


def _payload(response):
    if hasattr(response, "render"):
        response.render()
    return json.loads(response.content.decode())


def _count(user, team):
    response = InstanceViewSet.as_view({"get": "model_inst_count"})(_req("get", user, team))
    body = _payload(response)
    assert response.status_code == 200, body
    return body["data"]


def _list_count(user, team, model_id):
    response = InstanceViewSet.as_view({"post": "search"})(
        _req("post", user, team, {"model_id": model_id, "page": 1, "page_size": 50, "query_list": []})
    )
    body = _payload(response)
    assert response.status_code == 200, body
    return body["data"]["count"], [item["inst_uuid"] for item in body["data"]["insts"]]


def _user_info(username, team):
    return {"team": team, "user": username, "domain": "domain.com", "include_children": False}


@pytest.fixture
def named_user(orgs, graph):
    current, _other = orgs
    _profile("u1-named", current)
    user = _auth_user("u1-named", current)
    _bind_rule("u1-named", current, "u1-named-rule", _named(HOST_A, HOST_B))
    return user, current


@pytest.fixture
def condition_user(orgs, graph):
    current, _other = orgs
    _set_creator(graph, "u2-condition")
    _profile("u2-condition", current)
    user = _auth_user("u2-condition", current)
    _bind_rule("u2-condition", current, "u2-condition-rule", [_condition_linux()])
    return user, current


@pytest.fixture
def host_all_user(orgs, graph):
    current, _other = orgs
    _profile("u3-host-all", current)
    user = _auth_user("u3-host-all", current)
    _bind_rule("u3-host-all", current, "u3-host-all-rule", ALL_LEAF)
    return user, current


@pytest.fixture
def no_rule_user(orgs, graph):
    current, _other = orgs
    _profile("u4-norule", current)
    user = _auth_user("u4-norule", current)
    return user, current


@pytest.fixture
def admin_user(orgs, graph):
    current, _other = orgs
    _profile("u-admin", current)
    user = _auth_user("u-admin", current, superuser=True)
    return user, current


def test_parent_instances_module_still_reads_as_org_full_permission(named_user):
    _user, group = named_user
    payload = get_user_rules_by_app(group.id, "u1-named", "domain.com", "cmdb", "instances", "")
    assert payload["instance"] == []
    team_ids = [item.get("id") if isinstance(item, dict) else item for item in payload.get("team") or []]
    assert group.id in team_ids


def test_host_leaf_keeps_named_uuids(named_user):
    _user, group = named_user
    payload = get_user_rules_by_app(group.id, "u1-named", "domain.com", "cmdb", "instances", "host")
    assert [item["id"] for item in payload.get("instance") or []] == [HOST_A, HOST_B]
    assert payload.get("team") == []


def test_module_rules_keep_per_model_leaves(named_user):
    _user, group = named_user
    payload = get_user_rules_by_module(group.id, "u1-named", "domain.com", "cmdb", "instances")
    data = payload.get("data") or payload
    assert set((data.get("host") or {}).get("instance") and [item["id"] for item in data["host"]["instance"]] or []) == {HOST_A, HOST_B}
    mysql_leaf = data.get("mysql") or {}
    switch_leaf = data.get("switch") or {}
    assert mysql_leaf.get("instance") == []
    assert switch_leaf.get("instance") == []
    assert mysql_leaf.get("team") == []
    assert switch_leaf.get("team") == []


def test_condition_leaf_keeps_condition_rows(condition_user):
    _user, group = condition_user
    parent = get_user_rules_by_app(group.id, "u2-condition", "domain.com", "cmdb", "instances", "")
    leaf = get_user_rules_by_app(group.id, "u2-condition", "domain.com", "cmdb", "instances", "host")
    assert parent.get("condition") in (None, [])
    assert leaf.get("condition")
    assert leaf["condition"][0]["query_list"][0]["value"] == "Linux"
    assert [item.get("id") for item in leaf.get("instance") or []] == []


def test_named_grant_count_matches_list_and_hides_unauthorized_models(named_user):
    user, group = named_user
    counts = _count(user, group.id)
    host_total, host_ids = _list_count(user, group.id, "host")
    mysql_total, _ = _list_count(user, group.id, "mysql")
    switch_total, _ = _list_count(user, group.id, "switch")

    assert host_total == 3
    assert set(host_ids) == {HOST_A, HOST_B, HOST_G}
    assert counts.get("host") == host_total
    assert mysql_total == 0
    assert switch_total == 0
    assert counts.get("mysql", 0) == 0
    assert counts.get("switch", 0) == 0
    assert HOST_OTHER not in host_ids


def test_condition_grant_count_matches_current_hits_plus_creator(condition_user):
    user, group = condition_user
    counts = _count(user, group.id)
    host_total, host_ids = _list_count(user, group.id, "host")

    assert set(host_ids) == {HOST_LINUX_1, HOST_LINUX_2, HOST_G}
    assert host_total == 3
    assert counts.get("host") == host_total
    assert counts.get("mysql", 0) == 0


def test_single_model_all_grant_does_not_open_other_models(host_all_user):
    user, group = host_all_user
    counts = _count(user, group.id)
    host_total, host_ids = _list_count(user, group.id, "host")

    assert host_total == 10
    assert HOST_OTHER not in host_ids
    assert counts.get("host") == 10
    assert counts.get("mysql", 0) == 0
    assert counts.get("switch", 0) == 0


def test_user_without_rule_keeps_current_org_scope(no_rule_user):
    user, group = no_rule_user
    counts = _count(user, group.id)
    host_total, _ = _list_count(user, group.id, "host")
    assert host_total == 10
    assert counts.get("host") == 10
    assert counts.get("mysql") == 1


def test_admin_count_stays_on_current_org(admin_user):
    user, group = admin_user
    counts = _count(user, group.id)
    host_total, host_ids = _list_count(user, group.id, "host")
    assert host_total == 10
    assert HOST_OTHER not in host_ids
    assert counts.get("host") == 10
    assert counts.get("mysql") == 1


def test_named_grant_dashboard_statistics_use_filtered_counts(named_user, monkeypatch):
    user, group = named_user
    monkeypatch.setattr(
        N.ClassificationManage,
        "search_model_classification",
        lambda language=None: [{"classification_id": "host_manage", "classification_name": "主机管理"}],
    )
    monkeypatch.setattr(
        N.ModelManage,
        "search_model",
        lambda **kwargs: [
            {"model_id": "host", "model_name": "主机", "classification_id": "host_manage"},
            {"model_id": "mysql", "model_name": "MySQL", "classification_id": "database"},
        ],
    )
    monkeypatch.setattr(N, "_build_nats_model_permission_map", lambda _user_info: {group.id: {"inst_names": [], "permission_instances_map": {}}})

    stats = N.get_cmdb_statistics(user_info=_user_info(user.username, group.id))
    class_counts = N.get_classification_model_instance_counts(
        classification_id="host_manage",
        user_info=_user_info(user.username, group.id),
    )
    top = N.get_cmdb_model_instance_top(limit=5, user_info=_user_info(user.username, group.id))

    assert stats["data"]["instance_count"] == 3
    host_rows = [item for item in class_counts["data"] if item.get("label") == "主机"]
    assert host_rows and host_rows[0]["value"] == 3
    top_host = [item for item in top["data"] if item.get("model_id") == "host"]
    assert top_host
    assert top_host[0]["count"] == 3


def test_license_public_count_ignores_user_data_permission(named_user):
    _user, _group = named_user
    result = N.model_inst_count()
    assert result["data"]["host"] == 11
    assert result["data"]["mysql"] == 1


def test_failed_module_rule_read_denies_count(named_user, monkeypatch):
    user, group = named_user
    monkeypatch.setattr("apps.cmdb.utils.permission_util.get_permissions_rules", lambda **kwargs: {})
    counts = _count(user, group.id)
    host_total, host_ids = _list_count(user, group.id, "host")
    assert host_total == 3
    assert set(host_ids) == {HOST_A, HOST_B, HOST_G}
    assert counts.get("host") == 1
    assert counts.get("mysql", 0) == 0


def test_malformed_module_rule_payload_denies_count(named_user, monkeypatch):
    user, group = named_user
    monkeypatch.setattr(
        "apps.cmdb.utils.permission_util.get_permissions_rules",
        lambda **kwargs: {"result": True},
    )
    counts = _count(user, group.id)
    host_total, _ = _list_count(user, group.id, "host")
    assert host_total == 3
    assert counts.get("host", 0) == 1
    assert counts.get("mysql", 0) == 0


def test_module_auditor_count_stays_on_current_org(orgs, graph):
    current, _other = orgs
    _profile("u-auditor", current)
    user = _auth_user("u-auditor", current, roles=["cmdb--module_auditor"])
    _bind_rule("u-auditor", current, "u-auditor-rule", _named(HOST_A, HOST_B))
    counts = _count(user, current.id)
    host_total, host_ids = _list_count(user, current.id, "host")
    assert host_total == 10
    assert HOST_OTHER not in host_ids
    assert counts.get("host") == 10
    assert counts.get("mysql") == 1

    from apps.cmdb.services.context_permission import build_instance_count_permission
    from apps.cmdb.services.instance import InstanceManage

    count_permission = build_instance_count_permission(_user_info(user.username, current.id))
    nats_counts = InstanceManage.model_inst_count(
        permissions_map=count_permission.permissions_map,
        creator=user.username,
        permission_by_model=count_permission.permission_by_model,
        fallback_permissions_map=count_permission.fallback_permissions_map,
    )
    assert count_permission.permission_by_model is None
    assert nats_counts.get("host") == 10
    assert nats_counts.get("mysql") == 1
