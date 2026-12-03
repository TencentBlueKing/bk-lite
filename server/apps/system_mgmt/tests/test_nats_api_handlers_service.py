"""apps/system_mgmt/nats_api.py 处理函数服务层测试。

nats handler 直接可调用（@nats_client.register 返回原函数）。
只 mock 真实外部边界（cache、send_msg、jwt token 验证等），断言真实 DB 行为与返回结构。
"""

import types
from unittest.mock import Mock

import pytest
from django.db import connection

from apps.core.utils.internal_event_auth import sign_internal_event, verify_internal_event
from apps.rpc.system_mgmt import SystemMgmt
from apps.system_mgmt import nats_api
from apps.system_mgmt.models import App, Channel, Group, GroupDataRule, Menu, Role, User
from apps.system_mgmt.models.channel import ChannelChoices
from apps.system_mgmt.utils.i18n import system_mgmt_message
from nats_client.registry import default_registry

pytestmark = [pytest.mark.django_db, pytest.mark.integration]


def _authenticated_dispatch(**kwargs):
    request_payload = {
        "required_delivery_mode": "",
        "producer": "lite-apm",
        "ack_mode": "",
        "ack_token": "",
        **kwargs,
    }
    return nats_api.dispatch_notification(
        **request_payload,
        internal_auth=sign_internal_event(
            "system_mgmt.dispatch_notification",
            request_payload,
            caller=request_payload["producer"],
        ),
    )


def test_nats_api_compat_exports_local_and_nats_entrypoints():
    expected_entrypoints = {
        "get_pilot_permission_by_token",
        "verify_token",
        "revoke_token",
        "get_user_menus",
        "get_client",
        "get_client_detail",
        "get_group_users",
        "get_group_users_scoped",
        "get_authorized_groups_scoped",
        "get_all_users",
        "init_user_default_attributes",
        "create_guest_role",
        "create_default_rule",
        "get_all_groups",
        "get_archived_groups",
        "get_channel_detail",
        "search_channel_list",
        "search_channel_list_scoped",
        "list_notification_channels_scoped",
        "search_notification_recipients_scoped",
        "dispatch_notification",
        "probe_notification_channel",
        "send_msg_with_channel",
        "_list_opspilot_nats_channels",
        "sync_opspilot_nats_channels",
        "delete_opspilot_nats_channels",
        "search_opspilot_nats_channels",
        "_list_workflow_nats_channels",
        "sync_workflow_nats_channels",
        "delete_workflow_nats_channels",
        "search_workflow_nats_channels",
        "send_email_to_receiver",
        "get_user_rules",
        "get_user_rules_by_module",
        "get_user_rules_by_app",
        "get_group_id",
        "login",
        "reset_pwd",
        "wechat_user_register",
        "get_wechat_settings",
        "generate_qr_code_by_user_id",
        "verify_otp_code",
        "verify_otp_code_by_user_id",
        "verify_otp_login",
        "get_namespace_by_domain",
        "bk_lite_user_login",
        "get_login_module_domain_list",
        "delete_rules",
        "verify_bk_token",
        "save_error_log",
        "save_operation_log",
        "save_operation_logs",
    }
    local_only_entrypoints = {
        "_list_opspilot_nats_channels",
        "_list_workflow_nats_channels",
        "create_default_rule",
        "bk_lite_user_login",
        "wechat_user_register",
    }
    registered_entrypoints = expected_entrypoints - local_only_entrypoints

    exported_entrypoints = {name for name in expected_entrypoints if callable(getattr(nats_api, name, None))}
    actual_registered_entrypoints = {item["name"] for item in default_registry.registry.values()}

    assert exported_entrypoints == expected_entrypoints
    assert registered_entrypoints <= actual_registered_entrypoints
    assert local_only_entrypoints.isdisjoint(actual_registered_entrypoints)


def test_bk_lite_user_login_keeps_local_app_client_path(monkeypatch):
    user = User.objects.create(
        username="cross_domain_user",
        password="x",
        display_name="Cross Domain User",
        email="cross-domain@example.com",
        domain="corp.example.com",
    )
    issued = {}

    def fake_get_user_login_token(actual_user, username):
        issued.update(user=actual_user, username=username)
        return {"result": True, "data": {"token": "local-only"}}

    monkeypatch.setattr(nats_api._login, "get_user_login_token", fake_get_user_login_token)

    result = SystemMgmt().bk_lite_user_login(user.username, user.domain)

    assert result == {"result": True, "data": {"token": "local-only"}}
    assert issued == {"user": user, "username": user.username}
    assert "bk_lite_user_login" not in {item["name"] for item in default_registry.registry.values()}


# ---------------------------------------------------------------------------
# _collect_ancestor_group_ids / get_user_all_roles
# ---------------------------------------------------------------------------
def test_collect_ancestor_group_ids_empty():
    assert nats_api._collect_ancestor_group_ids([]) == set()


def test_collect_ancestor_group_ids_walks_up():
    g1 = Group.objects.create(name="A1", parent_id=0)
    g2 = Group.objects.create(name="A2", parent_id=g1.id)
    g3 = Group.objects.create(name="A3", parent_id=g2.id)
    result = nats_api._collect_ancestor_group_ids([g3.id])
    assert result == {g1.id, g2.id, g3.id}


def test_get_user_all_roles_personal_and_group_inherit():
    role_personal = Role.objects.create(name="r_personal", app="cmdb")
    role_group = Role.objects.create(name="r_group", app="cmdb")
    role_parent = Role.objects.create(name="r_parent", app="cmdb")

    parent = Group.objects.create(name="GP", parent_id=0, allow_inherit_roles=True)
    parent.roles.add(role_parent)
    child = Group.objects.create(name="GC", parent_id=parent.id, allow_inherit_roles=False)
    child.roles.add(role_group)

    user = User.objects.create(
        username="ru",
        password="x",
        display_name="ru",
        email="r@x.com",
        role_list=[role_personal.id],
        group_list=[child.id],
    )
    roles = set(nats_api.get_user_all_roles(user))
    # 个人角色 + 子组角色 + 继承的父组角色（父 allow_inherit_roles=True）
    assert {role_personal.id, role_group.id, role_parent.id} <= roles


