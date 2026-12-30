"""模型数据权限按分类叶子汇总后的列表、对象和相邻入口行为。"""

import io
import json
from types import SimpleNamespace

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook
from rest_framework import status
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.cmdb.constants.constants import OPERATE, PERMISSION_MODEL, VIEW
from apps.cmdb.services.context_permission import build_model_picker_permission_map
from apps.cmdb.utils.permission_util import CmdbRulesFormatUtil
from apps.cmdb.views.model import ModelViewSet

VIEWS = "apps.cmdb.views.model"
PERM = "apps.cmdb.utils.permission_util"
MODEL_SERVICE = "apps.cmdb.services.model.ModelManage.search_model"


CATALOG = [
    {"_id": 1, "model_id": "host", "classification_id": "host_manage", "group": [1], "model_name": "主机"},
    {"_id": 2, "model_id": "host_b", "classification_id": "host_manage", "group": [1], "model_name": "主机B"},
    {"_id": 3, "model_id": "custom_model", "classification_id": "custom_group", "group": [1], "model_name": "自定义"},
    {"_id": 4, "model_id": "public_model", "classification_id": "host_manage", "group": [99], "model_name": "公共"},
    {"_id": 5, "model_id": "other_org_model", "classification_id": "host_manage", "group": [2], "model_name": "其他组织"},
    {"_id": 6, "model_id": "child_host", "classification_id": "host_manage", "group": [3], "model_name": "子组织主机"},
    {"_id": 7, "model_id": "hidden_model", "classification_id": "host_manage", "group": [1], "model_name": "隐藏", "is_visible": False},
]


def _user(**kwargs):
    data = {
        "username": "u1",
        "domain": "domain.com",
        "group_list": [{"id": 1}],
        "roles": [],
        "is_superuser": False,
        "is_auditor": False,
        "is_authenticated": True,
        "is_anonymous": False,
        "locale": "zh-Hans",
        "permission": {
            "cmdb": {
                "model_management-View",
                "model_management-Edit Model",
                "model_management-Delete Model",
                "model_management-Add Model",
            }
        },
    }
    data.update(kwargs)
    return SimpleNamespace(**data)


def _req(method, user, data=None, query="", files=None):
    factory = APIRequestFactory()
    fn = getattr(factory, method)
    path = "/x/" + (f"?{query}" if query else "")
    if files is not None:
        request = fn(path, data=files, format="multipart")
    elif data is None:
        request = fn(path)
    else:
        request = fn(path, data=data, format="json")
    request.COOKIES["current_team"] = "1"
    force_authenticate(request, user=user)
    return request


def _body(response):
    if hasattr(response, "render"):
        response.render()
        return json.loads(response.rendered_content)
    return json.loads(response.content)


def _module_payload(leaves):
    return {"result": True, "data": leaves, "team": [1]}


def _named_leaf(model_id, permission):
    return {"instance": [{"id": model_id, "permission": permission}], "team": [], "condition": []}


def _named_rows(rows):
    return {"instance": [{"id": model_id, "permission": permission} for model_id, permission in rows], "team": [], "condition": []}


def _none_leaf():
    return {"instance": [], "team": [], "condition": []}


def _all_leaf(permission):
    return {"instance": [], "team": [{"id": 1, "permission": permission}], "condition": []}


def _xlsx_with_models(model_ids):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "models"
    sheet.append(["模型ID", "模型名称"])
    sheet.append(["model_id", "model_name"])
    for model_id in model_ids:
        sheet.append([model_id, model_id])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return SimpleUploadedFile("models.xlsx", buffer.getvalue())


def _filter_catalog(permissions_map=None, include_hidden=False, classification_ids=None, **_kwargs):
    models = [dict(item) for item in CATALOG]
    if not include_hidden:
        models = [item for item in models if item.get("is_visible", True)]
    if classification_ids:
        wanted = {str(item) for item in classification_ids}
        models = [item for item in models if str(item.get("classification_id")) in wanted]
    if permissions_map is None:
        return models
    visible = []
    seen = set()
    for org_id, payload in permissions_map.items():
        inst_names = payload.get("inst_names") or []
        for model in models:
            groups = {int(item) for item in model.get("group") or []}
            if int(org_id) not in groups:
                continue
            if inst_names and model["model_id"] not in inst_names:
                continue
            if model["model_id"] not in seen:
                seen.add(model["model_id"])
                visible.append(dict(model))
    return visible


@pytest.fixture
def catalog(monkeypatch):
    monkeypatch.setattr(MODEL_SERVICE, _filter_catalog)
    monkeypatch.setattr(
        f"{PERM}.CmdbRulesFormatUtil.get_authorized_team_ids",
        staticmethod(lambda user, current_team, include_children: [1, 3] if include_children else [1]),
    )
    monkeypatch.setattr(f"{VIEWS}.get_default_group_id", lambda: [99])
    monkeypatch.setattr(f"{VIEWS}.get_current_team_from_request", lambda request: 1)
    monkeypatch.setattr(
        f"{VIEWS}.ModelManage.search_model_info",
        lambda model_id: next((dict(item) for item in CATALOG if item["model_id"] == model_id), {}),
    )
    monkeypatch.setattr(f"{VIEWS}.BusinessModelVisibility.is_visible", lambda model: bool(model) and model.get("is_visible", True))
    monkeypatch.setattr(
        f"{VIEWS}.BusinessModelVisibility.filter_models",
        lambda models, graph=None: {item["model_id"]: item for item in models if item.get("is_visible", True)},
    )
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model", _filter_catalog)
    monkeypatch.setattr(f"{VIEWS}._monitor_syncable_model_ids", lambda team: set())
    monkeypatch.setattr(f"{VIEWS}.ModelViewSet.organizations", lambda self, request, model: [1] if 1 in (model.get("group") or []) else [])
    monkeypatch.setattr(f"{VIEWS}.create_change_record", lambda **kwargs: None)
    monkeypatch.setattr(
        f"{PERM}.get_permission_rules",
        lambda **kwargs: {"team": [{"id": 1, "permission": ["View", "Operate"]}], "instance": []},
    )


def _stub_module_rules(monkeypatch, payload):
    monkeypatch.setattr(f"{PERM}.get_permissions_rules", lambda *a, **k: payload)


def _permission_map(user=None):
    return CmdbRulesFormatUtil.format_user_context_permissions(user or _user(), 1, False, "", PERMISSION_MODEL)


def _list_ids(user):
    response = ModelViewSet.as_view({"get": "list"})(_req("get", user))
    body = _body(response)
    return response, {item["model_id"]: item for item in body.get("data") or []}


def test_named_view_grant_does_not_become_org_full(catalog, monkeypatch):
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View"]), "custom_group": _none_leaf()}),
    )
    permission_map = _permission_map()
    host = {"model_id": "host", "group": [1]}
    other = {"model_id": "custom_model", "group": [1]}
    sibling = {"model_id": "host_b", "group": [1]}

    assert permission_map[1]["inst_names"] == ["host"]
    assert CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, VIEW, "host", permission_map, host, default_group_id=99)
    assert not CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, OPERATE, "host", permission_map, host, default_group_id=99)
    assert not CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, VIEW, "host_b", permission_map, sibling, default_group_id=99)
    assert not CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, VIEW, "custom_model", permission_map, other, default_group_id=99)


