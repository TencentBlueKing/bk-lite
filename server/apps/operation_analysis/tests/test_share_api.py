import uuid
from types import SimpleNamespace

import pytest
from rest_framework.test import APIClient

from apps.operation_analysis.models.datasource_models import DataSourceAPIModel, NameSpace
from apps.operation_analysis.models.models import Architecture, Dashboard, Directory, NetworkTopology
from apps.system_mgmt.models.app import App
from apps.system_mgmt.models.menu import Menu
from apps.system_mgmt.models.role import Role
from apps.system_mgmt.models.user import Group, User


@pytest.fixture
def dashboard(db):
    directory = Directory.objects.create(name=f"share-api-dir-{uuid.uuid4()}", groups=[1], created_by="alice")
    return Dashboard.objects.create(
        name=f"share-api-dashboard-{uuid.uuid4()}",
        directory=directory,
        groups=[1],
        created_by="alice",
        domain="domain.com",
        view_sets=[],
    )


@pytest.fixture
def sharer(db):
    User.objects.create(
        username="alice",
        domain="domain.com",
        display_name="Alice",
        email="alice@example.com",
        password="x",
        group_list=[{"id": 1}],
    )
    return SimpleNamespace(
        id=1,
        pk=1,
        username="alice",
        domain="domain.com",
        disabled=False,
        is_superuser=True,
        is_authenticated=True,
        locale="zh-Hans",
        group_list=[{"id": 1}],
    )


@pytest.fixture
def visitor(db):
    User.objects.create(
        username="bob",
        domain="other.com",
        display_name="Bob",
        email="bob@example.com",
        password="x",
        group_list=[{"id": 99}],
    )
    return SimpleNamespace(
        id=2,
        pk=2,
        username="bob",
        domain="other.com",
        disabled=False,
        is_superuser=False,
        is_authenticated=True,
        locale="zh-Hans",
        group_list=[{"id": 99}],
    )


@pytest.mark.django_db
def test_prepare_is_login_exempt_for_auth_middleware():
    """未登录 prepare 不带 Bearer；必须绕过 AuthMiddleware，否则登录后会被误判为会话过期。"""
    from django.test import RequestFactory

    from apps.core.middlewares.auth_middleware import AuthMiddleware
    from apps.operation_analysis.views.share_view import DashboardShareAccessViewSet

    view = DashboardShareAccessViewSet.as_view({"post": "prepare"})
    assert getattr(view, "login_exempt", False) is True

    mw = AuthMiddleware(get_response=lambda request: None)
    request = RequestFactory().post(
        "/api/v1/operation_analysis/api/dashboard_share/prepare/",
        data='{"token":"x"}',
        content_type="application/json",
    )
    assert mw.process_view(request, view, [], {}) is None


@pytest.mark.django_db
def test_anonymous_prepare_returns_state_without_bearer(settings, dashboard, sharer, monkeypatch):
    settings.DASHBOARD_SHARE_SIGNING_KEY = "test-signing-key-at-least-32-bytes"
    monkeypatch.setattr(
        "apps.operation_analysis.services.share_service.can_view_canvas",
        lambda **_: True,
    )
    sharer_client = APIClient()
    sharer_client.force_authenticate(sharer)
    sharer_client.cookies["current_team"] = "1"
    created = sharer_client.post(
        f"/api/v1/operation_analysis/api/dashboard/{dashboard.id}/share/",
        {},
        format="json",
    )
    token = created.data["url"].rsplit("/", 1)[-1]

    anonymous = APIClient()
    response = anonymous.post(
        "/api/v1/operation_analysis/api/dashboard_share/prepare/",
        {"token": token},
        format="json",
    )
    assert response.status_code == 200
    assert "state" in response.data
    assert response.data["state"]
    assert "bk_dashboard_share_prep" in response.cookies
    assert "group_tree" not in response.data
    assert "space_id" not in response.data


