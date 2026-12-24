"""多个 system_mgmt ViewSet 的 API 行为测试（经 DRF 路由，superuser 绕过权限）。

覆盖：group_data_rule / custom_menu_group / login_module / operation_log / error_log。
只 mock 真实外部边界（log_operation、celery delay、clear_users_permission_cache）。
"""
import logging
from unittest.mock import patch

import pytest
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.core.logger import SafeLogException
from apps.system_mgmt.models import CustomMenuGroup, ErrorLog, Group, GroupDataRule, LoginModule, OperationLog

pytestmark = pytest.mark.django_db

V = "/api/v1/system_mgmt"


@pytest.fixture
def super_client(db):
    from apps.base.models import User as BaseUser

    admin = BaseUser.objects.create_user(username="vsadmin", password="pw", domain="domain.com", locale="en")
    admin.is_superuser = True
    admin.save()
    client = APIClient()
    client.force_authenticate(user=admin)
    # current_team cookie 供 GroupFilterMixin 使用
    client.cookies["current_team"] = "1"
    return client


# ---------------------------------------------------------------------------
# group_data_rule
# ---------------------------------------------------------------------------
@pytest.fixture
def cmdb_catalog():
    catalog = [{"name": "instances", "children": [{"name": "host"}]}]
    with patch("apps.system_mgmt.viewset.group_data_rule_viewset.CMDB.get_module_list", return_value=catalog):
        yield


def test_group_data_rule_list_and_create(cmdb_catalog):
    from apps.base.models import User as BaseUser

    admin = BaseUser.objects.create_user(username="gdradmin", password="pw", domain="domain.com", locale="en")
    admin.is_superuser = True
    admin.save()
    client = APIClient()
    client.force_authenticate(user=admin)

    with patch("apps.system_mgmt.utils.operation_log_utils.log_operation"):
        create = client.post(
            f"{V}/group_data_rule/",
            {
                "name": "规则1",
                "app": "cmdb",
                "group_id": 5,
                "group_name": "组5",
                "rules": {"a": 1},
            },
            format="json",
        )
    assert create.status_code in (200, 201)
    assert GroupDataRule.objects.filter(name="规则1").exists()

    lst = client.get(f"{V}/group_data_rule/")
    assert lst.status_code == 200


def test_group_data_rule_list_search_matches_name(super_client):
    GroupDataRule.objects.create(name="itsm-rule", app="cmdb", group_id=1, group_name="g", rules={})
    GroupDataRule.objects.create(name="other-rule", app="cmdb", group_id=1, group_name="g", rules={})

    matched = super_client.get(f"{V}/group_data_rule/?app=cmdb&search=itsm&page=1&page_size=20")
    assert matched.status_code == 200
    names = [item["name"] for item in matched.json()["data"]["items"]]
    assert names == ["itsm-rule"]


def test_catalog_for_logs_sanitized_failure(caplog):
    from apps.system_mgmt.viewset.group_data_rule_viewset import GroupDataRuleViewSet

    sentinel = "catalog-save-secret"
    caught = {}

    def boom():
        error = RuntimeError(sentinel)
        caught["error"] = error
        raise error

    view = GroupDataRuleViewSet()
    fake_client = type("C", (), {"get_module_list": staticmethod(boom)})()
    with patch.object(GroupDataRuleViewSet, "get_client", return_value=fake_client), caplog.at_level(logging.ERROR, logger="system-manager"):
        with pytest.raises(ValidationError, match="resource catalog is unavailable"):
            view._catalog_for("cmdb")

    records = [record for record in caplog.records if "event=data_rule_catalog_failed" in record.getMessage()]
    assert len(records) == 1
    record = records[0]
    error = caught["error"]
    assert record.msg == "event=data_rule_catalog_failed failed_stage=get_module_list app=%s error_type=%s"
    assert record.args == ("cmdb", "RuntimeError")
    assert record.getMessage() == "event=data_rule_catalog_failed failed_stage=get_module_list app=cmdb error_type=RuntimeError"
    assert record.exc_info[0] is SafeLogException
    assert record.exc_info[1] is not error
    assert record.exc_info[2] is error.__traceback__
    formatted = logging.Formatter("%(levelname)s %(message)s").format(record)
    assert sentinel not in formatted
    assert sentinel not in caplog.text
    assert str(error) == sentinel