def test_classification_all_models_does_not_open_other_classifications(catalog, monkeypatch):
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _all_leaf(["View", "Operate"]), "custom_group": _none_leaf()}),
    )
    permission_map = CmdbRulesFormatUtil.format_user_context_permissions(_user(), 1, False, "host", PERMISSION_MODEL)
    host = {"model_id": "host", "group": [1]}
    sibling = {"model_id": "host_b", "group": [1]}
    other = {"model_id": "custom_model", "group": [1]}

    assert set(permission_map[1]["inst_names"]) == {"host", "host_b", "hidden_model"}
    assert CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, OPERATE, "host", permission_map, host, default_group_id=99)
    assert CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, OPERATE, "host_b", permission_map, sibling, default_group_id=99)
    assert not CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, VIEW, "custom_model", permission_map, other, default_group_id=99)
    assert "team_permission" not in permission_map[1]


def test_no_model_rule_keeps_org_full(catalog, monkeypatch):
    _stub_module_rules(monkeypatch, {"result": True, "data": {}, "team": [1]})
    permission_map = _permission_map()
    other = {"model_id": "custom_model", "group": [1]}
    assert permission_map[1]["inst_names"] == []
    assert CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, OPERATE, "custom_model", permission_map, other, default_group_id=99)


def test_missing_model_key_keeps_org_full(catalog, monkeypatch):
    _stub_module_rules(monkeypatch, {"result": True, "data": {}, "team": [1]})
    permission_map = _permission_map()
    host = {"model_id": "host", "group": [1]}
    assert CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, OPERATE, "host", permission_map, host, default_group_id=99)


def test_rpc_failure_fail_closes(catalog, monkeypatch):
    _stub_module_rules(monkeypatch, {})
    permission_map = _permission_map()
    host = {"model_id": "host", "group": [1]}
    assert permission_map[1]["inst_names"]
    assert not CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, VIEW, "host", permission_map, host, default_group_id=99)


def test_saved_none_leaves_deny_models(catalog, monkeypatch):
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _none_leaf(), "custom_group": _none_leaf()}),
    )
    permission_map = _permission_map()
    host = {"model_id": "host", "group": [1]}
    assert permission_map[1]["inst_names"]
    assert not CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, VIEW, "host", permission_map, host, default_group_id=99)


def test_all_view_plus_named_operate_unions_to_operate(catalog, monkeypatch):
    _stub_module_rules(
        monkeypatch,
        _module_payload(
            {
                "host_manage": {
                    "instance": [{"id": "host", "permission": ["View", "Operate"]}],
                    "team": [{"id": 1, "permission": ["View"]}],
                    "condition": [],
                },
                "custom_group": _none_leaf(),
            }
        ),
    )
    permission_map = _permission_map()
    host = {"model_id": "host", "group": [1]}
    sibling = {"model_id": "host_b", "group": [1]}
    assert CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, OPERATE, "host", permission_map, host, default_group_id=99)
    assert CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, VIEW, "host_b", permission_map, sibling, default_group_id=99)
    assert not CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, OPERATE, "host_b", permission_map, sibling, default_group_id=99)


def test_named_operate_and_other_classification_view(catalog, monkeypatch):
    _stub_module_rules(
        monkeypatch,
        _module_payload(
            {
                "host_manage": _named_rows([("host", ["View"]), ("host_b", ["View", "Operate"])]),
                "custom_group": _all_leaf(["View"]),
            }
        ),
    )
    permission_map = _permission_map()
    host = {"model_id": "host", "group": [1]}
    sibling = {"model_id": "host_b", "group": [1]}
    other = {"model_id": "custom_model", "group": [1]}
    assert CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, VIEW, "host", permission_map, host, default_group_id=99)
    assert not CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, OPERATE, "host", permission_map, host, default_group_id=99)
    assert CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, OPERATE, "host_b", permission_map, sibling, default_group_id=99)
    assert CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, VIEW, "custom_model", permission_map, other, default_group_id=99)
    assert not CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, OPERATE, "custom_model", permission_map, other, default_group_id=99)


def test_named_grant_follows_model_id_after_classification_change(catalog, monkeypatch):
    moved = [dict(item) for item in CATALOG]
    for item in moved:
        if item["model_id"] == "host":
            item["classification_id"] = "custom_group"
    monkeypatch.setattr(
        MODEL_SERVICE, lambda **kwargs: [dict(item) for item in moved] if kwargs.get("permissions_map") is None else _filter_catalog(**kwargs)
    )
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View"]), "custom_group": _none_leaf()}),
    )
    permission_map = _permission_map()
    host = {"model_id": "host", "group": [1], "classification_id": "custom_group"}
    sibling = {"model_id": "host_b", "group": [1]}
    assert CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, VIEW, "host", permission_map, host, default_group_id=99)
    assert not CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, VIEW, "host_b", permission_map, sibling, default_group_id=99)


def test_classification_all_covers_later_model_named_grant_does_not(catalog, monkeypatch):
    later = [dict(item) for item in CATALOG] + [{"model_id": "later_host", "classification_id": "host_manage", "group": [1], "model_name": "后增主机"}]
    monkeypatch.setattr(MODEL_SERVICE, lambda **kwargs: later if kwargs.get("permissions_map") is None else later)
    _stub_module_rules(monkeypatch, _module_payload({"host_manage": _all_leaf(["View", "Operate"]), "custom_group": _none_leaf()}))
    all_map = _permission_map()
    later_model = {"model_id": "later_host", "group": [1]}
    assert CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, OPERATE, "later_host", all_map, later_model, default_group_id=99)

    _stub_module_rules(monkeypatch, _module_payload({"host_manage": _named_leaf("host", ["View"]), "custom_group": _none_leaf()}))
    named_map = _permission_map()
    assert not CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, VIEW, "later_host", named_map, later_model, default_group_id=99)


@pytest.mark.django_db
def test_list_named_view_only_returns_granted_and_default_org_models(catalog, monkeypatch):
    user = _user()
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View"]), "custom_group": _none_leaf()}),
    )
    response, rows = _list_ids(user)
    assert response.status_code == status.HTTP_200_OK
    assert set(rows) == {"host", "public_model"}
    assert rows["host"]["permission"] == [VIEW]
    assert rows["public_model"]["permission"] == [VIEW]


@pytest.mark.django_db
def test_list_named_operate_includes_operate_permission(catalog, monkeypatch):
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View", "Operate"]), "custom_group": _none_leaf()}),
    )
    _, rows = _list_ids(_user())
    assert set(rows) == {"host", "public_model"}
    assert set(rows["host"]["permission"]) == {VIEW, OPERATE}


