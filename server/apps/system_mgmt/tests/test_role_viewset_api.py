"""RoleViewSet 自定义 action 的 API 行为测试（经 DRF 路由，superuser 绕过权限）。

只 mock 真实外部边界（log_operation、clear_users_permission_cache、cache）；
断言真实 DB 副作用与响应结构。
"""
from unittest.mock import patch

import pytest
from rest_framework.test import APIClient

from apps.system_mgmt.models import Group, Menu, Role, User

pytestmark = pytest.mark.django_db

BASE = "/api/v1/system_mgmt/role"


@pytest.fixture
def super_client(db):
    from apps.base.models import User as BaseUser

    admin = BaseUser.objects.create_user(
        username="rvadmin",
        password="pw",
        domain="domain.com",
        locale="en",
    )
    admin.is_superuser = True
    admin.save()
    client = APIClient()
    client.force_authenticate(user=admin)
    return client


@pytest.fixture(autouse=True)
def _silence_logs():
    with patch("apps.system_mgmt.viewset.role_viewset.log_operation"), patch("apps.system_mgmt.viewset.role_viewset.clear_users_permission_cache"):
        yield


def test_search_role_list(super_client):
    Role.objects.create(name="r1", app="cmdb", description="cmdb role")
    Role.objects.create(name="r2", app="monitor")
    resp = super_client.post(f"{BASE}/search_role_list/", {"client_id": ["cmdb"]}, format="json")
    assert resp.status_code == 200
    data = resp.json()["data"]
    names = {r["name"] for r in data}
    assert names == {"r1"}
    assert data[0]["description"] == "cmdb role"


def test_search_role_list_orders_by_creation(super_client):
    early = Role.objects.create(name="zzz", app="cmdb")
    late = Role.objects.create(name="aaa", app="cmdb")
    resp = super_client.post(f"{BASE}/search_role_list/", {"client_id": ["cmdb"]}, format="json")
    assert resp.status_code == 200
    assert [row["id"] for row in resp.json()["data"]] == [early.id, late.id]


def test_search_role_list_pins_module_roles_before_creation_order(super_client):
    custom = Role.objects.create(name="admin", app="cmdb")
    module_admin = Role.objects.create(name="module_admin", app="cmdb")
    later = Role.objects.create(name="normal", app="cmdb")
    module_auditor = Role.objects.create(name="module_auditor", app="cmdb")
    resp = super_client.post(f"{BASE}/search_role_list/", {"client_id": ["cmdb"]}, format="json")
    assert resp.status_code == 200
    assert [row["name"] for row in resp.json()["data"]] == [
        "module_admin",
        "module_auditor",
        custom.name,
        later.name,
    ]
    assert [row["id"] for row in resp.json()["data"]] == [
        module_admin.id,
        module_auditor.id,
        custom.id,
        later.id,
    ]


def test_get_role_tree(super_client):
    role = Role.objects.create(name="ra", app="cmdb")
    resp = super_client.post(
        f"{BASE}/get_role_tree/",
        {"client_list": [{"id": 2, "name": "cmdb", "is_build_in": False, "display_name": "CMDB"}]},
        format="json",
    )
    assert resp.status_code == 200
    tree = resp.json()["data"]
    assert tree[0]["id"] == 2
    assert tree[0]["children"][0]["id"] == role.id
    assert any(c["name"] == "ra" for c in tree[0]["children"])
    # 应用层 display_name 透传
    assert tree[0]["display_name"] == "CMDB"


def test_get_role_tree_display_name_missing(super_client):
    """display_name 缺失时不影响原有路径，且应用层兜底为空串，角色层不携带该字段。"""
    Role.objects.create(name="rb", app="cmdb")
    resp = super_client.post(
        f"{BASE}/get_role_tree/",
        {"client_list": [{"id": 2, "name": "cmdb", "is_build_in": False}]},
        format="json",
    )
    assert resp.status_code == 200
    tree = resp.json()["data"]
    assert tree[0]["display_name"] == ""
    assert tree[0]["name"] == "cmdb"
    assert tree[0]["children"][0]["name"] == "rb"
    assert "display_name" not in tree[0]["children"][0]


def test_create_role(super_client):
    resp = super_client.post(f"{BASE}/create_role/", {"client_id": "cmdb", "name": "新角色"}, format="json")
    assert resp.status_code == 200
    assert resp.json()["result"] is True
    role = Role.objects.get(name="新角色", app="cmdb")
    assert not role.description