def test_accessible_groups_hides_archived_organizations(super_client):
    active = Group.objects.create(name="rule-active-org", parent_id=0, is_delete=False)
    archived = Group.objects.create(name="rule-archived-org", parent_id=0, is_delete=True)
    guest = Group.objects.create(name="OpsPilotGuest", parent_id=0, is_delete=False)

    resp = super_client.get(f"{V}/group_data_rule/accessible_groups/")

    assert resp.status_code == 200
    ids = {item["id"] for item in resp.json()["data"]}
    assert active.id in ids
    assert archived.id not in ids
    assert guest.id not in ids


def test_group_data_rule_retrieve_disabled(super_client):
    rule = GroupDataRule.objects.create(name="r", app="cmdb", group_id=1, group_name="g", rules={})
    resp = super_client.get(f"{V}/group_data_rule/{rule.id}/")
    assert resp.status_code == 405


def test_group_data_rule_update_and_destroy(super_client, cmdb_catalog):
    rule = GroupDataRule.objects.create(name="r", app="cmdb", group_id=1, group_name="g", rules={})
    with patch("apps.system_mgmt.utils.operation_log_utils.log_operation"), patch(
        "apps.system_mgmt.viewset.group_data_rule_viewset.clear_users_permission_cache"
    ):
        upd = super_client.put(
            f"{V}/group_data_rule/{rule.id}/",
            {"name": "r-new", "app": "cmdb", "group_id": 1, "group_name": "g", "rules": {}},
            format="json",
        )
        assert upd.status_code == 200
        rule.refresh_from_db()
        assert rule.name == "r-new"

        dele = super_client.delete(f"{V}/group_data_rule/{rule.id}/")
        assert dele.status_code in (200, 204)
        assert not GroupDataRule.objects.filter(id=rule.id).exists()


def test_registered_app_without_data_object_api_is_client_error(super_client):
    message = "This application has no data object API"
    for app in ("alarm", "apm", "rum", "workflow", "system-manager"):
        module = super_client.get(f"{V}/group_data_rule/get_app_module/?app={app}")
        assert module.status_code == 400
        assert module.json() == {"result": False, "message": message}

        data = super_client.get(f"{V}/group_data_rule/get_app_data/?app={app}&module=x&page=1&page_size=10&group_id=1")
        assert data.status_code == 400
        assert data.json() == {"result": False, "message": message}


def test_unknown_client_id_is_app_not_found(super_client):
    for app in ("ops-console", "not-a-real-app"):
        module = super_client.get(f"{V}/group_data_rule/get_app_module/?app={app}")
        assert module.status_code == 400
        assert module.json() == {"result": False, "message": "APP not found"}

        data = super_client.get(f"{V}/group_data_rule/get_app_data/?app={app}&module=x&page=1&page_size=10&group_id=1")
        assert data.status_code == 400
        assert data.json() == {"result": False, "message": "APP not found"}


def test_group_data_rule_get_app_module(super_client):
    fake_client = type("C", (), {"get_module_list": staticmethod(lambda: [{"display_name": "模块A"}])})()
    with patch.object(
        __import__("apps.system_mgmt.viewset.group_data_rule_viewset", fromlist=["GroupDataRuleViewSet"]).GroupDataRuleViewSet,
        "get_client",
        return_value=fake_client,
    ):
        resp = super_client.get(f"{V}/group_data_rule/get_app_module/?app=cmdb")
    assert resp.status_code == 200
    assert resp.json()["result"] is True


def test_group_data_rule_get_app_module_catalog_failure_is_client_error(super_client, caplog):
    sentinel = "catalog-secret-token"
    caught = {}

    def boom():
        error = RuntimeError(sentinel)
        caught["error"] = error
        raise error

    fake_client = type("C", (), {"get_module_list": staticmethod(boom)})()
    with patch.object(
        __import__("apps.system_mgmt.viewset.group_data_rule_viewset", fromlist=["GroupDataRuleViewSet"]).GroupDataRuleViewSet,
        "get_client",
        return_value=fake_client,
    ), caplog.at_level(logging.ERROR, logger="system-manager"):
        resp = super_client.get(f"{V}/group_data_rule/get_app_module/?app=cmdb")

    assert resp.status_code == 400
    assert resp.json() == {"result": False, "message": "Failed to load the resource catalog. Try again later."}
    records = [record for record in caplog.records if "event=data_rule_catalog_failed" in record.getMessage()]
    assert len(records) == 1
    record = records[0]
    error = caught["error"]
    assert record.msg == "event=data_rule_catalog_failed failed_stage=get_app_module app=%s error_type=%s"
    assert record.args == ("cmdb", "RuntimeError")
    assert record.getMessage() == "event=data_rule_catalog_failed failed_stage=get_app_module app=cmdb error_type=RuntimeError"
    assert record.exc_info[0] is SafeLogException
    assert record.exc_info[1] is not error
    assert record.exc_info[2] is error.__traceback__
    formatted = logging.Formatter("%(levelname)s %(message)s").format(record)
    assert sentinel not in formatted
    assert sentinel not in caplog.text
    assert str(error) == sentinel