def test_verify_token_regular_user_resolves_underscore_import(monkeypatch):
    """回归测试：apps/system_mgmt/nats/auth.py 通过 `from .common import *` 引入
    `_collect_ancestor_group_ids`，但 Python 的 import * 默认不导入下划线名字，
    导致非超管用户的 verify_token 在调用 _collect_ancestor_group_ids 时抛 NameError，
    上游 AuthBackend 捕获后返回 None → 前端表现为「登录持续过期」。

    触发链路：
        AuthBackend._verify_token_with_system_mgmt
          → SystemMgmt().verify_token (RPC)
            → apps.system_mgmt.nats.auth.verify_token
              → _collect_ancestor_group_ids(user.group_list)  ← NameError

    这里把 nats_api._verify_token 桩成 fake，强制走非超管分支
    （is_superuser=False → 必须调用 _collect_ancestor_group_ids）。
    """
    from apps.core.utils.permission_cache import clear_token_info_cache

    parent = Group.objects.create(name="VT_Parent", parent_id=0)
    user = User.objects.create(
        username="vt_regular",
        password="x",
        display_name="vt",
        email="vt@x.com",
        domain="domain.com",
        role_list=[],
        group_list=[parent.id],
    )
    # 避免 get_cached_token_info 命中旧数据
    clear_token_info_cache(user.username, user.domain)

    fake_user = types.SimpleNamespace(
        id=user.id,
        username=user.username,
        domain=user.domain,
        display_name=user.display_name,
        email=user.email,
        role_list=user.role_list,
        group_list=user.group_list,
        locale=user.locale,
        timezone=user.timezone,
    )
    # 同步到 _auth._verify_token（nats_api.verify_token 入口会 _sync_compat_globals）
    monkeypatch.setattr(nats_api, "_verify_token", lambda token: fake_user)

    # 修复前：此处抛 NameError: name '_collect_ancestor_group_ids' is not defined
    # 修复后：返回成功结果，且 group_list 含 user 直属组
    result = nats_api.verify_token("dummy-token")

    assert result["result"] is True, f"verify_token 应返回成功，实际: {result}"
    assert result["data"]["username"] == "vt_regular"
    assert any(g["id"] == parent.id for g in result["data"]["group_list"])


# ---------------------------------------------------------------------------
# get_client / get_client_detail
# ---------------------------------------------------------------------------
def test_get_client_all_apps():
    App.objects.create(name="appA", display_name="A", url="/a")
    App.objects.create(name="appB", display_name="B", url="/b")
    result = nats_api.get_client()
    assert result["result"] is True
    names = {a["name"] for a in result["data"]}
    assert {"appA", "appB"} <= names


def test_get_client_filter_by_client_id():
    App.objects.create(name="onlyme", display_name="X", url="/x")
    App.objects.create(name="other", display_name="Y", url="/y")
    result = nats_api.get_client(client_id="onlyme")
    names = {a["name"] for a in result["data"]}
    assert names == {"onlyme"}


def test_get_client_user_not_found():
    result = nats_api.get_client(username="nobody")
    assert result == {"result": False, "message": "User not found"}


def test_get_client_superuser_sees_all():
    App.objects.create(name="app1", display_name="1", url="/1")
    admin_role = Role.objects.create(name="admin", app="")
    User.objects.create(
        username="super",
        password="x",
        display_name="s",
        email="s@x.com",
        domain="domain.com",
        role_list=[admin_role.id],
        group_list=[],
    )
    result = nats_api.get_client(username="super")
    assert result["result"] is True
    assert any(a["name"] == "app1" for a in result["data"])


@pytest.mark.django_db
def test_get_client_auditor_sees_all_apps():
    from apps.system_mgmt.nats.clients import get_client
    from apps.system_mgmt.services.platform_roles import ensure_platform_auditor_role

    App.objects.get_or_create(name="cmdb", defaults={"display_name": "CMDB", "url": "/cmdb"})
    App.objects.get_or_create(name="monitor", defaults={"display_name": "Monitor", "url": "/monitor"})
    role = ensure_platform_auditor_role()
    User.objects.create(username="aud", domain="domain.com", role_list=[role.id], group_list=[], password="x", display_name="aud", email="aud@x.com")
    result = get_client(username="aud", domain="domain.com")
    names = {row["name"] for row in result["data"]}
    assert "cmdb" in names
    assert "monitor" in names


def test_get_client_restricted_user_includes_ops_console():
    App.objects.create(name="ops-console", display_name="Console", url="/ops-console/home")
    App.objects.create(name="cmdb", display_name="CMDB", url="/cmdb")
    App.objects.create(name="monitor", display_name="Monitor", url="/monitor")
    role = Role.objects.create(name="guest", app="cmdb", menu_list=[])
    User.objects.create(
        username="guest",
        password="x",
        display_name="g",
        email="g@x.com",
        domain="domain.com",
        role_list=[role.id],
        group_list=[],
    )
    result = nats_api.get_client(username="guest")
    names = {row["name"] for row in result["data"]}
    assert names == {"ops-console", "cmdb"}

    scoped = nats_api.get_client(client_id="cmdb", username="guest")
    assert {row["name"] for row in scoped["data"]} == {"cmdb"}


def test_get_client_detail_found_and_missing():
    App.objects.create(name="dc", display_name="DC", description="d", description_cn="中文", url="/dc")
    ok = nats_api.get_client_detail("dc")
    assert ok["result"] is True
    assert ok["data"]["name"] == "dc"
    assert ok["data"]["description_cn"] == "中文"
    missing = nats_api.get_client_detail("nope")
    assert missing == {"result": False, "message": "Client not found"}


# ---------------------------------------------------------------------------
# get_user_menus
# ---------------------------------------------------------------------------
def test_get_user_menus_superuser():
    Menu.objects.create(name="m1", display_name="M1-x", order=1, app="cmdb", menu_type="t")
    result = nats_api.get_user_menus("cmdb", roles=[], username="u", is_superuser=True)
    assert result["result"] is True
    assert isinstance(result["data"], list)


def test_get_user_menus_with_role_filter():
    m1 = Menu.objects.create(name="host-view", display_name="主机-查看-x", order=1, app="cmdb", menu_type="t")
    Menu.objects.create(name="host-edit", display_name="主机-编辑-x", order=2, app="cmdb", menu_type="t")
    role = Role.objects.create(name="viewer", app="cmdb", menu_list=[m1.id])
    result = nats_api.get_user_menus("cmdb", roles=[role.id], username="u", is_superuser=False)
    assert result["result"] is True
    # 仅 host-view 被授权
    flat = [c["name"] for grp in result["data"] for c in grp["children"]]
    assert "host" in flat


@pytest.mark.django_db
def test_get_user_menus_auditor_only_view():
    from apps.system_mgmt.nats.clients import get_user_menus

    Menu.objects.create(app="cmdb", name="asset_info-View", display_name="资产-View", menu_type="asset", order=1)
    Menu.objects.create(app="cmdb", name="asset_info-Add", display_name="资产-Add", menu_type="asset", order=2)
    result = get_user_menus("cmdb", roles=[], username="aud", is_superuser=False, is_auditor=True)
    ops = result["data"][0]["children"][0]["operation"]
    assert "View" in ops
    assert "Add" not in ops


@pytest.mark.django_db
def test_get_user_menus_superuser_wins_over_auditor_flag():
    from apps.system_mgmt.nats.clients import get_user_menus

    Menu.objects.create(app="cmdb", name="asset_info-View", display_name="资产-View", menu_type="asset", order=1)
    Menu.objects.create(app="cmdb", name="asset_info-Add", display_name="资产-Add", menu_type="asset", order=2)
    result = get_user_menus("cmdb", roles=[], username="admin", is_superuser=True, is_auditor=True)
    ops = result["data"][0]["children"][0]["operation"]
    assert "View" in ops
    assert "Add" in ops


# ---------------------------------------------------------------------------
# get_group_users / get_all_users
# ---------------------------------------------------------------------------
def test_get_group_users_all():
    User.objects.create(username="gu1", password="x", display_name="g1", email="g1@x.com", group_list=[1])
    result = nats_api.get_group_users()
    assert result["result"] is True
    assert any(u["username"] == "gu1" for u in result["data"])


