"""CMDB 模型视图覆盖测试（patch ModelManage + 权限）。

对照 specs/capabilities/legacy-prd-cmdb-模型管理.md：模型增删改查、模型关联、自动关联规则、属性增删改查、
唯一校验规则、模型复制、关联类型、导入导出配置等接口层逻辑与权限校验。
"""

import importlib
import io
import json

import pytest
from rest_framework import status
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.cmdb.models.field_group import FieldGroup
from apps.cmdb.views.model import ModelViewSet
from apps.core.exceptions.base_app_exception import BaseAppException

VIEWS = "apps.cmdb.views.model"


# custom_reporting 是商业版能力：其模型编排行为（bootstrap/sync）测试随实现迁到
# apps/cmdb_enterprise/tests/test_custom_reporting_model_behavior.py（社区不再持有）。


@pytest.fixture
def superuser(authenticated_user):
    u = authenticated_user
    u.is_superuser = True
    u.group_list = [{"id": 1}]
    u.locale = "zh-Hans"
    return u


@pytest.fixture(autouse=True)
def _perm(monkeypatch):
    monkeypatch.setattr(
        f"{VIEWS}.CmdbRulesFormatUtil.format_user_groups_permissions",
        lambda *a, **k: {1: {"permission_instances_map": {}, "inst_names": []}},
    )
    monkeypatch.setattr(f"{VIEWS}.CmdbRulesFormatUtil.has_object_permission", lambda **k: True)
    monkeypatch.setattr(f"{VIEWS}.get_default_group_id", lambda: [1])
    monkeypatch.setattr(f"{VIEWS}.ModelViewSet.organizations", lambda self, r, m: [1])
    monkeypatch.setattr(f"{VIEWS}.create_change_record", lambda **k: None)
    monkeypatch.setattr(
        f"{VIEWS}.ModelManage.search_model_info",
        lambda model_id: {"model_id": model_id, "model_name": model_id, "group": [1], "is_visible": True},
    )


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


# --------------------------------------------------------------------------
# model_add_permission（纯函数）
# --------------------------------------------------------------------------


def test_model_add_permission_default_group_view():
    models = [{"model_id": "host", "group": [1]}]
    ModelViewSet.model_add_permission(models, permission_instances_map={}, default_group=1)
    assert "View" in models[0]["permission"]


def test_model_add_permission_by_model_id():
    models = [{"model_id": "host", "group": [6]}]
    pmap = {6: {"permission_instances_map": {"host": ["View"]}}}
    ModelViewSet.model_add_permission(models, permission_instances_map=pmap, default_group=1)
    assert models[0]["permission"] == ["View"]


def test_model_add_permission_same_model_id_other_org_denied():
    models = [{"model_id": "host", "group": [9]}]
    pmap = {6: {"permission_instances_map": {"host": ["View"]}}}
    ModelViewSet.model_add_permission(models, permission_instances_map=pmap, default_group=1)
    assert models[0]["permission"] == []


def test_model_add_permission_same_model_id_ignores_other_org_permissions():
    models = [{"model_id": "host", "group": [6]}]
    pmap = {
        6: {"permission_instances_map": {"host": ["View"]}},
        8: {"permission_instances_map": {"host": ["Operate"]}},
    }
    ModelViewSet.model_add_permission(models, permission_instances_map=pmap, default_group=1)
    assert models[0]["permission"] == ["View"]


def test_model_add_permission_merges_default_group_and_same_org_permission():
    models = [{"model_id": "host", "group": [1, 6]}]
    pmap = {6: {"permission_instances_map": {"host": ["Operate"]}}}
    ModelViewSet.model_add_permission(models, permission_instances_map=pmap, default_group=1)
    assert set(models[0]["permission"]) == {"View", "Operate"}


# --------------------------------------------------------------------------
# get_model_info
# --------------------------------------------------------------------------


@pytest.mark.django_db
def test_get_model_info_not_found(superuser, monkeypatch):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_info", lambda model_id: {})
    response = ModelViewSet.as_view({"get": "get_model_info"})(_req("get", superuser), model_id="host")
    assert response.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.django_db
def test_get_hidden_model_info_returns_not_found_for_superuser(superuser, monkeypatch):
    monkeypatch.setattr(
        f"{VIEWS}.ModelManage.search_model_info",
        lambda model_id: {
            "model_id": "docker",
            "model_name": "Docker",
            "group": [1],
            "is_visible": False,
        },
    )

    response = ModelViewSet.as_view({"get": "get_model_info"})(
        _req("get", superuser),
        model_id="docker",
    )

    assert response.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.django_db
