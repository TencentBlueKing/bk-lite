"""运营分析数据权限：实例规则 ∪ 整组织授权，View/Operate 与目录联动。"""

import json

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from apps.operation_analysis.models.carousel import CanvasCarousel, CanvasCarouselItem
from apps.operation_analysis.models.datasource_models import DataConnection, DataSourceAPIModel
from apps.operation_analysis.models.models import Dashboard, Directory, NetworkTopology, Report, Screen
from apps.operation_analysis.nats.nats import get_operation_analysis_module_list
from apps.operation_analysis.services.directory_service import DictDirectoryService

pytestmark = pytest.mark.django_db

CANVAS_MENU = {
    "view-View",
    "view-AddChart",
    "view-EditChart",
    "view-DeleteChart",
}
DATASOURCE_MENU = {
    "data_source-View",
    "data_source-Add",
    "data_source-Edit",
    "data_source-Delete",
}
RULE_PATCH_TARGETS = (
    "apps.core.utils.viewset_utils.get_permission_rules",
    "apps.core.utils.serializers.get_permission_rules",
    "apps.operation_analysis.services.import_export.authorization_service.get_permission_rules",
    "apps.operation_analysis.services.data_permission.get_permission_rules",
)


def _team_grant(team_id=1, permission=None):
    return {"instance": [], "team": [{"id": team_id, "permission": permission or ["View", "Operate"]}]}


def _instance_grant(instance_id, permission):
    return {"instance": [{"id": instance_id, "permission": permission}], "team": []}


def _patch_rules(monkeypatch, mapping, default=None):
    fallback = default if default is not None else _team_grant()

    def get_rules(user, current_team, app_name, permission_key, include_children=False):
        del user, app_name, include_children
        if permission_key in mapping:
            return mapping[permission_key]
        if callable(fallback):
            return fallback(current_team, permission_key)
        return fallback

    for target in RULE_PATCH_TARGETS:
        monkeypatch.setattr(target, get_rules, raising=False)


def _client(user, permissions=None):
    user.is_superuser = False
    user.permission = {"ops-analysis": set(permissions or (CANVAS_MENU | DATASOURCE_MENU))}
    user.group_list = [{"id": 1, "name": "Default"}]
    client = APIClient()
    client.force_authenticate(user=user)
    client.cookies["current_team"] = "1"
    client.cookies["include_children"] = "0"
    return client


def _payload(response):
    body = json.loads(response.content)
    if isinstance(body, dict) and "data" in body:
        return body["data"]
    return body


def _items(response):
    data = _payload(response)
    if isinstance(data, dict) and "items" in data:
        return data["items"]
    return data


def _directory(name, groups=None, parent=None):
    return Directory.objects.create(name=name, groups=groups or [1], parent=parent, created_by="owner")


def _dashboard(name, directory, groups=None, created_by="owner"):
    return Dashboard.objects.create(
        name=name,
        groups=groups or [1],
        directory=directory,
        created_by=created_by,
    )


def _denied(response):
    if response.status_code in {status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND}:
        return True
    if response.status_code >= 400:
        return True
    body = json.loads(response.content) if response.content else {}
    return isinstance(body, dict) and body.get("result") is False


def test_module_list_includes_all_six_canvas_types():
    modules = get_operation_analysis_module_list()
    children = [item["name"] for item in modules[0]["children"]]
    assert children == [
        "dashboard",
        "topology",
        "architecture",
        "screen",
        "report",
        "networkTopology",
    ]


@pytest.mark.parametrize(
    ("child_module", "factory"),
    [
        ("dashboard", lambda directory: Dashboard.objects.create(name="规则盘", groups=[1], directory=directory, created_by="owner")),
        ("screen", lambda directory: Screen.objects.create(name="规则大屏", groups=[1], directory=directory, created_by="owner", view_sets={})),
        ("report", lambda directory: Report.objects.create(name="规则报表", groups=[1], directory=directory, created_by="owner", view_sets={})),
        (
            "networkTopology",
            lambda directory: NetworkTopology.objects.create(
                name="规则网络拓扑",
                groups=[1],
                directory=directory,
                created_by="owner",
                base_url="https://weops.example",
                token="token",
            ),
        ),
    ],
)
def test_directory_modules_data_lists_new_canvas_types(child_module, factory):
    directory = _directory("规则目录")
    instance = factory(directory)
    result = DictDirectoryService.get_directory_modules_data(child_module, page=1, page_size=10, group_id=1)
    ids = [item["id"] for item in result["items"]]
    assert instance.id in ids