@pytest.mark.django_db
def test_prepare_then_exchange_with_nonce_cookie(settings, dashboard, sharer, visitor, monkeypatch):
    settings.DASHBOARD_SHARE_SIGNING_KEY = "test-signing-key-at-least-32-bytes"
    monkeypatch.setattr(
        "apps.operation_analysis.services.share_service.can_view_canvas",
        lambda **_: True,
    )
    # 全局测试用 DummyCache，这里换成可读写内存缓存，否则 prepare state 无法跨请求
    store = {}

    def cache_add(key, value, timeout=None):
        if key in store:
            return False
        store[key] = value
        return True

    monkeypatch.setattr(
        "apps.operation_analysis.services.share_service.cache.set",
        lambda key, value, timeout=None: store.__setitem__(key, value),
    )
    monkeypatch.setattr(
        "apps.operation_analysis.services.share_service.cache.get",
        lambda key, default=None: store.get(key, default),
    )
    monkeypatch.setattr(
        "apps.operation_analysis.services.share_service.cache.delete",
        lambda key: store.pop(key, None) is not None,
    )
    monkeypatch.setattr(
        "apps.operation_analysis.services.share_service.cache.add",
        cache_add,
    )
    monkeypatch.setattr(
        "apps.operation_analysis.services.share_service.cache.incr",
        lambda key: store.__setitem__(key, int(store.get(key, 0)) + 1) or store[key],
    )

    sharer_client = APIClient()
    sharer_client.force_authenticate(sharer)
    sharer_client.cookies["current_team"] = "1"
    created = sharer_client.post(
        f"/api/v1/operation_analysis/api/dashboard/{dashboard.id}/share/",
        {},
        format="json",
    )
    token = created.data["url"].rsplit("/", 1)[-1]

    browser = APIClient()
    prepared = browser.post(
        "/api/v1/operation_analysis/api/dashboard_share/prepare/",
        {"token": token},
        format="json",
    )
    assert prepared.status_code == 200
    assert "bk_dashboard_share_prep" in prepared.cookies
    nonce = prepared.cookies["bk_dashboard_share_prep"].value
    state = prepared.data["state"]

    browser.force_authenticate(visitor)
    mismatched = browser.post(
        "/api/v1/operation_analysis/api/dashboard_share/exchange/",
        {"state": state},
        format="json",
        HTTP_COOKIE="bk_dashboard_share_prep=wrong-nonce",
    )
    assert mismatched.status_code == 404

    exchanged = browser.post(
        "/api/v1/operation_analysis/api/dashboard_share/exchange/",
        {"state": state},
        format="json",
        HTTP_COOKIE=f"bk_dashboard_share_prep={nonce}",
    )
    assert exchanged.status_code == 200, exchanged.data
    assert exchanged.data["session_id"]
    assert "group_tree" not in exchanged.data
    assert "space_id" not in exchanged.data

    replay = browser.post(
        "/api/v1/operation_analysis/api/dashboard_share/exchange/",
        {"state": state},
        format="json",
        HTTP_COOKIE=f"bk_dashboard_share_prep={nonce}",
    )
    assert replay.status_code == 404


@pytest.mark.django_db
def test_share_api_is_idempotent_and_post_only(settings, dashboard, sharer, monkeypatch):
    settings.DASHBOARD_SHARE_SIGNING_KEY = "test-signing-key-at-least-32-bytes"
    monkeypatch.setattr(
        "apps.operation_analysis.services.share_service.can_view_canvas",
        lambda **_: True,
    )
    client = APIClient()
    client.force_authenticate(sharer)
    client.cookies["current_team"] = "1"
    path = f"/api/v1/operation_analysis/api/dashboard/{dashboard.id}/share/"

    first = client.post(path, {}, format="json")
    second = client.post(path, {}, format="json")

    assert first.status_code == second.status_code == 200
    assert first.data["url"] == second.data["url"]
    assert set(first.data) == {"id", "url", "status", "sharer_username", "resource_type"}
    assert client.get(path).status_code == 405
    assert client.delete(f"{path}{first.data['id']}/").status_code == 404


@pytest.mark.django_db
def test_cross_tenant_visitor_can_exchange_and_read_dashboard(settings, dashboard, sharer, visitor, monkeypatch):
    settings.DASHBOARD_SHARE_SIGNING_KEY = "test-key"
    monkeypatch.setattr("apps.operation_analysis.services.share_service.can_view_canvas", lambda **_: True)
    sharer_client = APIClient()
    sharer_client.force_authenticate(sharer)
    sharer_client.cookies["current_team"] = "1"
    created = sharer_client.post(
        f"/api/v1/operation_analysis/api/dashboard/{dashboard.id}/share/",
        {},
        format="json",
    )
    token = created.data["url"].rsplit("/", 1)[-1]

    visitor_client = APIClient()
    visitor_client.force_authenticate(visitor)
    exchanged = visitor_client.post(
        "/api/v1/operation_analysis/api/dashboard_share/exchange/",
        {"token": token},
        format="json",
    )
    assert exchanged.status_code == 200

    detail = visitor_client.get(
        f"/api/v1/operation_analysis/api/dashboard_share/session/{exchanged.data['session_id']}/",
    )
    assert detail.status_code == 200
    assert detail.data["id"] == dashboard.id
    assert "groups" not in detail.data
    assert "created_by" not in detail.data


@pytest.mark.django_db
def test_share_session_module_apps_follow_sharer_not_visitor(settings, dashboard, sharer, visitor, monkeypatch):
    settings.DASHBOARD_SHARE_SIGNING_KEY = "test-signing-key-at-least-32-bytes"
    monkeypatch.setattr("apps.operation_analysis.services.share_service.can_view_canvas", lambda **_: True)
    App.objects.create(name="cmdb", display_name="CMDB", url="/cmdb")
    App.objects.create(name="monitor", display_name="Monitor", url="/monitor")
    cmdb_role = Role.objects.create(name="share-identity-guest", app="cmdb")
    monitor_role = Role.objects.create(name="share-opener-guest", app="monitor")
    alice = User.objects.get(username="alice", domain="domain.com")
    alice.role_list = [cmdb_role.id]
    # 角色解析按整数组织 ID 走；夹具里的 dict 组列表会让 get_user_all_roles 抛错。
    alice.group_list = []
    alice.save(update_fields=["role_list", "group_list"])
    bob = User.objects.get(username="bob", domain="other.com")
    bob.role_list = [monitor_role.id]
    bob.group_list = []
    bob.save(update_fields=["role_list", "group_list"])

    _, _, detail = _open_share_session(
        sharer,
        visitor,
        f"/api/v1/operation_analysis/api/dashboard/{dashboard.id}/share/",
        1,
    )

    assert detail.status_code == 200
    assert detail.data["authorized_app_names"] == ["cmdb"]


