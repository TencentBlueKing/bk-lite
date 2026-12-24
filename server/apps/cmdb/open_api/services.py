from rest_framework.exceptions import ValidationError

from apps.cmdb.constants.constants import OPERATE, PERMISSION_INSTANCES, PERMISSION_MODEL, VIEW
from apps.cmdb.services.classification import ClassificationManage
from apps.cmdb.services.instance import InstanceBatchError, InstanceManage
from apps.cmdb.services.model import ModelManage
from apps.cmdb.services.model_visibility import BusinessModelVisibility
from apps.cmdb.utils.base import get_default_group_id
from apps.cmdb.utils.permission_util import CmdbRulesFormatUtil
from apps.core.exceptions.base_app_exception import BaseAppException

from .errors import CMDBOpenAPIError
from .serializers import (
    AssociationCreateSerializer,
    BatchCreateSerializer,
    BatchDeleteSerializer,
    BatchUpdateSerializer,
    InstanceListQuerySerializer,
    validate_instance_payload,
)


def _raise_open_api_batch_error(exc: InstanceBatchError):
    error_contract = {
        "validation": ("cmdb.validation.failed", 400),
        "unique_conflict": ("cmdb.instance.unique_conflict", 409),
        "not_found": ("cmdb.instance.not_found", 404),
        "incomplete": ("cmdb.instance.batch_incomplete", 500),
    }
    code, status_code = error_contract.get(exc.reason, ("cmdb.request.failed", 500))
    raise CMDBOpenAPIError(code, exc.message, status_code, exc.data) from exc


def _organization_ids(instance):
    result = set()
    for item in instance.get("organization", []) or []:
        try:
            result.add(int(item))
        except (TypeError, ValueError):
            continue
    return result


def _as_uuid_str(value) -> str:
    return str(value)


def serialize_instance(instance):
    aliases = {
        "_creator": "creator",
        "_created_at": "created_at",
        "_updated_at": "updated_at",
    }
    hidden = {"_id", "_labels", "permission", "_collect_sources"}
    payload = {aliases.get(key, key): value for key, value in instance.items() if key not in hidden}
    monitor_id = payload.get("monitor_id")
    if monitor_id in (None, ""):
        payload.pop("monitor_id", None)
    else:
        payload["monitor_id"] = str(monitor_id)
    return payload


def serialize_model_attr(attr):
    result = dict(attr)
    result["required"] = bool(attr.get("is_required", False))
    return result