@pytest.mark.django_db
def test_list_classification_all_operate_hides_other_classification(catalog, monkeypatch):
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _all_leaf(["View", "Operate"]), "custom_group": _none_leaf()}),
    )
    _, rows = _list_ids(_user())
    assert set(rows) == {"host", "host_b", "public_model"}
    assert "custom_model" not in rows
    assert "other_org_model" not in rows
    assert "child_host" not in rows
    assert "hidden_model" not in rows


@pytest.mark.django_db
def test_list_none_leaves_only_default_org_models(catalog, monkeypatch):
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _none_leaf(), "custom_group": _none_leaf()}),
    )
    _, rows = _list_ids(_user())
    assert set(rows) == {"public_model"}


@pytest.mark.django_db
def test_list_no_rule_keeps_current_org_models(catalog, monkeypatch):
    _stub_module_rules(monkeypatch, {"result": True, "data": {}, "team": [1]})
    _, rows = _list_ids(_user())
    assert {"host", "host_b", "custom_model", "public_model"} <= set(rows)
    assert "other_org_model" not in rows
    assert "hidden_model" not in rows


@pytest.mark.django_db
def test_list_include_children_adds_child_org_when_rule_covers_it(catalog, monkeypatch):
    monkeypatch.setattr(
        f"{PERM}.get_permissions_rules",
        lambda *a, **k: {
            "result": True,
            "data": {
                "host_manage": {
                    "instance": [],
                    "team": [{"id": 1, "permission": ["View", "Operate"]}, {"id": 3, "permission": ["View", "Operate"]}],
                    "condition": [],
                },
                "custom_group": _none_leaf(),
            },
            "team": [1, 3],
        },
    )
    request = _req("get", _user())
    request.COOKIES["include_children"] = "1"
    response = ModelViewSet.as_view({"get": "list"})(request)
    ids = {item["model_id"] for item in _body(response)["data"]}
    assert "child_host" in ids
    assert "other_org_model" not in ids


@pytest.mark.django_db
def test_normal_user_include_hidden_still_hides_hidden_models(catalog, monkeypatch):
    _stub_module_rules(monkeypatch, {"result": True, "data": {}, "team": [1]})
    response = ModelViewSet.as_view({"get": "list"})(_req("get", _user(), query="include_hidden=true"))
    ids = {item["model_id"] for item in _body(response)["data"]}
    assert "hidden_model" not in ids


@pytest.mark.django_db
def test_detail_and_update_follow_named_view_grant(catalog, monkeypatch):
    user = _user()
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View"]), "custom_group": _none_leaf()}),
    )
    detail = ModelViewSet.as_view({"get": "get_model_info"})(_req("get", user), model_id="host")
    denied = ModelViewSet.as_view({"get": "get_model_info"})(_req("get", user), model_id="custom_model")
    sibling = ModelViewSet.as_view({"get": "get_model_info"})(_req("get", user), model_id="host_b")
    public = ModelViewSet.as_view({"get": "get_model_info"})(_req("get", user), model_id="public_model")
    update = ModelViewSet.as_view({"put": "update"})(_req("put", user, data={"model_name": "x"}), pk="host")
    delete = ModelViewSet.as_view({"delete": "destroy"})(_req("delete", user), pk="host")
    assert detail.status_code == status.HTTP_200_OK
    assert denied.status_code == status.HTTP_403_FORBIDDEN
    assert sibling.status_code == status.HTTP_403_FORBIDDEN
    assert public.status_code == status.HTTP_200_OK
    assert update.status_code == status.HTTP_403_FORBIDDEN
    assert delete.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
def test_named_operate_can_update_granted_model_only(catalog, monkeypatch):
    user = _user()
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View", "Operate"]), "custom_group": _none_leaf()}),
    )
    monkeypatch.setattr(f"{VIEWS}.ModelManage.update_model", lambda model_id, data: {"model_id": "host", **data})
    ok = ModelViewSet.as_view({"put": "update"})(_req("put", user, data={"model_name": "主机改"}), pk="host")
    denied = ModelViewSet.as_view({"put": "update"})(_req("put", user, data={"model_name": "x"}), pk="host_b")
    public_update = ModelViewSet.as_view({"put": "update"})(_req("put", user, data={"model_name": "x"}), pk="public_model")
    assert ok.status_code == status.HTTP_200_OK
    assert denied.status_code == status.HTTP_403_FORBIDDEN
    assert public_update.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
def test_object_read_and_write_entries_follow_named_view_grant(catalog, monkeypatch):
    user = _user()
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View"]), "custom_group": _none_leaf()}),
    )
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_attr", lambda *a, **k: [])
    monkeypatch.setattr(
        f"{VIEWS}.ModelManage.search_models_by_ids",
        lambda model_ids: {
            model_id: next(dict(item) for item in CATALOG if item["model_id"] == model_id)
            for model_id in model_ids
            if any(item["model_id"] == model_id for item in CATALOG)
        },
    )
    monkeypatch.setattr(f"{VIEWS}.ModelManage.model_association_search", lambda *a, **k: [])
    monkeypatch.setattr(f"{VIEWS}.ModelManage.get_model_auto_relation_rules", lambda model_id: [])
    attr_ok = ModelViewSet.as_view({"get": "model_attr_list"})(_req("get", user), model_id="host")
    attr_denied = ModelViewSet.as_view({"get": "model_attr_list"})(_req("get", user), model_id="custom_model")
    batch_ok = ModelViewSet.as_view({"post": "model_attr_list_batch"})(_req("post", user, data={"model_ids": ["host"]}))
    batch_denied = ModelViewSet.as_view({"post": "model_attr_list_batch"})(_req("post", user, data={"model_ids": ["host", "custom_model"]}))
    asso_ok = ModelViewSet.as_view({"get": "model_association_list"})(_req("get", user), model_id="host")
    asso_denied = ModelViewSet.as_view({"get": "model_association_list"})(_req("get", user), model_id="custom_model")
    auto_ok = ModelViewSet.as_view({"get": "model_auto_association_rules"})(_req("get", user), model_id="host")
    auto_denied = ModelViewSet.as_view({"get": "model_auto_association_rules"})(_req("get", user), model_id="custom_model")
    attr_write = ModelViewSet.as_view({"post": "model_attr_create"})(_req("post", user, data={"attr_id": "a"}), model_id="host")
    monkeypatch.setattr(f"{VIEWS}.ModelManage.copy_model", lambda *a, **k: {"model_id": "host_copy"})
    copy_ok = ModelViewSet.as_view({"post": "model_copy"})(
        _req("post", user, data={"new_model_id": "host_copy", "new_model_name": "复制", "copy_attributes": True}),
        model_id="host",
    )
    copy_denied = ModelViewSet.as_view({"post": "model_copy"})(
        _req("post", user, data={"new_model_id": "custom_copy", "new_model_name": "复制", "copy_attributes": True}),
        model_id="custom_model",
    )
    assert attr_ok.status_code == status.HTTP_200_OK
    assert attr_denied.status_code == status.HTTP_403_FORBIDDEN
    assert batch_ok.status_code == status.HTTP_200_OK
    assert batch_denied.status_code == status.HTTP_403_FORBIDDEN
    assert asso_ok.status_code == status.HTTP_200_OK
    assert asso_denied.status_code == status.HTTP_403_FORBIDDEN
    assert auto_ok.status_code == status.HTTP_200_OK
    assert auto_denied.status_code == status.HTTP_403_FORBIDDEN
    assert attr_write.status_code == status.HTTP_403_FORBIDDEN
    assert copy_denied.status_code == status.HTTP_403_FORBIDDEN
    assert copy_ok.status_code == status.HTTP_200_OK


