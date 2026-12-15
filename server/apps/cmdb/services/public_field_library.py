# -- coding: utf-8 --
# @File: public_field_library.py
from typing import Any

from django.db import transaction
from nanoid import generate

from apps.cmdb.constants.constants import ATTR_TYPE_MAP
from apps.cmdb.models import FieldGroup
from apps.cmdb.models.public_field_library import PublicFieldLibrary
from apps.cmdb.services.model import PROTECTED_MODEL_ATTR_IDS, ModelManage
from apps.cmdb.validators import IdentifierValidator
from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.logger import cmdb_logger as logger

PUBLIC_FIELD_LIBRARY_MANAGER: Any = getattr(PublicFieldLibrary, "objects")

# 库字段定义不允许使用的 attr_id：系统受保护字段 + 模型默认自带的实例名
FORBIDDEN_LIBRARY_ATTR_IDS = frozenset(PROTECTED_MODEL_ATTR_IDS | {"inst_name"})
DEFAULT_ATTR_GROUP = "default"


def _generate_library_id() -> str:
    return f"pfl_{generate(size=12)}"


def _validate_attrs(attrs: list) -> None:
    if not isinstance(attrs, list):
        raise BaseAppException("attrs 必须是数组")
    seen_ids = set()
    for idx, attr in enumerate(attrs):
        if not isinstance(attr, dict):
            raise BaseAppException(f"attrs[{idx}] 必须是对象")
        attr_id = attr.get("attr_id")
        if not IdentifierValidator.is_valid(attr_id):
            raise BaseAppException(f"attrs[{idx}].attr_id {IdentifierValidator.get_error_message('属性ID')}")
        if attr_id in FORBIDDEN_LIBRARY_ATTR_IDS:
            raise BaseAppException(f"attrs[{idx}].attr_id {attr_id} 为系统字段，不允许加入公共字段库")
        if attr_id in seen_ids:
            raise BaseAppException(f"attrs 中存在重复的 attr_id: {attr_id}")
        seen_ids.add(attr_id)
        attr_name = attr.get("attr_name")
        if not attr_name or not isinstance(attr_name, str):
            raise BaseAppException(f"attrs[{idx}].attr_name 必须是非空字符串")
        attr_type = attr.get("attr_type")
        if attr_type not in ATTR_TYPE_MAP:
            raise BaseAppException(f"attrs[{idx}].attr_type 非法: {attr_type}")


def _serialize(library: PublicFieldLibrary) -> dict:
    return {
        "library_id": library.library_id,
        "name": library.name,
        "team": library.team,
        "attrs": library.attrs,
        "created_at": library.created_at.isoformat() if library.created_at else None,
        "updated_at": library.updated_at.isoformat() if library.updated_at else None,
        "created_by": library.created_by,
        "updated_by": library.updated_by,
    }


def create_library(payload: dict, operator: str) -> dict:
    name = (payload.get("name") or "").strip()
    if not name:
        raise BaseAppException("公共字段库名称不能为空")

    team = payload.get("team", [])
    if not isinstance(team, list):
        raise BaseAppException("team 必须是数组")

    attrs = payload.get("attrs", [])
    _validate_attrs(attrs)

    library = PUBLIC_FIELD_LIBRARY_MANAGER.create(
        library_id=_generate_library_id(),
        name=name,
        team=team,
        attrs=attrs,
        created_by=operator,
        updated_by=operator,
    )
    logger.info(f"[PublicFieldLibrary] created library_id={library.library_id}, name={name}, operator={operator}")
    return _serialize(library)


def update_library(library_id: str, payload: dict, operator: str, *, authorize=None) -> dict:
    with transaction.atomic():
        library = PUBLIC_FIELD_LIBRARY_MANAGER.select_for_update().filter(library_id=library_id).first()
        if not library:
            raise BaseAppException("公共字段库不存在")
        if authorize:
            authorize(library)

        update_fields = ["updated_at", "updated_by"]
        library.updated_by = operator

        if "name" in payload:
            name = (payload["name"] or "").strip()
            if not name:
                raise BaseAppException("公共字段库名称不能为空")
            library.name = name
            update_fields.append("name")

        if "team" in payload:
            team = payload["team"]
            if not isinstance(team, list):
                raise BaseAppException("team 必须是数组")
            library.team = team
            update_fields.append("team")

        if "attrs" in payload:
            attrs = payload["attrs"]
            _validate_attrs(attrs)
            library.attrs = attrs
            update_fields.append("attrs")

        library.save(update_fields=update_fields)

    logger.info(f"[PublicFieldLibrary] updated library_id={library_id}, fields={update_fields}, operator={operator}")
    return _serialize(library)