def test_get_model_info_ok(superuser, monkeypatch):
    monkeypatch.setattr(
        f"{VIEWS}.ModelManage.search_model_info",
        lambda model_id: {"model_id": "host", "model_name": "主机", "group": [1]},
    )
    response = ModelViewSet.as_view({"get": "get_model_info"})(_req("get", superuser), model_id="host")
    assert response.status_code == status.HTTP_200_OK
    assert _body(response)["data"]["model_id"] == "host"


@pytest.mark.django_db
def test_get_model_info_denied_when_name_permission_only_exists_in_other_org(superuser, monkeypatch):
    permission_module = importlib.reload(importlib.import_module("apps.cmdb.utils.permission_util"))

    superuser.group_list = [{"id": 9}]
    monkeypatch.setattr(
        f"{VIEWS}.ModelManage.search_model_info",
        lambda model_id: {"model_id": "host", "model_name": "主机", "group": [9]},
    )
    monkeypatch.setattr(
        f"{VIEWS}.CmdbRulesFormatUtil.has_object_permission",
        permission_module.CmdbRulesFormatUtil.has_object_permission,
    )
    monkeypatch.setattr(
        f"{VIEWS}.CmdbRulesFormatUtil.format_user_groups_permissions",
        lambda *a, **k: {6: {"permission_instances_map": {"host": ["View"]}, "inst_names": ["host"]}},
    )
    request = _req("get", superuser)
    request.COOKIES["current_team"] = "9"
    response = ModelViewSet.as_view({"get": "get_model_info"})(request, model_id="host")
    assert response.status_code == status.HTTP_403_FORBIDDEN


# --------------------------------------------------------------------------
# create / list
# --------------------------------------------------------------------------


@pytest.mark.django_db
def test_create_invalid_id(superuser):
    response = ModelViewSet.as_view({"post": "create"})(_req("post", superuser, data={"model_id": "1bad!"}))
    assert _body(response)["result"] is False


@pytest.mark.django_db
def test_create_ok(superuser, monkeypatch):
    monkeypatch.setattr(
        f"{VIEWS}.ModelManage.create_model",
        lambda data, username="admin": {"model_id": data["model_id"]},
    )
    response = ModelViewSet.as_view({"post": "create"})(_req("post", superuser, data={"model_id": "host", "model_name": "主机"}))
    assert _body(response)["data"]["model_id"] == "host"


@pytest.mark.django_db
def test_list_models(superuser, monkeypatch):
    monkeypatch.setattr(
        f"{VIEWS}.ModelManage.search_model",
        lambda language=None, permissions_map=None, **kwargs: [{"model_id": "host", "group": [1]}],
    )
    response = ModelViewSet.as_view({"get": "list"})(_req("get", superuser))
    assert _body(response)["data"][0]["model_id"] == "host"


@pytest.mark.django_db
def test_list_models_marks_monitor_syncable(superuser, monkeypatch):
    """模型列表回填联动能力位：监控中心没有对端对象的模型为 False。"""
    monkeypatch.setattr(
        f"{VIEWS}.ModelManage.search_model",
        lambda language=None, permissions_map=None, **kwargs: [
            {"model_id": "host", "group": [1]},
            {"model_id": "weblogic", "group": [1]},
            {"model_id": "system", "group": [1]},
            {"model_id": "application", "group": [1]},
        ],
    )
    response = ModelViewSet.as_view({"get": "list"})(_req("get", superuser))
    rows = {row["model_id"]: row["monitor_syncable"] for row in _body(response)["data"]}
    assert rows["host"] is True
    assert rows["weblogic"] is True
    assert rows["system"] is False
    assert rows["application"] is False


# --------------------------------------------------------------------------
# destroy
# --------------------------------------------------------------------------


@pytest.mark.django_db
def test_destroy_not_found(superuser, monkeypatch):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_info", lambda pk: {})
    response = ModelViewSet.as_view({"delete": "destroy"})(_req("delete", superuser), pk="host")
    assert response.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.django_db