def test_view_only_rule_hides_unauthorized_dashboard_and_blocks_operate(authenticated_user, monkeypatch, settings):
    settings.DASHBOARD_SHARE_SIGNING_KEY = "test-signing-key-at-least-32-bytes"
    directory = _directory("权限目录")
    allowed = _dashboard("授权盘", directory)
    hidden = _dashboard("未授权盘", directory)
    _patch_rules(
        monkeypatch,
        {"directory.dashboard": _instance_grant(allowed.id, ["View"])},
    )
    client = _client(authenticated_user)

    listed = _items(client.get("/api/v1/operation_analysis/api/dashboard/"))
    listed_ids = {item["id"] for item in listed}
    assert allowed.id in listed_ids
    assert hidden.id not in listed_ids

    detail = client.get(f"/api/v1/operation_analysis/api/dashboard/{allowed.id}/")
    assert detail.status_code == status.HTTP_200_OK
    assert _payload(detail)["permissions"] == ["View"]

    hidden_detail = client.get(f"/api/v1/operation_analysis/api/dashboard/{hidden.id}/")
    assert _denied(hidden_detail)

    tree = _payload(client.get("/api/v1/operation_analysis/api/directory/tree/"))
    tree_text = json.dumps(tree, ensure_ascii=False)
    assert "授权盘" in tree_text
    assert "未授权盘" not in tree_text
    allowed_node = _find_tree_node(tree, allowed.id, "dashboard")
    assert allowed_node["permissions"] == ["View"]

    export = client.post(
        "/api/v1/operation_analysis/api/import_export/export/",
        {"scope": "single", "object_type": "dashboard", "object_ids": [allowed.id]},
        format="json",
    )
    assert export.status_code == status.HTTP_200_OK
    export_body = json.dumps(_payload(export), ensure_ascii=False)
    assert "授权盘" in export_body
    hidden_export = client.post(
        "/api/v1/operation_analysis/api/import_export/export/",
        {"scope": "single", "object_type": "dashboard", "object_ids": [hidden.id]},
        format="json",
    )
    assert _denied(hidden_export)
    assert "未授权盘" not in json.dumps(_payload(hidden_export), ensure_ascii=False)

    homepage = client.get("/api/v1/operation_analysis/api/homepage/access/", {"dashboard_id": hidden.id})
    homepage_data = _payload(homepage)
    assert homepage_data.get("status") != "ok"

    carousel = CanvasCarousel.objects.create(name="权限轮播", groups=[1], created_by="owner")
    CanvasCarouselItem.objects.create(carousel=carousel, resource_type="dashboard", canvas_id=allowed.id, position=0)
    CanvasCarouselItem.objects.create(carousel=carousel, resource_type="dashboard", canvas_id=hidden.id, position=1)
    carousel_detail = _payload(client.get(f"/api/v1/operation_analysis/api/canvas_carousel/{carousel.id}/"))
    playable_ids = {item.get("canvas_id") or item.get("id") for item in carousel_detail.get("items", []) if item.get("available", True)}
    assert hidden.id not in playable_ids

    patch = client.patch(
        f"/api/v1/operation_analysis/api/dashboard/{allowed.id}/",
        {"name": "改名盘"},
        format="json",
    )
    assert patch.status_code == status.HTTP_403_FORBIDDEN
    delete = client.delete(f"/api/v1/operation_analysis/api/dashboard/{allowed.id}/")
    assert delete.status_code == status.HTTP_403_FORBIDDEN
    copy = client.post(
        f"/api/v1/operation_analysis/api/dashboard/{allowed.id}/copy/",
        {"directory": directory.id, "groups": [1]},
        format="json",
    )
    assert copy.status_code == status.HTTP_403_FORBIDDEN
    share = client.post(f"/api/v1/operation_analysis/api/dashboard/{allowed.id}/share/", {}, format="json")
    assert share.status_code == status.HTTP_200_OK
    carousel = CanvasCarousel.objects.create(name="仅查看轮播", groups=[1], created_by="owner")
    appended = client.post(
        f"/api/v1/operation_analysis/api/canvas_carousel/{carousel.id}/append/",
        {"resource_type": "dashboard", "canvas_id": allowed.id},
        format="json",
    )
    assert appended.status_code == status.HTTP_200_OK
    imported = client.post(
        f"/api/v1/operation_analysis/api/dashboard/{allowed.id}/import-update/",
        {"yaml_content": "meta: {}"},
        format="json",
    )
    assert imported.status_code == status.HTTP_403_FORBIDDEN
    draft = client.post(
        f"/api/v1/operation_analysis/api/canvas_draft/dashboard/{allowed.id}/checkpoints/",
        {"payload": {}},
        format="json",
    )
    assert draft.status_code == status.HTTP_403_FORBIDDEN
    allowed.refresh_from_db()
    assert allowed.name == "授权盘"