class CMDBOpenAPIService:
    def __init__(self, context):
        self.context = context
        self._instance_permission_cache = {}
        self._model_visibility_cache = {}

    def _model_permissions(self, model_id=""):
        permissions = self.context.permission_map(model_id, PERMISSION_MODEL)
        default_group_id = get_default_group_id()[0]
        permissions.setdefault(
            default_group_id,
            {"permission_instances_map": {}, "inst_names": [], "__default_model": [VIEW]},
        )
        return permissions

    def list_models(self):
        self.context.require_feature("model_management-View")
        return ModelManage.search_model(
            language=self.context.user.locale,
            permissions_map=self._model_permissions(),
            include_hidden=False,
        )

    def list_classifications(self):
        visible_ids = {item["classification_id"] for item in self.list_models()}
        rows = ClassificationManage.search_model_classification(
            self.context.user.locale,
            include_hidden=False,
        )
        return [row for row in rows if row.get("classification_id") in visible_ids]

    def _visible_model(self, model_id):
        model = ModelManage.search_model_info(model_id)
        if not BusinessModelVisibility.is_visible(model):
            raise CMDBOpenAPIError("cmdb.model.not_found", "模型不存在", 404)
        if not CmdbRulesFormatUtil.has_object_permission(
            obj_type=PERMISSION_MODEL,
            operator=VIEW,
            model_id=model_id,
            permission_instances_map=self._model_permissions(model_id),
            instance=model,
            default_group_id=get_default_group_id()[0],
        ):
            raise CMDBOpenAPIError("cmdb.model.not_found", "模型不存在", 404)
        return model

    def get_model(self, model_id):
        self.context.require_feature("model_management-View")
        return self._visible_model(model_id)

    def _serialize_model_attrs(self, model_id):
        return [serialize_model_attr(attr) for attr in ModelManage.search_model_attr(model_id)]

    def get_model_attrs(self, model_id):
        self.get_model(model_id)
        return self._serialize_model_attrs(model_id)

    def _visible_model_attrs(self, model_id):
        self._visible_model(model_id)
        return self._serialize_model_attrs(model_id)

    def get_model_associations(self, model_id):
        self.get_model(model_id)
        return ModelManage.model_association_search(model_id, business_only=True)

    def _instance_permission_map(self, model_id):
        if model_id not in self._instance_permission_cache:
            self._instance_permission_cache[model_id] = self.context.permission_map(model_id, PERMISSION_INSTANCES)
        return self._instance_permission_cache[model_id]

    def _model_is_visible(self, model_id):
        if model_id not in self._model_visibility_cache:
            model = ModelManage.search_model_info(model_id)
            self._model_visibility_cache[model_id] = BusinessModelVisibility.is_visible(model)
        return self._model_visibility_cache[model_id]

    def _loaded_instance_access_error(self, model_id, instance, operator):
        if not self._model_is_visible(model_id):
            return CMDBOpenAPIError("cmdb.instance.not_found", "实例不存在", 404)
        if not instance or instance.get("model_id") != model_id or not set(self.context.org_ids) & set(_organization_ids(instance)):
            return CMDBOpenAPIError("cmdb.instance.not_found", "实例不存在", 404)
        if instance.get("_creator") == self.context.user.username:
            return None
        if CmdbRulesFormatUtil.has_object_permission(
            obj_type=PERMISSION_INSTANCES,
            operator=operator,
            model_id=model_id,
            permission_instances_map=self._instance_permission_map(model_id),
            instance=instance,
        ):
            return None
        return CMDBOpenAPIError("cmdb.permission.denied", "权限不足", 403)

    def _get_instance(self, model_id, inst_uuid, operator):
        if not self._model_is_visible(model_id):
            raise CMDBOpenAPIError("cmdb.instance.not_found", "实例不存在", 404)
        try:
            instance = InstanceManage.query_entity_by_uuid(inst_uuid)
        except BaseAppException as exc:
            message = getattr(exc, "message", str(exc))
            if "UUIDv4" in message or "inst_uuid 必须" in message:
                raise CMDBOpenAPIError("cmdb.validation.failed", message, 400) from None
            raise CMDBOpenAPIError("cmdb.instance.not_found", "实例不存在", 404) from None
        error = self._loaded_instance_access_error(model_id, instance, operator)
        if error is not None:
            raise error
        return instance

    def list_instances(self, model_id, query):
        self.context.require_feature("asset_info-View")
        attrs = self._visible_model_attrs(model_id)
        serializer = InstanceListQuerySerializer(data=query, context={"attrs": attrs})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        instances, count = InstanceManage.instance_list(
            model_id=model_id,
            params=list(data["filters"]),
            page=data["page"],
            page_size=data["page_size"],
            order=data["order"],
            permission_map=self._instance_permission_map(model_id),
            creator=self.context.user.username,
        )
        return {
            "count": count,
            "page": data["page"],
            "page_size": data["page_size"],
            "items": [serialize_instance(instance) for instance in instances],
        }

    def create_instance(self, model_id, payload):
        self.context.require_feature("asset_info-Add")
        attrs = self.get_model_attrs(model_id)
        data = validate_instance_payload(
            payload,
            attrs,
            team_id=self.context.team_id,
            for_update=False,
        )
        result = InstanceManage.instance_create(
            model_id,
            data,
            self.context.user.username,
            allowed_org_ids=[self.context.team_id],
            audit_source="OpenAPI",
        )
        return serialize_instance(result)

    def update_instance(self, model_id, inst_uuid, payload):
        self.context.require_feature("asset_info-Edit")
        self._get_instance(model_id, inst_uuid, OPERATE)
        data = validate_instance_payload(
            payload,
            self.get_model_attrs(model_id),
            team_id=self.context.team_id,
            for_update=True,
        )
        result = InstanceManage.instance_update_by_uuid(
            self.context.user_groups,
            self.context.user.roles,
            _as_uuid_str(inst_uuid),
            data,
            self.context.user.username,
            allowed_org_ids=list(self.context.org_ids),
            audit_source="OpenAPI",
        )
        return serialize_instance(result)

    def delete_instance(self, model_id, inst_uuid):
        self.context.require_feature("asset_info-Delete")
        instance = self._get_instance(model_id, inst_uuid, OPERATE)
        deleted_uuid = instance.get("inst_uuid") or _as_uuid_str(inst_uuid)
        InstanceManage.instance_batch_delete_by_uuids(
            self.context.user_groups,
            self.context.user.roles,
            [deleted_uuid],
            self.context.user.username,
            audit_source="OpenAPI",
        )
        return {"deleted": [deleted_uuid]}

    def list_instance_associations(self, model_id, inst_uuid):
        self.context.require_feature("asset_info-View")
        self._get_instance(model_id, inst_uuid, VIEW)
        result = InstanceManage.instance_association_instance_list_by_uuid(
            model_id,
            _as_uuid_str(inst_uuid),
            business_only=True,
        )
        visible_groups = []
        for group in result:
            inst_list = []
            for item in group.get("inst_list", []):
                if self._loaded_instance_access_error(item.get("model_id"), item, VIEW) is not None:
                    continue
                inst_list.append(serialize_instance(item))
            if not inst_list:
                continue
            group["inst_list"] = inst_list
            visible_groups.append(group)
        return visible_groups

    def create_instance_association(self, model_id, inst_uuid, payload):
        self.context.require_feature("asset_info-Add Associate")
        serializer = AssociationCreateSerializer(data=payload)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        target_inst_uuid = _as_uuid_str(data["target_inst_uuid"])
        src = self._get_instance(model_id, inst_uuid, OPERATE)
        self._get_instance(data["target_model_id"], target_inst_uuid, OPERATE)
        association = ModelManage.model_association_info_search(data["model_asst_id"])
        if not association or association.get("src_model_id") != model_id or association.get("dst_model_id") != data["target_model_id"]:
            raise CMDBOpenAPIError("cmdb.association.invalid_direction", "关联方向非法", 400)
        try:
            return InstanceManage.instance_association_create_by_uuid(
                src_inst_uuid=src["inst_uuid"],
                dst_inst_uuid=target_inst_uuid,
                model_asst_id=data["model_asst_id"],
                operator=self.context.user.username,
            )
        except BaseAppException as exc:
            if exc.message == "instance association repetition":
                raise CMDBOpenAPIError("cmdb.association.conflict", "关联关系已存在", 409) from exc
            raise

    def delete_instance_association(self, model_id, inst_uuid, dst_inst_uuid, model_asst_id):
        self.context.require_feature("asset_info-Delete Associate")
        association = ModelManage.model_association_info_search(model_asst_id)
        if not association or association.get("src_model_id") != model_id:
            raise CMDBOpenAPIError("cmdb.association.not_found", "关联关系不存在", 404)
        dst_model_id = association.get("dst_model_id")
        if not dst_model_id:
            raise CMDBOpenAPIError("cmdb.association.not_found", "关联关系不存在", 404)
        src = self._get_instance(model_id, inst_uuid, OPERATE)
        self._get_instance(dst_model_id, dst_inst_uuid, OPERATE)
        try:
            return InstanceManage.instance_association_delete_by_key(
                src_inst_uuid=src["inst_uuid"],
                dst_inst_uuid=_as_uuid_str(dst_inst_uuid),
                model_asst_id=model_asst_id,
                operator=self.context.user.username,
            )
        except BaseAppException as exc:
            if exc.message in {"实例关联不存在", "实例关联业务键不唯一"}:
                raise CMDBOpenAPIError("cmdb.association.not_found", "关联关系不存在", 404) from exc
            raise

    def batch_create_instances(self, model_id, payload):
        self.context.require_feature("asset_info-Add")
        serializer = BatchCreateSerializer(data=payload)
        serializer.is_valid(raise_exception=True)
        attrs = self.get_model_attrs(model_id)
        items = []
        for index, item in enumerate(serializer.validated_data["items"]):
            try:
                items.append(
                    validate_instance_payload(
                        item,
                        attrs,
                        team_id=self.context.team_id,
                        for_update=False,
                    )
                )
            except ValidationError as exc:
                raise CMDBOpenAPIError(
                    "cmdb.validation.failed",
                    "请求参数非法",
                    400,
                    {"index": index},
                ) from exc

        try:
            created = InstanceManage.instance_batch_create(
                model_id,
                items,
                self.context.user.username,
                [self.context.team_id],
                audit_source="OpenAPI",
            )
        except InstanceBatchError as exc:
            _raise_open_api_batch_error(exc)
        return {"created": [serialize_instance(item) for item in created]}

    def _ensure_batch_instances_operable(self, model_id, inst_uuids):
        model = ModelManage.search_model_info(model_id)
        if not BusinessModelVisibility.is_visible(model):
            raise CMDBOpenAPIError(
                "cmdb.instance.not_found",
                "实例不存在",
                404,
                {"inst_uuid": inst_uuids[0]},
            )
        try:
            instances = InstanceManage.query_entity_by_uuids(inst_uuids)
        except BaseAppException as exc:
            message = getattr(exc, "message", str(exc))
            if "UUIDv4" in message or "inst_uuid 必须" in message:
                raise CMDBOpenAPIError("cmdb.validation.failed", message, 400) from None
            raise CMDBOpenAPIError("cmdb.instance.not_found", "实例不存在", 404) from None
        found = {str(item.get("inst_uuid")): item for item in instances}
        for inst_uuid in inst_uuids:
            instance = found.get(inst_uuid)
            if not instance or instance.get("model_id") != model_id or not set(self.context.org_ids) & set(_organization_ids(instance)):
                raise CMDBOpenAPIError("cmdb.instance.not_found", "实例不存在", 404, {"inst_uuid": inst_uuid})
            creator_allowed = instance.get("_creator") == self.context.user.username
            if not creator_allowed and not CmdbRulesFormatUtil.has_object_permission(
                obj_type=PERMISSION_INSTANCES,
                operator=OPERATE,
                model_id=model_id,
                permission_instances_map=self._instance_permission_map(model_id),
                instance=instance,
            ):
                raise CMDBOpenAPIError("cmdb.permission.denied", "权限不足", 403, {"inst_uuid": inst_uuid})

    def batch_update_instances(self, model_id, payload):
        self.context.require_feature("asset_info-Edit")
        serializer = BatchUpdateSerializer(data=payload)
        serializer.is_valid(raise_exception=True)
        inst_uuids = list(dict.fromkeys(_as_uuid_str(value) for value in serializer.validated_data["inst_uuids"]))
        self._ensure_batch_instances_operable(model_id, inst_uuids)

        update_data = validate_instance_payload(
            serializer.validated_data["update_data"],
            self.get_model_attrs(model_id),
            team_id=self.context.team_id,
            for_update=True,
        )
        try:
            updated = InstanceManage.batch_instance_update_by_uuids(
                self.context.user_groups,
                self.context.user.roles,
                inst_uuids,
                update_data,
                self.context.user.username,
                list(self.context.org_ids),
                audit_source="OpenAPI",
            )
        except InstanceBatchError as exc:
            _raise_open_api_batch_error(exc)
        return {"updated": [serialize_instance(item) for item in updated]}

    def batch_delete_instances(self, model_id, payload):
        self.context.require_feature("asset_info-Delete")
        serializer = BatchDeleteSerializer(data=payload)
        serializer.is_valid(raise_exception=True)
        inst_uuids = list(dict.fromkeys(_as_uuid_str(value) for value in serializer.validated_data["inst_uuids"]))
        self._ensure_batch_instances_operable(model_id, inst_uuids)

        try:
            InstanceManage.instance_batch_delete_by_uuids(
                self.context.user_groups,
                self.context.user.roles,
                inst_uuids,
                self.context.user.username,
                audit_source="OpenAPI",
            )
        except InstanceBatchError as exc:
            _raise_open_api_batch_error(exc)
        return {"deleted": inst_uuids}