def test_destroy_no_org(superuser, monkeypatch):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_info", lambda pk: {"model_id": "host", "group": [1], "_id": 1})
    monkeypatch.setattr(f"{VIEWS}.ModelViewSet.organizations", lambda self, r, m: [])
    response = ModelViewSet.as_view({"delete": "destroy"})(_req("delete", superuser), pk="host")
    assert response.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
def test_destroy_ok(superuser, monkeypatch):
    monkeypatch.setattr(
        f"{VIEWS}.ModelManage.search_model_info",
        lambda pk: {"model_id": "host", "model_name": "主机", "group": [1], "_id": 7},
    )
    monkeypatch.setattr(f"{VIEWS}.ModelManage.check_model_exist_association", lambda pk: None)
    monkeypatch.setattr(f"{VIEWS}.ModelManage.check_model_exist_inst", lambda pk: None)
    monkeypatch.setattr(f"{VIEWS}.ModelManage.delete_model", lambda _id, model_id: None)
    response = ModelViewSet.as_view({"delete": "destroy"})(_req("delete", superuser), pk="host")
    assert response.status_code == status.HTTP_200_OK


# --------------------------------------------------------------------------
# update
# --------------------------------------------------------------------------


@pytest.mark.django_db
def test_update_not_found(superuser, monkeypatch):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_info", lambda pk: {})
    response = ModelViewSet.as_view({"put": "update"})(_req("put", superuser, data={}), pk="host")
    assert response.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.django_db
def test_update_ok(superuser, monkeypatch):
    monkeypatch.setattr(
        f"{VIEWS}.ModelManage.search_model_info",
        lambda pk: {"model_id": "host", "model_name": "主机", "group": [1], "_id": 7},
    )
    monkeypatch.setattr(f"{VIEWS}.ModelManage.update_model", lambda _id, data: {"_id": _id, **data})
    response = ModelViewSet.as_view({"put": "update"})(_req("put", superuser, data={"model_name": "主机2"}), pk="host")
    assert _body(response)["data"]["model_name"] == "主机2"


# --------------------------------------------------------------------------
# model_association_create
# --------------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("denied_by", "expected"),
    [("organization", "抱歉！您没有此模型的权限"), ("object", "抱歉！您没有目标模型的权限")],
)
def test_model_association_create_denied_on_destination(superuser, monkeypatch, denied_by, expected):
    def has_object_permission(**kwargs):
        return kwargs["model_id"] == "a" or denied_by != "object"

    def organizations(self, request, model):
        return [] if denied_by == "organization" and model["model_id"] == "b" else [1]

    monkeypatch.setattr(ModelViewSet, "organizations", organizations)
    monkeypatch.setattr(f"{VIEWS}.CmdbRulesFormatUtil.has_object_permission", has_object_permission)
    monkeypatch.setattr(f"{VIEWS}.ModelManage.model_association_create", lambda **kw: pytest.fail("unexpected write"))
    request = _req("post", superuser, data={"src_model_id": "a", "dst_model_id": "b", "asst_id": "c"})

    response = ModelViewSet.as_view({"post": "model_association_create"})(request)

    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert expected in str(_body(response))


@pytest.mark.django_db
def test_default_group_view_does_not_grant_copy_or_edit(superuser, monkeypatch):
    monkeypatch.setattr(ModelViewSet, "organizations", lambda *a: [])
    monkeypatch.setattr(f"{VIEWS}.ModelManage.get_model_auto_relation_rules", lambda model_id: [])
    monkeypatch.setattr(f"{VIEWS}.ModelManage.save_model_auto_relation_rule", lambda *a, **kw: pytest.fail("unexpected write"))
    rules = ModelViewSet.as_view({"get": "model_auto_association_rules", "post": "model_auto_association_rules"})
    copy = ModelViewSet.as_view({"post": "model_copy"})

    assert rules(_req("get", superuser), model_id="host").status_code == status.HTTP_200_OK
    assert rules(_req("post", superuser, {"model_asst_id": "edge"}), model_id="host").status_code == status.HTTP_403_FORBIDDEN
    assert copy(_req("post", superuser), model_id="host").status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
def test_model_association_create_src_missing(superuser, monkeypatch):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_info", lambda mid: {})
    response = ModelViewSet.as_view({"post": "model_association_create"})(
        _req("post", superuser, data={"src_model_id": "a", "dst_model_id": "b", "asst_id": "c"})
    )
    assert response.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.django_db