def test_team_grant_and_unrestricted_user_see_org_dashboards(authenticated_user, monkeypatch):
    directory = _directory("整组织目录")
    first = _dashboard("盘A", directory)
    second = _dashboard("盘B", directory)
    client = _client(authenticated_user)

    _patch_rules(monkeypatch, {"directory.dashboard": _team_grant(1, ["View", "Operate"])})
    listed = {item["id"] for item in _items(client.get("/api/v1/operation_analysis/api/dashboard/"))}
    assert {first.id, second.id} <= listed
    update = client.patch(
        f"/api/v1/operation_analysis/api/dashboard/{first.id}/",
        {"desc": "可操作"},
        format="json",
    )
    assert update.status_code == status.HTTP_200_OK

    _patch_rules(monkeypatch, {}, default=_team_grant())
    listed = {item["id"] for item in _items(client.get("/api/v1/operation_analysis/api/dashboard/"))}
    assert {first.id, second.id} <= listed


def test_creator_without_rule_cannot_see_or_operate_own_dashboard(authenticated_user, monkeypatch):
    directory = _directory("创建人目录")
    owned = _dashboard("自己创建的盘", directory, created_by=authenticated_user.username)
    _patch_rules(monkeypatch, {"directory.dashboard": _instance_grant(owned.id + 999, ["View", "Operate"])})
    client = _client(authenticated_user)

    listed = {item["id"] for item in _items(client.get("/api/v1/operation_analysis/api/dashboard/"))}
    assert owned.id not in listed
    detail = client.get(f"/api/v1/operation_analysis/api/dashboard/{owned.id}/")
    assert _denied(detail)
    update = client.patch(
        f"/api/v1/operation_analysis/api/dashboard/{owned.id}/",
        {"desc": "创建人也不能改"},
        format="json",
    )
    assert _denied(update)


def test_directory_tree_keeps_ancestors_and_hides_empty_restricted_directories(authenticated_user, monkeypatch):
    root = _directory("根目录")
    child = _directory("深层目录", parent=root)
    empty = _directory("空目录")
    visible = _dashboard("深层盘", child)
    _dashboard("其他盘", empty)
    _patch_rules(monkeypatch, {"directory.dashboard": _instance_grant(visible.id, ["View"])})
    client = _client(authenticated_user)

    tree = _payload(client.get("/api/v1/operation_analysis/api/directory/tree/"))
    names = json.dumps(tree, ensure_ascii=False)
    assert "根目录" in names
    assert "深层目录" in names
    assert "深层盘" in names
    assert "空目录" not in names
    assert "其他盘" not in names


def test_unrestricted_user_still_sees_empty_directory(authenticated_user, monkeypatch):
    empty = _directory("无画布目录")
    _patch_rules(monkeypatch, {}, default=_team_grant())
    client = _client(authenticated_user)
    tree = _payload(client.get("/api/v1/operation_analysis/api/directory/tree/"))
    assert "无画布目录" in json.dumps(tree, ensure_ascii=False)
    assert empty.id