def _group_tree_ids(nodes):
    ids = []
    for node in nodes:
        ids.append(node["id"])
        ids.extend(_group_tree_ids(node.get("subGroups") or []))
    return ids


SHARE_GROUP_TREE_KEYS = {"id", "name", "hasAuth", "subGroupCount", "subGroups", "parentId"}
ORGANIZATION_FILTER = {
    "id": "org_id__string",
    "key": "org_id",
    "name": "组织",
    "type": "string",
    "enabled": True,
    "order": 0,
    "inputConfig": {"control": "organization"},
}


def _assert_share_group_tree_allowlist(nodes):
    for node in nodes:
        assert set(node) <= SHARE_GROUP_TREE_KEYS
        _assert_share_group_tree_allowlist(node.get("subGroups") or [])


def _open_share_session(sharer, visitor, share_path, current_team):
    sharer_client = APIClient()
    sharer_client.force_authenticate(sharer)
    sharer_client.cookies["current_team"] = str(current_team)
    created = sharer_client.post(share_path, {}, format="json")
    token = created.data["url"].rsplit("/", 1)[-1]
    visitor_client = APIClient()
    visitor_client.force_authenticate(visitor)
    exchanged = visitor_client.post(
        "/api/v1/operation_analysis/api/dashboard_share/exchange/",
        {"token": token},
        format="json",
    )
    assert exchanged.status_code == 200
    assert "group_tree" not in exchanged.data
    assert "space_id" not in exchanged.data
    detail = visitor_client.get(
        f"/api/v1/operation_analysis/api/dashboard_share/session/{exchanged.data['session_id']}/",
    )
    return created, exchanged, detail


@pytest.mark.django_db
def test_share_session_returns_sharer_group_tree_and_space_id(settings, dashboard, sharer, visitor, monkeypatch):
    settings.DASHBOARD_SHARE_SIGNING_KEY = "test-key"
    monkeypatch.setattr("apps.operation_analysis.services.share_service.can_view_canvas", lambda **_: True)

    parent = Group.objects.create(name=f"share-org-parent-{uuid.uuid4()}", parent_id=0)
    child = Group.objects.create(name=f"share-org-child-{uuid.uuid4()}", parent_id=parent.id)
    visitor_group = Group.objects.create(name=f"visitor-org-{uuid.uuid4()}", parent_id=0)
    alice = User.objects.get(username="alice", domain="domain.com")
    alice.group_list = [parent.id, child.id]
    alice.save(update_fields=["group_list"])
    bob = User.objects.get(username="bob", domain="other.com")
    bob.group_list = [visitor_group.id]
    bob.save(update_fields=["group_list"])
    dashboard.groups = [parent.id]
    dashboard.filters = [ORGANIZATION_FILTER]
    dashboard.save(update_fields=["groups", "filters"])

    created, exchanged, detail = _open_share_session(
        sharer,
        visitor,
        f"/api/v1/operation_analysis/api/dashboard/{dashboard.id}/share/",
        parent.id,
    )
    assert created.status_code == 200
    assert "group_tree" not in created.data
    assert exchanged.status_code == 200
    assert detail.status_code == 200
    assert detail.data["space_id"] == parent.id
    tree_ids = _group_tree_ids(detail.data["group_tree"])
    assert parent.id in tree_ids
    assert child.id in tree_ids
    assert visitor_group.id not in tree_ids
    assert "permission" not in detail.data
    assert "roles" not in detail.data
    assert "role_ids" not in detail.data
    assert "groups" not in detail.data
    _assert_share_group_tree_allowlist(detail.data["group_tree"])


@pytest.mark.django_db
def test_share_session_omits_group_tree_when_organization_filter_disabled(settings, dashboard, sharer, visitor, monkeypatch):
    settings.DASHBOARD_SHARE_SIGNING_KEY = "test-key"
    monkeypatch.setattr("apps.operation_analysis.services.share_service.can_view_canvas", lambda **_: True)
    dashboard.filters = [{**ORGANIZATION_FILTER, "enabled": False}]
    dashboard.save(update_fields=["filters"])

    _, _, detail = _open_share_session(
        sharer,
        visitor,
        f"/api/v1/operation_analysis/api/dashboard/{dashboard.id}/share/",
        1,
    )
    assert detail.status_code == 200
    assert "group_tree" not in detail.data
    assert "space_id" not in detail.data