def test_group_data_rule_get_app_module_rejects_non_list_catalog(super_client):
    fake_client = type("C", (), {"get_module_list": staticmethod(lambda: {"result": False})})()
    with patch.object(
        __import__("apps.system_mgmt.viewset.group_data_rule_viewset", fromlist=["GroupDataRuleViewSet"]).GroupDataRuleViewSet,
        "get_client",
        return_value=fake_client,
    ):
        resp = super_client.get(f"{V}/group_data_rule/get_app_module/?app=cmdb")
    assert resp.status_code == 400
    assert resp.json() == {"result": False, "message": "Failed to load the resource catalog. Try again later."}


def test_group_data_rule_get_app_data_resource_failure_is_client_error(super_client, caplog):
    sentinel = "resource-secret-token"
    caught = {}

    def boom(**_kwargs):
        error = RuntimeError(sentinel)
        caught["error"] = error
        raise error

    fake_client = type("C", (), {"get_module_data": staticmethod(boom)})()
    with patch.object(
        __import__("apps.system_mgmt.viewset.group_data_rule_viewset", fromlist=["GroupDataRuleViewSet"]).GroupDataRuleViewSet,
        "get_client",
        return_value=fake_client,
    ), caplog.at_level(logging.ERROR, logger="system-manager"):
        resp = super_client.get(f"{V}/group_data_rule/get_app_data/?app=cmdb&module=instances&child_module=host&page=1&page_size=10&group_id=1")

    assert resp.status_code == 400
    assert resp.json() == {"result": False, "message": "Failed to load resource data. Try again later."}
    records = [record for record in caplog.records if "event=data_rule_resource_failed" in record.getMessage()]
    assert len(records) == 1
    record = records[0]
    error = caught["error"]
    assert record.msg == "event=data_rule_resource_failed failed_stage=get_app_data app=%s error_type=%s"
    assert record.args == ("cmdb", "RuntimeError")
    assert record.getMessage() == "event=data_rule_resource_failed failed_stage=get_app_data app=cmdb error_type=RuntimeError"
    assert record.exc_info[0] is SafeLogException
    assert record.exc_info[1] is not error
    assert record.exc_info[2] is error.__traceback__
    formatted = logging.Formatter("%(levelname)s %(message)s").format(record)
    assert sentinel not in formatted
    assert sentinel not in caplog.text
    assert str(error) == sentinel


# ---------------------------------------------------------------------------
# custom_menu_group
# ---------------------------------------------------------------------------
def test_custom_menu_group_list_and_create(super_client):
    with patch("apps.system_mgmt.utils.operation_log_utils.log_operation"):
        create = super_client.post(
            f"{V}/custom_menu_group/",
            {"display_name": "菜单A", "app": "cmdb", "menus": []},
            format="json",
        )
    assert create.status_code in (200, 201)
    grp = CustomMenuGroup.objects.get(display_name="菜单A", app="cmdb")
    assert grp.is_build_in is False

    lst = super_client.get(f"{V}/custom_menu_group/")
    assert lst.status_code == 200


def test_custom_menu_group_update_builtin_forbidden(super_client):
    grp = CustomMenuGroup.objects.create(display_name="内置", app="cmdb", is_build_in=True, menus=[])
    resp = super_client.put(
        f"{V}/custom_menu_group/{grp.id}/",
        {"display_name": "x", "app": "cmdb", "menus": []},
        format="json",
    )
    assert resp.status_code == 403