@pytest.mark.parametrize("canvas_type", ["screen", "report", "networkTopology"])
def test_new_canvas_types_obey_view_and_operate_rules(authenticated_user, monkeypatch, canvas_type):
    directory = _directory(f"{canvas_type}目录")
    if canvas_type == "screen":
        allowed = Screen.objects.create(name="授权大屏", groups=[1], directory=directory, created_by="owner", view_sets={})
        hidden = Screen.objects.create(name="隐藏大屏", groups=[1], directory=directory, created_by="owner", view_sets={})
        endpoint = "screen"
    elif canvas_type == "report":
        allowed = Report.objects.create(name="授权报表", groups=[1], directory=directory, created_by="owner", view_sets={})
        hidden = Report.objects.create(name="隐藏报表", groups=[1], directory=directory, created_by="owner", view_sets={})
        endpoint = "report"
    else:
        allowed = NetworkTopology.objects.create(
            name="授权网络拓扑",
            groups=[1],
            directory=directory,
            created_by="owner",
            base_url="https://weops.example",
            token="token",
        )
        hidden = NetworkTopology.objects.create(
            name="隐藏网络拓扑",
            groups=[1],
            directory=directory,
            created_by="owner",
            base_url="https://weops.example",
            token="token",
        )
        endpoint = "network_topology"

    _patch_rules(monkeypatch, {f"directory.{canvas_type}": _instance_grant(allowed.id, ["View"])})
    client = _client(authenticated_user)
    listed = {item["id"] for item in _items(client.get(f"/api/v1/operation_analysis/api/{endpoint}/"))}
    assert allowed.id in listed
    assert hidden.id not in listed
    detail = client.get(f"/api/v1/operation_analysis/api/{endpoint}/{allowed.id}/")
    assert detail.status_code == status.HTTP_200_OK
    assert "View" in (_payload(detail).get("permissions") or [])
    update = client.patch(
        f"/api/v1/operation_analysis/api/{endpoint}/{allowed.id}/",
        {"desc": "不可改"},
        format="json",
    )
    assert update.status_code == status.HTTP_403_FORBIDDEN


def test_screen_display_grant_requires_org_and_view(authenticated_user, monkeypatch, settings):
    settings.DASHBOARD_SHARE_SIGNING_KEY = "test-signing-key-at-least-32-bytes"
    directory = _directory("投屏目录")
    screen = Screen.objects.create(name="投屏大屏", groups=[1], directory=directory, created_by="owner", view_sets={})
    hidden = Screen.objects.create(name="未授权大屏", groups=[1], directory=directory, created_by="owner", view_sets={})
    other = Screen.objects.create(name="他组织大屏", groups=[99], directory=_directory("他组织目录", groups=[99]), created_by="owner", view_sets={})
    client = _client(authenticated_user)

    _patch_rules(monkeypatch, {"directory.screen": _instance_grant(screen.id, ["View"])})
    created = client.post(
        f"/api/v1/operation_analysis/api/screen/{screen.id}/display_grant/",
        {"duration_days": 7},
        format="json",
    )
    assert created.status_code == status.HTTP_200_OK
    pause = client.post(f"/api/v1/operation_analysis/api/screen/{screen.id}/display_grant/pause/", {}, format="json")
    assert pause.status_code == status.HTTP_200_OK
    resume = client.post(f"/api/v1/operation_analysis/api/screen/{screen.id}/display_grant/resume/", {}, format="json")
    assert resume.status_code == status.HTTP_200_OK
    regenerated = client.post(
        f"/api/v1/operation_analysis/api/screen/{screen.id}/display_grant/regenerate/",
        {"duration_days": 7},
        format="json",
    )
    assert regenerated.status_code == status.HTTP_200_OK

    hidden_create = client.post(
        f"/api/v1/operation_analysis/api/screen/{hidden.id}/display_grant/",
        {"duration_days": 7},
        format="json",
    )
    hidden_pause = client.post(f"/api/v1/operation_analysis/api/screen/{hidden.id}/display_grant/pause/", {}, format="json")
    hidden_resume = client.post(f"/api/v1/operation_analysis/api/screen/{hidden.id}/display_grant/resume/", {}, format="json")
    assert _denied(hidden_create)
    assert _denied(hidden_pause)
    assert _denied(hidden_resume)

    other_org = client.post(
        f"/api/v1/operation_analysis/api/screen/{other.id}/display_grant/",
        {"duration_days": 7},
        format="json",
    )
    assert _denied(other_org)
    _patch_rules(monkeypatch, {"directory.screen": _instance_grant(other.id, ["View"])})
    other_pause = client.post(f"/api/v1/operation_analysis/api/screen/{other.id}/display_grant/pause/", {}, format="json")
    other_resume = client.post(f"/api/v1/operation_analysis/api/screen/{other.id}/display_grant/resume/", {}, format="json")
    assert other_pause.status_code == status.HTTP_403_FORBIDDEN
    assert other_resume.status_code == status.HTTP_403_FORBIDDEN