@pytest.mark.django_db
def test_unique_and_duplicate_rules_require_model_view_and_operate(catalog, monkeypatch):
    user = _user()
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View"]), "custom_group": _none_leaf()}),
    )
    monkeypatch.setattr(f"{VIEWS}.ModelManage.get_model_unique_rules", lambda model_id, editing_rule_id=None: [])
    monkeypatch.setattr(
        f"{VIEWS}._duplicate_rules",
        lambda: SimpleNamespace(
            list_duplicate_rules=lambda model_id: [],
            island_counts=lambda model_id: {"island": 0},
            create_duplicate_rule=lambda *a, **k: {},
            set_association_required=lambda *a, **k: {},
        ),
    )
    unique_ok = ModelViewSet.as_view({"get": "model_unique_rules"})(_req("get", user), model_id="host")
    unique_denied = ModelViewSet.as_view({"get": "model_unique_rules"})(_req("get", user), model_id="custom_model")
    unique_write = ModelViewSet.as_view({"post": "model_unique_rules"})(_req("post", user, data={"field_ids": ["inst_name"]}), model_id="host")
    duplicate_ok = ModelViewSet.as_view({"get": "model_duplicate_rules"})(_req("get", user), model_id="host")
    duplicate_denied = ModelViewSet.as_view({"get": "model_duplicate_rules"})(_req("get", user), model_id="custom_model")
    duplicate_write = ModelViewSet.as_view({"post": "model_duplicate_rules"})(_req("post", user, data={"field_ids": ["inst_name"]}), model_id="host")
    island_ok = ModelViewSet.as_view({"get": "model_island_counts"})(_req("get", user), model_id="host")
    island_denied = ModelViewSet.as_view({"get": "model_island_counts"})(_req("get", user), model_id="custom_model")
    required_denied = ModelViewSet.as_view({"put": "model_association_required"})(
        _req("put", user, data={"model_asst_id": "a", "required": True}),
        model_id="host",
    )
    assert unique_ok.status_code == status.HTTP_200_OK
    assert unique_denied.status_code == status.HTTP_403_FORBIDDEN
    assert unique_write.status_code == status.HTTP_403_FORBIDDEN
    assert duplicate_ok.status_code == status.HTTP_200_OK
    assert duplicate_denied.status_code == status.HTTP_403_FORBIDDEN
    assert duplicate_write.status_code == status.HTTP_403_FORBIDDEN
    assert island_ok.status_code == status.HTTP_200_OK
    assert island_denied.status_code == status.HTTP_403_FORBIDDEN
    assert required_denied.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
def test_named_operate_can_write_unique_rules_on_granted_model(catalog, monkeypatch):
    user = _user()
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View", "Operate"]), "custom_group": _none_leaf()}),
    )
    monkeypatch.setattr(f"{VIEWS}.ModelManage.create_model_unique_rule", lambda *a, **k: {"rule_id": "u1"})
    ok = ModelViewSet.as_view({"post": "model_unique_rules"})(_req("post", user, data={"field_ids": ["inst_name"]}), model_id="host")
    denied = ModelViewSet.as_view({"post": "model_unique_rules"})(_req("post", user, data={"field_ids": ["inst_name"]}), model_id="host_b")
    assert ok.status_code == status.HTTP_200_OK
    assert denied.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
def test_export_empty_ids_only_includes_viewable_models(catalog, monkeypatch):
    user = _user()
    captured = {}
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View"]), "custom_group": _none_leaf()}),
    )

    def fake_export(language=None, model_ids=None):
        captured["model_ids"] = list(model_ids or [])
        return io.BytesIO(b"xlsx")

    monkeypatch.setattr(f"{VIEWS}.ModelManage.export_model_config", fake_export)
    response = ModelViewSet.as_view({"post": "export_model_config"})(_req("post", user, data={}))
    assert response.status_code == status.HTTP_200_OK
    assert set(captured["model_ids"]) == {"host", "public_model"}


@pytest.mark.django_db
def test_export_rejects_unauthorized_model_id(catalog, monkeypatch):
    user = _user()
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View"]), "custom_group": _none_leaf()}),
    )
    response = ModelViewSet.as_view({"post": "export_model_config"})(_req("post", user, data={"model_ids": ["custom_model"]}))
    assert response.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
def test_export_requested_granted_model_only(catalog, monkeypatch):
    user = _user()
    captured = {}
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View"]), "custom_group": _none_leaf()}),
    )

    def fake_export(language=None, model_ids=None):
        captured["model_ids"] = list(model_ids or [])
        return io.BytesIO(b"xlsx")

    monkeypatch.setattr(f"{VIEWS}.ModelManage.export_model_config", fake_export)
    response = ModelViewSet.as_view({"post": "export_model_config"})(_req("post", user, data={"model_ids": ["host"]}))
    assert response.status_code == status.HTTP_200_OK
    assert captured["model_ids"] == ["host"]


@pytest.mark.django_db
def test_import_rejects_existing_model_without_operate(catalog, monkeypatch):
    user = _user()
    imported = {"called": False}
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View"]), "custom_group": _none_leaf()}),
    )
    monkeypatch.setattr(f"{VIEWS}.ModelManage.import_model_config", lambda file: imported.__setitem__("called", True))
    response = ModelViewSet.as_view({"post": "import_model_config"})(_req("post", user, files={"file": _xlsx_with_models(["host"])}))
    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert imported["called"] is False


@pytest.mark.django_db
def test_import_operate_user_rejects_whole_file_when_sibling_present(catalog, monkeypatch):
    user = _user()
    imported = {"called": False}
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View", "Operate"]), "custom_group": _none_leaf()}),
    )
    monkeypatch.setattr(f"{VIEWS}.ModelManage.import_model_config", lambda file: imported.__setitem__("called", True))
    ok = ModelViewSet.as_view({"post": "import_model_config"})(_req("post", user, files={"file": _xlsx_with_models(["host"])}))
    assert ok.status_code == status.HTTP_200_OK
    assert imported["called"] is True
    imported["called"] = False
    denied = ModelViewSet.as_view({"post": "import_model_config"})(_req("post", user, files={"file": _xlsx_with_models(["host", "host_b"])}))
    assert denied.status_code == status.HTTP_403_FORBIDDEN
    assert imported["called"] is False


@pytest.mark.django_db
def test_menu_without_data_grant_only_sees_default_org_models(catalog, monkeypatch):
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _none_leaf(), "custom_group": _none_leaf()}),
    )
    user = _user()
    _, rows = _list_ids(user)
    detail = ModelViewSet.as_view({"get": "get_model_info"})(_req("get", user), model_id="host")
    assert set(rows) == {"public_model"}
    assert detail.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