@pytest.mark.django_db
def test_share_session_omits_group_tree_without_organization_filter(settings, dashboard, sharer, visitor, monkeypatch):
    settings.DASHBOARD_SHARE_SIGNING_KEY = "test-key"
    monkeypatch.setattr("apps.operation_analysis.services.share_service.can_view_canvas", lambda **_: True)
    dashboard.filters = [{"id": "keyword__string", "key": "keyword", "type": "string", "inputConfig": {"control": "input"}}]
    dashboard.save(update_fields=["filters"])

    _, _, detail = _open_share_session(
        sharer,
        visitor,
        f"/api/v1/operation_analysis/api/dashboard/{dashboard.id}/share/",
        1,
    )
    assert detail.status_code == 200
    assert "group_tree" not in detail.data
    assert "space_id" not in detail.data


@pytest.mark.django_db
def test_share_session_reads_legacy_input_mode_organization(settings, dashboard, sharer, visitor, monkeypatch):
    settings.DASHBOARD_SHARE_SIGNING_KEY = "test-key"
    monkeypatch.setattr("apps.operation_analysis.services.share_service.can_view_canvas", lambda **_: True)
    parent = Group.objects.create(name=f"legacy-org-{uuid.uuid4()}", parent_id=0)
    alice = User.objects.get(username="alice", domain="domain.com")
    alice.group_list = [parent.id]
    alice.save(update_fields=["group_list"])
    dashboard.groups = [parent.id]
    dashboard.filters = [
        {
            "id": "team__string",
            "key": "team",
            "type": "string",
            "enabled": True,
            "inputMode": "organization",
        }
    ]
    dashboard.save(update_fields=["groups", "filters"])

    _, _, detail = _open_share_session(
        sharer,
        visitor,
        f"/api/v1/operation_analysis/api/dashboard/{dashboard.id}/share/",
        parent.id,
    )
    assert detail.status_code == 200
    assert detail.data["space_id"] == parent.id
    assert parent.id in _group_tree_ids(detail.data["group_tree"])


@pytest.mark.django_db
def test_share_session_omits_group_tree_for_architecture_and_network_topology(settings, sharer, visitor, monkeypatch):
    settings.DASHBOARD_SHARE_SIGNING_KEY = "test-key"
    monkeypatch.setattr("apps.operation_analysis.services.share_service.can_view_canvas", lambda **_: True)
    directory = Directory.objects.create(name=f"share-no-org-dir-{uuid.uuid4()}", groups=[1], created_by="alice")
    architecture = Architecture.objects.create(
        name=f"share-architecture-{uuid.uuid4()}",
        directory=directory,
        groups=[1],
        created_by="alice",
        domain="domain.com",
        view_sets=[],
    )
    network = NetworkTopology.objects.create(
        name=f"share-network-{uuid.uuid4()}",
        directory=directory,
        groups=[1],
        created_by="alice",
        base_url="https://weops.example.com",
        token="encrypted-token",
    )

    _, _, architecture_detail = _open_share_session(
        sharer,
        visitor,
        f"/api/v1/operation_analysis/api/architecture/{architecture.id}/share/",
        1,
    )
    _, _, network_detail = _open_share_session(
        sharer,
        visitor,
        f"/api/v1/operation_analysis/api/network_topology/{network.id}/share/",
        1,
    )
    assert architecture_detail.status_code == 200
    assert "group_tree" not in architecture_detail.data
    assert "space_id" not in architecture_detail.data
    assert network_detail.status_code == 200
    assert "group_tree" not in network_detail.data
    assert "space_id" not in network_detail.data


@pytest.mark.django_db
def test_share_query_rejects_datasource_not_declared_by_dashboard(settings, dashboard, sharer, visitor, monkeypatch):
    settings.DASHBOARD_SHARE_SIGNING_KEY = "test-key"
    monkeypatch.setattr("apps.operation_analysis.services.share_service.can_view_canvas", lambda **_: True)
    datasource = DataSourceAPIModel.objects.create(
        name=f"unrelated-{uuid.uuid4()}",
        rest_api="monitor/test",
        groups=[1],
        created_by="alice",
        updated_by="alice",
    )
    sharer_client = APIClient()
    sharer_client.force_authenticate(sharer)
    sharer_client.cookies["current_team"] = "1"
    created = sharer_client.post(
        f"/api/v1/operation_analysis/api/dashboard/{dashboard.id}/share/",
        {},
        format="json",
    )
    token = created.data["url"].rsplit("/", 1)[-1]
    visitor_client = APIClient()
    visitor_client.force_authenticate(visitor)
    exchanged = visitor_client.post(
        "/api/v1/operation_analysis/api/dashboard_share/exchange/",
        {"token": token},
        format="json",
    )

    response = visitor_client.post(
        f"/api/v1/operation_analysis/api/dashboard_share/session/" f"{exchanged.data['session_id']}/query/{datasource.id}/",
        {},
        format="json",
    )

    assert response.status_code == 403