def test_builtin_canvas_and_datasource_return_view_and_operate(authenticated_user, monkeypatch):
    directory = _directory("内置目录")
    dashboard = Dashboard.objects.create(
        name="内置盘",
        groups=[1],
        directory=directory,
        created_by="system",
        is_build_in=True,
        build_in_key="builtin-permission-board",
    )
    datasource = DataSourceAPIModel.objects.create(
        name="内置源",
        rest_api="monitor/builtin",
        groups=[1],
        created_by="system",
        is_build_in=True,
        build_in_key="builtin-permission-source",
    )
    _patch_rules(
        monkeypatch,
        {
            "directory.dashboard": {"instance": [], "team": []},
            "datasource": {"instance": [], "team": []},
        },
    )
    client = _client(authenticated_user)

    detail = client.get(f"/api/v1/operation_analysis/api/dashboard/{dashboard.id}/")
    assert detail.status_code == status.HTTP_200_OK
    assert _payload(detail)["permissions"] == ["View", "Operate"]
    tree = _payload(client.get("/api/v1/operation_analysis/api/directory/tree/"))
    node = _find_tree_node(tree, dashboard.id, "dashboard")
    assert node["permissions"] == ["View", "Operate"]

    source_detail = client.get(f"/api/v1/operation_analysis/api/data_source/{datasource.id}/")
    assert source_detail.status_code == status.HTTP_200_OK
    assert _payload(source_detail).get("result") is not False
    assert _payload(source_detail)["permissions"] == ["View", "Operate"]

    copied = client.post(
        f"/api/v1/operation_analysis/api/dashboard/{dashboard.id}/copy/",
        {"directory": directory.id, "groups": [1]},
        format="json",
    )
    assert copied.status_code == status.HTTP_201_CREATED
    update = client.patch(
        f"/api/v1/operation_analysis/api/dashboard/{dashboard.id}/",
        {"name": "改内置"},
        format="json",
    )
    assert update.status_code == status.HTTP_403_FORBIDDEN
    delete = client.delete(f"/api/v1/operation_analysis/api/dashboard/{dashboard.id}/")
    assert delete.status_code == status.HTTP_403_FORBIDDEN