def test_operate_grant_without_edit_menu_is_rejected_by_menu(catalog, monkeypatch):
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View", "Operate"]), "custom_group": _none_leaf()}),
    )
    user = _user(permission={"cmdb": {"model_management-View"}})
    update = ModelViewSet.as_view({"put": "update"})(_req("put", user, data={"model_name": "x"}), pk="host")
    assert update.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
def test_missing_view_menu_rejects_model_list(catalog, monkeypatch):
    _stub_module_rules(monkeypatch, {"result": True, "data": {}, "team": [1]})
    user = _user(permission={"cmdb": set()})
    response = ModelViewSet.as_view({"get": "list"})(_req("get", user))
    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_picker_lists_org_models_without_using_configurer_named_grants(monkeypatch):
    monkeypatch.setattr(
        "apps.cmdb.services.context_permission.authorized_teams_for_identity",
        lambda user_obj, team, include_children=False: [1],
    )
    permission_map = build_model_picker_permission_map({"user": "admin", "team": 1, "domain": "domain.com"})
    assert permission_map == {1: {"permission_instances_map": {}, "inst_names": []}}
    assert build_model_picker_permission_map({}) is None


def test_openapi_model_permission_map_uses_classification_aggregation(catalog, monkeypatch):
    from apps.cmdb.open_api.auth import CMDBOpenAPIContext

    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View"]), "custom_group": _none_leaf()}),
    )
    context = CMDBOpenAPIContext(
        user=_user(),
        team_id=1,
        include_children=False,
        org_ids=(1,),
    )
    permission_map = context.permission_map("host", PERMISSION_MODEL)
    host = {"model_id": "host", "group": [1]}
    other = {"model_id": "custom_model", "group": [1]}
    assert CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, VIEW, "host", permission_map, host, default_group_id=99)
    assert not CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, VIEW, "custom_model", permission_map, other, default_group_id=99)


def _saved_model_rules(host_rows, custom_rows):
    from apps.system_mgmt.services.data_rule_grants import fill_unadded_types

    catalog = [
        {
            "name": "model",
            "children": [
                {"name": "host_manage", "display_name": "逻辑主机"},
                {"name": "custom_group", "display_name": "自定义"},
            ],
        }
    ]
    return fill_unadded_types({"model": {"host_manage": host_rows, "custom_group": custom_rows}}, catalog)


def _bind_rule(suffix, rules):
    from apps.system_mgmt.models import Group, GroupDataRule, User, UserRule

    group = Group.objects.create(name=f"model-team-{suffix}", parent_id=0)
    user = User.objects.create(
        username=f"model-u-{suffix}",
        display_name=f"model-u-{suffix}",
        email=f"model-u-{suffix}@example.com",
        password="x",
        domain="domain.com",
        group_list=[group.id],
        role_list=[],
    )
    rule = GroupDataRule.objects.create(
        name=f"rule-{suffix}",
        app="cmdb",
        group_id=group.id,
        group_name=group.name,
        rules=rules,
    )
    UserRule.objects.create(username=user.username, domain=user.domain, group_rule=rule)
    user.permission = {
        "cmdb": {
            "model_management-View",
            "model_management-Edit Model",
            "model_management-Delete Model",
            "model_management-Add Model",
        }
    }
    user.roles = []
    user.is_superuser = False
    user.is_auditor = False
    user.locale = "zh-Hans"
    return group, user, rule


@pytest.mark.django_db
def test_saved_classification_rules_drive_fixed_model_permission_map(monkeypatch):
    from apps.system_mgmt.nats.permissions import get_user_rules_by_app, get_user_rules_by_module

    saved = _saved_model_rules(
        [{"id": "host", "name": "主机", "permission": ["View"]}],
        [{"id": "-1", "name": "", "permission": []}],
    )
    group, user, _rule = _bind_rule("saved-view", saved)
    catalog = [
        {"model_id": "host", "classification_id": "host_manage", "group": [group.id], "model_name": "主机"},
        {"model_id": "host_b", "classification_id": "host_manage", "group": [group.id], "model_name": "主机B"},
        {"model_id": "custom_model", "classification_id": "custom_group", "group": [group.id], "model_name": "自定义"},
    ]
    monkeypatch.setattr(MODEL_SERVICE, lambda **kwargs: [dict(item) for item in catalog])

    parent = get_user_rules_by_app(group.id, user.username, user.domain, "cmdb", "model", "")
    by_model_id = get_user_rules_by_app(group.id, user.username, user.domain, "cmdb", "model", "host")
    by_module = get_user_rules_by_module(group.id, user.username, user.domain, "cmdb", "model")
    permission_map = CmdbRulesFormatUtil.format_user_context_permissions(user, group.id, False, "", PERMISSION_MODEL)
    host = {"model_id": "host", "group": [group.id]}
    other = {"model_id": "custom_model", "group": [group.id]}

    assert parent["team"] == [{"id": group.id, "permission": ["View", "Operate"]}]
    assert by_model_id["team"] == [{"id": group.id, "permission": ["View", "Operate"]}]
    assert [row["id"] for row in by_module["data"]["host_manage"]["instance"]] == ["host"]
    assert permission_map[group.id]["inst_names"] == ["host"]
    assert CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, VIEW, "host", permission_map, host, default_group_id=99)
    assert not CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, OPERATE, "host", permission_map, host, default_group_id=99)
    assert not CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, VIEW, "custom_model", permission_map, other, default_group_id=99)


@pytest.mark.django_db
def test_two_saved_rules_union_view_and_operate(monkeypatch):
    first = _saved_model_rules(
        [{"id": "host", "name": "主机", "permission": ["View"]}],
        [{"id": "-1", "name": "", "permission": []}],
    )
    group, user, _rule = _bind_rule("union-a", first)
    second = _saved_model_rules(
        [{"id": "host", "name": "主机", "permission": ["View", "Operate"]}],
        [{"id": "custom_model", "name": "自定义", "permission": ["View"]}],
    )
    from apps.system_mgmt.models import GroupDataRule, UserRule

    extra = GroupDataRule.objects.create(
        name="rule-union-b",
        app="cmdb",
        group_id=group.id,
        group_name=group.name,
        rules=second,
    )
    UserRule.objects.create(username=user.username, domain=user.domain, group_rule=extra)
    catalog = [
        {"model_id": "host", "classification_id": "host_manage", "group": [group.id], "model_name": "主机"},
        {"model_id": "host_b", "classification_id": "host_manage", "group": [group.id], "model_name": "主机B"},
        {"model_id": "custom_model", "classification_id": "custom_group", "group": [group.id], "model_name": "自定义"},
    ]
    monkeypatch.setattr(MODEL_SERVICE, lambda **kwargs: [dict(item) for item in catalog])
    permission_map = CmdbRulesFormatUtil.format_user_context_permissions(user, group.id, False, "", PERMISSION_MODEL)
    host = {"model_id": "host", "group": [group.id]}
    other = {"model_id": "custom_model", "group": [group.id]}
    sibling = {"model_id": "host_b", "group": [group.id]}
    assert CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, OPERATE, "host", permission_map, host, default_group_id=99)
    assert CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, VIEW, "custom_model", permission_map, other, default_group_id=99)
    assert not CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, OPERATE, "custom_model", permission_map, other, default_group_id=99)
    assert not CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, VIEW, "host_b", permission_map, sibling, default_group_id=99)