@pytest.mark.django_db
def test_share_resolves_declared_option_source_as_the_canvas_org(settings, dashboard, sharer, visitor, monkeypatch):
    settings.DASHBOARD_SHARE_SIGNING_KEY = "test-key"
    monkeypatch.setattr("apps.operation_analysis.services.share_service.can_view_canvas", lambda **_: True)
    declared = DataSourceAPIModel.objects.create(
        name=f"declared-{uuid.uuid4()}",
        rest_api=f"demo/declared-{uuid.uuid4()}",
        groups=[1],
        created_by="alice",
        updated_by="alice",
    )
    foreign = DataSourceAPIModel.objects.create(
        name=f"foreign-{uuid.uuid4()}",
        rest_api=f"demo/foreign-{uuid.uuid4()}",
        groups=[1],
        created_by="alice",
        updated_by="alice",
    )
    dashboard.view_sets = [{"valueConfig": {"dataSource": declared.id}}]
    dashboard.save(update_fields=["view_sets"])
    sharer_client = APIClient()
    sharer_client.force_authenticate(sharer)
    sharer_client.cookies["current_team"] = "1"
    created = sharer_client.post(
        f"/api/v1/operation_analysis/api/dashboard/{dashboard.id}/share/",
        {},
        format="json",
    )
    token = created.data["url"].rsplit("/", 1)[-1]
    visitor_client = APIClient()
    visitor_client.force_authenticate(visitor)
    visitor_client.cookies["current_team"] = "99"
    exchanged = visitor_client.post(
        "/api/v1/operation_analysis/api/dashboard_share/exchange/",
        {"token": token},
        format="json",
    )
    session_id = exchanged.data["session_id"]

    allowed = visitor_client.post(
        f"/api/v1/operation_analysis/api/dashboard_share/session/{session_id}/resolve_option_source/",
        {"sourceId": declared.id},
        format="json",
    )
    assert allowed.status_code == 200
    assert allowed.data["status"] == "resolved"
    assert allowed.data["id"] == declared.id

    denied = visitor_client.post(
        f"/api/v1/operation_analysis/api/dashboard_share/session/{session_id}/resolve_option_source/",
        {"sourceId": foreign.id},
        format="json",
    )
    assert denied.status_code == 200
    assert denied.data == {"status": "forbidden"}
    assert foreign.name not in str(denied.data)

    login_resolve = visitor_client.post(
        "/api/v1/operation_analysis/api/data_source/resolve_option_source/",
        {"sourceId": declared.id},
        format="json",
    )
    assert login_resolve.status_code == 403