def test_datasource_rules_apply_to_management_but_not_canvas_fetch(authenticated_user, monkeypatch):
    allowed = DataSourceAPIModel.objects.create(name="授权源", rest_api="monitor/allowed", groups=[1], created_by="owner")
    hidden = DataSourceAPIModel.objects.create(name="隐藏源", rest_api="monitor/hidden", groups=[1], created_by="owner")
    connection = DataConnection.objects.create(
        name="授权连接",
        connection_type=DataConnection.TYPE_REST_API,
        groups=[1],
        created_by="owner",
    )
    hidden_connection = DataConnection.objects.create(
        name="隐藏连接",
        connection_type=DataConnection.TYPE_REST_API,
        groups=[1],
        created_by="owner",
    )
    directory = _directory("取数目录")
    dashboard = Dashboard.objects.create(
        name="取数盘",
        groups=[1],
        directory=directory,
        created_by="owner",
        view_sets=[{"valueConfig": {"dataSource": hidden.id}}],
    )
    _patch_rules(
        monkeypatch,
        {
            "directory.dashboard": _instance_grant(dashboard.id, ["View"]),
            "datasource": {
                "instance": [
                    {"id": allowed.id, "permission": ["View"]},
                    {"id": connection.id, "permission": ["View"]},
                ],
                "team": [],
            },
        },
    )
    client = _client(authenticated_user)

    listed = {item["id"] for item in _items(client.get("/api/v1/operation_analysis/api/data_source/"))}
    assert allowed.id in listed
    assert hidden.id not in listed
    hidden_detail = client.get(f"/api/v1/operation_analysis/api/data_source/{hidden.id}/")
    assert _denied(hidden_detail)
    edit = client.patch(
        f"/api/v1/operation_analysis/api/data_source/{allowed.id}/",
        {"desc": "仅查看不能改"},
        format="json",
    )
    assert edit.status_code == status.HTTP_403_FORBIDDEN
    delete = client.delete(f"/api/v1/operation_analysis/api/data_source/{allowed.id}/")
    assert delete.status_code == status.HTTP_403_FORBIDDEN
    preview = client.post(f"/api/v1/operation_analysis/api/data_source/{allowed.id}/preview/", {}, format="json")
    test_connection = client.post(f"/api/v1/operation_analysis/api/data_source/{allowed.id}/test_connection/", {}, format="json")
    assert preview.status_code == status.HTTP_403_FORBIDDEN
    assert test_connection.status_code == status.HTTP_403_FORBIDDEN

    connections = {item["id"] for item in _items(client.get("/api/v1/operation_analysis/api/data_connection/"))}
    assert connection.id in connections
    assert hidden_connection.id not in connections
    delete_connection = client.delete(f"/api/v1/operation_analysis/api/data_connection/{connection.id}/")
    assert delete_connection.status_code == status.HTTP_403_FORBIDDEN

    lookup = client.get(
        "/api/v1/operation_analysis/api/data_source/",
        {"ids": str(hidden.id), "mode": "detail"},
    )
    lookup_items = _payload(lookup)
    assert any(item.get("id") == hidden.id for item in lookup_items)

    monkeypatch.setattr(
        "apps.operation_analysis.views.datasource_view.GetNatsData.get_data",
        lambda self: {"result": True, "data": {"items": [{"host": "hidden-ok"}]}},
    )
    source_data = client.post(
        f"/api/v1/operation_analysis/api/data_source/get_source_data/{hidden.id}/",
        {},
        format="json",
    )
    assert source_data.status_code == status.HTTP_200_OK
    assert _payload(source_data)["data"] == {"items": [{"host": "hidden-ok"}]}


def test_preview_and_test_connection_reject_hidden_data_connection(authenticated_user, monkeypatch):
    hidden = DataConnection.objects.create(
        name="隐藏连接",
        connection_type=DataConnection.TYPE_MYSQL,
        groups=[1],
        created_by="owner",
        config={},
    )
    allowed = DataConnection.objects.create(
        name="可见连接",
        connection_type=DataConnection.TYPE_MYSQL,
        groups=[1],
        created_by="owner",
        config={},
    )
    _patch_rules(
        monkeypatch,
        {"datasource": _instance_grant(allowed.id, ["View", "Operate"])},
    )
    client = _client(authenticated_user)
    hidden_detail = client.get(f"/api/v1/operation_analysis/api/data_connection/{hidden.id}/")
    assert _denied(hidden_detail)

    calls = []

    class _Executor:
        def preview(self, *args, **kwargs):
            calls.append("preview")
            return {"items": []}

        def test_connection(self, connection_config):
            calls.append(("test", connection_config))

    monkeypatch.setattr(
        "apps.operation_analysis.views.datasource_view.get_preview_executor",
        lambda source_type: _Executor(),
    )
    monkeypatch.setattr(
        "apps.operation_analysis.views.datasource_view.resolve_datasource_connection",
        lambda *args, **kwargs: calls.append("resolve") or {"host": "should-not-run"},
    )

    preview = client.post(
        "/api/v1/operation_analysis/api/data_source/preview/",
        {"source_type": "mysql", "connection": hidden.id, "groups": [1]},
        format="json",
    )
    test_connection = client.post(
        "/api/v1/operation_analysis/api/data_source/test_connection/",
        {"source_type": "mysql", "connection": hidden.id, "groups": [1]},
        format="json",
    )
    assert preview.status_code == status.HTTP_403_FORBIDDEN
    assert test_connection.status_code == status.HTTP_403_FORBIDDEN
    assert calls == []