def test_get_group_users_by_group():
    g = Group.objects.create(name="GUG", parent_id=0)
    User.objects.create(username="ingrp", password="x", display_name="i", email="i@x.com", group_list=[g.id])
    User.objects.create(username="notin", password="x", display_name="n", email="n@x.com", group_list=[99999])
    result = nats_api.get_group_users(group=g.id)
    names = {u["username"] for u in result["data"]}
    assert "ingrp" in names and "notin" not in names


def test_get_all_users():
    user = User.objects.create(
        username="allu",
        password="x",
        display_name="A",
        email="a@x.com",
        phone="13800009999",
        role_list=[1],
    )
    result = nats_api.get_all_users()
    assert result["result"] is True
    returned_user = next(item for item in result["data"] if item["username"] == "allu")
    assert returned_user == {
        "id": user.id,
        "username": "allu",
        "display_name": "A",
    }


def test_get_group_id():
    g = Group.objects.create(name="GidGroup", parent_id=0)
    result = nats_api.get_group_id("GidGroup")
    assert result["result"] is True
    assert result["data"] == g.id


# ---------------------------------------------------------------------------
# get_authorized_groups_scoped / _get_actor_user_scope
# ---------------------------------------------------------------------------
def test_actor_scope_missing_username_returns_empty():
    user_obj, groups, error = nats_api._get_actor_user_scope({"current_team": 1})
    assert user_obj is None and groups == [] and error is None


def test_actor_scope_superuser():
    g = Group.objects.create(name="SG", parent_id=0)
    admin_role, _ = Role.objects.get_or_create(name="admin", app="")
    User.objects.create(
        username="sa",
        password="x",
        display_name="sa",
        email="sa@x.com",
        domain="domain.com",
        role_list=[admin_role.id],
    )
    ctx = {"username": "sa", "domain": "domain.com", "current_team": g.id, "is_superuser": True}
    user_obj, groups, error = nats_api._get_actor_user_scope(ctx)
    assert user_obj is not None
    assert groups == [g.id]
    assert error is None


def test_get_authorized_groups_scoped():
    g = Group.objects.create(name="AG", parent_id=0)
    admin_role, _ = Role.objects.get_or_create(name="admin", app="")
    User.objects.create(
        username="au",
        password="x",
        display_name="au",
        email="au@x.com",
        domain="domain.com",
        role_list=[admin_role.id],
    )
    ctx = {"username": "au", "domain": "domain.com", "current_team": g.id, "is_superuser": True}
    result = nats_api.get_authorized_groups_scoped(ctx)
    assert result["result"] is True
    assert result["data"] == [g.id]


def test_get_authorized_groups_scoped_rejects_archived_current_team():
    archived = Group.objects.create(name="archived-team", parent_id=0, is_delete=True)
    admin_role, _ = Role.objects.get_or_create(name="admin", app="")
    User.objects.create(
        username="arch-team-admin",
        password="x",
        display_name="arch-team-admin",
        email="arch-team-admin@x.com",
        domain="domain.com",
        role_list=[admin_role.id],
        group_list=[archived.id],
    )
    result = nats_api.get_authorized_groups_scoped({"username": "arch-team-admin", "domain": "domain.com", "current_team": archived.id})
    assert result["result"] is False
    assert "归档" in result["message"] or "archived" in result["message"].lower()


def test_get_group_users_scoped_no_scope_returns_empty():
    result = nats_api.get_group_users_scoped({"username": "x"})
    assert result == {"result": True, "data": []}


# ---------------------------------------------------------------------------
# create_guest_role / create_default_rule
# ---------------------------------------------------------------------------
def test_create_guest_role_creates_groups_and_roles():
    result = nats_api.create_guest_role()
    assert result["result"] is True
    assert Group.objects.filter(name="Guest", parent_id=0).exists()
    assert Group.objects.filter(name="OpsPilotGuest", parent_id=0).exists()
    assert Role.objects.filter(name="guest", app="opspilot").exists()


def test_create_default_rule_creates_rule():
    Group.objects.create(name="OpsPilotGuest", parent_id=0)
    result = nats_api.create_default_rule(
        llm_model={"id": 1, "name": "llm"},
        ocr_model=[{"id": 2, "name": "ocr"}],
        embed_model=[{"id": 3, "name": "embed"}],
        rerank_model={"id": 4, "name": "rerank"},
    )
    assert result == {"result": True}
    rule = GroupDataRule.objects.get(name="OpsPilot内置规则", app="opspilot")
    assert rule.rules["provider"]["llm_model"][0]["id"] == 1


# ---------------------------------------------------------------------------
# get_channel_detail / search_channel_list
# ---------------------------------------------------------------------------
def test_get_channel_detail_found_and_missing():
    ch = Channel.objects.create(
        name="mychan",
        channel_type=ChannelChoices.EMAIL,
        config={"k": "v"},
        description="d",
        team=[1, 2],
    )
    ok = nats_api.get_channel_detail(ch.id)
    assert ok["result"] is True
    assert ok["data"]["name"] == "mychan"
    assert ok["data"]["team"] == [1, 2]
    missing = nats_api.get_channel_detail(999999)
    assert missing["result"] is False
    assert missing["message"] == "传入的channel_id无法匹配到channel"
    missing_en = nats_api.get_channel_detail(999999, locale="en")
    assert missing_en["message"] == "No channel matches the given channel_id"


def test_search_channel_list_empty_teams():
    result = nats_api.search_channel_list(teams=None)
    assert result == {"result": True, "data": []}


def test_search_channel_list_filters_by_team_and_type():
    Channel.objects.create(name="c1", channel_type=ChannelChoices.EMAIL, config={}, description="d", team=[5])
    Channel.objects.create(name="c2", channel_type=ChannelChoices.EMAIL, config={}, description="d", team=[6])
    result = nats_api.search_channel_list(channel_type=ChannelChoices.EMAIL, teams=[5])
    names = {c["name"] for c in result["data"]}
    assert "c1" in names and "c2" not in names


def test_search_channel_list_scoped_without_actor_returns_empty():
    Channel.objects.create(
        name="hidden-without-actor",
        channel_type=ChannelChoices.EMAIL,
        config={},
        description="d",
        team=[7],
    )

    result = nats_api.search_channel_list_scoped(None, teams=[7])

    assert result == {"result": True, "data": []}


def test_search_channel_list_scoped_intersects_requested_teams_with_persisted_user_scope():
    allowed_group = Group.objects.create(name="channel-scope-allowed", parent_id=0)
    forbidden_group = Group.objects.create(name="channel-scope-forbidden", parent_id=0)
    actor = User.objects.create(
        username="channel-scope-user",
        domain="domain.com",
        password="x",
        group_list=[allowed_group.id],
    )
    Channel.objects.create(
        name="allowed-channel",
        channel_type=ChannelChoices.EMAIL,
        config={},
        description="allowed",
        team=[allowed_group.id],
    )
    Channel.objects.create(
        name="forbidden-channel",
        channel_type=ChannelChoices.EMAIL,
        config={},
        description="forbidden",
        team=[forbidden_group.id],
    )

    result = nats_api.search_channel_list_scoped(
        {
            "username": actor.username,
            "domain": actor.domain,
            "current_team": allowed_group.id,
            "is_superuser": True,
        },
        teams=[allowed_group.id, forbidden_group.id],
    )

    assert [channel["name"] for channel in result["data"]] == ["allowed-channel"]