def test_custom_menu_group_destroy_builtin_forbidden(super_client):
    grp = CustomMenuGroup.objects.create(display_name="内置2", app="cmdb", is_build_in=True, menus=[])
    resp = super_client.delete(f"{V}/custom_menu_group/{grp.id}/")
    assert resp.status_code == 403


def test_custom_menu_group_change_enable(super_client):
    page = [{"name": "search", "url": "/cmdb/search"}]
    other = CustomMenuGroup.objects.create(display_name="老的", app="cmdb", is_enabled=True, is_build_in=False, menus=page)
    grp = CustomMenuGroup.objects.create(display_name="新的", app="cmdb", is_enabled=False, is_build_in=False, menus=page)
    with patch("apps.system_mgmt.utils.operation_log_utils.log_operation"):
        resp = super_client.post(f"{V}/custom_menu_group/{grp.id}/change_enable/", {"is_enabled": True}, format="json")
    assert resp.status_code == 200
    grp.refresh_from_db()
    other.refresh_from_db()
    # 启用新的会禁用同 app 其它
    assert grp.is_enabled is True
    assert other.is_enabled is False


def test_custom_menu_group_disable_last_returns_to_builtin(super_client):
    builtin = CustomMenuGroup.objects.create(display_name="内置", app="cmdb", is_enabled=False, is_build_in=True, menus=[])
    custom = CustomMenuGroup.objects.create(display_name="自定义", app="cmdb", is_enabled=True, is_build_in=False, menus=[])
    with patch("apps.system_mgmt.utils.operation_log_utils.log_operation"):
        resp = super_client.post(f"{V}/custom_menu_group/{custom.id}/change_enable/", {"is_enabled": False}, format="json")
    assert resp.status_code == 200
    builtin.refresh_from_db()
    custom.refresh_from_db()
    assert custom.is_enabled is False
    assert builtin.is_enabled is True


def test_custom_menu_group_copy_rejects_empty_menus(super_client):
    grp = CustomMenuGroup.objects.create(display_name="有菜单", app="cmdb", is_build_in=False, menus=[{"name": "search"}])
    with patch("apps.system_mgmt.utils.operation_log_utils.log_operation"):
        resp = super_client.post(
            f"{V}/custom_menu_group/{grp.id}/copy/",
            {"menus": []},
            format="json",
        )
    assert resp.status_code == 400
    assert not CustomMenuGroup.objects.filter(app="cmdb", display_name="有菜单_copy").exists()


def test_custom_menu_group_update_rejects_empty_menus(super_client):
    grp = CustomMenuGroup.objects.create(display_name="有菜单", app="cmdb", is_build_in=False, menus=[{"name": "search"}])
    resp = super_client.put(
        f"{V}/custom_menu_group/{grp.id}/",
        {"display_name": "有菜单", "app": "cmdb", "menus": []},
        format="json",
    )
    assert resp.status_code == 400
    grp.refresh_from_db()
    assert grp.menus == [{"name": "search"}]


def test_custom_menu_group_enable_rejects_empty_menus(super_client):
    grp = CustomMenuGroup.objects.create(display_name="空的", app="cmdb", is_enabled=False, is_build_in=False, menus=[])
    resp = super_client.post(f"{V}/custom_menu_group/{grp.id}/change_enable/", {"is_enabled": True}, format="json")
    assert resp.status_code == 400
    grp.refresh_from_db()
    assert grp.is_enabled is False


EMPTY_DIRECTORY = [{"title": "目录", "name": "folder", "children": [{"title": "子目录", "name": "nested", "children": []}]}]
SEARCH_PAGE = [{"name": "search", "url": "/cmdb/search"}]


def test_custom_menu_group_create_allows_empty_directory_then_edit(super_client):
    with patch("apps.system_mgmt.utils.operation_log_utils.log_operation"):
        create = super_client.post(
            f"{V}/custom_menu_group/",
            {"display_name": "先建组", "app": "cmdb", "menus": EMPTY_DIRECTORY},
            format="json",
        )
    assert create.status_code in (200, 201)
    grp = CustomMenuGroup.objects.get(display_name="先建组", app="cmdb")
    assert grp.menus == EMPTY_DIRECTORY

    rejected = super_client.put(
        f"{V}/custom_menu_group/{grp.id}/",
        {"display_name": "先建组", "app": "cmdb", "menus": EMPTY_DIRECTORY},
        format="json",
    )
    assert rejected.status_code == 400

    saved = super_client.put(
        f"{V}/custom_menu_group/{grp.id}/",
        {"display_name": "先建组", "app": "cmdb", "menus": SEARCH_PAGE},
        format="json",
    )
    assert saved.status_code == 200
    grp.refresh_from_db()
    assert grp.menus == SEARCH_PAGE