@pytest.mark.django_db
def test_share_condition_field_source_is_queryable_without_opening_other_ids(settings, dashboard, sharer, visitor, monkeypatch):
    settings.DASHBOARD_SHARE_SIGNING_KEY = "test-key"
    monkeypatch.setattr("apps.operation_analysis.services.share_service.can_view_canvas", lambda **_: True)
    seen = {}

    def fake_get_data(self):
        seen["params"] = dict(self.params)
        return {"result": True, "data": [{"name": "host", "label": "主机"}]}

    monkeypatch.setattr(
        "apps.operation_analysis.common.get_nats_source_data.GetNatsData.get_data",
        fake_get_data,
    )
    chart = DataSourceAPIModel.objects.create(
        name=f"chart-{uuid.uuid4()}",
        rest_api=f"demo/chart-{uuid.uuid4()}",
        groups=[1],
        created_by="alice",
        updated_by="alice",
    )
    option = DataSourceAPIModel.objects.create(
        name=f"option-{uuid.uuid4()}",
        rest_api=f"demo/option-{uuid.uuid4()}",
        groups=[1],
        params=[{"name": "site_id", "type": "string", "filterType": "params"}],
        created_by="alice",
        updated_by="alice",
    )
    fields = DataSourceAPIModel.objects.create(
        name=f"fields-{uuid.uuid4()}",
        rest_api=f"demo/fields-{uuid.uuid4()}",
        groups=[1],
        params=[
            {"name": "metric_id", "type": "string", "filterType": "params"},
            {"name": "secret_filter", "type": "string", "filterType": "params"},
        ],
        created_by="alice",
        updated_by="alice",
    )
    chart.params = [
        {
            "name": "site",
            "type": "string",
            "filterType": "params",
            "inputConfig": {
                "control": "select",
                "optionsSource": {
                    "type": "dynamic",
                    "sourceId": option.id,
                    "valueField": "id",
                    "labelField": "name",
                    "queryParams": {"site_id": {"ref": "site"}},
                },
            },
        }
    ]
    chart.save(update_fields=["params"])
    foreign = DataSourceAPIModel.objects.create(
        name=f"foreign-fields-{uuid.uuid4()}",
        rest_api=f"demo/foreign-fields-{uuid.uuid4()}",
        groups=[1],
        created_by="alice",
        updated_by="alice",
    )
    locked = DataSourceAPIModel.objects.create(
        name=f"locked-fields-{uuid.uuid4()}",
        rest_api=f"demo/locked-fields-{uuid.uuid4()}",
        groups=[2],
        created_by="alice",
        updated_by="alice",
    )
    DataSourceAPIModel.objects.create(
        name=f"ambiguous-a-{uuid.uuid4()}",
        rest_api="demo/ambiguous-condition-fields",
        groups=[1],
        created_by="alice",
        updated_by="alice",
    )
    DataSourceAPIModel.objects.create(
        name=f"ambiguous-b-{uuid.uuid4()}",
        rest_api="demo/ambiguous-condition-fields",
        groups=[1],
        created_by="alice",
        updated_by="alice",
    )
    data_source_menu = Menu.objects.create(
        name="data_source-View",
        display_name="View data source",
        url="",
        app="ops-analysis",
    )
    role = Role.objects.create(
        name=f"condition-field-role-{uuid.uuid4()}",
        app="ops-analysis",
        menu_list=[data_source_menu.id],
    )
    persisted_sharer = User.objects.get(username="alice", domain="domain.com")
    persisted_sharer.role_list = [role.id]
    persisted_sharer.group_list = [1]
    persisted_sharer.save(update_fields=["role_list", "group_list"])
    dashboard.view_sets = [{"valueConfig": {"dataSource": chart.id, "dataSourceParams": []}}]
    dashboard.filters = [
        {
            "id": "row_filter__conditionFilter",
            "key": "row_filter",
            "name": "条件",
            "type": "conditionFilter",
            "order": 1,
            "enabled": True,
            "inputConfig": {
                "control": "conditionFilter",
                "fields": {
                    "kind": "dynamic",
                    "sourceId": fields.id,
                    "valueField": "name",
                    "labelField": "label",
                    "queryParams": {"metric_id": {"ref": "metric_id"}},
                },
            },
        }
    ]
    dashboard.save(update_fields=["view_sets", "filters"])
    sharer_client = APIClient()
    sharer_client.force_authenticate(sharer)
    sharer_client.cookies["current_team"] = "1"
    created = sharer_client.post(
        f"/api/v1/operation_analysis/api/dashboard/{dashboard.id}/share/",
        {},
        format="json",
    )
    visitor_client = APIClient()
    visitor_client.force_authenticate(visitor)
    visitor_client.cookies["current_team"] = "99"
    exchanged = visitor_client.post(
        "/api/v1/operation_analysis/api/dashboard_share/exchange/",
        {"token": created.data["url"].rsplit("/", 1)[-1]},
        format="json",
    )
    session_id = exchanged.data["session_id"]

    def resolve(body):
        return visitor_client.post(
            f"/api/v1/operation_analysis/api/dashboard_share/session/{session_id}/resolve_option_source/",
            body,
            format="json",
        )

    chart_resolved = resolve({"sourceId": chart.id})
    option_resolved = resolve({"sourceId": option.id})
    fields_resolved = resolve({"sourceId": fields.id})
    assert chart_resolved.data["status"] == "resolved"
    assert option_resolved.data["id"] == option.id
    assert fields_resolved.data == {"status": "resolved", "id": fields.id}

    loaded = visitor_client.post(
        f"/api/v1/operation_analysis/api/dashboard_share/session/{session_id}/query/{fields.id}/",
        {"metric_id": "metric-1"},
        format="json",
    )
    assert loaded.status_code == 200
    assert loaded.data["data"] == [{"name": "host", "label": "主机"}]
    assert seen["params"]["metric_id"] == "metric-1"

    option_loaded = visitor_client.post(
        f"/api/v1/operation_analysis/api/dashboard_share/session/{session_id}/query/{option.id}/",
        {"site_id": "site-1"},
        format="json",
    )
    assert option_loaded.status_code == 200
    assert seen["params"]["site_id"] == "site-1"

    crossed = visitor_client.post(
        f"/api/v1/operation_analysis/api/dashboard_share/session/{session_id}/query/{fields.id}/",
        {"site_id": "site-1"},
        format="json",
    )
    assert crossed.status_code == 400
    undeclared_schema_key = visitor_client.post(
        f"/api/v1/operation_analysis/api/dashboard_share/session/{session_id}/query/{fields.id}/",
        {"secret_filter": "hidden"},
        format="json",
    )
    assert undeclared_schema_key.status_code == 400
    assert fields.name not in str(undeclared_schema_key.data)
    chart_extra = visitor_client.post(
        f"/api/v1/operation_analysis/api/dashboard_share/session/{session_id}/query/{chart.id}/",
        {"metric_id": "metric-1"},
        format="json",
    )
    assert chart_extra.status_code == 400

    denied = resolve({"sourceId": foreign.id})
    assert denied.data == {"status": "forbidden"}
    assert foreign.name not in str(denied.data)
    assert str(foreign.id) not in str(denied.data)
    locked_result = resolve({"sourceId": locked.id})
    assert locked_result.data == {"status": "forbidden"}
    assert locked.name not in str(locked_result.data)
    missing = resolve({"sourceId": 999999})
    assert missing.data == {"status": "missing"}
    ambiguous = resolve({"sourceRef": {"type": "rest_api", "value": "demo/ambiguous-condition-fields"}})
    assert ambiguous.data == {"status": "ambiguous"}
    assert "id" not in ambiguous.data

    foreign_query = visitor_client.post(
        f"/api/v1/operation_analysis/api/dashboard_share/session/{session_id}/query/{foreign.id}/",
        {},
        format="json",
    )
    assert foreign_query.status_code == 403
    assert foreign.name not in str(foreign_query.data)

    login_resolve = visitor_client.post(
        "/api/v1/operation_analysis/api/data_source/resolve_option_source/",
        {"sourceId": fields.id},
        format="json",
    )
    assert login_resolve.status_code == 403