def test_search_channel_list_scoped_include_children_returns_only_authorized_descendants():
    parent = Group.objects.create(name="channel-scope-parent", parent_id=0)
    authorized_child = Group.objects.create(name="channel-scope-authorized-child", parent_id=parent.id)
    unauthorized_child = Group.objects.create(name="channel-scope-unauthorized-child", parent_id=parent.id)
    actor = User.objects.create(
        username="channel-scope-child-user",
        domain="domain.com",
        password="x",
        group_list=[parent.id, authorized_child.id],
    )
    Channel.objects.create(
        name="parent-channel",
        channel_type=ChannelChoices.EMAIL,
        config={},
        description="parent",
        team=[parent.id],
    )
    Channel.objects.create(
        name="authorized-child-channel",
        channel_type=ChannelChoices.EMAIL,
        config={},
        description="authorized-child",
        team=[authorized_child.id],
    )
    Channel.objects.create(
        name="unauthorized-child-channel",
        channel_type=ChannelChoices.EMAIL,
        config={},
        description="unauthorized-child",
        team=[unauthorized_child.id],
    )

    result = nats_api.search_channel_list_scoped(
        {
            "username": actor.username,
            "domain": actor.domain,
            "current_team": parent.id,
        },
        teams=None,
        include_children=True,
    )

    assert {channel["name"] for channel in result["data"]} == {
        "parent-channel",
        "authorized-child-channel",
    }


@pytest.mark.skipif(
    connection.vendor == "sqlite",
    reason="现有 Channel.team JSON contains 查询只支持生产 PostgreSQL",
)
def test_search_channel_list_filters_nats_method_without_exposing_config():
    Channel.objects.create(
        name="alert-center",
        channel_type=ChannelChoices.NATS,
        config={"method_name": "receive_alert_events", "secret": "hidden"},
        description="d",
        team=[5],
    )
    Channel.objects.create(
        name="workflow",
        channel_type=ChannelChoices.NATS,
        config={"method_name": "trigger_workflow_by_nats"},
        description="d",
        team=[5],
    )

    result = nats_api.search_channel_list(
        channel_type=ChannelChoices.NATS,
        teams=[5],
        channel_method="receive_alert_events",
    )

    assert result["data"] == [
        {
            "id": Channel.objects.get(name="alert-center").id,
            "name": "alert-center",
            "channel_type": "nats",
            "description": "d",
            "supports_notify_person": False,
        }
    ]


def test_search_channel_list_projects_notify_person_only_for_nats():
    Channel.objects.create(name="nats-enabled", channel_type=ChannelChoices.NATS, config={"supports_notify_person": True}, description="d", team=[8])
    Channel.objects.create(
        name="nats-disabled", channel_type=ChannelChoices.NATS, config={"supports_notify_person": "true"}, description="d", team=[8]
    )
    Channel.objects.create(
        name="email", channel_type=ChannelChoices.EMAIL, config={"supports_notify_person": True, "secret": "hidden"}, description="d", team=[8]
    )

    result = nats_api.search_channel_list(teams=[8])

    by_name = {item["name"]: item for item in result["data"]}
    assert by_name["nats-enabled"]["supports_notify_person"] is True
    assert by_name["nats-disabled"]["supports_notify_person"] is False
    assert "supports_notify_person" not in by_name["email"]
    assert "secret" not in str(result)


def test_search_channel_list_include_children():
    parent = Group.objects.create(name="CParent", parent_id=0)
    child = Group.objects.create(name="CChild", parent_id=parent.id)
    Channel.objects.create(name="cc", channel_type=ChannelChoices.EMAIL, config={}, description="d", team=[child.id])
    result = nats_api.search_channel_list(teams=[parent.id], include_children=True)
    names = {c["name"] for c in result["data"]}
    assert "cc" in names


def test_public_notification_directory_exposes_capabilities_without_private_config():
    group = Group.objects.create(name="notify-team", parent_id=0)
    actor = User.objects.create(
        username="notify-user",
        domain="domain.com",
        password="x",
        group_list=[group.id],
    )
    email = Channel.objects.create(
        name="邮件",
        channel_type=ChannelChoices.EMAIL,
        config={"smtp_pwd": "encrypted-secret"},
        description="值班邮件",
        team=[group.id],
    )
    alert_copy = Channel.objects.create(
        name="告警中心",
        channel_type=ChannelChoices.NATS,
        config={"method_name": "receive_alert_events", "secret": "hidden"},
        description="事件副本",
        team=[group.id],
    )

    response = nats_api.list_notification_channels_scoped(
        {
            "username": actor.username,
            "domain": actor.domain,
            "current_team": group.id,
        },
        teams=[group.id],
    )

    assert response["result"] is True
    assert response["data"] == [
        {
            "id": email.id,
            "name": "邮件",
            "channel_type": "email",
            "description": "值班邮件",
            "delivery_mode": "message",
            "recipient_mode": "system_user",
            "availability": "available",
        },
        {
            "id": alert_copy.id,
            "name": "告警中心",
            "channel_type": "nats",
            "description": "事件副本",
            "delivery_mode": "alert_event_copy",
            "recipient_mode": "none",
            "availability": "available",
        },
    ]
    assert "config" not in str(response)
    assert "secret" not in str(response)


def test_probe_notification_channel_checks_alert_copy_responder(monkeypatch):
    group = Group.objects.create(name="probe-team", parent_id=0)
    channel = Channel.objects.create(
        name="告警中心",
        channel_type=ChannelChoices.NATS,
        config={"namespace": "bklite", "method_name": "receive_alert_events", "timeout": 60},
        team=[group.id],
    )
    captured = {}

    def probe(channel_obj, content, *, timeout_override=None):
        captured.update({"channel": channel_obj.id, "content": content, "timeout": timeout_override})
        return {"result": True, "data": {"status": "ok"}, "message": ""}

    monkeypatch.setattr("apps.system_mgmt.nats.channels.send_nats_message", probe)

    response = nats_api.probe_notification_channel(channel.id)

    assert response == {
        "result": True,
        "code": "available",
        "retryable": False,
        "message": "success",
        "delivery_mode": "alert_event_copy",
    }
    assert captured == {"channel": channel.id, "content": {"health_probe": True}, "timeout": 2}


def test_probe_notification_channel_capability_only_does_not_touch_responder(
    monkeypatch,
):
    group = Group.objects.create(name="capability-team", parent_id=0)
    channel = Channel.objects.create(
        name="告警中心",
        channel_type=ChannelChoices.NATS,
        config={"namespace": "bklite", "method_name": "receive_alert_events"},
        team=[group.id],
    )
    monkeypatch.setattr(
        "apps.system_mgmt.nats.channels.send_nats_message",
        lambda *args, **kwargs: pytest.fail("capability-only probe must not call responder"),
    )

    response = nats_api.probe_notification_channel(channel.id, capability_only=True)

    assert response["result"] is True
    assert response["delivery_mode"] == "alert_event_copy"


