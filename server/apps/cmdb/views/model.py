from rest_framework import status, viewsets
from rest_framework.decorators import action

from apps.cmdb.constants.constants import ASSOCIATION_TYPE, OPERATE, OPERATOR_MODEL, PERMISSION_MODEL, VIEW
from apps.cmdb.language.service import SettingLanguage
from apps.cmdb.model_ops.extensions import is_file_attr_type
from apps.cmdb.models import DELETE_INST, UPDATE_INST, FieldGroup
from apps.cmdb.models.change_record import MODEL_MANAGEMENT_CHANGE
from apps.cmdb.services.classification import ClassificationManage
from apps.cmdb.services.model import ModelManage
from apps.cmdb.services.model_visibility import BusinessModelVisibility
from apps.cmdb.utils.base import get_current_team_from_request, get_default_group_id
from apps.cmdb.utils.change_record import create_change_record
from apps.cmdb.utils.permission_util import CmdbRulesFormatUtil
from apps.cmdb.validators import IdentifierValidator
from apps.cmdb.views.mixins import CmdbPermissionMixin
from apps.core.decorators.api_permission import HasPermission
from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.logger import cmdb_logger as logger
from apps.core.utils.web_utils import WebUtils
from apps.module_link.monitor_catalog import CMDB_MODEL_HAS_MONITOR_OBJECT

MODEL_ATTR_LIST_BATCH_LIMIT = 50


def _monitor_syncable_model_ids(current_team: int | None) -> set[str]:
    """可联动的模型 id：监控中心有对端对象的模型 ∪ 本团队已配过映射的模型。"""
    linkable = set(CMDB_MODEL_HAS_MONITOR_OBJECT)
    try:
        from apps.module_link.services.cmdb_monitor import CmdbMonitorTaskService

        linkable |= CmdbMonitorTaskService.team_mapped_model_ids(current_team)
    except Exception:
        # 胶水模块未装 / 查表失败：退回内置目录，不因能力位查询失败而让模型列表整体报错
        logger.warning("event=cmdb_model_monitor_syncable_degraded team=%s", current_team, exc_info=True)
    return linkable


def _public_model_attrs(attrs: list) -> list:
    from apps.cmdb.services.module_ingest import filter_user_facing_attrs

    return [attr for attr in filter_user_facing_attrs(attrs) if not attr.get("is_display_field")]