@pytest.mark.django_db
def test_share_datasource_metadata_is_scoped_and_secret_free(settings, dashboard, sharer, visitor, monkeypatch):
    settings.DASHBOARD_SHARE_SIGNING_KEY = "test-key"
    monkeypatch.setattr("apps.operation_analysis.services.share_service.can_view_canvas", lambda **_: True)
    datasource = DataSourceAPIModel.objects.create(
        name=f"shared-{uuid.uuid4()}",
        rest_api="monitor/test",
        groups=[1],
        required_app="monitor",
        params=[{"name": "host", "type": "string"}],
        connection_config={"password": "secret"},
        created_by="alice",
        updated_by="alice",
    )
    dashboard.view_sets = [{"valueConfig": {"dataSource": datasource.id}}]
    dashboard.save(update_fields=["view_sets"])
    sharer_client = APIClient()
    sharer_client.force_authenticate(sharer)
    sharer_client.cookies["current_team"] = "1"
    created = sharer_client.post(
        f"/api/v1/operation_analysis/api/dashboard/{dashboard.id}/share/",
        {},
        format="json",
    )
    visitor_client = APIClient()
    visitor_client.force_authenticate(visitor)
    exchanged = visitor_client.post(
        "/api/v1/operation_analysis/api/dashboard_share/exchange/",
        {"token": created.data["url"].rsplit("/", 1)[-1]},
        format="json",
    )

    response = visitor_client.get(
        f"/api/v1/operation_analysis/api/dashboard_share/session/" f"{exchanged.data['session_id']}/data_sources/",
    )

    assert response.status_code == 200
    assert response.data[0]["id"] == datasource.id
    assert "connection_config" not in response.data[0]
    assert "query_config" not in response.data[0]
    assert "rest_api" not in response.data[0]
    assert "tag" not in response.data[0]
    assert response.data[0]["required_app"] == "monitor"


def _share_data_sources_for_dashboard(settings, dashboard, sharer, visitor, monkeypatch, datasource):
    settings.DASHBOARD_SHARE_SIGNING_KEY = "test-key"
    monkeypatch.setattr("apps.operation_analysis.services.share_service.can_view_canvas", lambda **_: True)
    dashboard.view_sets = [{"valueConfig": {"dataSource": datasource.id}}]
    dashboard.save(update_fields=["view_sets"])
    sharer_client = APIClient()
    sharer_client.force_authenticate(sharer)
    sharer_client.cookies["current_team"] = "1"
    created = sharer_client.post(
        f"/api/v1/operation_analysis/api/dashboard/{dashboard.id}/share/",
        {},
        format="json",
    )
    visitor_client = APIClient()
    visitor_client.force_authenticate(visitor)
    exchanged = visitor_client.post(
        "/api/v1/operation_analysis/api/dashboard_share/exchange/",
        {"token": created.data["url"].rsplit("/", 1)[-1]},
        format="json",
    )
    return visitor_client.get(
        f"/api/v1/operation_analysis/api/dashboard_share/session/" f"{exchanged.data['session_id']}/data_sources/",
    )


@pytest.mark.django_db
def test_share_datasource_includes_empty_groups_builtin(settings, dashboard, sharer, visitor, monkeypatch):
    datasource = DataSourceAPIModel.objects.create(
        name=f"global-builtin-{uuid.uuid4()}",
        rest_api="builtin/global-share",
        groups=[],
        is_build_in=True,
        build_in_key=f"builtin::global-share-{uuid.uuid4()}",
        created_by="alice",
        updated_by="alice",
    )
    response = _share_data_sources_for_dashboard(settings, dashboard, sharer, visitor, monkeypatch, datasource)
    assert response.status_code == 200
    assert [item["id"] for item in response.data] == [datasource.id]


@pytest.mark.django_db
def test_share_datasource_returns_denied_stub_for_restricted_builtin_outside_space(settings, dashboard, sharer, visitor, monkeypatch):
    datasource = DataSourceAPIModel.objects.create(
        name=f"restricted-builtin-{uuid.uuid4()}",
        rest_api="builtin/restricted-share",
        groups=[2],
        is_build_in=True,
        required_app="alarm",
        build_in_key=f"builtin::restricted-share-{uuid.uuid4()}",
        created_by="alice",
        updated_by="alice",
    )
    response = _share_data_sources_for_dashboard(settings, dashboard, sharer, visitor, monkeypatch, datasource)
    assert response.status_code == 200
    assert response.data == [
        {
            "id": datasource.id,
            "hasAuth": False,
            "required_app": "alarm",
        }
    ]
    assert "rest_api" not in response.data[0]
    assert "name" not in response.data[0]