def test_model_association_create_ok(superuser, monkeypatch):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_info", lambda mid: {"model_id": mid, "group": [1], "_id": mid})
    monkeypatch.setattr(f"{VIEWS}.ModelManage.model_association_create", lambda **k: {"_id": 100})
    response = ModelViewSet.as_view({"post": "model_association_create"})(
        _req("post", superuser, data={"src_model_id": "a", "dst_model_id": "b", "asst_id": "c"})
    )
    assert _body(response)["data"]["_id"] == 100


# --------------------------------------------------------------------------
# model_association_delete / batch_delete
# --------------------------------------------------------------------------


@pytest.mark.django_db
def test_model_association_delete_not_found(superuser, monkeypatch):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.model_association_info_search", lambda aid: {})
    response = ModelViewSet.as_view({"delete": "model_association_delete"})(_req("delete", superuser), model_asst_id="a_b_c")
    assert response.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.django_db
def test_model_association_delete_ok(superuser, monkeypatch):
    monkeypatch.setattr(
        f"{VIEWS}.ModelManage.model_association_info_search",
        lambda aid: {"_id": 1, "src_model_id": "a", "dst_model_id": "b"},
    )
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_info", lambda mid: {"model_id": mid, "group": [1], "_id": mid})
    monkeypatch.setattr(f"{VIEWS}.ModelManage.model_association_delete", lambda _id: None)
    response = ModelViewSet.as_view({"delete": "model_association_delete"})(_req("delete", superuser), model_asst_id="a_b_c")
    assert response.status_code == status.HTTP_200_OK


@pytest.mark.django_db
def test_model_association_batch_delete_empty(superuser):
    response = ModelViewSet.as_view({"post": "model_association_batch_delete"})(_req("post", superuser, data={"model_asst_ids": []}))
    assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
def test_model_association_batch_delete_too_many(superuser):
    response = ModelViewSet.as_view({"post": "model_association_batch_delete"})(
        _req("post", superuser, data={"model_asst_ids": [f"a{i}" for i in range(201)]})
    )
    assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
def test_model_association_batch_delete_mixed(superuser, monkeypatch):
    monkeypatch.setattr(
        f"{VIEWS}.ModelManage.model_association_info_search",
        lambda aid: {"_id": 1, "src_model_id": "a", "dst_model_id": "b"},
    )
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_info", lambda mid: {"model_id": mid, "group": [1], "_id": mid})
    monkeypatch.setattr(f"{VIEWS}.ModelManage.model_association_delete", lambda _id: None)
    response = ModelViewSet.as_view({"post": "model_association_batch_delete"})(_req("post", superuser, data={"model_asst_ids": ["a_b_c", "", 123]}))
    data = _body(response)["data"]
    assert data["success_count"] == 1
    assert data["failed_count"] == 2


# --------------------------------------------------------------------------
# model_association_list
# --------------------------------------------------------------------------


@pytest.mark.django_db
def test_model_association_list_ok(superuser, monkeypatch):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_info", lambda mid: {"model_id": mid, "group": [1]})
    monkeypatch.setattr(
        f"{VIEWS}.ModelManage.model_association_search",
        lambda mid, **kwargs: [{"_id": 1}],
    )
    response = ModelViewSet.as_view({"get": "model_association_list"})(_req("get", superuser), model_id="host")
    assert _body(response)["data"][0]["_id"] == 1


# --------------------------------------------------------------------------
# model_auto_association_rules（GET / POST）
# --------------------------------------------------------------------------


@pytest.mark.django_db
def test_auto_association_rules_get(superuser, monkeypatch):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_info", lambda mid: {"model_id": mid, "group": [1]})
    monkeypatch.setattr(f"{VIEWS}.ModelManage.get_model_auto_relation_rules", lambda mid: [{"rule_id": "r1"}])
    response = ModelViewSet.as_view({"get": "model_auto_association_rules"})(_req("get", superuser), model_id="host")
    assert _body(response)["data"][0]["rule_id"] == "r1"


@pytest.mark.django_db
def test_auto_association_rules_post_missing_asst(superuser, monkeypatch):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_info", lambda mid: {"model_id": mid, "group": [1]})
    response = ModelViewSet.as_view({"post": "model_auto_association_rules"})(_req("post", superuser, data={}), model_id="host")
    assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