def test_public_notification_recipient_search_is_scoped_and_bounded():
    group = Group.objects.create(name="recipient-team", parent_id=0)
    other_group = Group.objects.create(name="other-team", parent_id=0)
    actor = User.objects.create(username="actor", domain="domain.com", password="x", group_list=[group.id])
    matching = User.objects.create(
        username="alice",
        display_name="Alice On-call",
        domain="domain.com",
        password="x",
        group_list=[group.id],
    )
    User.objects.create(
        username="alice-hidden",
        display_name="Alice Hidden",
        domain="domain.com",
        password="x",
        group_list=[other_group.id],
    )

    response = nats_api.search_notification_recipients_scoped(
        {"username": actor.username, "domain": actor.domain, "current_team": group.id},
        teams=[group.id],
        search="alice",
        limit=1,
    )

    assert response == {
        "result": True,
        "data": [{"id": matching.id, "username": "alice", "display_name": "Alice On-call"}],
    }


@pytest.mark.parametrize(
    ("channel_type", "recipients", "organizations", "expected_code"),
    [
        (ChannelChoices.ENTERPRISE_WECHAT_BOT, [], [7], "delivered"),
        (ChannelChoices.ENTERPRISE_WECHAT_BOT, ["on-call"], [7], "delivered"),
        (ChannelChoices.ENTERPRISE_WECHAT_BOT, [], [8], "channel_forbidden"),
        (ChannelChoices.ENTERPRISE_WECHAT_BOT, [" "], [7], "invalid_recipients"),
        (ChannelChoices.ENTERPRISE_WECHAT_BOT, "on-call", [7], "invalid_recipients"),
        (ChannelChoices.ENTERPRISE_WECHAT_BOT, ["x" * 151], [7], "invalid_recipients"),
        (ChannelChoices.ENTERPRISE_WECHAT_BOT, ["x"] * 101, [7], "invalid_recipients"),
        (ChannelChoices.EMAIL, [], [7], "invalid_recipients"),
        (ChannelChoices.ENTERPRISE_WECHAT, [], [7], "invalid_recipients"),
        (ChannelChoices.NATS, [], [7], "invalid_recipients"),
    ],
)
def test_notification_dispatch_optional_recipients_preserves_validation(monkeypatch, channel_type, recipients, organizations, expected_code):
    channel = Channel.objects.create(name="通知渠道", channel_type=channel_type, config={}, description="", team=[7])
    send = Mock(return_value={"result": True})
    monkeypatch.setattr("apps.system_mgmt.nats.channels.send_msg_with_channel", send)

    result = nats_api.dispatch_notification(
        delivery_key="workflow:notification:recipients",
        channel_id=channel.id,
        organization_ids=organizations,
        recipients=recipients,
        title="通知",
        body="统计完成",
        event_payload={},
    )

    assert result["code"] == expected_code
    assert result["result"] is (expected_code == "delivered")
    if expected_code == "delivered":
        send.assert_called_once_with(channel.id, "通知", "统计完成", recipients)
    else:
        send.assert_not_called()


def test_public_notification_dispatch_normalizes_success_and_terminal_failure(monkeypatch):
    channel = Channel.objects.create(
        name="Webhook",
        channel_type=ChannelChoices.CUSTOM_WEBHOOK,
        config={"webhook_url": "encrypted"},
        description="hook",
        team=[7],
    )
    sent = {}

    def fake_send(channel_id, title, content, receivers, attachments=None):
        sent.update(channel_id=channel_id, title=title, content=content, receivers=receivers)
        return {"result": True}

    monkeypatch.setattr("apps.system_mgmt.nats.channels.send_msg_with_channel", fake_send)

    delivered = nats_api.dispatch_notification(
        delivery_key="apm:event:channel",
        channel_id=channel.id,
        organization_ids=[7],
        recipients=["on-call"],
        title="APM 告警",
        body="checkout 错误率过高",
        event_payload={"event_key": "event"},
    )
    missing = nats_api.dispatch_notification(
        delivery_key="apm:missing",
        channel_id=999999,
        organization_ids=[7],
        recipients=[],
        title="x",
        body="y",
        event_payload={},
    )

    assert delivered == {"result": True, "code": "delivered", "retryable": False, "message": "success"}
    assert sent == {
        "channel_id": channel.id,
        "title": "APM 告警",
        "content": "checkout 错误率过高",
        "receivers": ["on-call"],
    }
    assert missing == {
        "result": False,
        "code": "channel_not_found",
        "retryable": False,
        "message": "通知渠道不存在。",
    }


def test_public_notification_dispatch_builds_alert_center_event_copy(monkeypatch):
    channel = Channel.objects.create(
        name="告警中心",
        channel_type=ChannelChoices.NATS,
        config={"method_name": "receive_alert_events"},
        description="copy",
        team=[9],
    )
    sent = {}

    def fake_send(channel_obj, content, **kwargs):
        sent.update(channel_id=channel_obj.id, content=content)
        return {"result": True, "data": {"ingestion": {"accepted": 1, "skipped": 0, "errored": 0}}}

    monkeypatch.setattr("apps.system_mgmt.nats.channels.send_nats_message", fake_send)

    result = _authenticated_dispatch(
        delivery_key="apm:event:copy",
        channel_id=channel.id,
        organization_ids=[9],
        recipients=[],
        title="ignored",
        body="ignored",
        event_payload={"event_key": "event-1", "organizations": [9]},
    )

    assert result["result"] is True
    receiver_auth = sent["content"].pop("internal_auth")
    assert sent["content"] == {
        "source_id": "nats",
        "pusher": "lite-apm",
        "events": [{"event_key": "event-1", "organizations": [9]}],
    }
    assert verify_internal_event("alerts.receive_alert_events", sent["content"], receiver_auth, caller="lite-apm") is True