def test_create_role_with_description(super_client):
    resp = super_client.post(
        f"{BASE}/create_role/",
        {"client_id": "cmdb", "name": "带描述角色", "description": "用于区分相近名称"},
        format="json",
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"] is True
    assert body["data"]["description"] == "用于区分相近名称"
    role = Role.objects.get(id=body["data"]["id"])
    role.refresh_from_db()
    assert role.description == "用于区分相近名称"


def test_get_role_tree_includes_description(super_client):
    Role.objects.create(name="ra", app="cmdb", description="tree desc")
    resp = super_client.post(
        f"{BASE}/get_role_tree/",
        {"client_list": [{"id": 2, "name": "cmdb", "is_build_in": False, "display_name": "CMDB"}]},
        format="json",
    )
    assert resp.status_code == 200
    child = resp.json()["data"][0]["children"][0]
    assert child["description"] == "tree desc"
    assert "display_name" not in child


def test_update_role(super_client):
    role = Role.objects.create(name="old", app="cmdb", description="keep me")
    resp = super_client.post(f"{BASE}/update_role/", {"role_id": role.id, "role_name": "new"}, format="json")
    assert resp.status_code == 200
    role.refresh_from_db()
    assert role.name == "new"
    assert role.description == "keep me"


def test_update_role_description_keeps_menu_list(super_client):
    role = Role.objects.create(name="old", app="cmdb", description="before", menu_list=[11, 22])
    resp = super_client.post(
        f"{BASE}/update_role/",
        {"role_id": role.id, "role_name": "old", "description": "after"},
        format="json",
    )
    assert resp.status_code == 200
    role.refresh_from_db()
    assert role.description == "after"
    assert role.menu_list == [11, 22]


def test_delete_role_protected(super_client):
    resp = super_client.post(f"{BASE}/delete_role/", {"role_id": 1, "role_name": "admin"}, format="json")
    assert resp.json()["result"] is False


def test_delete_role_success(super_client):
    role = Role.objects.create(name="todelete", app="cmdb")
    resp = super_client.post(f"{BASE}/delete_role/", {"role_id": role.id, "role_name": "todelete"}, format="json")
    assert resp.json()["result"] is True
    assert not Role.objects.filter(id=role.id).exists()


def test_get_role_menus(super_client):
    m1 = Menu.objects.create(name="menu-a", display_name="A-x", order=1, app="cmdb", menu_type="t")
    role = Role.objects.create(name="withmenus", app="cmdb", menu_list=[m1.id])
    resp = super_client.get(f"{BASE}/get_role_menus/?role_id={role.id}")
    assert resp.status_code == 200
    assert "menu-a" in resp.json()["data"]


def test_get_all_menus_action(super_client):
    Menu.objects.create(name="x-view", display_name="X-查看-x", order=1, app="cmdb", menu_type="t")
    resp = super_client.get(f"{BASE}/get_all_menus/?client_id=cmdb")
    assert resp.status_code == 200
    assert isinstance(resp.json()["data"], list)


def test_add_user_and_delete_user(super_client):
    role = Role.objects.create(name="assignable", app="cmdb")
    user = User.objects.create(username="rvu", password="x", display_name="U", email="u@x.com", role_list=[])
    add = super_client.post(f"{BASE}/add_user/", {"role_id": role.id, "user_ids": [user.id]}, format="json")
    assert add.json()["result"] is True
    user.refresh_from_db()
    assert role.id in user.role_list

    rm = super_client.post(f"{BASE}/delete_user/", {"role_id": role.id, "user_ids": [user.id]}, format="json")
    assert rm.json()["result"] is True
    user.refresh_from_db()
    assert role.id not in user.role_list


def test_set_role_menus(super_client):
    m1 = Menu.objects.create(name="set-a", display_name="A-x", order=1, app="cmdb", menu_type="t")
    Menu.objects.create(name="set-b", display_name="B-x", order=2, app="cmdb", menu_type="t")
    role = Role.objects.create(name="setmenus", app="cmdb", menu_list=[])
    resp = super_client.post(f"{BASE}/set_role_menus/", {"role_id": role.id, "menus": ["set-a"]}, format="json")
    assert resp.json()["result"] is True
    role.refresh_from_db()
    assert role.menu_list == [m1.id]


def test_set_role_menus_invalidates_inherited_group_users(super_client):
    menu = Menu.objects.create(name="inherited-menu", display_name="I-x", order=1, app="cmdb", menu_type="t")
    role = Role.objects.create(name="inherited-role", app="cmdb", menu_list=[])
    parent = Group.objects.create(name="MenuParent", parent_id=0, allow_inherit_roles=True)
    parent.roles.add(role)
    child = Group.objects.create(name="MenuChild", parent_id=parent.id)
    User.objects.create(
        username="inherited-menu-user",
        password="x",
        display_name="Inherited",
        email="inherited@x.com",
        group_list=[child.id],
    )

    with patch("apps.system_mgmt.viewset.role_viewset.clear_users_permission_cache") as clear_cache:
        resp = super_client.post(
            f"{BASE}/set_role_menus/",
            {"role_id": role.id, "menus": [menu.name]},
            format="json",
        )

    assert resp.json()["result"] is True
    affected_users = clear_cache.call_args.args[0]
    assert {user["username"] for user in affected_users} == {"inherited-menu-user"}


def test_batch_assign_and_revoke_group_roles(super_client):
    role = Role.objects.create(name="grouprole", app="cmdb")
    g1 = Group.objects.create(name="GR1", parent_id=0)
    g2 = Group.objects.create(name="GR2", parent_id=0)
    assign = super_client.post(
        f"{BASE}/batch_assign_group_roles/",
        {"group_ids": [g1.id, g2.id], "role_id": role.id},
        format="json",
    )
    assert assign.json()["result"] is True
    assert role.group_set.count() == 2

    revoke = super_client.post(
        f"{BASE}/revoke_group_roles/",
        {"group_ids": [g1.id], "role_id": role.id},
        format="json",
    )
    assert revoke.json()["result"] is True
    assert role.group_set.count() == 1


def test_revoke_group_role_invalidates_descendant_users(super_client):
    role = Role.objects.create(name="inherited-revoke", app="cmdb")
    parent = Group.objects.create(name="RevokeParent", parent_id=0, allow_inherit_roles=True)
    child = Group.objects.create(name="RevokeChild", parent_id=parent.id)
    parent.roles.add(role)
    User.objects.create(
        username="inherited-revoke-user",
        password="x",
        display_name="Inherited",
        email="revoke@x.com",
        group_list=[child.id],
    )

    with patch("apps.system_mgmt.viewset.role_viewset.clear_users_permission_cache") as clear_cache:
        resp = super_client.post(
            f"{BASE}/revoke_group_roles/",
            {"group_ids": [parent.id], "role_id": role.id},
            format="json",
        )

    assert resp.json()["result"] is True
    affected_users = clear_cache.call_args.args[0]
    assert {user["username"] for user in affected_users} == {"inherited-revoke-user"}


def test_batch_assign_missing_params(super_client):
    resp = super_client.post(f"{BASE}/batch_assign_group_roles/", {"group_ids": []}, format="json")
    assert resp.json()["result"] is False


def test_batch_assign_nonexistent_group(super_client):
    role = Role.objects.create(name="r", app="cmdb")
    resp = super_client.post(
        f"{BASE}/batch_assign_group_roles/",
        {"group_ids": [999999], "role_id": role.id},
        format="json",
    )
    assert resp.json()["result"] is False


def test_batch_assign_rejects_archived_group(super_client):
    role = Role.objects.create(name="assign-archived", app="cmdb")
    archived = Group.objects.create(name="AssignArchived", parent_id=0, is_delete=True)
    resp = super_client.post(
        f"{BASE}/batch_assign_group_roles/",
        {"group_ids": [archived.id], "role_id": role.id},
        format="json",
    )
    assert resp.json()["result"] is False
    assert not role.group_set.filter(id=archived.id).exists()


def test_revoke_rejects_archived_group(super_client):
    role = Role.objects.create(name="revoke-archived", app="cmdb")
    archived = Group.objects.create(name="RevokeArchived", parent_id=0, is_delete=True)
    role.group_set.add(archived)
    resp = super_client.post(
        f"{BASE}/revoke_group_roles/",
        {"group_ids": [archived.id], "role_id": role.id},
        format="json",
    )
    assert resp.json()["result"] is False
    assert role.group_set.filter(id=archived.id).exists()


def test_get_role_groups(super_client):
    role = Role.objects.create(name="rg", app="cmdb")
    g = Group.objects.create(name="RGGroup", parent_id=0)
    archived = Group.objects.create(name="RGArchived", parent_id=0, is_delete=True)
    role.group_set.add(g, archived)
    resp = super_client.get(f"{BASE}/get_role_groups/?role_id={role.id}")
    assert resp.status_code == 200
    names = {i["name"] for i in resp.json()["data"]["items"]}
    assert "RGGroup" in names
    assert "RGArchived" not in names


def test_get_role_groups_missing_role_id(super_client):
    resp = super_client.get(f"{BASE}/get_role_groups/")
    assert resp.json()["result"] is False


def test_get_groups_roles(super_client):
    role = Role.objects.create(name="ggr", app="cmdb")
    g = Group.objects.create(name="GGRGroup", parent_id=0)
    role.group_set.add(g)
    resp = super_client.post(f"{BASE}/get_groups_roles/", {"group_ids": [g.id]}, format="json")
    assert resp.status_code == 200
    assert any(r["name"] == "ggr" for r in resp.json()["data"])


def test_get_groups_roles_empty(super_client):
    resp = super_client.post(f"{BASE}/get_groups_roles/", {"group_ids": []}, format="json")
    assert resp.json() == {"result": True, "data": []}


def test_search_role_users(super_client):
    role = Role.objects.create(name="sru", app="cmdb")
    User.objects.create(username="finduser", password="x", display_name="Find", email="f@x.com", role_list=[role.id])
    resp = super_client.get(f"{BASE}/search_role_users/?role_id={role.id}&search=find")
    assert resp.status_code == 200
    items = resp.json()["data"]["items"]
    assert any(i["username"] == "finduser" for i in items)
