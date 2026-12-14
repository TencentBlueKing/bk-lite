"""CMDB 公共字段库服务覆盖测试。

复制式语义：库 CRUD + 字段定义校验 + apply_library_to_model 的选中/冲突/失败分类与分组排序。
apply 编排逻辑通过桩 create_model_attr / search_model_info 隔离测试，深度字段校验由模型测试覆盖。
"""

import json

import pytest

from apps.cmdb.models import FieldGroup
from apps.cmdb.models.public_field_library import PublicFieldLibrary
from apps.cmdb.services import public_field_library as svc
from apps.core.exceptions.base_app_exception import BaseAppException


def _attr(attr_id="owner", attr_name="负责人", attr_type="str", **extra):
    base = {"attr_id": attr_id, "attr_name": attr_name, "attr_type": attr_type, "attr_group": "default"}
    base.update(extra)
    return base


def _make(library_id="pfl_1", team=None, attrs=None):
    return PublicFieldLibrary.objects.create(
        library_id=library_id,
        name="公共字段",
        team=team or [1],
        attrs=attrs if attrs is not None else [_attr()],
        created_by="admin",
        updated_by="admin",
    )


@pytest.fixture
def patch_model(monkeypatch):
    """桩 search_model_info / parse_attrs / create_model_attr，记录创建调用。"""
    state = {"created": [], "raise_on": {}, "model_attrs": [_attr("inst_name", "实例名"), _attr("organization", "所属组织", "organization")]}

    monkeypatch.setattr(
        "apps.cmdb.services.model.ModelManage.parse_attrs",
        lambda raw: json.loads(raw) if isinstance(raw, str) else (raw or []),
    )
    monkeypatch.setattr(
        "apps.cmdb.services.model.ModelManage.search_model_info",
        lambda model_id: {"model_id": model_id, "model_name": "测试模型", "attrs": json.dumps(state["model_attrs"])},
    )

    def _create(model_id, attr_info, username="admin"):
        attr_id = attr_info["attr_id"]
        if attr_id in state["raise_on"]:
            raise BaseAppException(state["raise_on"][attr_id])
        state["created"].append(dict(attr_info))
        return attr_info

    monkeypatch.setattr("apps.cmdb.services.model.ModelManage.create_model_attr", _create)
    return state


# --------------------------------------------------------------------------
# _validate_attrs
# --------------------------------------------------------------------------


def test_validate_attrs_not_list():
    with pytest.raises(BaseAppException):
        svc._validate_attrs("x")


def test_validate_attrs_bad_item():
    with pytest.raises(BaseAppException):
        svc._validate_attrs(["x"])


def test_validate_attrs_invalid_id():
    with pytest.raises(BaseAppException):
        svc._validate_attrs([_attr(attr_id="1bad")])


def test_validate_attrs_forbidden_organization():
    with pytest.raises(BaseAppException):
        svc._validate_attrs([_attr(attr_id="organization")])


def test_validate_attrs_forbidden_inst_name():
    with pytest.raises(BaseAppException):
        svc._validate_attrs([_attr(attr_id="inst_name")])


def test_validate_attrs_dup_id():
    with pytest.raises(BaseAppException):
        svc._validate_attrs([_attr("owner"), _attr("owner")])


def test_validate_attrs_missing_name():
    with pytest.raises(BaseAppException):
        svc._validate_attrs([_attr(attr_name="")])


def test_validate_attrs_bad_type():
    with pytest.raises(BaseAppException):
        svc._validate_attrs([_attr(attr_type="unknown")])


def test_validate_attrs_ok():
    svc._validate_attrs([_attr("owner"), _attr("env", "环境", "enum")])


def test_generate_library_id():
    assert svc._generate_library_id().startswith("pfl_")


# --------------------------------------------------------------------------
# CRUD
# --------------------------------------------------------------------------


@pytest.mark.django_db
def test_create_library_ok():
    result = svc.create_library({"name": "公共字段", "team": [1], "attrs": [_attr()]}, "admin")
    assert result["library_id"].startswith("pfl_")
    assert result["attrs"][0]["attr_id"] == "owner"


@pytest.mark.django_db
def test_create_library_empty_name():
    with pytest.raises(BaseAppException):
        svc.create_library({"name": "  "}, "admin")


@pytest.mark.django_db
def test_create_library_bad_team():
    with pytest.raises(BaseAppException):
        svc.create_library({"name": "x", "team": "no"}, "admin")