@pytest.mark.parametrize("producer", ["lite-apm", "lite-patch"])
def test_rpc_dispatch_reaches_alerts_with_authenticated_bounded_organization(monkeypatch, producer):
    """覆盖 producer RPC -> system_mgmt -> alerts 的真实认证与落库接缝。"""
    from apps.alerts.constants.constants import LevelType
    from apps.alerts.models.alert_source import AlertSource
    from apps.alerts.models.models import Event, Level
    from apps.alerts.nats import nats as alerts_nats

    for level_id in (0, 1, 2, 3):
        Level.objects.create(
            level_id=level_id,
            level_name=f"L{level_id}",
            level_display_name=f"等级{level_id}",
            level_type=LevelType.EVENT,
        )
    AlertSource.objects.create(
        name="端到端 NATS 源",
        source_id="nats",
        source_type="nats",
        secret="x",
        team_secrets={},
        is_active=True,
        is_effective=True,
        config={
            "event_fields_mapping": {
                "title": "title",
                "level": "level",
                "item": "item",
                "start_time": "start_time",
            }
        },
    )
    channel = Channel.objects.create(
        name="告警中心端到端",
        channel_type=ChannelChoices.NATS,
        config={"namespace": "bklite", "method_name": "receive_alert_events"},
        description="copy",
        team=[9],
    )

    def deliver_to_alerts(_channel, content, **_kwargs):
        return alerts_nats.receive_alert_events(**content)

    monkeypatch.setattr("apps.system_mgmt.nats.channels.send_nats_message", deliver_to_alerts)
    monkeypatch.setenv("ALERTS_ALLOW_LEGACY_INTERNAL_EVENT_AUTH", "false")
    monkeypatch.setenv(f"ALERTS_INTERNAL_EVENT_AUTH_{producer.upper().replace('-', '_')}_KEY", f"{producer}-secret")

    event_title = f"{producer} 端到端认证告警"
    result = SystemMgmt().dispatch_notification(
        delivery_key=f"{producer}:event:e2e-auth",
        channel_id=channel.id,
        organization_ids=[9, 99],
        recipients=[],
        title="ignored",
        body="ignored",
        event_payload={
            "title": event_title,
            "level": "0",
            "item": "cpu",
            "start_time": "1700000000",
            "organizations": [99],
        },
        required_delivery_mode="alert_event_copy",
        producer=producer,
        internal_caller=producer,
    )

    assert result == {"result": True, "code": "delivered", "retryable": False, "message": "success"}
    assert Event.objects.get(title=event_title).team == [9]


def test_public_notification_dispatch_uses_shared_channel_organization_for_nats(monkeypatch):
    channel = Channel.objects.create(
        name="组织内 NATS",
        channel_type=ChannelChoices.NATS,
        config={"namespace": "notify", "method_name": "send"},
        description="message",
        team=[9, 7],
    )
    sent = {}

    def fake_send(channel_id, title, content, receivers, attachments=None):
        sent.update(channel_id=channel_id, title=title, content=content, receivers=receivers)
        return {"result": True}

    monkeypatch.setattr("apps.system_mgmt.nats.channels.send_msg_with_channel", fake_send)

    result = nats_api.dispatch_notification(
        delivery_key="apm:event:nats-team",
        channel_id=channel.id,
        organization_ids=[1, 9, 7],
        recipients=["on-call"],
        title="APM 告警",
        body="checkout 错误率过高",
        event_payload={"event_key": "event-1"},
    )

    assert result["result"] is True
    assert sent["content"] == {
        "message": "checkout 错误率过高",
        "team": 7,
        "user_ids": ["on-call"],
    }


def test_public_notification_dispatch_rejects_missing_system_user_without_retry(monkeypatch):
    channel = Channel.objects.create(
        name="邮件",
        channel_type=ChannelChoices.EMAIL,
        config={},
        description="mail",
        team=[7],
    )
    send = Mock()
    monkeypatch.setattr("apps.system_mgmt.nats.channels.send_msg_with_channel", send)

    result = nats_api.dispatch_notification(
        delivery_key="apm:event:email",
        channel_id=channel.id,
        organization_ids=[7],
        recipients=["999999"],
        title="title",
        body="body",
        event_payload={},
    )

    assert result["result"] is False
    assert result["code"] == "invalid_recipients"
    assert result["retryable"] is False
    send.assert_not_called()


def test_public_notification_dispatch_escapes_rich_text_before_transport(monkeypatch):
    channel = Channel.objects.create(
        name="飞书",
        channel_type=ChannelChoices.FEISHU_BOT,
        config={},
        description="bot",
        team=[7],
    )
    send = Mock(return_value={"result": True})
    monkeypatch.setattr("apps.system_mgmt.nats.channels.send_msg_with_channel", send)

    result = nats_api.dispatch_notification(
        delivery_key="apm:event:bot",
        channel_id=channel.id,
        organization_ids=[7],
        recipients=["on-call"],
        title="<b>[title]</b>",
        body="**<script>alert(1)</script>**",
        event_payload={},
    )

    assert result["result"] is True
    _, sent_title, sent_body, _ = send.call_args.args
    assert "<" not in sent_title
    assert "<" not in sent_body
    assert "\\[title\\]" in sent_title
    assert "\\*\\*" in sent_body


def test_public_notification_dispatch_email_appends_clickable_report_link(monkeypatch):
    from apps.system_mgmt.models import User

    user = User.objects.create(username="mail_user", email="mail_user@example.com", password="x", group_list=[{"id": 7}])
    channel = Channel.objects.create(
        name="邮件",
        channel_type=ChannelChoices.EMAIL,
        config={},
        description="mail",
        team=[7],
    )
    send = Mock(return_value={"result": True})
    monkeypatch.setattr("apps.system_mgmt.nats.channels.send_msg_with_channel", send)
    report_link = "https://portal.example/workflow/api/artifacts/shared/?token=abc_def"

    result = nats_api.dispatch_notification(
        delivery_key="workflow:email:report",
        channel_id=channel.id,
        organization_ids=[7],
        recipients=[str(user.id)],
        title="Windows 主机健康巡检报告",
        body="Windows 主机健康巡检已完成，请下载 Word 报告。",
        event_payload={"report_link": report_link},
    )

    assert result["result"] is True
    _, sent_title, sent_body, _ = send.call_args.args
    assert sent_title == "Windows 主机健康巡检报告"
    assert "\\_" not in sent_body
    assert f'<a href="{report_link}">下载报告</a>' in sent_body
    assert "报告下载（24 小时内有效）：" in sent_body
    assert "<script>" not in sent_body


# ---------------------------------------------------------------------------
# send_email_to_receiver / send_msg_with_channel
# ---------------------------------------------------------------------------
def test_send_msg_with_channel_channel_not_found():
    result = nats_api.send_msg_with_channel(999999, "title", "content", ["a@x.com"])
    assert result["result"] is False


@pytest.mark.parametrize("content", [None, {"pusher": []}, {"pusher": ""}])
def test_send_msg_with_channel_rejects_invalid_alert_event_envelope(content):
    channel = Channel.objects.create(
        name="告警中心非法入参",
        channel_type=ChannelChoices.NATS,
        config={"namespace": "bklite", "method_name": "receive_alert_events"},
        description="copy",
        team=[3],
    )

    result = nats_api.send_msg_with_channel(channel.id, "", content, [])

    assert result == {
        "result": False,
        "code": "invalid_payload",
        "retryable": False,
        "message": "告警事件内容无效。",
    }