def test_hidden_connection_references_are_denied(authenticated_user, monkeypatch):
    hidden = DataConnection.objects.create(
        name="隐藏引用连接",
        connection_type=DataConnection.TYPE_REST_API,
        groups=[1],
        created_by="owner",
        config={},
    )
    DataSourceAPIModel.objects.create(
        name="引用隐藏连接的源",
        rest_api="monitor/ref",
        groups=[1],
        created_by="owner",
        connection=hidden,
    )
    allowed = DataConnection.objects.create(
        name="可见引用连接",
        connection_type=DataConnection.TYPE_REST_API,
        groups=[1],
        created_by="owner",
        config={},
    )
    _patch_rules(
        monkeypatch,
        {"datasource": _instance_grant(allowed.id, ["View"])},
    )
    client = _client(authenticated_user)
    monkeypatch.setattr(
        "apps.operation_analysis.views.data_connection_view.visible_connection_references",
        lambda instance, current_team: DataSourceAPIModel.objects.none(),
    )
    hidden_refs = client.get(f"/api/v1/operation_analysis/api/data_connection/{hidden.id}/references/")
    assert hidden_refs.status_code == status.HTTP_403_FORBIDDEN
    allowed_refs = client.get(f"/api/v1/operation_analysis/api/data_connection/{allowed.id}/references/")
    assert allowed_refs.status_code == status.HTTP_200_OK


def test_include_children_builtin_canvas_can_subscribe(authenticated_user, monkeypatch):
    from apps.system_mgmt.models import Channel

    directory = _directory("子组织内置目录", groups=[2])
    builtin = Dashboard.objects.create(
        name="子组织内置盘",
        groups=[2],
        directory=directory,
        created_by="system",
        is_build_in=True,
        build_in_key="builtin-child-subscribe",
    )
    ordinary = _dashboard("子组织普通盘", directory, groups=[2])
    channel = Channel.objects.create(
        name="子组织订阅通道",
        channel_type="email",
        config={},
        description="测试",
        team=[1],
    )
    _patch_rules(monkeypatch, {"directory.dashboard": {"instance": [], "team": []}})
    client = _client(authenticated_user, permissions=CANVAS_MENU | {"view-View"})
    authenticated_user.group_list = [{"id": 1, "name": "父"}, {"id": 2, "name": "子"}]
    authenticated_user.group_tree = [{"id": 1, "name": "父", "subGroups": [{"id": 2, "name": "子"}]}]
    client.cookies["include_children"] = "1"

    tree = _payload(client.get("/api/v1/operation_analysis/api/directory/tree/"))
    assert _find_tree_node(tree, builtin.id, "dashboard") is not None
    detail = client.get(f"/api/v1/operation_analysis/api/dashboard/{builtin.id}/")
    assert detail.status_code == status.HTTP_200_OK

    created = client.post(
        "/api/v1/operation_analysis/api/dashboard_subscription/",
        {
            "dashboard": builtin.id,
            "name": "子组织内置订阅",
            "recipient_email": "ops@example.com",
            "email_channel": channel.id,
        },
        format="json",
    )
    assert created.status_code == status.HTTP_201_CREATED

    ordinary_detail = client.get(f"/api/v1/operation_analysis/api/dashboard/{ordinary.id}/")
    assert _denied(ordinary_detail)
    ordinary_sub = client.post(
        "/api/v1/operation_analysis/api/dashboard_subscription/",
        {
            "dashboard": ordinary.id,
            "name": "子组织普通订阅",
            "recipient_email": "ops@example.com",
            "email_channel": channel.id,
        },
        format="json",
    )
    assert ordinary_sub.status_code == status.HTTP_403_FORBIDDEN


def _find_tree_node(nodes, data_id, node_type):
    for node in nodes or []:
        if node.get("data_id") == data_id and node.get("type") == node_type:
            return node
        found = _find_tree_node(node.get("children") or [], data_id, node_type)
        if found:
            return found
    return None