@pytest.mark.django_db
def test_update_library_ok():
    _make()
    result = svc.update_library("pfl_1", {"name": "新名", "attrs": [_attr("env", "环境", "str")]}, "admin")
    assert result["name"] == "新名"
    assert result["attrs"][0]["attr_id"] == "env"


@pytest.mark.django_db
def test_update_library_not_found():
    with pytest.raises(BaseAppException):
        svc.update_library("missing", {"name": "x"}, "admin")


@pytest.mark.django_db
def test_delete_library_ok():
    _make()
    svc.delete_library("pfl_1", "admin")
    assert not PublicFieldLibrary.objects.filter(library_id="pfl_1").exists()


@pytest.mark.django_db
def test_delete_library_not_found():
    with pytest.raises(BaseAppException):
        svc.delete_library("missing", "admin")


@pytest.mark.django_db
def test_list_libraries_editable():
    _make(library_id="pfl_a", team=[1])
    _make(library_id="pfl_b", team=[2])
    _make(library_id="pfl_global", team=[])
    items = {lib["library_id"]: lib for lib in svc.list_libraries(team=[1])}
    assert items["pfl_a"]["editable"] is True
    assert items["pfl_b"]["editable"] is False
    assert items["pfl_global"]["editable"] is True


# --------------------------------------------------------------------------
# apply_library_to_model
# --------------------------------------------------------------------------


@pytest.mark.django_db
def test_apply_library_not_found(patch_model):
    with pytest.raises(BaseAppException):
        svc.apply_library_to_model("host", "missing", None, "admin")


@pytest.mark.django_db
def test_apply_model_not_present(monkeypatch, patch_model):
    _make()
    monkeypatch.setattr("apps.cmdb.services.model.ModelManage.search_model_info", lambda model_id: None)
    with pytest.raises(BaseAppException):
        svc.apply_library_to_model("host", "pfl_1", None, "admin")


@pytest.mark.django_db
def test_apply_all_fields(patch_model):
    _make(attrs=[_attr("owner"), _attr("env", "环境", "str")])
    FieldGroup.objects.create(model_id="host", group_name="default", attr_orders=["inst_name"])
    result = svc.apply_library_to_model("host", "pfl_1", None, "admin")
    assert {a["attr_id"] for a in result["applied"]} == {"owner", "env"}
    assert not result["skipped"] and not result["failed"]
    # 复制后字段强制为非内置
    assert all(c["is_pre"] is False for c in patch_model["created"])
    # 分组排序追加
    fg = FieldGroup.objects.get(model_id="host", group_name="default")
    assert "owner" in fg.attr_orders and "env" in fg.attr_orders


@pytest.mark.django_db
def test_apply_conflict_skipped(patch_model):
    patch_model["model_attrs"].append(_attr("owner"))
    _make(attrs=[_attr("owner"), _attr("env", "环境", "str")])
    result = svc.apply_library_to_model("host", "pfl_1", None, "admin")
    assert {a["attr_id"] for a in result["applied"]} == {"env"}
    assert {s["attr_id"] for s in result["skipped"]} == {"owner"}


@pytest.mark.django_db
def test_apply_selection_and_not_found(patch_model):
    _make(attrs=[_attr("owner"), _attr("env", "环境", "str")])
    result = svc.apply_library_to_model("host", "pfl_1", ["owner", "ghost"], "admin")
    assert {a["attr_id"] for a in result["applied"]} == {"owner"}
    assert {f["attr_id"] for f in result["failed"]} == {"ghost"}


@pytest.mark.django_db
def test_apply_create_failure_reported(patch_model):
    patch_model["raise_on"]["env"] = "字段类型非法"
    _make(attrs=[_attr("owner"), _attr("env", "环境", "str")])
    result = svc.apply_library_to_model("host", "pfl_1", None, "admin")
    assert {a["attr_id"] for a in result["applied"]} == {"owner"}
    assert {f["attr_id"] for f in result["failed"]} == {"env"}


@pytest.mark.django_db
def test_apply_attr_group_fallback(patch_model):
    _make(attrs=[_attr("owner", attr_group="nonexistent")])
    FieldGroup.objects.create(model_id="host", group_name="default", attr_orders=[])
    result = svc.apply_library_to_model("host", "pfl_1", None, "admin")
    assert result["applied"][0]["attr_id"] == "owner"
    assert patch_model["created"][0]["attr_group"] == "default"