class ModelViewSet(CmdbPermissionMixin, viewsets.ViewSet):
    @property
    def default_group_id(self):
        return get_default_group_id()[0]

    @staticmethod
    def model_add_permission(model_list, permission_instances_map: dict, default_group=None):
        # 默认group为default的判断 全部人都可以查看
        group_instances_map = CmdbRulesFormatUtil.format_organizations_instances_map(permission_instances_map)
        for model_info in model_list:
            model_info["permission"] = []

            groups = model_info["group"]
            # 多个实力权限都可以配置一样
            for group in groups:
                if group == default_group:
                    model_info["permission"].append(VIEW)

                if group not in group_instances_map:
                    continue
                for _permission in group_instances_map[group]["permission"]:
                    if _permission not in model_info["permission"]:
                        model_info["permission"].append(_permission)

            permission_data = group_instances_map.get(model_info["model_id"])
            if not permission_data:
                continue

            organization_permission_map = permission_data.get("organization_permission_map", {})
            for group in groups:
                for _permission in organization_permission_map.get(group, set()):
                    if _permission not in model_info["permission"]:
                        model_info["permission"].append(_permission)

        return permission_instances_map

    def organizations(self, request, instance):
        """Get user's organizations for model. Delegates to mixin."""
        return self.get_user_organizations(request, instance, "group")

    def _view_permissions(self, request, model_id, model_info):
        permissions = CmdbRulesFormatUtil.format_user_groups_permissions(request=request, model_id=model_id, permission_type=PERMISSION_MODEL)
        error = self.require_model_view_permission(
            request,
            model_info,
            default_group_id=self.default_group_id,
            error_message="抱歉！您没有此模型的权限",
            permissions_map=permissions,
        )
        return permissions, error

    def _readable_model(self, request, model_id):
        model_info = ModelManage.search_model_info(model_id)
        if not BusinessModelVisibility.is_visible(model_info):
            return None, WebUtils.response_error("模型不存在", status_code=status.HTTP_404_NOT_FOUND)
        _, error = self._view_permissions(request, model_id, model_info)
        if error:
            return None, error
        return model_info, None

    def _model_object_access(self, request, model_id, *, operator, permissions_from_record=False):
        """模型写入和复制均需直接组织交集。模型更新、删除按存储 ID 查规则，按请求 ID 核对对象。"""
        model_info = ModelManage.search_model_info(model_id)
        if not BusinessModelVisibility.is_visible(model_info):
            return None, "not_found"

        permissions = CmdbRulesFormatUtil.format_user_groups_permissions(
            request=request,
            model_id=model_info["model_id"] if permissions_from_record else model_id,
            permission_type=PERMISSION_MODEL,
        )
        if not self.organizations(request, model_info):
            return None, "outside_organization"
        if not CmdbRulesFormatUtil.has_object_permission(
            obj_type=PERMISSION_MODEL,
            operator=operator,
            model_id=model_id,
            permission_instances_map=permissions,
            instance=model_info,
            default_group_id=self.default_group_id,
        ):
            return None, "permission_denied"
        return model_info, ""

    def _writable_model(self, request, model_id, *, endpoint="", permissions_from_record=False):
        model_info, denial = self._model_object_access(request, model_id, operator=OPERATE, permissions_from_record=permissions_from_record)
        if denial == "not_found":
            return None, WebUtils.response_error(f"{endpoint}模型不存在", status_code=status.HTTP_404_NOT_FOUND)
        if denial:
            label = endpoint if endpoint and denial == "permission_denied" else "此"
            return None, WebUtils.response_error(f"抱歉！您没有{label}模型的权限", status_code=status.HTTP_403_FORBIDDEN)
        return model_info, None

    def _list_permission_map(self, request):
        permissions_map = CmdbRulesFormatUtil.format_user_groups_permissions(request, model_id="", permission_type=PERMISSION_MODEL)
        current_team = get_current_team_from_request(request)
        default_group_id = self.default_group_id
        default_group_permission = {"permission_instances_map": {}, "inst_names": []}
        if default_group_id != current_team:
            default_group_permission["__default_model"] = [VIEW]
        default_group_id_permission = permissions_map.pop(default_group_id, default_group_permission)
        permissions_map[default_group_id] = default_group_id_permission
        return permissions_map, default_group_id, default_group_id_permission, current_team

    def _viewable_models(self, request):
        permissions_map, _, _, _ = self._list_permission_map(request)
        return ModelManage.search_model(
            language=getattr(request.user, "locale", None) or "zh-Hans",
            permissions_map=permissions_map,
        )

    def _viewable_model_ids(self, request):
        return [model["model_id"] for model in self._viewable_models(request)]

    def _import_model_ids(self, raw):
        from io import BytesIO

        import pandas as pd

        sheets = pd.read_excel(BytesIO(raw), sheet_name=None, header=1)
        models = sheets.get("models")
        if models is None:
            return []
        if hasattr(models, "fillna"):
            models = models.fillna("")
        rows = models.to_dict(orient="records") if hasattr(models, "to_dict") else []
        model_ids = []
        for row in rows:
            model_id = str(row.get("model_id") or row.get("模型ID") or "").strip()
            if model_id and model_id not in model_ids:
                model_ids.append(model_id)
        return model_ids

    @HasPermission("model_management-View")
    @action(detail=False, methods=["get"], url_path="get_model_info/(?P<model_id>.+?)")
    def get_model_info(self, request, model_id: str):
        model_info = ModelManage.search_model_info(model_id)
        if not BusinessModelVisibility.is_visible(model_info):
            return WebUtils.response_error("模型不存在", status_code=status.HTTP_404_NOT_FOUND)

        permissions_map, permission_error = self._view_permissions(request, model_id=model_info["model_id"], model_info=model_info)
        if permission_error:
            return permission_error

        self.model_add_permission(
            permission_instances_map=permissions_map,
            model_list=[model_info],
            default_group=self.default_group_id,
        )

        return WebUtils.response_success(model_info)

    @HasPermission("model_management-Add Model")
    def create(self, request):
        model_id = request.data.get("model_id", "")
        if not IdentifierValidator.is_valid(model_id):
            return WebUtils.response_error(IdentifierValidator.get_error_message("模型ID"))

        result = ModelManage.create_model(request.data, username=request.user.username)
        return WebUtils.response_success(result)

    @HasPermission("model_management-View")
    def list(self, request):
        permissions_map, default_group_id, default_group_id_permission, current_team = self._list_permission_map(request)
        # 默认的组织模型 全部人都可以查看
        # TODO 默认组织的权限，默认组织应该全部都有VIEW权限，但是操作权限就需要看组织了，组织全选或者配置了组织权限的，就再补充操作权限

        raw_include = request.query_params.get("include_hidden", "").lower()
        include_hidden = raw_include in ("1", "true", "yes") and bool(getattr(request.user, "is_superuser", False))

        result = ModelManage.search_model(
            language=request.user.locale,
            permissions_map=permissions_map,
            include_hidden=include_hidden,
        )
        # 回填联动能力位：前端据此决定是否出现「同步到监控」入口与新建后的同步确认
        syncable_models = _monitor_syncable_model_ids(current_team)
        for model in result:
            model["monitor_syncable"] = model.get("model_id") in syncable_models
        # 重新把配置了的默认组织权限加上，因为默认组织权限是全部人都有查看的权限的 但是操作权限需要单独配置
        permissions_map[default_group_id]["inst_names"] = default_group_id_permission["inst_names"]
        # 补充权限
        self.model_add_permission(
            permission_instances_map=permissions_map,
            model_list=result,
            default_group=default_group_id,
        )

        return WebUtils.response_success(result)

    @action(detail=False, methods=["post"], url_path="save_layout")
    def save_layout(self, request):
        if not getattr(request.user, "is_superuser", False):
            return WebUtils.response_error(
                "permission denied",
                status_code=status.HTTP_403_FORBIDDEN,
            )
        classifications = request.data.get("classifications") or []
        models = request.data.get("models") or []
        if not isinstance(classifications, list) or not isinstance(models, list):
            return WebUtils.response_error(
                "classifications and models must be lists",
                status_code=status.HTTP_400_BAD_REQUEST,
            )
        # Snapshot prior classification state so we can revert if the
        # subsequent model write fails (graph DB has no native transaction).
        prior_classifications = ClassificationManage.snapshot_classification_layout(
            [c.get("classification_id") for c in classifications if c.get("classification_id")]
        )
        ClassificationManage.update_classification_layout(classifications)
        try:
            ModelManage.update_model_orders(models)
        except Exception:
            # Best-effort revert of classification side. Model side either
            # raised before any write or partially wrote; partial model state
            # can be safely re-applied on user retry because save is idempotent.
            ClassificationManage.update_classification_layout(prior_classifications)
            raise
        return WebUtils.response_success()

    @HasPermission("model_management-Delete Model")
    def destroy(self, request, pk: str):
        model_info, error = self._writable_model(request, pk, permissions_from_record=True)
        if error is not None:
            return error

        ModelManage.check_model_exist_association(pk)
        # 校验模型是否存在实例
        ModelManage.check_model_exist_inst(pk)
        # 执行删除
        model_info = ModelManage.search_model_info(pk)
        ModelManage.delete_model(model_info.get("_id"), model_info["model_id"])

        create_change_record(
            operator=request.user.username,
            model_id=model_info["model_id"],
            label="模型管理",
            _type=DELETE_INST,
            message=f"删除模型. 模型名称: {model_info['model_name']}",
            inst_id=model_info["_id"],
            model_object=OPERATOR_MODEL,
            scenario=MODEL_MANAGEMENT_CHANGE,
        )

        # 删除该模型下的所有字段分组配置，避免属性变更后字段分组配置不一致的问题
        FieldGroup.objects.filter(model_id=model_info["model_id"]).delete()

        return WebUtils.response_success()

    @HasPermission("model_management-Edit Model")
    def update(self, request, pk: str):
        model_info, error = self._writable_model(request, pk, permissions_from_record=True)
        if error is not None:
            return error

        data = ModelManage.update_model(model_info.get("_id"), request.data)
        create_change_record(
            operator=request.user.username,
            model_id=model_info["model_id"],
            label="模型管理",
            _type=UPDATE_INST,
            message=f"修改模型. 模型名称: {model_info['model_name']}",
            inst_id=model_info["_id"],
            model_object=OPERATOR_MODEL,
            scenario=MODEL_MANAGEMENT_CHANGE,
        )
        return WebUtils.response_success(data)

    @HasPermission("model_management-Add Model")
    @action(detail=False, methods=["post"], url_path="association")
    def model_association_create(self, request):
        src_model_id = request.data["src_model_id"]
        dst_model_id = request.data["dst_model_id"]

        src_model_info, error = self._writable_model(request, src_model_id, endpoint="源")
        if error is not None:
            return error
        dst_model_info, error = self._writable_model(request, dst_model_id, endpoint="目标")
        if error is not None:
            return error

        model_asst_id = f"{src_model_id}_{request.data['asst_id']}_{dst_model_id}"
        result = ModelManage.model_association_create(
            src_id=src_model_info["_id"],
            dst_id=dst_model_info["_id"],
            model_asst_id=model_asst_id,
            **request.data,
        )
        return WebUtils.response_success(result)

    @HasPermission("model_management-Edit Model")
    @action(detail=False, methods=["put"], url_path="association/(?P<model_asst_id>.+)/context_link")
    def model_association_context_link(self, request, model_asst_id: str):
        association_info, reason, error_code = self._association_operate_permission(request, model_asst_id)
        if not association_info:
            status_code = status.HTTP_403_FORBIDDEN if error_code == "permission_denied" else status.HTTP_404_NOT_FOUND
            return WebUtils.response_error(reason, status_code=status_code)
        payload = request.data if hasattr(request.data, "get") else {}
        result = ModelManage.set_association_context_link(model_asst_id, payload.get("context_link"))
        return WebUtils.response_success(result)

    @HasPermission("model_management-Edit Model")
    @action(detail=False, methods=["put"], url_path="association/(?P<model_asst_id>.+)/quick_filter")
    def model_association_quick_filter(self, request, model_asst_id: str):
        association_info, reason, error_code = self._association_operate_permission(request, model_asst_id)
        if not association_info:
            status_code = status.HTTP_403_FORBIDDEN if error_code == "permission_denied" else status.HTTP_404_NOT_FOUND
            return WebUtils.response_error(reason, status_code=status_code)
        payload = request.data if hasattr(request.data, "get") else {}
        result = ModelManage.set_association_quick_filter(model_asst_id, payload.get("quick_filter"))
        return WebUtils.response_success(result)

    @HasPermission("model_management-Delete Model")
    @action(detail=False, methods=["delete"], url_path="association/(?P<model_asst_id>.+?)")
    def model_association_delete(self, request, model_asst_id: str):
        success, reason, error_code = self._delete_model_association_with_permission(request, model_asst_id)
        if not success:
            status_code = status.HTTP_403_FORBIDDEN if error_code == "permission_denied" else status.HTTP_404_NOT_FOUND
            return WebUtils.response_error(reason, status_code=status_code)
        return WebUtils.response_success()

    @HasPermission("model_management-Delete Model")
    @action(detail=False, methods=["post"], url_path="association/batch_delete")
    def model_association_batch_delete(self, request):
        model_asst_ids = request.data.get("model_asst_ids", [])
        if not isinstance(model_asst_ids, list) or not model_asst_ids:
            return WebUtils.response_error("model_asst_ids 不能为空", status_code=status.HTTP_400_BAD_REQUEST)

        if len(model_asst_ids) > 200:
            return WebUtils.response_error("单次最多删除200条模型关系", status_code=status.HTTP_400_BAD_REQUEST)

        success_ids = []
        failed_items = []
        for model_asst_id in model_asst_ids:
            if not isinstance(model_asst_id, str) or not model_asst_id:
                failed_items.append({"model_asst_id": model_asst_id, "reason": "model_asst_id 非法", "code": "invalid_id"})
                continue
            try:
                success, reason, error_code = self._delete_model_association_with_permission(request, model_asst_id)
                if success:
                    success_ids.append(model_asst_id)
                else:
                    failed_items.append({"model_asst_id": model_asst_id, "reason": reason, "code": error_code})
            except Exception as e:  # noqa: BLE001 - 批量删除应尽可能继续处理后续项
                failed_items.append({"model_asst_id": model_asst_id, "reason": str(e), "code": "unknown_error"})

        result = {
            "requested_count": len(model_asst_ids),
            "processed_count": len(model_asst_ids),
            "total": len(model_asst_ids),
            "success_count": len(success_ids),
            "failed_count": len(failed_items),
            "success_ids": success_ids,
            "failed_items": failed_items,
        }
        return WebUtils.response_success(result)

    @HasPermission("model_management-View")
    @action(detail=False, methods=["get"], url_path="(?P<model_id>.+?)/association")
    def model_association_list(self, request, model_id: str):
        _, error = self._readable_model(request, model_id)
        if error is not None:
            return error

        result = ModelManage.model_association_search(
            model_id,
            business_only=True,
            language=request.user.locale,
        )
        return WebUtils.response_success(result)

    @HasPermission("model_management-View")
    @action(detail=False, methods=["get", "post"], url_path="(?P<model_id>.+?)/auto_association_rules")
    def model_auto_association_rules(self, request, model_id: str):
        if request.method == "GET":
            _, error = self._readable_model(request, model_id)
        else:
            _, error = self._writable_model(request, model_id)
        if error is not None:
            return error

        try:
            if request.method == "GET":
                result = ModelManage.get_model_auto_relation_rules(model_id)
            else:
                model_asst_id = request.data.get("model_asst_id")
                if not model_asst_id:
                    return WebUtils.response_error("model_asst_id 不能为空", status_code=status.HTTP_400_BAD_REQUEST)
                result = ModelManage.save_model_auto_relation_rule(
                    model_id,
                    model_asst_id,
                    request.data,
                    username=request.user.username,
                )
        except BaseAppException as err:
            return WebUtils.response_error(error_message=err.message, status_code=status.HTTP_400_BAD_REQUEST)

        return WebUtils.response_success(result)

    @HasPermission("model_management-Edit Model")
    @action(detail=False, methods=["put", "delete"], url_path="(?P<model_id>.+?)/auto_association_rules/(?P<model_asst_id>.+?)/(?P<rule_id>.+?)")
    def model_auto_association_rule_detail(self, request, model_id: str, model_asst_id: str, rule_id: str):
        _, error = self._writable_model(request, model_id)
        if error is not None:
            return error

        try:
            if request.method == "PUT":
                result = ModelManage.update_model_auto_relation_rule(
                    model_id,
                    model_asst_id,
                    rule_id,
                    request.data,
                    username=request.user.username,
                )
            else:
                ModelManage.delete_model_auto_relation_rule(model_id, model_asst_id, rule_id)
                result = True
        except BaseAppException as err:
            return WebUtils.response_error(error_message=err.message, status_code=status.HTTP_400_BAD_REQUEST)

        return WebUtils.response_success(result)

    @staticmethod
    def _add_attr_to_group(model_id, data):
        field_group = FieldGroup.objects.filter(model_id=model_id, group_name=data.get("attr_group")).first()
        if field_group:
            attr_id = data.get("attr_id")
            if attr_id not in field_group.attr_orders:
                field_group.attr_orders.append(attr_id)
                field_group.save()

    @HasPermission("model_management-Add Model")
    @action(detail=False, methods=["post"], url_path="(?P<model_id>.+?)/attr")
    def model_attr_create(self, request, model_id):
        _, error = self._writable_model(request, model_id)
        if error is not None:
            return error

        result = ModelManage.create_model_attr(model_id, request.data, username=request.user.username)
        self._add_attr_to_group(model_id, request.data)
        return WebUtils.response_success(result)

    @HasPermission("model_management-Edit Model")
    @action(detail=False, methods=["put"], url_path="(?P<model_id>.+?)/attr_update")
    def model_attr_update(self, request, model_id):
        _, error = self._writable_model(request, model_id)
        if error is not None:
            return error

        result = ModelManage.update_model_attr(model_id, request.data, username=request.user.username)

        self._add_attr_to_group(model_id, request.data)

        # 如果修改的是枚举类型字段，需要更新所有实例的 _display 冗余字段
        attr_type = request.data.get("attr_type")
        if attr_type == "enum":
            attr_id = request.data.get("attr_id")
            new_options = request.data.get("option", [])
            ModelManage.update_enum_instances_display(model_id, attr_id, new_options)
        elif is_file_attr_type(attr_type):
            # 附件/图片字段：回填历史实例的文件名词干 _display，使其可被全文检索命中
            attr_id = request.data.get("attr_id")
            ModelManage.rebuild_file_instances_display(model_id, attr_id)

        return WebUtils.response_success(result)

    @HasPermission("model_management-Delete Model")
    @action(
        detail=False,
        methods=["delete"],
        url_path="(?P<model_id>.+?)/attr/(?P<attr_id>.+?)",
    )
    def model_attr_delete(self, request, model_id: str, attr_id: str):
        _, error = self._writable_model(request, model_id)
        if error is not None:
            return error

        result = ModelManage.delete_model_attr(model_id, attr_id, username=request.user.username)

        # 把分组信息也更新了
        field_group = FieldGroup.objects.filter(model_id=model_id, attr_orders__contains=attr_id).first()
        if field_group:
            field_group.attr_orders = [i for i in field_group.attr_orders if i != attr_id]
            field_group.save()

        return WebUtils.response_success(result)

    @HasPermission("model_management-View")
    @action(detail=False, methods=["get"], url_path="(?P<model_id>.+?)/attr_list")
    def model_attr_list(self, request, model_id: str):
        model_info, error = self._readable_model(request, model_id)
        if error is not None:
            return error

        result = ModelManage.search_model_attr(model_id, request.user.locale, model_info=model_info)
        return WebUtils.response_success(_public_model_attrs(result))

    @HasPermission("model_management-View")
    @action(detail=False, methods=["post"], url_path="attr_list/batch")
    def model_attr_list_batch(self, request):
        """一次返回多个模型的用户可见属性。逐个模型校验查看权限，任一失败则整批拒绝。"""
        model_ids = request.data.get("model_ids") if isinstance(request.data, dict) else None
        if not isinstance(model_ids, list) or not model_ids:
            return WebUtils.response_error("model_ids 不能为空", status_code=status.HTTP_400_BAD_REQUEST)
        if len(model_ids) > MODEL_ATTR_LIST_BATCH_LIMIT:
            return WebUtils.response_error(
                f"单次最多查询{MODEL_ATTR_LIST_BATCH_LIMIT}个模型属性",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        normalized: list[str] = []
        seen: set[str] = set()
        for model_id in model_ids:
            if not isinstance(model_id, str) or not model_id or len(model_id) > 128:
                return WebUtils.response_error("model_ids 含非法模型 ID", status_code=status.HTTP_400_BAD_REQUEST)
            if model_id in seen:
                continue
            seen.add(model_id)
            normalized.append(model_id)

        model_map = ModelManage.search_models_by_ids(normalized)
        visible_models = BusinessModelVisibility.filter_models(model_map.values())
        permitted: list[dict] = []
        for model_id in normalized:
            model_info = visible_models.get(model_id)
            if not model_info:
                return WebUtils.response_error("模型不存在", status_code=status.HTTP_404_NOT_FOUND)
            _, permission_error = self._view_permissions(request, model_id, model_info)
            if permission_error:
                return permission_error
            permitted.append(model_info)

        locale = getattr(request.user, "locale", None) or "zh-Hans"
        attrs = {
            model_info["model_id"]: _public_model_attrs(ModelManage.search_model_attr(model_info["model_id"], locale, model_info=model_info))
            for model_info in permitted
        }
        return WebUtils.response_success({"attrs": attrs})

    @HasPermission("model_management-View")
    def _model_unique_rule_list(self, request, model_id: str):
        result = ModelManage.get_model_unique_rules(
            model_id,
            request.query_params.get("editing_rule_id"),
        )
        return WebUtils.response_success(result)

    @HasPermission("model_management-Edit Model")
    def _model_unique_rule_create(self, request, model_id: str):
        result = ModelManage.create_model_unique_rule(
            model_id,
            request.data,
            username=request.user.username,
        )
        return WebUtils.response_success(result)

    @HasPermission("model_management-Edit Model")
    def _model_unique_rule_update(self, request, model_id: str, rule_id: str):
        result = ModelManage.update_model_unique_rule(
            model_id,
            rule_id,
            request.data,
            username=request.user.username,
        )
        return WebUtils.response_success(result)

    @HasPermission("model_management-Edit Model")
    def _model_unique_rule_delete(self, request, model_id: str, rule_id: str):
        result = ModelManage.delete_model_unique_rule(
            model_id,
            rule_id,
            username=request.user.username,
        )
        return WebUtils.response_success(result)

    @action(detail=False, methods=["get", "post"], url_path="(?P<model_id>.+?)/unique_rules")
    def model_unique_rules(self, request, model_id: str):
        if not BusinessModelVisibility.is_visible(ModelManage.search_model_info(model_id)):
            return WebUtils.response_error("模型不存在", status_code=status.HTTP_404_NOT_FOUND)
        if request.method == "GET":
            _, error = self._readable_model(request, model_id)
            if error is not None:
                return error
            return self._model_unique_rule_list(request, model_id)
        _, error = self._writable_model(request, model_id)
        if error is not None:
            return error
        return self._model_unique_rule_create(request, model_id)

    @action(detail=False, methods=["put", "delete"], url_path="(?P<model_id>.+?)/unique_rules/(?P<rule_id>.+?)")
    def model_unique_rule_detail(self, request, model_id: str, rule_id: str):
        if not BusinessModelVisibility.is_visible(ModelManage.search_model_info(model_id)):
            return WebUtils.response_error("模型不存在", status_code=status.HTTP_404_NOT_FOUND)
        _, error = self._writable_model(request, model_id)
        if error is not None:
            return error
        if request.method == "PUT":
            return self._model_unique_rule_update(request, model_id, rule_id)
        return self._model_unique_rule_delete(request, model_id, rule_id)

    @HasPermission("model_management-Add Model")
    @action(detail=False, methods=["post"], url_path="(?P<model_id>.+?)/copy")
    def model_copy(self, request, model_id: str):
        """
        复制模型
        请求参数：
        - new_model_id: 新模型ID（必填）
        - new_model_name: 新模型名称（必填）
        - classification_id: 模型分类ID（可选，不传则继承源模型）
        - group: 组织列表（可选，不传则继承源模型）
        - icn: 图标（可选，不传则继承源模型）
        - copy_attributes: 是否复制属性（可选，默认False）
        - copy_relationships: 是否复制关系（可选，默认False）
        """
        # 检查源模型是否存在
        # 复制要求直接组织交集，即使默认组模型可查看也不例外。
        _, denial = self._model_object_access(request, model_id, operator=VIEW)
        if denial == "not_found":
            return WebUtils.response_error(error_message="源模型不存在", status_code=status.HTTP_404_NOT_FOUND)
        if denial:
            return WebUtils.response_error(error_message="抱歉！您没有此模型的权限", status_code=status.HTTP_403_FORBIDDEN)

        # 获取请求参数
        new_model_id = request.data.get("new_model_id")
        new_model_name = request.data.get("new_model_name")
        classification_id = request.data.get("classification_id")  # 可选，不传则继承源模型
        group = request.data.get("group")  # 可选，不传则继承源模型
        icn = request.data.get("icn")  # 可选，不传则继承源模型
        copy_attributes = request.data.get("copy_attributes", False)
        copy_relationships = request.data.get("copy_relationships", False)

        # 参数校验
        if not new_model_id:
            return WebUtils.response_error(
                error_message="新模型ID不能为空",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        if not IdentifierValidator.is_valid(new_model_id):
            return WebUtils.response_error(
                error_message=IdentifierValidator.get_error_message("新模型ID"),
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        if not new_model_name:
            return WebUtils.response_error(
                error_message="新模型名称不能为空",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        if not copy_attributes and not copy_relationships:
            return WebUtils.response_error(
                error_message="至少选择一种复制方式（属性或关系）",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        # 执行复制
        result = ModelManage.copy_model(
            src_model_id=model_id,
            new_model_id=new_model_id,
            new_model_name=new_model_name,
            classification_id=classification_id,
            group=group,
            icn=icn,
            copy_attributes=copy_attributes,
            copy_relationships=copy_relationships,
            username=request.user.username,
        )

        return WebUtils.response_success(result)

    @HasPermission("model_management-View")
    @action(detail=False, methods=["get"], url_path="model_association_type")
    def model_association_type(self, request):
        lan = SettingLanguage(request.user.locale)
        result = []
        for asso in ASSOCIATION_TYPE:
            result.append(
                {
                    "asst_id": asso["asst_id"],
                    "asst_name": lan.get_val("ASSOCIATION_TYPE", asso["asst_id"]) or asso["asst_name"],
                    "is_pre": asso["is_pre"],
                }
            )

        return WebUtils.response_success(result)

    @HasPermission("model_management-View")
    @action(detail=False, methods=["post"], url_path="export_model_config")
    def export_model_config(self, request):
        from django.http import HttpResponse

        requested_ids = request.data.get("model_ids") or []
        if requested_ids:
            for model_id in requested_ids:
                _, error = self._readable_model(request, model_id)
                if error is not None:
                    return error
            model_ids = requested_ids
        else:
            model_ids = self._viewable_model_ids(request)

        if model_ids:
            file_stream = ModelManage.export_model_config(language=request.user.locale, model_ids=model_ids)
        else:
            from io import BytesIO

            from openpyxl import Workbook

            workbook = Workbook()
            file_stream = BytesIO()
            workbook.save(file_stream)
            file_stream.seek(0)

        response = HttpResponse(
            file_stream.read(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = 'attachment; filename="export_model_config.xlsx"'
        return response

    @HasPermission("model_management-Edit Model")
    @action(detail=False, methods=["post"], url_path="import_model_config")
    def import_model_config(self, request):
        file = request.FILES.get("file")
        if not file:
            return WebUtils.response_error(error_message="请上传Excel文件")

        if not file.name.endswith((".xlsx", ".xls")):
            return WebUtils.response_error(error_message="请上传Excel格式文件(.xlsx或.xls)")

        raw = file.read()
        if hasattr(file, "seek"):
            file.seek(0)
        try:
            import_model_ids = self._import_model_ids(raw)
        except Exception:
            return WebUtils.response_error(error_message="请上传Excel格式文件(.xlsx或.xls)")

        for model_id in import_model_ids:
            model_info = ModelManage.search_model_info(model_id)
            if not model_info or not BusinessModelVisibility.is_visible(model_info):
                continue
            _, error = self._writable_model(request, model_id)
            if error is not None:
                return error

        ModelManage.import_model_config(file)
        return WebUtils.response_success(response_data="", message="模型配置导入成功")

    def _association_operate_permission(self, request, model_asst_id: str):
        association_info = ModelManage.model_association_info_search(model_asst_id)
        if not association_info:
            return None, "模型关联不存在", "not_found"

        for field, endpoint in (("src_model_id", "源"), ("dst_model_id", "目标")):
            _, denial = self._model_object_access(request, association_info[field], operator=OPERATE)
            if denial == "not_found":
                return None, f"{endpoint}模型不存在", "not_found"
            if denial:
                return None, f"抱歉！您没有{endpoint}模型的权限", "permission_denied"
        return association_info, "", ""

    def _delete_model_association_with_permission(self, request, model_asst_id: str):
        association_info, reason, error_code = self._association_operate_permission(request, model_asst_id)
        if not association_info:
            return False, reason, error_code

        ModelManage.model_association_delete(association_info["_id"])
        return True, "", ""

    @action(detail=False, methods=["get", "post"], url_path="(?P<model_id>.+?)/duplicate_rules")
    def model_duplicate_rules(self, request, model_id: str):
        if request.method == "GET":
            _, error = self._readable_model(request, model_id)
            if error is not None:
                return error
            return self._model_duplicate_rule_list(request, model_id)
        _, error = self._writable_model(request, model_id)
        if error is not None:
            return error
        return self._model_duplicate_rule_create(request, model_id)

    @action(detail=False, methods=["put", "delete"], url_path="(?P<model_id>.+?)/duplicate_rules/(?P<rule_id>.+?)")
    def model_duplicate_rule_detail(self, request, model_id: str, rule_id: str):
        _, error = self._writable_model(request, model_id)
        if error is not None:
            return error
        if request.method == "PUT":
            return self._model_duplicate_rule_update(request, model_id, rule_id)
        return self._model_duplicate_rule_delete(request, model_id, rule_id)

    @HasPermission("model_management-View")
    def _model_duplicate_rule_list(self, request, model_id: str):
        return WebUtils.response_success(_duplicate_rules().list_duplicate_rules(model_id))

    @HasPermission("model_management-Edit Model")
    def _model_duplicate_rule_create(self, request, model_id: str):
        return WebUtils.response_success(
            _duplicate_rules().create_duplicate_rule(model_id, request.data.get("field_ids") or [], request.user.username)
        )

    @HasPermission("model_management-Edit Model")
    def _model_duplicate_rule_update(self, request, model_id: str, rule_id: str):
        return WebUtils.response_success(
            _duplicate_rules().update_duplicate_rule(model_id, rule_id, request.data.get("field_ids") or [], request.user.username)
        )

    @HasPermission("model_management-Edit Model")
    def _model_duplicate_rule_delete(self, request, model_id: str, rule_id: str):
        return WebUtils.response_success(_duplicate_rules().delete_duplicate_rule(model_id, rule_id, request.user.username))

    @HasPermission("model_management-Edit Model")
    @action(detail=False, methods=["put"], url_path="(?P<model_id>.+?)/association_required")
    def model_association_required(self, request, model_id: str):
        _, error = self._writable_model(request, model_id)
        if error is not None:
            return error
        result = _duplicate_rules().set_association_required(
            model_id,
            request.data.get("model_asst_id") or "",
            request.data.get("required"),
            request.user.username,
        )
        return WebUtils.response_success(result)

    @HasPermission("model_management-View")
    @action(detail=False, methods=["get"], url_path="(?P<model_id>.+?)/island_counts")
    def model_island_counts(self, request, model_id: str):
        _, error = self._readable_model(request, model_id)
        if error is not None:
            return error
        return WebUtils.response_success(_duplicate_rules().island_counts(model_id))


def _duplicate_rules():
    try:
        from apps.cmdb_enterprise.governance import rule_store
    except ImportError as exc:
        raise BaseAppException("当前版本不支持数据治理规则") from exc
    return rule_store