def test_auto_association_rules_post_ok(superuser, monkeypatch):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_info", lambda mid: {"model_id": mid, "group": [1]})
    monkeypatch.setattr(f"{VIEWS}.ModelManage.save_model_auto_relation_rule", lambda *a, **k: {"rule_id": "r2"})
    response = ModelViewSet.as_view({"post": "model_auto_association_rules"})(
        _req("post", superuser, data={"model_asst_id": "a_b_c"}), model_id="host"
    )
    assert _body(response)["data"]["rule_id"] == "r2"


@pytest.mark.django_db
def test_auto_association_rule_detail_put(superuser, monkeypatch):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_info", lambda mid: {"model_id": mid, "group": [1]})
    monkeypatch.setattr(f"{VIEWS}.ModelManage.update_model_auto_relation_rule", lambda *a, **k: {"ok": True})
    response = ModelViewSet.as_view({"put": "model_auto_association_rule_detail"})(
        _req("put", superuser, data={}), model_id="host", model_asst_id="a", rule_id="r1"
    )
    assert response.status_code == status.HTTP_200_OK


@pytest.mark.django_db
def test_auto_association_rule_detail_delete(superuser, monkeypatch):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_info", lambda mid: {"model_id": mid, "group": [1]})
    monkeypatch.setattr(f"{VIEWS}.ModelManage.delete_model_auto_relation_rule", lambda *a, **k: None)
    response = ModelViewSet.as_view({"delete": "model_auto_association_rule_detail"})(
        _req("delete", superuser), model_id="host", model_asst_id="a", rule_id="r1"
    )
    assert _body(response)["data"] is True


@pytest.mark.django_db
def test_auto_association_rule_detail_error(superuser, monkeypatch):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_info", lambda mid: {"model_id": mid, "group": [1]})

    def _raise(*a, **k):
        raise BaseAppException("规则冲突")

    monkeypatch.setattr(f"{VIEWS}.ModelManage.update_model_auto_relation_rule", _raise)
    response = ModelViewSet.as_view({"put": "model_auto_association_rule_detail"})(
        _req("put", superuser, data={}), model_id="host", model_asst_id="a", rule_id="r1"
    )
    assert response.status_code == status.HTTP_400_BAD_REQUEST


# --------------------------------------------------------------------------
# model_attr_create / update / delete / list
# --------------------------------------------------------------------------


@pytest.mark.django_db
def test_model_attr_create_ok(superuser, monkeypatch):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_info", lambda mid: {"model_id": mid, "group": [1]})
    monkeypatch.setattr(f"{VIEWS}.ModelManage.create_model_attr", lambda *a, **k: {"attr_id": "ip"})
    FieldGroup.objects.create(model_id="host", group_name="网络", order=1, created_by="admin", attr_orders=[])
    response = ModelViewSet.as_view({"post": "model_attr_create"})(
        _req("post", superuser, data={"attr_id": "ip", "attr_group": "网络"}), model_id="host"
    )
    assert _body(response)["data"]["attr_id"] == "ip"
    fg = FieldGroup.objects.get(model_id="host", group_name="网络")
    assert "ip" in fg.attr_orders


@pytest.mark.integration
@pytest.mark.django_db
def test_model_attr_update_enum(api_client, superuser, monkeypatch, fake_graph):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_info", lambda mid: {"model_id": mid, "group": [1]})
    called = {}
    monkeypatch.setattr(f"{VIEWS}.ModelManage.update_model_attr", lambda *a, **k: called.setdefault("definition", {"attr_id": "status"}))
    pages = iter([([{"_id": 1, "status": "1"}], 1), ([], 0)])
    graph = fake_graph("apps.cmdb.services.model", query_entity=lambda *_args, **_kwargs: next(pages))
    api_client.force_authenticate(user=superuser)

    response = api_client.put(
        "/api/v1/cmdb/api/model/host/attr_update/",
        {"attr_id": "status", "attr_type": "enum", "option": [{"id": "1", "name": "运行"}]},
        format="json",
    )
    assert response.status_code == status.HTTP_200_OK
    assert called["definition"] == {"attr_id": "status"}
    assert any(name == "batch_update_node_property_values" for name, _args, _kwargs in graph.calls)