def test_send_msg_with_channel_rejects_unsigned_alert_center_copy(monkeypatch):
    channel = Channel.objects.create(
        name="告警中心",
        channel_type=ChannelChoices.NATS,
        config={"namespace": "bklite", "method_name": "receive_alert_events"},
        description="copy",
        team=[3],
    )
    send = Mock(return_value={"result": True})
    monkeypatch.setenv("ALERTS_ALLOW_LEGACY_INTERNAL_EVENT_AUTH", "false")
    monkeypatch.setenv("ALERTS_INTERNAL_EVENT_AUTH_LITE_MONITOR_KEY", "monitor-secret")
    monkeypatch.setattr("apps.system_mgmt.nats_api.send_nats_message", send)

    result = nats_api.send_msg_with_channel(
        channel.id,
        "",
        {"source_id": "nats", "pusher": "lite-monitor", "events": [{"organizations": [3]}]},
        [],
    )

    assert result == {
        "result": False,
        "code": "internal_auth_required",
        "retryable": False,
        "message": "内部告警事件认证失败。",
    }
    send.assert_not_called()

    content = {"source_id": "nats", "pusher": "lite-monitor", "events": [{"organizations": [3]}]}
    request_payload = {
        "channel_id": channel.id,
        "title": "",
        "content": content,
        "receivers": [],
        "attachments": None,
    }
    result = nats_api.send_msg_with_channel(
        channel.id,
        "",
        content,
        [],
        internal_auth=sign_internal_event(
            "system_mgmt.send_msg_with_channel",
            request_payload,
            caller="lite-monitor",
        ),
    )

    assert result == {"result": True}
    signed_content = send.call_args.args[1]
    receiver_auth = signed_content.pop("internal_auth")
    assert verify_internal_event("alerts.receive_alert_events", signed_content, receiver_auth, caller="lite-monitor") is True


def test_send_msg_with_channel_legacy_sender_is_accepted_during_rolling_upgrade(monkeypatch):
    channel = Channel.objects.create(
        name="告警中心 rolling",
        channel_type=ChannelChoices.NATS,
        config={"namespace": "bklite", "method_name": "receive_alert_events"},
        description="copy",
        team=[3],
    )
    send = Mock(return_value={"result": True})
    monkeypatch.delenv("ALERTS_ALLOW_LEGACY_INTERNAL_EVENT_AUTH", raising=False)
    monkeypatch.setattr("apps.system_mgmt.nats_api.send_nats_message", send)

    result = nats_api.send_msg_with_channel(
        channel.id,
        "",
        {"source_id": "nats", "pusher": "lite-monitor", "events": [{"organizations": [3]}]},
        [],
    )

    assert result == {"result": True}
    assert send.call_args.args[1]["internal_auth"]["caller"] == "lite-monitor"


def test_send_msg_with_channel_rejects_caller_or_channel_organization_mismatch(monkeypatch):
    channel = Channel.objects.create(
        name="告警中心 bounded",
        channel_type=ChannelChoices.NATS,
        config={"namespace": "bklite", "method_name": "receive_alert_events"},
        description="copy",
        team=[3],
    )
    send = Mock(return_value={"result": True})
    monkeypatch.delenv("ALERTS_ALLOW_LEGACY_INTERNAL_EVENT_AUTH", raising=False)
    monkeypatch.setattr("apps.system_mgmt.nats_api.send_nats_message", send)

    content = {"source_id": "nats", "pusher": "lite-monitor", "events": [{"organizations": [3]}]}
    request_payload = {
        "channel_id": channel.id,
        "title": "",
        "content": content,
        "receivers": [],
        "attachments": None,
    }
    wrong_caller = sign_internal_event("system_mgmt.send_msg_with_channel", request_payload, caller="lite-log")
    assert nats_api.send_msg_with_channel(channel.id, "", content, [], internal_auth=wrong_caller)["code"] == "internal_auth_required"

    forbidden = {**content, "events": [{"organizations": [99]}]}
    forbidden_payload = {**request_payload, "content": forbidden}
    forbidden_auth = sign_internal_event("system_mgmt.send_msg_with_channel", forbidden_payload, caller="lite-monitor")
    assert nats_api.send_msg_with_channel(channel.id, "", forbidden, [], internal_auth=forbidden_auth)["code"] == "channel_forbidden"
    send.assert_not_called()

    mixed = {**content, "events": [{"organizations": [3]}, {"organizations": [99]}]}
    mixed_payload = {**request_payload, "content": mixed}
    mixed_auth = sign_internal_event("system_mgmt.send_msg_with_channel", mixed_payload, caller="lite-monitor")
    assert nats_api.send_msg_with_channel(channel.id, "", mixed, [], internal_auth=mixed_auth)["code"] == "channel_forbidden"
    send.assert_not_called()


def test_send_msg_with_channel_preserves_registered_external_source_contract(monkeypatch):
    channel = Channel.objects.create(
        name="告警中心外部来源",
        channel_type=ChannelChoices.NATS,
        config={"namespace": "bklite", "method_name": "receive_alert_events"},
        description="copy",
        team=[99],
    )
    send = Mock(return_value={"result": True})
    monkeypatch.setenv("ALERTS_ALLOW_LEGACY_INTERNAL_EVENT_AUTH", "false")
    monkeypatch.setattr("apps.system_mgmt.nats_api.send_nats_message", send)
    content = {
        "source_id": "registered-source",
        "pusher": "external-agent",
        "events": [{"title": "external", "organizations": [3]}],
    }

    result = nats_api.send_msg_with_channel(channel.id, "", content, [])

    assert result == {"result": True}
    assert send.call_args.args[1] == content


def test_send_msg_with_channel_unsigned_event_without_organizations_keeps_legacy_behavior(monkeypatch):
    channel = Channel.objects.create(
        name="告警中心 ordinary",
        channel_type=ChannelChoices.NATS,
        config={"namespace": "bklite", "method_name": "receive_alert_events"},
        description="copy",
        team=[3],
    )
    send = Mock(return_value={"result": True})
    monkeypatch.setenv("ALERTS_ALLOW_LEGACY_INTERNAL_EVENT_AUTH", "false")
    monkeypatch.setenv("ALERTS_INTERNAL_EVENT_AUTH_LITE_MONITOR_KEY", "monitor-secret")
    monkeypatch.setattr("apps.system_mgmt.nats_api.send_nats_message", send)

    result = nats_api.send_msg_with_channel(
        channel.id,
        "",
        {"source_id": "nats", "pusher": "lite-monitor", "events": [{"title": "ordinary"}]},
        [],
    )

    assert result == {"result": True}


def test_monitor_alert_copy_dispatch_is_capability_scoped_and_returns_ack(monkeypatch):
    channel = Channel.objects.create(
        name="告警中心",
        channel_type=ChannelChoices.NATS,
        config={"method_name": "receive_alert_events", "secret": "hidden"},
        description="alert copy",
        team=[1],
    )

    sent = {}

    def fake_send(channel_id, title, content, receivers, attachments=None, internal_auth=None):
        sent["content"] = content
        sent["internal_auth"] = internal_auth
        return {
            "result": True,
            "data": {"event_results": [{"delivery_id": "delivery-1", "status": "accepted", "retryable": False}]},
        }

    monkeypatch.setattr("apps.system_mgmt.nats.channels.send_msg_with_channel", fake_send)
    result = _authenticated_dispatch(
        delivery_key="delivery-1",
        channel_id=channel.id,
        organization_ids=[1],
        recipients=[],
        title="",
        body="alert",
        event_payload={"delivery_id": "delivery-1", "organizations": [1]},
        required_delivery_mode="alert_event_copy",
        producer="lite-monitor",
        ack_mode="per_event_v1",
        ack_token="receiver-secret",
    )

    assert result["result"] is True
    assert result["data"]["event_results"][0]["delivery_id"] == "delivery-1"
    assert sent["content"]["ack_token"] == "receiver-secret"
    assert sent["internal_auth"] is not None

    bounded = _authenticated_dispatch(
        delivery_key="delivery-bounded",
        channel_id=channel.id,
        organization_ids=[1, 999],
        recipients=[],
        title="",
        body="alert",
        event_payload={"delivery_id": "delivery-bounded", "organizations": [1, 999]},
        required_delivery_mode="alert_event_copy",
        producer="lite-monitor",
    )
    assert bounded["result"] is True
    assert sent["content"]["events"][0]["organizations"] == [1]

    forbidden = _authenticated_dispatch(
        delivery_key="delivery-2",
        channel_id=channel.id,
        organization_ids=[999],
        recipients=[],
        title="",
        body="alert",
        event_payload={},
        required_delivery_mode="alert_event_copy",
        producer="lite-monitor",
        ack_mode="per_event_v1",
    )
    assert forbidden["code"] == "channel_forbidden"
    assert forbidden["retryable"] is False