def test_custom_menu_group_partial_update_rejects_empty_list_and_directory(super_client):
    grp = CustomMenuGroup.objects.create(display_name="有菜单", app="cmdb", is_build_in=False, menus=SEARCH_PAGE)
    empty = super_client.patch(f"{V}/custom_menu_group/{grp.id}/", {"menus": []}, format="json")
    assert empty.status_code == 400
    directory = super_client.patch(f"{V}/custom_menu_group/{grp.id}/", {"menus": EMPTY_DIRECTORY}, format="json")
    assert directory.status_code == 400
    grp.refresh_from_db()
    assert grp.menus == SEARCH_PAGE


def test_custom_menu_group_copy_rejects_empty_directory(super_client):
    grp = CustomMenuGroup.objects.create(display_name="有菜单", app="cmdb", is_build_in=False, menus=SEARCH_PAGE)
    with patch("apps.system_mgmt.utils.operation_log_utils.log_operation"):
        sent = super_client.post(
            f"{V}/custom_menu_group/{grp.id}/copy/",
            {"menus": EMPTY_DIRECTORY},
            format="json",
        )
    assert sent.status_code == 400

    stored = CustomMenuGroup.objects.create(display_name="只有目录", app="cmdb", is_build_in=False, menus=EMPTY_DIRECTORY)
    with patch("apps.system_mgmt.utils.operation_log_utils.log_operation"):
        copied = super_client.post(f"{V}/custom_menu_group/{stored.id}/copy/", {}, format="json")
    assert copied.status_code == 400
    assert not CustomMenuGroup.objects.filter(app="cmdb", display_name__endswith="_copy").exists()


def test_custom_menu_group_enable_rejects_empty_directory(super_client):
    grp = CustomMenuGroup.objects.create(display_name="只有目录", app="cmdb", is_enabled=False, is_build_in=False, menus=EMPTY_DIRECTORY)
    resp = super_client.post(f"{V}/custom_menu_group/{grp.id}/change_enable/", {"is_enabled": True}, format="json")
    assert resp.status_code == 400
    grp.refresh_from_db()
    assert grp.is_enabled is False


def test_custom_menu_group_directory_with_page_can_be_saved_and_enabled(super_client):
    tree = [{"title": "目录", "name": "folder", "children": [{"name": "search", "url": "/cmdb/search"}]}]
    grp = CustomMenuGroup.objects.create(display_name="有页面", app="cmdb", is_enabled=False, is_build_in=False, menus=[])
    saved = super_client.put(
        f"{V}/custom_menu_group/{grp.id}/",
        {"display_name": "有页面", "app": "cmdb", "menus": tree},
        format="json",
    )
    assert saved.status_code == 200
    with patch("apps.system_mgmt.utils.operation_log_utils.log_operation"):
        enabled = super_client.post(f"{V}/custom_menu_group/{grp.id}/change_enable/", {"is_enabled": True}, format="json")
    assert enabled.status_code == 200
    grp.refresh_from_db()
    assert grp.is_enabled is True
    assert grp.menus == tree


def test_custom_menu_group_change_enable_missing_param(super_client):
    grp = CustomMenuGroup.objects.create(display_name="g", app="cmdb", is_build_in=False, menus=[])
    resp = super_client.post(f"{V}/custom_menu_group/{grp.id}/change_enable/", {}, format="json")
    assert resp.status_code == 400


def test_custom_menu_group_copy(super_client):
    grp = CustomMenuGroup.objects.create(
        display_name="原始",
        app="cmdb",
        is_build_in=False,
        menus=[{"id": 1, "name": "search", "url": "/cmdb/search"}],
    )
    with patch("apps.system_mgmt.utils.operation_log_utils.log_operation"):
        resp = super_client.post(f"{V}/custom_menu_group/{grp.id}/copy/", {}, format="json")
    assert resp.status_code == 200
    assert CustomMenuGroup.objects.filter(app="cmdb", display_name="原始_copy").exists()