@pytest.mark.integration
@pytest.mark.django_db
def test_model_attr_update_enum_propagates_display_refresh_failure(api_client, superuser, monkeypatch, fake_graph):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_info", lambda mid: {"model_id": mid, "group": [1]})
    monkeypatch.setattr(f"{VIEWS}.ModelManage.update_model_attr", lambda *a, **k: {"attr_id": "status"})

    def _raise(*_args, **_kwargs):
        raise RuntimeError("graph unavailable")

    pages = iter([([{"_id": 1, "status": "1"}], 1), ([], 0)])
    fake_graph(
        "apps.cmdb.services.model",
        query_entity=lambda *_args, **_kwargs: next(pages),
        batch_update_node_property_values=_raise,
    )

    api_client.force_authenticate(user=superuser)
    response = api_client.put(
        "/api/v1/cmdb/api/model/host/attr_update/",
        {"attr_id": "status", "attr_type": "enum", "option": [{"id": "1", "name": "运行"}]},
        format="json",
    )

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert response.json()["message"] == "枚举属性已更新，但实例展示字段刷新失败，请重试保存"


@pytest.mark.django_db
def test_model_attr_update_file_triggers_rebuild(superuser, monkeypatch):
    # 修改附件/图片字段时，应回填实例的文件名词干 _display
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_info", lambda mid: {"model_id": mid, "group": [1]})
    monkeypatch.setattr(f"{VIEWS}.ModelManage.update_model_attr", lambda *a, **k: {"attr_id": "doc"})
    monkeypatch.setattr(f"{VIEWS}.is_file_attr_type", lambda t: t in {"attachment", "image"})
    called = {}
    monkeypatch.setattr(
        f"{VIEWS}.ModelManage.rebuild_file_instances_display",
        lambda mid, aid: called.setdefault("hit", (mid, aid)),
    )
    response = ModelViewSet.as_view({"put": "model_attr_update"})(
        _req("put", superuser, data={"attr_id": "doc", "attr_type": "attachment"}), model_id="host"
    )
    assert response.status_code == status.HTTP_200_OK
    assert called.get("hit") == ("host", "doc")


@pytest.mark.django_db
def test_model_attr_delete_ok(superuser, monkeypatch):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_info", lambda mid: {"model_id": mid, "group": [1]})
    monkeypatch.setattr(f"{VIEWS}.ModelManage.delete_model_attr", lambda *a, **k: {"deleted": True})
    FieldGroup.objects.create(model_id="host", group_name="网络", order=1, created_by="admin", attr_orders=["ip"])
    response = ModelViewSet.as_view({"delete": "model_attr_delete"})(_req("delete", superuser), model_id="host", attr_id="ip")
    assert response.status_code == status.HTTP_200_OK
    fg = FieldGroup.objects.get(model_id="host", group_name="网络")
    assert "ip" not in fg.attr_orders


@pytest.mark.django_db
def test_model_attr_list(superuser, monkeypatch):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_info", lambda mid: {"model_id": mid, "group": [1]})
    monkeypatch.setattr(
        f"{VIEWS}.ModelManage.search_model_attr",
        lambda mid, locale, model_info=None: [{"attr_id": "ip"}, {"attr_id": "x", "is_display_field": True}],
    )
    response = ModelViewSet.as_view({"get": "model_attr_list"})(_req("get", superuser), model_id="host")
    data = _body(response)["data"]
    assert [a["attr_id"] for a in data] == ["ip"]  # display 字段被过滤


def _visible_model(model_id: str) -> dict:
    return {"model_id": model_id, "group": [1], "is_visible": True}


@pytest.mark.django_db
def test_model_attr_list_batch_dedupes_and_filters(superuser, monkeypatch):
    queried = {}

    def search(model_ids):
        queried["ids"] = list(model_ids)
        return {model_id: _visible_model(model_id) for model_id in model_ids}

    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_models_by_ids", search)
    monkeypatch.setattr(
        f"{VIEWS}.ModelManage.search_model_attr",
        lambda mid, locale, model_info=None: [
            {"attr_id": f"{mid}-ip"},
            {"attr_id": "show", "is_display_field": True},
        ],
    )
    response = ModelViewSet.as_view({"post": "model_attr_list_batch"})(
        _req("post", superuser, data={"model_ids": ["host", "mysql", "host"]}),
    )
    assert response.status_code == status.HTTP_200_OK
    data = _body(response)["data"]["attrs"]
    assert queried["ids"] == ["host", "mysql"]
    assert [item["attr_id"] for item in data["host"]] == ["host-ip"]
    assert [item["attr_id"] for item in data["mysql"]] == ["mysql-ip"]