def test_monitor_alert_copy_dispatch_preserves_retryable_per_event_rejection(monkeypatch):
    channel = Channel.objects.create(
        name="告警中心",
        channel_type=ChannelChoices.NATS,
        config={"method_name": "receive_alert_events"},
        description="alert copy",
        team=[1],
    )
    monkeypatch.setattr(
        "apps.system_mgmt.nats.channels.send_msg_with_channel",
        lambda *args, **kwargs: {
            "result": False,
            "message": "Alert events were only partially accepted.",
            "data": {"event_results": [{"delivery_id": "delivery-rejected", "status": "rejected", "retryable": True}]},
        },
    )

    result = _authenticated_dispatch(
        delivery_key="delivery-rejected",
        channel_id=channel.id,
        organization_ids=[1],
        recipients=[],
        title="",
        body="alert",
        event_payload={"delivery_id": "delivery-rejected", "organizations": [1]},
        required_delivery_mode="alert_event_copy",
        producer="lite-monitor",
        ack_mode="per_event_v1",
        ack_token="receiver-secret",
    )

    assert result["result"] is False
    assert result["retryable"] is True
    assert result["message"] == "Alert events were only partially accepted."
    assert result["data"]["event_results"] == [{"delivery_id": "delivery-rejected", "status": "rejected", "retryable": True}]


def test_dispatch_notification_post_send_failures_use_default_locale_messages(monkeypatch):
    webhook = Channel.objects.create(
        name="Webhook",
        channel_type=ChannelChoices.CUSTOM_WEBHOOK,
        config={"webhook_url": "encrypted"},
        description="hook",
        team=[7],
    )

    def dispatch_webhook(response):
        monkeypatch.setattr("apps.system_mgmt.nats.channels.send_msg_with_channel", Mock(return_value=response))
        return nats_api.dispatch_notification(
            delivery_key="apm:event:i18n",
            channel_id=webhook.id,
            organization_ids=[7],
            recipients=["on-call"],
            title="title",
            body="body",
            event_payload={},
        )

    monkeypatch.setattr(
        "apps.system_mgmt.nats.channels.send_msg_with_channel",
        Mock(side_effect=RuntimeError("transport down")),
    )
    unavailable = nats_api.dispatch_notification(
        delivery_key="apm:event:i18n",
        channel_id=webhook.id,
        organization_ids=[7],
        recipients=["on-call"],
        title="title",
        body="body",
        event_payload={},
    )
    assert unavailable["result"] is False
    assert unavailable["code"] == "provider_unavailable"
    assert unavailable["retryable"] is True
    assert unavailable["message"] == system_mgmt_message(None, "error.notification_provider_unavailable") == "通知传输暂不可用。"

    invalid = dispatch_webhook("not-a-dict")
    assert invalid["result"] is False
    assert invalid["code"] == "invalid_provider_response"
    assert invalid["retryable"] is True
    assert invalid["message"] == system_mgmt_message(None, "error.notification_invalid_provider_response") == "通知渠道返回格式无效。"

    delivery_failed = dispatch_webhook({"result": False, "code": "upstream_busy"})
    assert delivery_failed["result"] is False
    assert delivery_failed["code"] == "upstream_busy"
    assert delivery_failed["retryable"] is True
    assert delivery_failed["message"] == system_mgmt_message(None, "error.notification_delivery_failed") == "通知渠道投递失败。"

    provider_message = dispatch_webhook({"result": False, "code": "rejected", "message": "provider said no", "retryable": False})
    assert provider_message["code"] == "rejected"
    assert provider_message["retryable"] is False
    assert provider_message["message"] == "provider said no"

    alert_channel = Channel.objects.create(
        name="告警中心",
        channel_type=ChannelChoices.NATS,
        config={"method_name": "receive_alert_events"},
        description="alert copy",
        team=[1],
    )

    def dispatch_alert(response, **overrides):
        monkeypatch.setattr(
            "apps.system_mgmt.nats.channels.send_msg_with_channel",
            lambda *args, **kwargs: response,
        )
        payload = {
            "delivery_key": "delivery-i18n",
            "channel_id": alert_channel.id,
            "organization_ids": [1],
            "recipients": [],
            "title": "",
            "body": "alert",
            "event_payload": {"delivery_id": "delivery-i18n", "organizations": [1]},
            "required_delivery_mode": "alert_event_copy",
            "producer": "lite-monitor",
            "ack_mode": "per_event_v1",
            "ack_token": "receiver-secret",
        }
        payload.update(overrides)
        return _authenticated_dispatch(**payload)

    event_results = [{"delivery_id": "delivery-i18n", "status": "rejected", "retryable": False}]
    partial = dispatch_alert({"result": False, "data": {"event_results": event_results}})
    assert partial["result"] is False
    assert partial["code"] == "alert_copy_partial"
    assert partial["retryable"] is False
    assert partial["data"] == {"event_results": event_results}
    assert partial["message"] == system_mgmt_message(None, "error.alert_copy_partial_accepted") == "告警中心仅接受了部分事件副本。"

    partial_with_message = dispatch_alert(
        {
            "result": False,
            "message": "Alert events were only partially accepted.",
            "data": {"event_results": event_results},
        }
    )
    assert partial_with_message["message"] == "Alert events were only partially accepted."
    assert partial_with_message["data"] == {"event_results": event_results}

    rejected = dispatch_alert(
        {"result": True, "data": {"ingestion": {"accepted": 0, "skipped": 0, "errored": 1}}},
        ack_mode="",
        ack_token="",
    )
    assert rejected["result"] is False
    assert rejected["code"] == "alert_copy_rejected"
    assert rejected["retryable"] is True
    assert rejected["message"] == system_mgmt_message(None, "error.alert_copy_rejected") == "告警中心未接受事件副本。"


def test_get_wechat_settings():
    # 没有 wechat 配置时仍返回标准结构
    result = nats_api.get_wechat_settings()
    assert "result" in result


# ---------------------------------------------------------------------------
# revoke_token
# ---------------------------------------------------------------------------
def test_revoke_token_invalid():
    # 非法 token，解析失败 -> result False（异常被捕获）
    result = nats_api.revoke_token("Basic not-a-real-jwt")
    assert result["result"] is False