def delete_library(library_id: str, operator: str, *, authorize=None) -> None:
    with transaction.atomic():
        library = PUBLIC_FIELD_LIBRARY_MANAGER.select_for_update().filter(library_id=library_id).first()
        if not library:
            raise BaseAppException("公共字段库不存在")
        if authorize:
            authorize(library)
        library.delete()
    logger.info(f"[PublicFieldLibrary] deleted library_id={library_id}, operator={operator}")


def get_library_or_raise(library_id: str) -> PublicFieldLibrary:
    library = PUBLIC_FIELD_LIBRARY_MANAGER.filter(library_id=library_id).first()
    if not library:
        raise BaseAppException("公共字段库不存在")
    return library


def list_libraries(team: list | None = None) -> list[dict]:
    queryset = PUBLIC_FIELD_LIBRARY_MANAGER.all().order_by("-created_at")
    libraries = []
    for lib in queryset:
        editable = True
        if team is not None:
            lib_team_set = {str(t) for t in lib.team}
            user_team_set = {str(t) for t in team}
            editable = bool(lib_team_set & user_team_set) if lib_team_set else True
        item = _serialize(lib)
        item["editable"] = editable
        libraries.append(item)
    return libraries


def _append_attr_to_group(model_id: str, attr_group: str, attr_id: str) -> None:
    field_group = FieldGroup.objects.filter(model_id=model_id, group_name=attr_group).first()
    if not field_group:
        return
    attr_orders = field_group.attr_orders
    if attr_id not in attr_orders:
        attr_orders.append(attr_id)
        field_group.attr_orders = attr_orders
        field_group.save()


def apply_library_to_model(model_id: str, library_id: str, attr_ids: list | None, username: str) -> dict:
    """把公共字段库中选中的字段定义复制进目标模型（复制式语义）。

    冲突字段跳过不覆盖，与内置种子"只增量不覆盖"惯例一致；复制后字段归模型独立管理。
    返回 applied / skipped / failed 三类明细，供前端展示结果。
    """
    library = get_library_or_raise(library_id)
    library_attrs = library.attrs or []
    attr_map = {attr.get("attr_id"): attr for attr in library_attrs if isinstance(attr, dict)}

    if attr_ids:
        selected = []
        not_found = []
        for attr_id in attr_ids:
            if attr_id in attr_map:
                selected.append(attr_map[attr_id])
            else:
                not_found.append(attr_id)
    else:
        selected = list(library_attrs)
        not_found = []

    model_info = ModelManage.search_model_info(model_id)
    if not model_info:
        raise BaseAppException("model not present")

    existing_ids = {attr["attr_id"] for attr in ModelManage.parse_attrs(model_info.get("attrs", "[]"))}
    group_names = set(FieldGroup.objects.filter(model_id=model_id).values_list("group_name", flat=True))

    applied, skipped, failed = [], [], []
    for attr_id in not_found:
        failed.append({"attr_id": attr_id, "reason": "公共字段库中不存在该字段"})

    for field in selected:
        attr_id = field.get("attr_id")
        if attr_id in FORBIDDEN_LIBRARY_ATTR_IDS:
            skipped.append({"attr_id": attr_id, "reason": "系统字段，不允许添加"})
            continue
        if attr_id in existing_ids:
            skipped.append({"attr_id": attr_id, "reason": "模型已存在同名字段"})
            continue

        attr_info = dict(field)
        attr_info["is_pre"] = False
        attr_group = attr_info.get("attr_group") or DEFAULT_ATTR_GROUP
        if attr_group not in group_names:
            attr_group = DEFAULT_ATTR_GROUP
        attr_info["attr_group"] = attr_group

        try:
            ModelManage.create_model_attr(model_id, attr_info, username=username)
        except BaseAppException as e:
            failed.append({"attr_id": attr_id, "reason": str(e)})
            continue

        existing_ids.add(attr_id)
        _append_attr_to_group(model_id, attr_group, attr_id)
        applied.append({"attr_id": attr_id, "attr_name": attr_info.get("attr_name", "")})

    logger.info(
        f"[PublicFieldLibrary] apply library_id={library_id} model_id={model_id} operator={username} "
        f"applied={len(applied)} skipped={len(skipped)} failed={len(failed)}"
    )
    return {"applied": applied, "skipped": skipped, "failed": failed}