@pytest.mark.django_db
def test_model_attr_list_batch_rejects_empty_and_over_limit(superuser):
    view = ModelViewSet.as_view({"post": "model_attr_list_batch"})
    empty = view(_req("post", superuser, data={"model_ids": []}))
    assert empty.status_code == status.HTTP_400_BAD_REQUEST
    too_many = view(_req("post", superuser, data={"model_ids": [f"m{i}" for i in range(51)]}))
    assert too_many.status_code == status.HTTP_400_BAD_REQUEST
    invalid = view(_req("post", superuser, data={"model_ids": ["ok", 1]}))
    assert invalid.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
def test_model_attr_list_batch_missing_model_returns_404(superuser, monkeypatch):
    monkeypatch.setattr(
        f"{VIEWS}.ModelManage.search_models_by_ids",
        lambda model_ids: {"host": _visible_model("host")},
    )
    called = {"attr": 0}

    def attrs(*args, **kwargs):
        called["attr"] += 1
        return []

    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_attr", attrs)
    response = ModelViewSet.as_view({"post": "model_attr_list_batch"})(
        _req("post", superuser, data={"model_ids": ["host", "missing"]}),
    )
    assert response.status_code == status.HTTP_404_NOT_FOUND
    assert called["attr"] == 0


@pytest.mark.django_db
def test_model_attr_list_batch_forbidden_returns_no_attrs(superuser, monkeypatch):
    monkeypatch.setattr(
        f"{VIEWS}.ModelManage.search_models_by_ids",
        lambda model_ids: {model_id: _visible_model(model_id) for model_id in model_ids},
    )
    monkeypatch.setattr(f"{VIEWS}.CmdbRulesFormatUtil.has_object_permission", lambda **k: k["model_id"] != "secret")
    called = {"attr": 0}

    def attrs(*args, **kwargs):
        called["attr"] += 1
        return [{"attr_id": "ip"}]

    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_attr", attrs)
    response = ModelViewSet.as_view({"post": "model_attr_list_batch"})(
        _req("post", superuser, data={"model_ids": ["host", "secret"]}),
    )
    assert response.status_code == status.HTTP_403_FORBIDDEN
    assert called["attr"] == 0


# --------------------------------------------------------------------------
# unique_rules
# --------------------------------------------------------------------------


@pytest.mark.django_db
def test_unique_rules_get(superuser, monkeypatch):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.get_model_unique_rules", lambda mid, rid: [{"rule_id": "u1"}])
    response = ModelViewSet.as_view({"get": "model_unique_rules"})(_req("get", superuser), model_id="host")
    assert _body(response)["data"][0]["rule_id"] == "u1"


@pytest.mark.django_db
def test_unique_rules_post(superuser, monkeypatch):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.create_model_unique_rule", lambda *a, **k: {"rule_id": "u2"})
    response = ModelViewSet.as_view({"post": "model_unique_rules"})(_req("post", superuser, data={"attrs": []}), model_id="host")
    assert _body(response)["data"]["rule_id"] == "u2"


@pytest.mark.django_db
def test_unique_rule_detail_put(superuser, monkeypatch):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.update_model_unique_rule", lambda *a, **k: {"ok": True})
    response = ModelViewSet.as_view({"put": "model_unique_rule_detail"})(_req("put", superuser, data={}), model_id="host", rule_id="u1")
    assert response.status_code == status.HTTP_200_OK


@pytest.mark.django_db
def test_unique_rule_detail_delete(superuser, monkeypatch):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.delete_model_unique_rule", lambda *a, **k: {"ok": True})
    response = ModelViewSet.as_view({"delete": "model_unique_rule_detail"})(_req("delete", superuser), model_id="host", rule_id="u1")
    assert response.status_code == status.HTTP_200_OK


# --------------------------------------------------------------------------
# model_copy
# --------------------------------------------------------------------------