@pytest.mark.django_db
def test_field_group_follows_named_model_view_and_operate(catalog, monkeypatch):
    from apps.cmdb.models.field_group import FieldGroup
    from apps.cmdb.views.field_group import FieldGroupViewSet

    user = _user()
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View"]), "custom_group": _none_leaf()}),
    )
    monkeypatch.setattr(
        "apps.cmdb.views.field_group.ModelManage.search_model_info",
        lambda model_id: next((dict(item) for item in CATALOG if item["model_id"] == model_id), {}),
    )
    monkeypatch.setattr("apps.cmdb.views.field_group.get_default_group_id", lambda: [99])
    monkeypatch.setattr("apps.cmdb.views.mixins.get_current_team_from_request", lambda request, required=True: 1)
    FieldGroup.objects.create(model_id="host", group_name="主机分组", order=1, created_by="admin")
    FieldGroup.objects.create(model_id="custom_model", group_name="自定义分组", order=1, created_by="admin")

    host_list = FieldGroupViewSet.as_view({"get": "list"})(_req("get", user, query="model_id=host"))
    custom_list = FieldGroupViewSet.as_view({"get": "list"})(_req("get", user, query="model_id=custom_model"))
    all_list = FieldGroupViewSet.as_view({"get": "list"})(_req("get", user))
    create_denied = FieldGroupViewSet.as_view({"post": "create"})(_req("post", user, data={"model_id": "host", "group_name": "新分组"}))
    listed_model_ids = {item["model_id"] for item in _body(all_list)["data"]}

    assert host_list.status_code == status.HTTP_200_OK
    assert custom_list.status_code == status.HTTP_403_FORBIDDEN
    assert create_denied.status_code == status.HTTP_403_FORBIDDEN
    assert listed_model_ids == {"host"}


@pytest.mark.django_db
def test_list_classification_all_view_cannot_edit(catalog, monkeypatch):
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _all_leaf(["View"]), "custom_group": _none_leaf()}),
    )
    user = _user()
    _, rows = _list_ids(user)
    update = ModelViewSet.as_view({"put": "update"})(_req("put", user, data={"model_name": "x"}), pk="host")
    assert set(rows) == {"host", "host_b", "public_model"}
    assert rows["host"]["permission"] == [VIEW]
    assert rows["host_b"]["permission"] == [VIEW]
    assert update.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
def test_list_other_classification_all_operate_does_not_open_host_manage(catalog, monkeypatch):
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _none_leaf(), "custom_group": _all_leaf(["View", "Operate"])}),
    )
    user = _user()
    monkeypatch.setattr(f"{VIEWS}.ModelManage.update_model", lambda model_id, data: {"model_id": "custom_model", **data})
    _, rows = _list_ids(user)
    custom_ok = ModelViewSet.as_view({"put": "update"})(_req("put", user, data={"model_name": "自定义改"}), pk="custom_model")
    host_denied = ModelViewSet.as_view({"put": "update"})(_req("put", user, data={"model_name": "x"}), pk="host")
    sibling_denied = ModelViewSet.as_view({"get": "get_model_info"})(_req("get", user), model_id="host_b")
    assert set(rows) == {"custom_model", "public_model"}
    assert set(rows["custom_model"]["permission"]) == {VIEW, OPERATE}
    assert custom_ok.status_code == status.HTTP_200_OK
    assert host_denied.status_code == status.HTTP_403_FORBIDDEN
    assert sibling_denied.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
def test_module_admin_list_keeps_org_scope(catalog, monkeypatch):
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View"]), "custom_group": _none_leaf()}),
    )
    user = _user(roles=["cmdb--module_admin"])
    _, rows = _list_ids(user)
    assert {"host", "host_b", "custom_model", "public_model"} <= set(rows)
    assert "other_org_model" not in rows


@pytest.mark.django_db
def test_module_auditor_can_view_but_cannot_edit(catalog, monkeypatch):
    _stub_module_rules(monkeypatch, {"result": True, "data": {}, "team": [1]})
    user = _user(roles=["cmdb--module_auditor"])
    _, rows = _list_ids(user)
    detail = ModelViewSet.as_view({"get": "get_model_info"})(_req("get", user), model_id="host")
    update = ModelViewSet.as_view({"put": "update"})(_req("put", user, data={"model_name": "x"}), pk="host")
    delete = ModelViewSet.as_view({"delete": "destroy"})(_req("delete", user), pk="host")
    assert {"host", "host_b", "custom_model"} <= set(rows)
    assert detail.status_code == status.HTTP_200_OK
    assert update.status_code == status.HTTP_403_FORBIDDEN
    assert delete.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
def test_superuser_include_hidden_returns_hidden_models(catalog, monkeypatch):
    _stub_module_rules(monkeypatch, {"result": True, "data": {"all": {"team": [], "instance": []}}, "team": [1]})
    user = _user(is_superuser=True)
    response = ModelViewSet.as_view({"get": "list"})(_req("get", user, query="include_hidden=true"))
    ids = {item["model_id"] for item in _body(response)["data"]}
    assert "hidden_model" in ids
    assert "host" in ids


@pytest.mark.django_db
def test_named_view_user_cannot_mutate_unique_or_duplicate_rule_rows(catalog, monkeypatch):
    user = _user()
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View"]), "custom_group": _none_leaf()}),
    )
    unique_update = ModelViewSet.as_view({"put": "model_unique_rule_detail"})(
        _req("put", user, data={"field_ids": ["inst_name"]}),
        model_id="host",
        rule_id="u1",
    )
    unique_delete = ModelViewSet.as_view({"delete": "model_unique_rule_detail"})(
        _req("delete", user),
        model_id="host",
        rule_id="u1",
    )
    duplicate_update = ModelViewSet.as_view({"put": "model_duplicate_rule_detail"})(
        _req("put", user, data={"field_ids": ["inst_name"]}),
        model_id="host",
        rule_id="d1",
    )
    attr_update = ModelViewSet.as_view({"put": "model_attr_update"})(
        _req("put", user, data={"attr_id": "inst_name"}),
        model_id="host",
    )
    attr_delete = ModelViewSet.as_view({"delete": "model_attr_delete"})(
        _req("delete", user),
        model_id="host",
        attr_id="cpu",
    )
    assert unique_update.status_code == status.HTTP_403_FORBIDDEN
    assert unique_delete.status_code == status.HTTP_403_FORBIDDEN
    assert duplicate_update.status_code == status.HTTP_403_FORBIDDEN
    assert attr_update.status_code == status.HTTP_403_FORBIDDEN
    assert attr_delete.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