def test_custom_menu_group_get_menus(super_client):
    CustomMenuGroup.objects.create(display_name="启用的", app="cmdb", is_enabled=True, is_build_in=False, menus=[{"id": 1}])
    resp = super_client.get(f"{V}/custom_menu_group/get_menus/?app=cmdb")
    assert resp.status_code == 200
    assert resp.json()["data"]["menus"] == [{"id": 1}]


def test_custom_menu_group_get_menus_not_found(super_client):
    resp = super_client.get(f"{V}/custom_menu_group/get_menus/?app=nonexistent")
    assert resp.status_code == 404


def test_custom_menu_group_get_menus_missing_app(super_client):
    resp = super_client.get(f"{V}/custom_menu_group/get_menus/")
    assert resp.status_code == 400


# ---------------------------------------------------------------------------
# login_module
# ---------------------------------------------------------------------------
def test_login_module_legacy_routes_are_not_exposed(super_client):
    lm = LoginModule.objects.create(
        name="legacy-login-module",
        source_type="wechat",
        other_config={},
    )

    assert super_client.get(f"{V}/login_module/").status_code == 404
    assert (
        super_client.post(
            f"{V}/login_module/",
            {"name": "ldapX", "source_type": "ldap", "other_config": {}},
            format="json",
        ).status_code
        == 404
    )
    assert super_client.delete(f"{V}/login_module/{lm.id}/").status_code == 404
    assert LoginModule.objects.filter(id=lm.id).exists()


def test_login_module_sync_data():
    """sync_data 未通过 @action 路由，直接调用 viewset 方法验证下发 celery 任务。"""
    import types

    from apps.system_mgmt.viewset.login_module_viewset import LoginModuleViewSet

    lm = LoginModule.objects.create(name="syncmod", source_type="ldap", other_config={}, enabled=True)
    vs = LoginModuleViewSet()
    vs.loader = None
    vs.get_object = lambda: lm
    request = types.SimpleNamespace(user=types.SimpleNamespace(username="a", domain="domain.com", is_superuser=True), META={}, data={})
    with patch("apps.system_mgmt.viewset.login_module_viewset.sync_user_and_group_by_login_module") as m_task, patch(
        "apps.system_mgmt.viewset.login_module_viewset.log_operation"
    ) as mock_log:
        resp = vs.sync_data(request)
    import json

    assert json.loads(resp.content)["result"] is True
    m_task.delay.assert_called_once_with(lm.id)
    mock_log.assert_called_once()
    assert mock_log.call_args.kwargs["outcome"] == "accepted"
    assert mock_log.call_args.kwargs["target_type"] == "login_module"
    assert mock_log.call_args.kwargs["target_id"] == lm.id
    assert mock_log.call_args.kwargs["target_name"] == lm.name


# ---------------------------------------------------------------------------
# operation_log (GroupFilterMixin -> needs current_team cookie)
# ---------------------------------------------------------------------------
@pytest.fixture
def log_client(super_client):
    group = Group.objects.create(name="日志查询组织", parent_id=0)
    super_client.cookies["current_team"] = str(group.id)
    return super_client


def test_operation_log_list(log_client):
    resp = log_client.get(f"{V}/operation_log/")
    assert resp.status_code == 200


def test_operation_log_retrieve_disabled(super_client):
    log = OperationLog.objects.create(username="x", domain="domain.com", source_ip="127.0.0.1", app="cmdb", action_type="create", summary="s")
    resp = super_client.get(f"{V}/operation_log/{log.id}/")
    assert resp.status_code == 405


def test_operation_log_export_excel(log_client):
    resp = log_client.post(f"{V}/operation_log/export_excel/", {"selected_ids": []}, format="json")
    assert resp.status_code == 200
    assert "spreadsheetml" in resp["Content-Type"]


# ---------------------------------------------------------------------------
# error_log
# ---------------------------------------------------------------------------
def test_error_log_list(log_client):
    resp = log_client.get(f"{V}/error_log/")
    assert resp.status_code == 200


def test_error_log_write_methods_disabled(super_client):
    log = ErrorLog.objects.create(username="x", app="cmdb", module="m", error_message="e", domain="domain.com")
    # retrieve 禁用
    assert super_client.get(f"{V}/error_log/{log.id}/").status_code == 405
    # create 禁用
    assert super_client.post(f"{V}/error_log/", {}, format="json").status_code == 405