@pytest.mark.django_db
def test_model_copy_validations(superuser, monkeypatch):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_info", lambda mid: {"model_id": mid, "group": [1]})
    view = ModelViewSet.as_view({"post": "model_copy"})
    # 缺 new_model_id
    r1 = view(_req("post", superuser, data={}), model_id="host")
    assert r1.status_code == status.HTTP_400_BAD_REQUEST
    # 非法 new_model_id
    r2 = view(_req("post", superuser, data={"new_model_id": "1bad!"}), model_id="host")
    assert r2.status_code == status.HTTP_400_BAD_REQUEST
    # 缺 new_model_name
    r3 = view(_req("post", superuser, data={"new_model_id": "host2"}), model_id="host")
    assert r3.status_code == status.HTTP_400_BAD_REQUEST
    # 未选复制方式
    r4 = view(_req("post", superuser, data={"new_model_id": "host2", "new_model_name": "主机2"}), model_id="host")
    assert r4.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
def test_model_copy_ok(superuser, monkeypatch):
    monkeypatch.setattr(f"{VIEWS}.ModelManage.search_model_info", lambda mid: {"model_id": mid, "group": [1]})
    monkeypatch.setattr(f"{VIEWS}.ModelManage.copy_model", lambda **k: {"model_id": k["new_model_id"]})
    response = ModelViewSet.as_view({"post": "model_copy"})(
        _req("post", superuser, data={"new_model_id": "host2", "new_model_name": "主机2", "copy_attributes": True}),
        model_id="host",
    )
    assert _body(response)["data"]["model_id"] == "host2"


# --------------------------------------------------------------------------
# model_association_type / export / import
# --------------------------------------------------------------------------


@pytest.mark.django_db
def test_model_association_type(superuser):
    response = ModelViewSet.as_view({"get": "model_association_type"})(_req("get", superuser))
    assert response.status_code == status.HTTP_200_OK
    assert isinstance(_body(response)["data"], list)


@pytest.mark.django_db
def test_export_model_config(superuser, monkeypatch):
    captured = {}

    def fake_export(language=None, model_ids=None):
        captured["language"] = language
        captured["model_ids"] = model_ids
        return io.BytesIO(b"xlsxdata")

    monkeypatch.setattr(f"{VIEWS}.ModelManage.export_model_config", fake_export)
    response = ModelViewSet.as_view({"post": "export_model_config"})(_req("post", superuser, data={"model_ids": ["host", "sw"]}))
    assert response.status_code == status.HTTP_200_OK
    assert response["Content-Disposition"].startswith("attachment")
    assert captured["model_ids"] == ["host", "sw"]


@pytest.mark.django_db
def test_export_model_config_no_ids(superuser, monkeypatch):
    captured = {}

    def fake_export(language=None, model_ids=None):
        captured["model_ids"] = model_ids
        return io.BytesIO(b"xlsxdata")

    monkeypatch.setattr(f"{VIEWS}.ModelManage.export_model_config", fake_export)
    monkeypatch.setattr(
        f"{VIEWS}.ModelManage.search_model",
        lambda language=None, permissions_map=None, **kwargs: [{"model_id": "host", "group": [1]}, {"model_id": "sw", "group": [1]}],
    )
    response = ModelViewSet.as_view({"post": "export_model_config"})(_req("post", superuser, data={}))
    assert response.status_code == status.HTTP_200_OK
    assert captured["model_ids"] == ["host", "sw"]


@pytest.mark.django_db
def test_import_model_config_no_file(superuser):
    response = ModelViewSet.as_view({"post": "import_model_config"})(_req("post", superuser, files={}))
    assert _body(response)["result"] is False


@pytest.mark.django_db
def test_import_model_config_bad_ext(superuser):
    from django.core.files.uploadedfile import SimpleUploadedFile

    f = SimpleUploadedFile("a.txt", b"x")
    response = ModelViewSet.as_view({"post": "import_model_config"})(_req("post", superuser, files={"file": f}))
    assert _body(response)["result"] is False


@pytest.mark.django_db
def test_import_model_config_ok(superuser, monkeypatch):
    from io import BytesIO

    from django.core.files.uploadedfile import SimpleUploadedFile
    from openpyxl import Workbook

    monkeypatch.setattr(f"{VIEWS}.ModelManage.import_model_config", lambda file: None)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "models"
    sheet.append(["模型ID", "模型名称"])
    sheet.append(["model_id", "model_name"])
    sheet.append(["host", "主机"])
    buffer = BytesIO()
    workbook.save(buffer)
    f = SimpleUploadedFile("a.xlsx", buffer.getvalue())
    response = ModelViewSet.as_view({"post": "import_model_config"})(_req("post", superuser, files={"file": f}))
    assert response.status_code == status.HTTP_200_OK