@pytest.mark.django_db
def test_share_query_uses_sharer_runtime_authorization_context(settings, dashboard, sharer, visitor, monkeypatch):
    settings.DASHBOARD_SHARE_SIGNING_KEY = "test-key"
    monkeypatch.setattr("apps.operation_analysis.services.share_service.can_view_canvas", lambda **_: True)
    namespace = NameSpace.objects.create(
        name=f"shared-query-{uuid.uuid4()}",
        account="test",
        password="test",
        domain="localhost:4222",
    )
    datasource = DataSourceAPIModel.objects.create(
        name=f"shared-query-{uuid.uuid4()}",
        rest_api="monitor/test",
        groups=[1],
        params=[{"name": "region", "value": "east"}],
        created_by="alice",
        updated_by="alice",
    )
    datasource.namespaces.add(namespace)
    dashboard.view_sets = [
        {
            "valueConfig": {
                "dataSource": datasource.id,
                "dataSourceParams": [{"name": "region", "filterType": "filter"}],
            }
        }
    ]
    dashboard.save(update_fields=["view_sets"])
    data_source_menu = Menu.objects.create(
        name="data_source-View",
        display_name="View data source",
        url="",
        app="ops-analysis",
    )
    role = Role.objects.create(
        name=f"shared-query-role-{uuid.uuid4()}",
        app="ops-analysis",
        menu_list=[data_source_menu.id],
    )
    persisted_sharer = User.objects.get(username="alice", domain="domain.com")
    persisted_sharer.role_list = [role.id]
    persisted_sharer.group_list = []
    persisted_sharer.save(update_fields=["role_list", "group_list"])

    def fake_get_data(self):
        if not self.params["user_info"]["permission"]:
            raise RuntimeError("missing sharer runtime authorization")
        return {"result": True, "data": [{"region": "east", "count": 1}]}

    monkeypatch.setattr(
        "apps.operation_analysis.common.get_nats_source_data.GetNatsData.get_data",
        fake_get_data,
    )
    sharer_client = APIClient()
    sharer_client.force_authenticate(sharer)
    sharer_client.cookies["current_team"] = "1"
    created = sharer_client.post(
        f"/api/v1/operation_analysis/api/dashboard/{dashboard.id}/share/",
        {},
        format="json",
    )
    visitor_client = APIClient()
    visitor_client.force_authenticate(visitor)
    exchanged = visitor_client.post(
        "/api/v1/operation_analysis/api/dashboard_share/exchange/",
        {"token": created.data["url"].rsplit("/", 1)[-1]},
        format="json",
    )

    response = visitor_client.post(
        f"/api/v1/operation_analysis/api/dashboard_share/session/" f"{exchanged.data['session_id']}/query/{datasource.id}/",
        {"region": "east"},
        format="json",
    )

    assert response.status_code == 200
    # 查询契约自 902bf359 起是 {data, warnings}。断言写成于 b0fd03ab，当时视图还直接返回列表。
    assert response.data == {"data": [{"region": "east", "count": 1}], "warnings": []}


@pytest.mark.parametrize(
    "endpoint, audit_action",
    [
        ("session_detail", "open"),
        ("query", "query"),
        ("data_sources", "data_sources"),
        ("resolve_option_source", "resolve_option_source"),
        ("display_network_status_topology", "network_status_topology"),
        ("application3d_wall", "application3d_wall"),
        ("application3d_application_detail", "application3d_application_detail"),
        ("application3d_architecture", "application3d_architecture"),
        ("application3d_alarm_detail", "application3d_alarm_detail"),
        ("application3d_metric", "application3d_metric"),
        ("dashboard_scene_permissions", "dashboard_scene_permissions"),
        ("related_topology", "related_topology"),
        ("application_topology", "application_topology"),
        ("room3d_rooms", "room3d_rooms"),
        ("room3d_layout", "room3d_layout"),
        ("network_topology_metric_values", "nt_metric_values"),
        ("network_topology_link_runtime", "nt_link_runtime"),
    ],
)
def test_session_rejection_preserves_endpoint_audit(mocker, endpoint, audit_action):
    from apps.operation_analysis.views import share_view

    view = share_view.DashboardShareAccessViewSet()
    request = SimpleNamespace(user=object(), data={})
    load = mocker.patch.object(view, "_load_principal", side_effect=[share_view.ShareLinkInvalid(), share_view.ShareRateLimited()])
    audit = mocker.patch.object(share_view, "log_share_access")
    call = getattr(view, endpoint)

    invalid = call(request, session_id="expired")
    assert invalid.status_code == 404
    assert invalid.data == share_view.invalid_share_response()
    audit.assert_called_once_with(request, action=audit_action, result="reject", reason="invalid")

    audit.reset_mock()
    throttled = call(request, session_id="limited")
    assert throttled.status_code == 429
    assert throttled.data == {"detail": share_view.oa_message("messages.rate_limited", "请求过于频繁")}
    if endpoint in {"data_sources", "dashboard_scene_permissions"}:
        audit.assert_not_called()
    else:
        audit.assert_called_once_with(request, action=audit_action, result="reject", reason="rate_limited")
    assert load.call_args_list == [mocker.call(request, "expired"), mocker.call(request, "limited")]