def test_named_operate_cannot_associate_unauthorized_target(catalog, monkeypatch):
    user = _user()
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View", "Operate"]), "custom_group": _none_leaf()}),
    )
    created = {"called": False}
    monkeypatch.setattr(f"{VIEWS}.ModelManage.model_association_create", lambda **kwargs: created.__setitem__("called", True) or {})
    response = ModelViewSet.as_view({"post": "model_association_create"})(
        _req("post", user, data={"src_model_id": "host", "dst_model_id": "host_b", "asst_id": "run"})
    )
    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert created["called"] is False


@pytest.mark.django_db
def test_create_model_stays_menu_only(catalog, monkeypatch):
    user = _user()
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View"]), "custom_group": _none_leaf()}),
    )
    monkeypatch.setattr(f"{VIEWS}.ModelManage.create_model", lambda data, username="": {"model_id": data["model_id"]})
    created = ModelViewSet.as_view({"post": "create"})(
        _req("post", user, data={"model_id": "later_host", "model_name": "后增", "classification_id": "host_manage"})
    )
    _, rows = _list_ids(user)
    assert created.status_code == status.HTTP_200_OK
    assert "later_host" not in rows


@pytest.mark.django_db
def test_non_superuser_cannot_save_layout(catalog, monkeypatch):
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _all_leaf(["View", "Operate"]), "custom_group": _none_leaf()}),
    )
    response = ModelViewSet.as_view({"post": "save_layout"})(_req("post", _user(), data={"classifications": [], "models": []}))
    assert response.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
def test_view_only_user_can_export_but_cannot_import(catalog, monkeypatch):
    user = _user()
    captured = {}
    imported = {"called": False}
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _all_leaf(["View"]), "custom_group": _none_leaf()}),
    )

    def fake_export(language=None, model_ids=None):
        captured["model_ids"] = list(model_ids or [])
        return io.BytesIO(b"xlsx")

    monkeypatch.setattr(f"{VIEWS}.ModelManage.export_model_config", fake_export)
    monkeypatch.setattr(f"{VIEWS}.ModelManage.import_model_config", lambda file: imported.__setitem__("called", True))
    exported = ModelViewSet.as_view({"post": "export_model_config"})(_req("post", user, data={}))
    imported_resp = ModelViewSet.as_view({"post": "import_model_config"})(_req("post", user, files={"file": _xlsx_with_models(["host"])}))
    assert exported.status_code == status.HTTP_200_OK
    assert set(captured["model_ids"]) == {"host", "host_b", "public_model"}
    assert imported_resp.status_code == status.HTTP_403_FORBIDDEN
    assert imported["called"] is False


@pytest.mark.django_db
def test_classification_all_operate_can_import_existing_models(catalog, monkeypatch):
    user = _user()
    imported = {"called": False}
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _all_leaf(["View", "Operate"]), "custom_group": _none_leaf()}),
    )
    monkeypatch.setattr(f"{VIEWS}.ModelManage.import_model_config", lambda file: imported.__setitem__("called", True))
    ok = ModelViewSet.as_view({"post": "import_model_config"})(_req("post", user, files={"file": _xlsx_with_models(["host", "host_b"])}))
    denied = ModelViewSet.as_view({"post": "import_model_config"})(_req("post", user, files={"file": _xlsx_with_models(["host", "custom_model"])}))
    assert ok.status_code == status.HTTP_200_OK
    assert imported["called"] is True
    imported["called"] = False
    assert denied.status_code == status.HTTP_403_FORBIDDEN
    assert imported["called"] is False


@pytest.mark.django_db
def test_operate_user_can_write_field_group_on_granted_model(catalog, monkeypatch):
    from apps.cmdb.views.field_group import FieldGroupViewSet

    user = _user()
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View", "Operate"]), "custom_group": _none_leaf()}),
    )
    monkeypatch.setattr(
        "apps.cmdb.views.field_group.ModelManage.search_model_info",
        lambda model_id: next((dict(item) for item in CATALOG if item["model_id"] == model_id), {}),
    )
    monkeypatch.setattr("apps.cmdb.views.field_group.get_default_group_id", lambda: [99])
    monkeypatch.setattr("apps.cmdb.views.mixins.get_current_team_from_request", lambda request, required=True: 1)
    created = FieldGroupViewSet.as_view({"post": "create"})(_req("post", user, data={"model_id": "host", "group_name": "新分组"}))
    denied = FieldGroupViewSet.as_view({"post": "create"})(_req("post", user, data={"model_id": "host_b", "group_name": "新分组"}))
    assert created.status_code == status.HTTP_200_OK
    assert denied.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
def test_openapi_service_hides_unauthorized_models(catalog, monkeypatch):
    from apps.cmdb.open_api.auth import CMDBOpenAPIContext
    from apps.cmdb.open_api.errors import CMDBOpenAPIError
    from apps.cmdb.open_api.services import CMDBOpenAPIService

    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View"]), "custom_group": _none_leaf()}),
    )
    monkeypatch.setattr("apps.cmdb.open_api.services.get_default_group_id", lambda: [99])
    monkeypatch.setattr(
        "apps.cmdb.open_api.services.ModelManage.search_model",
        lambda language=None, permissions_map=None, include_hidden=False, **kwargs: _filter_catalog(
            permissions_map=permissions_map, include_hidden=include_hidden
        ),
    )
    monkeypatch.setattr(
        "apps.cmdb.open_api.services.ModelManage.search_model_info",
        lambda model_id: next((dict(item) for item in CATALOG if item["model_id"] == model_id), {}),
    )
    monkeypatch.setattr(
        "apps.cmdb.open_api.services.ClassificationManage.search_model_classification",
        lambda language, include_hidden=False: [
            {"classification_id": "host_manage"},
            {"classification_id": "custom_group"},
        ],
    )
    monkeypatch.setattr("apps.cmdb.open_api.services.BusinessModelVisibility.is_visible", lambda model: bool(model))
    user = _user()
    user.locale = "zh-Hans"
    service = CMDBOpenAPIService(
        CMDBOpenAPIContext(user=user, team_id=1, include_children=False, org_ids=(1,)),
    )
    listed = {item["model_id"] for item in service.list_models()}
    classifications = {item["classification_id"] for item in service.list_classifications()}
    host = service.get_model("host")
    with pytest.raises(CMDBOpenAPIError) as denied:
        service.get_model("custom_model")
    assert listed == {"host", "public_model"}
    assert classifications == {"host_manage"}
    assert host["model_id"] == "host"
    assert denied.value.code == "cmdb.model.not_found"


@pytest.mark.django_db
def test_llm_model_reads_follow_named_view_grant(monkeypatch):
    from apps.cmdb.nats.nats import get_model_info, search_model_attrs_for_llm, search_models_for_llm

    saved = _saved_model_rules(
        [{"id": "host", "name": "主机", "permission": ["View"]}],
        [{"id": "-1", "name": "", "permission": []}],
    )
    group, user, _rule = _bind_rule("llm-view", saved)
    catalog = [
        {"model_id": "host", "classification_id": "host_manage", "group": [group.id], "model_name": "主机"},
        {"model_id": "host_b", "classification_id": "host_manage", "group": [group.id], "model_name": "主机B"},
        {"model_id": "custom_model", "classification_id": "custom_group", "group": [group.id], "model_name": "自定义"},
        {"model_id": "public_model", "classification_id": "host_manage", "group": [99], "model_name": "公共"},
    ]
    monkeypatch.setattr("apps.cmdb.nats.nats.ModelManage.search_model", lambda **kwargs: [dict(item) for item in catalog])
    monkeypatch.setattr(
        "apps.cmdb.nats.nats.ModelManage.search_model_info",
        lambda model_id: next((dict(item) for item in catalog if item["model_id"] == model_id), {}),
    )
    monkeypatch.setattr("apps.cmdb.nats.nats.ModelManage.search_model_attr", lambda *a, **k: [{"attr_id": "inst_name"}])
    monkeypatch.setattr("apps.cmdb.nats.nats.get_default_group_id", lambda: [99])
    monkeypatch.setattr("apps.cmdb.nats.nats.BusinessModelVisibility.is_visible", lambda model: bool(model))
    monkeypatch.setattr(MODEL_SERVICE, lambda **kwargs: [dict(item) for item in catalog])
    user_info = {"user": user.username, "domain": user.domain, "team": group.id, "include_children": False}

    listed = {item["model_id"] for item in search_models_for_llm({"user_info": user_info})}
    host = get_model_info({"model_id": "host", "user_info": user_info})
    attrs = search_model_attrs_for_llm({"model_id": "host", "user_info": user_info})
    with pytest.raises(ValueError, match="insufficient model permission"):
        get_model_info({"model_id": "custom_model", "user_info": user_info})
    with pytest.raises(ValueError, match="insufficient model permission"):
        search_model_attrs_for_llm({"model_id": "host_b", "user_info": user_info})
    assert listed == {"host", "public_model"}
    assert host["model_id"] == "host"
    assert attrs[0]["attr_id"] == "inst_name"


@pytest.mark.django_db
def test_rule_change_and_unbind_refresh_model_scope(monkeypatch):
    from apps.core.utils.permission_cache import clear_user_permission_cache
    from apps.system_mgmt.models import UserRule

    saved = _saved_model_rules(
        [{"id": "host", "name": "主机", "permission": ["View"]}],
        [{"id": "-1", "name": "", "permission": []}],
    )
    group, user, rule = _bind_rule("rule-change", saved)
    catalog = [
        {"model_id": "host", "classification_id": "host_manage", "group": [group.id], "model_name": "主机"},
        {"model_id": "host_b", "classification_id": "host_manage", "group": [group.id], "model_name": "主机B"},
        {"model_id": "custom_model", "classification_id": "custom_group", "group": [group.id], "model_name": "自定义"},
    ]
    monkeypatch.setattr(MODEL_SERVICE, lambda **kwargs: [dict(item) for item in catalog])
    host = {"model_id": "host", "group": [group.id]}

    view_map = CmdbRulesFormatUtil.format_user_context_permissions(user, group.id, False, "", PERMISSION_MODEL)
    assert CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, VIEW, "host", view_map, host, default_group_id=99)
    assert not CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, OPERATE, "host", view_map, host, default_group_id=99)

    rule.rules = _saved_model_rules(
        [{"id": "host", "name": "主机", "permission": ["View", "Operate"]}],
        [{"id": "-1", "name": "", "permission": []}],
    )
    rule.save(update_fields=["rules"])
    clear_user_permission_cache(user.username, user.domain)
    operate_map = CmdbRulesFormatUtil.format_user_context_permissions(user, group.id, False, "", PERMISSION_MODEL)
    assert CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, OPERATE, "host", operate_map, host, default_group_id=99)

    rule.rules = _saved_model_rules(
        [{"id": "-1", "name": "", "permission": []}],
        [{"id": "-1", "name": "", "permission": []}],
    )
    rule.save(update_fields=["rules"])
    clear_user_permission_cache(user.username, user.domain)
    none_map = CmdbRulesFormatUtil.format_user_context_permissions(user, group.id, False, "", PERMISSION_MODEL)
    assert not CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, VIEW, "host", none_map, host, default_group_id=99)

    UserRule.objects.filter(username=user.username, domain=user.domain).delete()
    clear_user_permission_cache(user.username, user.domain)
    unbound_map = CmdbRulesFormatUtil.format_user_context_permissions(user, group.id, False, "", PERMISSION_MODEL)
    assert unbound_map[group.id]["inst_names"] == []
    assert CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, OPERATE, "host", unbound_map, host, default_group_id=99)


@pytest.mark.django_db
def test_deleted_named_model_does_not_expand_sibling_models(catalog, monkeypatch):
    remaining = [dict(item) for item in CATALOG if item["model_id"] != "host"]
    monkeypatch.setattr(MODEL_SERVICE, lambda **kwargs: remaining if kwargs.get("permissions_map") is None else _filter_catalog(**kwargs))
    _stub_module_rules(
        monkeypatch,
        _module_payload({"host_manage": _named_leaf("host", ["View"]), "custom_group": _none_leaf()}),
    )
    permission_map = _permission_map()
    sibling = {"model_id": "host_b", "group": [1]}
    assert "host_b" not in (permission_map[1].get("inst_names") or [])
    assert not CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, VIEW, "host_b", permission_map, sibling, default_group_id=99)


@pytest.mark.django_db
def test_copied_rule_keeps_same_named_model_scope(monkeypatch):
    from apps.system_mgmt.models import User, UserRule
    from apps.system_mgmt.services.data_rule_grants import copy_rule

    saved = _saved_model_rules(
        [{"id": "host", "name": "主机", "permission": ["View"]}],
        [{"id": "-1", "name": "", "permission": []}],
    )
    group, user, rule = _bind_rule("copy-src", saved)
    copied = copy_rule(rule, app="cmdb", org_id=group.id, name="copied-rule")
    other = User.objects.create(
        username="model-u-copy-dst",
        display_name="model-u-copy-dst",
        email="model-u-copy-dst@example.com",
        password="x",
        domain="domain.com",
        group_list=[group.id],
        role_list=[],
    )
    UserRule.objects.create(username=other.username, domain=other.domain, group_rule=copied)
    catalog = [
        {"model_id": "host", "classification_id": "host_manage", "group": [group.id], "model_name": "主机"},
        {"model_id": "host_b", "classification_id": "host_manage", "group": [group.id], "model_name": "主机B"},
        {"model_id": "custom_model", "classification_id": "custom_group", "group": [group.id], "model_name": "自定义"},
    ]
    monkeypatch.setattr(MODEL_SERVICE, lambda **kwargs: [dict(item) for item in catalog])
    permission_map = CmdbRulesFormatUtil.format_user_context_permissions(other, group.id, False, "", PERMISSION_MODEL)
    host = {"model_id": "host", "group": [group.id]}
    sibling = {"model_id": "host_b", "group": [group.id]}
    assert CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, VIEW, "host", permission_map, host, default_group_id=99)
    assert not CmdbRulesFormatUtil.has_object_permission(PERMISSION_MODEL, VIEW, "host_b", permission_map, sibling, default_group_id=99)
