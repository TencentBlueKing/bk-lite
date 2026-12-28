# -- coding: utf-8 --
from __future__ import annotations

import os
from typing import Any

from rest_framework.exceptions import PermissionDenied

from apps.core.utils.module_scope import effective_module_privilege
from apps.core.utils.permission_utils import get_permission_rules
from apps.operation_analysis.constants.import_export import ConflictAction, ConflictReason, ImportExportErrorCode, ObjectType
from apps.operation_analysis.models.datasource_models import DataSourceAPIModel, NameSpace
from apps.operation_analysis.schemas.import_export_schema import YAMLDocument, iter_canvas_sections
from apps.operation_analysis.services.import_export.object_models import OBJECT_MODELS
from apps.operation_analysis.services.user_messages import oa_message


class ImportExportAuthorizationService:
    APP_NAME = "operation_analysis"
    APP_PERMISSION_NAME = "ops-analysis"
    EXPORT_DEPENDENCY_PERMISSION_MODE_ENV = "OPS_ANALYSIS_EXPORT_DEPENDENCY_PERMISSION_MODE"
    ORG_SCOPED_OBJECT_TYPES = {
        ObjectType.DASHBOARD,
        ObjectType.TOPOLOGY,
        ObjectType.ARCHITECTURE,
        ObjectType.SCREEN,
        ObjectType.REPORT,
        ObjectType.NETWORK_TOPOLOGY,
        ObjectType.DATASOURCE,
    }

    EXPORT_PERMISSION_MAP = {
        ObjectType.DASHBOARD: {"permission": "view-View", "permission_key": "directory.dashboard"},
        ObjectType.TOPOLOGY: {"permission": "view-View", "permission_key": "directory.topology"},
        ObjectType.ARCHITECTURE: {"permission": "view-View", "permission_key": "directory.architecture"},
        ObjectType.SCREEN: {"permission": "view-View", "permission_key": "directory.screen"},
        ObjectType.REPORT: {"permission": "view-View", "permission_key": "directory.report"},
        ObjectType.NETWORK_TOPOLOGY: {"permission": "view-View", "permission_key": "directory.networkTopology"},
        ObjectType.DATASOURCE: {"permission": "data_source-View", "permission_key": "datasource"},
        ObjectType.NAMESPACE: {"permission": "namespace-View", "permission_key": None},
    }

    IMPORT_ACTION_PERMISSION_MAP = {
        ObjectType.DASHBOARD: {"create": "view-AddChart", "overwrite": "view-EditChart"},
        ObjectType.TOPOLOGY: {"create": "view-AddChart", "overwrite": "view-EditChart"},
        ObjectType.ARCHITECTURE: {"create": "view-AddChart", "overwrite": "view-EditChart"},
        ObjectType.SCREEN: {"create": "view-AddChart", "overwrite": "view-EditChart"},
        ObjectType.REPORT: {"create": "view-AddChart", "overwrite": "view-EditChart"},
        ObjectType.NETWORK_TOPOLOGY: {"create": "view-AddChart", "overwrite": "view-EditChart"},
        ObjectType.DATASOURCE: {"create": "data_source-Add", "overwrite": "data_source-Edit"},
        ObjectType.NAMESPACE: {"create": "namespace-Add", "overwrite": "namespace-Edit"},
    }

    @classmethod
    def get_request_permissions(cls, request) -> set[str]:
        user_permissions = getattr(request.user, "permission", set())
        if isinstance(user_permissions, dict):
            permissions = user_permissions.get(cls.APP_PERMISSION_NAME, set())
        elif isinstance(user_permissions, set):
            permissions = user_permissions
        else:
            permissions = set()
        return set(permissions)

    @classmethod
    def has_permission(cls, request, permission: str) -> bool:
        if getattr(request.user, "is_superuser", False):
            return True
        return permission in cls.get_request_permissions(request)

    @classmethod
    def validate_current_team(cls, request, current_team: int | None) -> int | None:
        if getattr(request.user, "is_superuser", False):
            return current_team

        if not current_team:
            raise PermissionDenied(oa_message("messages.team_access_denied", "无权访问该团队数据"))

        if effective_module_privilege(request.user, cls.APP_PERMISSION_NAME) == "admin":
            return current_team

        user_group_ids = cls._normalize_ids(getattr(request.user, "group_list", []))
        if current_team not in user_group_ids:
            raise PermissionDenied(oa_message("messages.team_access_denied", "无权访问该团队数据"))
        return current_team

    @classmethod
    def filter_export_object_ids(
        cls,
        request,
        object_type: str,
        object_ids: list[int],
        current_team: int | None,
        *,
        allow_partial: bool = False,
    ) -> list[int]:
        object_enum = ObjectType(object_type)
        cls.validate_current_team(request, current_team)

        export_config = cls.EXPORT_PERMISSION_MAP[object_enum]
        if not cls.has_permission(request, export_config["permission"]):
            raise PermissionDenied(
                oa_message(
                    "messages.export_permission_missing",
                    "缺少导出 {object_type} 所需权限 {permission}",
                    object_type=object_enum.value,
                    permission=export_config["permission"],
                )
            )

        group_ids = cls._get_export_group_ids(request, current_team)
        filtered_ids = cls._filter_ids_by_org(object_enum, object_ids, current_team, group_ids)
        filtered_ids = cls._filter_ids_by_scope(request, object_enum, filtered_ids, current_team)
        if not filtered_ids or (not allow_partial and set(filtered_ids) != set(object_ids)):
            raise PermissionDenied(oa_message("messages.export_objects_denied", "无权导出所选对象或对象不存在"))
        return filtered_ids

    @classmethod
    def is_legacy_export_dependency_permission_mode(cls) -> bool:
        return os.getenv(cls.EXPORT_DEPENDENCY_PERMISSION_MODE_ENV, "enforce").strip().lower() == "legacy"

    @classmethod
    def validate_export_dependencies(
        cls,
        request,
        scope_type: str,
        object_type: str,
        object_ids: list[int],
        current_team: int | None,
    ) -> tuple[set[int], set[int], dict[int, set[int]]]:
        """校验导出闭包中的每类依赖，避免顶层授权后的隐式扩展绕过权限。"""
        from apps.operation_analysis.services.import_export.export_service import ExportService

        datasource_ids, namespace_ids, datasource_namespace_ids = ExportService.collect_export_dependencies(
            scope_type,
            object_type,
            object_ids,
            lock=True,
        )
        locked_root_ids = cls.filter_export_object_ids(request, object_type, object_ids, current_team)
        if set(locked_root_ids) != set(object_ids):
            raise PermissionDenied(oa_message("messages.export_scope_changed", "导出对象的权限范围已发生变化"))

        if cls.is_legacy_export_dependency_permission_mode():
            return datasource_ids, namespace_ids, datasource_namespace_ids

        canvas_types = {
            ObjectType.DASHBOARD,
            ObjectType.TOPOLOGY,
            ObjectType.ARCHITECTURE,
            ObjectType.SCREEN,
            ObjectType.REPORT,
            ObjectType.NETWORK_TOPOLOGY,
        }
        if ObjectType(object_type) in canvas_types:
            cls._validate_export_dependency_org_ids(request, ObjectType.DATASOURCE, datasource_ids, current_team)
        else:
            cls._validate_export_dependency_ids(request, ObjectType.DATASOURCE, datasource_ids, current_team)
        cls._validate_export_dependency_ids(request, ObjectType.NAMESPACE, namespace_ids, current_team)
        return datasource_ids, namespace_ids, datasource_namespace_ids

    @classmethod
    def _validate_export_dependency_ids(
        cls,
        request,
        object_type: ObjectType,
        object_ids: set[int],
        current_team: int | None,
    ) -> None:
        if not object_ids:
            return

        ordered_ids = sorted(object_ids)
        allowed_ids = cls.filter_export_object_ids(
            request,
            object_type.value,
            ordered_ids,
            current_team,
        )
        if set(allowed_ids) != object_ids:
            raise PermissionDenied(oa_message("messages.export_dependency_denied", "导出依赖包含当前用户无权访问的对象"))

    @classmethod
    def _validate_export_dependency_org_ids(
        cls,
        request,
        object_type: ObjectType,
        object_ids: set[int],
        current_team: int | None,
    ) -> None:
        if not object_ids:
            return

        ordered_ids = sorted(object_ids)
        group_ids = cls._get_export_group_ids(request, current_team)
        allowed_ids = cls._filter_ids_by_org(object_type, ordered_ids, current_team, group_ids)
        if set(allowed_ids) != object_ids:
            raise PermissionDenied(oa_message("messages.export_dependency_denied", "导出依赖包含当前用户无权访问的对象"))

    @classmethod
    def apply_precheck_permissions(
        cls,
        request,
        doc: YAMLDocument,
        result: dict[str, Any],
        current_team: int | None,
    ) -> dict[str, Any]:
        cls.validate_current_team(request, current_team)
        if getattr(request.user, "is_superuser", False):
            return result

        permission_errors = []
        conflict_map = {conflict["object_key"]: conflict for conflict in result.get("conflicts", [])}

        for object_type, items in cls.iter_import_items(doc):
            permission_config = cls.IMPORT_ACTION_PERMISSION_MAP[object_type]
            create_allowed = cls.has_permission(request, permission_config["create"])
            overwrite_allowed = cls.has_permission(request, permission_config["overwrite"])
            view_allowed = cls.has_permission(request, cls.EXPORT_PERMISSION_MAP[object_type]["permission"])

            existing_map = cls.get_existing_objects_batch(object_type, items)

            for item in items:
                conflict = conflict_map.get(item.key)
                if object_type == ObjectType.DATASOURCE and cls._apply_identity_conflict_permissions(
                    request,
                    item,
                    conflict,
                    create_allowed,
                    view_allowed,
                    current_team,
                    permission_errors,
                    permission_config,
                ):
                    continue

                existing = existing_map.get(cls._item_lookup_key(object_type, item))
                if not existing:
                    if not create_allowed:
                        permission_errors.append(
                            cls.build_permission_error(
                                object_type,
                                item,
                                [permission_config["create"]],
                                oa_message(
                                    "messages.import_item_permission_missing",
                                    "{object_type} '{name}' 缺少权限 {permission}",
                                    object_type=object_type.value,
                                    name=item.name,
                                    permission=permission_config["create"],
                                ),
                            )
                        )
                    continue

                if not conflict:
                    continue

                if not view_allowed or not cls.can_access_existing_object(request, object_type, existing, current_team):
                    permission_actions = [ConflictAction.RENAME.value] if create_allowed else []
                    suggested_actions = cls._intersect_precheck_actions(conflict, permission_actions)
                    conflict["reason"] = ConflictReason.NO_PERMISSION_CONFLICT
                    conflict["suggested_actions"] = suggested_actions
                    if not suggested_actions:
                        permission_errors.append(
                            cls.build_permission_error(
                                object_type,
                                item,
                                [cls.EXPORT_PERMISSION_MAP[object_type]["permission"], permission_config["create"]],
                                oa_message(
                                    "messages.import_item_existing_denied",
                                    "{object_type} '{name}' 无权访问现有对象且缺少重命名所需权限",
                                    object_type=object_type.value,
                                    name=item.name,
                                ),
                            )
                        )
                    continue

                permission_actions = []
                if overwrite_allowed and cls.can_operate_existing_object(request, object_type, existing, current_team):
                    permission_actions.append(ConflictAction.OVERWRITE.value)
                permission_actions.append(ConflictAction.SKIP.value)
                if create_allowed:
                    permission_actions.append(ConflictAction.RENAME.value)

                conflict["reason"] = ConflictReason.NAME_CONFLICT
                conflict["suggested_actions"] = cls._intersect_precheck_actions(conflict, permission_actions)

        if permission_errors:
            result["valid"] = False
            result.setdefault("errors", []).extend(permission_errors)

        return result

    @classmethod
    def _apply_identity_conflict_permissions(
        cls,
        request,
        item,
        conflict,
        create_allowed: bool,
        view_allowed: bool,
        current_team: int | None,
        permission_errors: list,
        permission_config: dict,
    ) -> bool:
        """身份冲突只保留复用和另存。不能被名称冲突的覆盖/跳过动作改掉。"""
        if not conflict:
            return False
        from apps.operation_analysis.services.import_export.datasource_package_identity import find_identity_row

        identity_row = find_identity_row(item)
        if identity_row is None:
            return False
        reason = conflict.get("reason")
        offered = set(conflict.get("suggested_actions") or [])
        identity_actions = {ConflictAction.REUSE_TARGET.value, ConflictAction.IMPORT_AS_NEW.value}
        if reason != ConflictReason.IDENTITY_CONFIG_CONFLICT and not (reason == ConflictReason.NO_PERMISSION_CONFLICT and offered & identity_actions):
            return False

        accessible = view_allowed and cls.can_access_existing_object(request, ObjectType.DATASOURCE, identity_row, current_team)
        permission_actions = []
        if accessible:
            permission_actions.append(ConflictAction.REUSE_TARGET.value)
        if create_allowed:
            permission_actions.append(ConflictAction.IMPORT_AS_NEW.value)
        if not accessible:
            conflict["reason"] = ConflictReason.NO_PERMISSION_CONFLICT
        conflict["suggested_actions"] = cls._intersect_precheck_actions(conflict, permission_actions)
        if not conflict["suggested_actions"]:
            permission_errors.append(
                cls.build_permission_error(
                    ObjectType.DATASOURCE,
                    item,
                    [permission_config["create"]],
                    oa_message(
                        "messages.import_item_permission_missing",
                        "{object_type} '{name}' 缺少权限 {permission}",
                        object_type=ObjectType.DATASOURCE.value,
                        name=item.name,
                        permission=permission_config["create"],
                    ),
                )
            )
        return True

    @staticmethod
    def _intersect_precheck_actions(conflict: dict[str, Any], permission_actions: list[str]) -> list[str]:
        """权限过滤只能收窄预检动作，不能重新放宽安全或兼容约束。"""
        precheck_actions = set(conflict.get("suggested_actions", []))
        return [action for action in permission_actions if action in precheck_actions]

    @classmethod
    def validate_conflict_decisions(cls, conflicts: list[dict], conflict_decisions: dict[str, str]) -> list[dict]:
        errors = []
        for conflict in conflicts:
            allowed_actions = conflict.get("suggested_actions", [])
            if not allowed_actions:
                continue

            action = conflict_decisions.get(conflict["object_key"], ConflictAction.RENAME.value)
            if action not in allowed_actions:
                errors.append(
                    {
                        "code": ImportExportErrorCode.IMPORT_PERMISSION_DENIED,
                        "message": oa_message(
                            "messages.conflict_action_denied",
                            "对象 '{object_key}' 不允许执行冲突动作 {action}",
                            object_key=conflict["object_key"],
                            action=action,
                        ),
                        "object_key": conflict["object_key"],
                        "object_type": conflict["object_type"],
                        "allowed_actions": allowed_actions,
                    }
                )
        return errors

    @classmethod
    def validate_import_submit_permissions(
        cls,
        request,
        doc: YAMLDocument,
        conflicts: list[dict],
        conflict_decisions: dict[str, str],
        current_team: int | None,
    ):
        cls.validate_current_team(request, current_team)
        if getattr(request.user, "is_superuser", False):
            return

        denied_permissions = []
        conflict_map = {conflict["object_key"]: conflict for conflict in conflicts}

        for object_type, items in cls.iter_import_items(doc):
            permission_config = cls.IMPORT_ACTION_PERMISSION_MAP[object_type]

            existing_map = cls.get_existing_objects_batch(object_type, items)

            for item in items:
                existing = existing_map.get(cls._item_lookup_key(object_type, item))
                conflict = conflict_map.get(item.key)
                action = conflict_decisions.get(item.key, ConflictAction.RENAME.value)

                if conflict and action not in conflict.get("suggested_actions", []):
                    denied_permissions.append(
                        {
                            "code": ImportExportErrorCode.IMPORT_PERMISSION_DENIED,
                            "message": oa_message(
                                "messages.conflict_action_denied",
                                "对象 '{object_key}' 不允许执行冲突动作 {action}",
                                object_key=item.key,
                                action=action,
                            ),
                            "object_key": item.key,
                            "object_type": object_type.value,
                            "allowed_actions": conflict.get("suggested_actions", []),
                        }
                    )
                    continue

                if existing and action == ConflictAction.SKIP.value:
                    continue
                if action == ConflictAction.REUSE_TARGET.value:
                    continue

                required_permission = (
                    permission_config["overwrite"] if existing and action == ConflictAction.OVERWRITE.value else permission_config["create"]
                )

                if not cls.has_permission(request, required_permission):
                    denied_permissions.append(
                        cls.build_permission_error(
                            object_type,
                            item,
                            [required_permission],
                            oa_message(
                                "messages.import_item_permission_missing",
                                "{object_type} '{name}' 缺少权限 {permission}",
                                object_type=object_type.value,
                                name=item.name,
                                permission=required_permission,
                            ),
                        )
                    )
                    continue

                if (
                    existing
                    and action == ConflictAction.OVERWRITE.value
                    and not cls.can_operate_existing_object(request, object_type, existing, current_team)
                ):
                    denied_permissions.append(
                        cls.build_permission_error(
                            object_type,
                            item,
                            [required_permission],
                            oa_message(
                                "messages.import_item_existing_denied",
                                "{object_type} '{name}' 无权访问现有对象且缺少重命名所需权限",
                                object_type=object_type.value,
                                name=item.name,
                            ),
                        )
                    )

        if denied_permissions:
            raise PermissionDenied(
                {
                    "success": False,
                    "message": oa_message("messages.import_permission_denied", "当前用户没有本次 YAML 导入所需的对象权限"),
                    "errors": denied_permissions,
                }
            )

    @classmethod
    def iter_import_items(cls, doc: YAMLDocument):
        yield ObjectType.NAMESPACE, getattr(doc, "namespaces", [])
        yield ObjectType.DATASOURCE, getattr(doc, "datasources", [])
        yield from iter_canvas_sections(doc)

    @classmethod
    def build_permission_error(cls, object_type: ObjectType, item, required_permissions: list[str], message: str) -> dict:
        return {
            "code": ImportExportErrorCode.IMPORT_PERMISSION_DENIED,
            "message": message,
            "object_key": item.key,
            "object_type": object_type.value,
            "required_permission": ", ".join(required_permissions),
            "details": {"required_permissions": required_permissions},
        }

    @classmethod
    def get_existing_object(cls, object_type: ObjectType, item):
        if object_type == ObjectType.DATASOURCE:
            return DataSourceAPIModel.objects.filter(name=item.name, rest_api=item.rest_api).first()
        model = OBJECT_MODELS.get(object_type)
        return model.objects.filter(name=item.name).first() if model is not None else None

    @classmethod
    def get_existing_objects_batch(cls, object_type: ObjectType, items) -> dict:
        """批量查询一组 items 对应的已存在对象，返回 {lookup_key: object} 字典，消除 N+1 查询。"""
        if not items:
            return {}

        if object_type == ObjectType.DATASOURCE:
            # DataSourceAPIModel 以 (name, rest_api) 为唯一键
            lookup_pairs = [(item.name, item.rest_api) for item in items]
            names = [p[0] for p in lookup_pairs]
            requested = set(lookup_pairs)
            qs = DataSourceAPIModel.objects.filter(name__in=names)
            return {(obj.name, obj.rest_api): obj for obj in qs if (obj.name, obj.rest_api) in requested}

        name_set = [item.name for item in items]
        model = OBJECT_MODELS.get(object_type)
        if model is None:
            return {}
        return {obj.name: obj for obj in model.objects.filter(name__in=name_set)}

    @staticmethod
    def _item_lookup_key(object_type: ObjectType, item):
        """返回用于 get_existing_objects_batch 结果字典的查找键。"""
        if object_type == ObjectType.DATASOURCE:
            return (item.name, item.rest_api)
        return item.name

    @classmethod
    def can_access_existing_object(cls, request, object_type: ObjectType, existing, current_team: int | None) -> bool:
        if getattr(request.user, "is_superuser", False):
            return True

        if object_type in cls.ORG_SCOPED_OBJECT_TYPES and current_team and hasattr(existing, "groups"):
            if object_type == ObjectType.DATASOURCE:
                from apps.operation_analysis.common.datasource_visibility import can_access_datasource_in_org

                if not can_access_datasource_in_org(existing, int(current_team)):
                    return False
            elif current_team not in (getattr(existing, "groups", None) or []):
                return False

        export_config = cls.EXPORT_PERMISSION_MAP[object_type]
        permission_key = export_config.get("permission_key")
        if not permission_key:
            return True

        permission_data = cls._get_permission_data(request, permission_key, current_team)
        allowed_team_ids = cls._normalize_ids(permission_data.get("team", []))
        if current_team in allowed_team_ids:
            return True

        allowed_instance_ids = cls._normalize_ids(permission_data.get("instance", []))
        return existing.id in allowed_instance_ids

    @classmethod
    def can_operate_existing_object(cls, request, object_type: ObjectType, existing, current_team: int | None) -> bool:
        if getattr(request.user, "is_superuser", False):
            return True
        if getattr(existing, "is_build_in", False):
            return False
        if not cls.can_access_existing_object(request, object_type, existing, current_team):
            return False
        permission_key = cls.EXPORT_PERMISSION_MAP[object_type].get("permission_key")
        if not permission_key:
            return True
        from apps.core.utils.permission_utils import grant_team_ids

        permission_data = cls._get_permission_data(request, permission_key, current_team)
        if current_team in set(grant_team_ids(permission_data.get("team", []), "Operate")):
            return True
        for item in permission_data.get("instance", []) or []:
            if not isinstance(item, dict):
                continue
            try:
                if int(item.get("id")) == int(existing.id) and "Operate" in (item.get("permission") or []):
                    return True
            except (TypeError, ValueError):
                continue
        return False

    @classmethod
    def _filter_ids_by_scope(
        cls,
        request,
        object_type: ObjectType,
        object_ids: list[int],
        current_team: int | None,
    ) -> list[int]:
        if getattr(request.user, "is_superuser", False) or not object_ids:
            return object_ids

        permission_key = cls.EXPORT_PERMISSION_MAP[object_type].get("permission_key")
        if not permission_key:
            return object_ids

        permission_data = cls._get_permission_data(request, permission_key, current_team)
        allowed_team_ids = cls._normalize_ids(permission_data.get("team", []))
        if current_team in allowed_team_ids:
            return object_ids

        allowed_instance_ids = cls._normalize_ids(permission_data.get("instance", []))
        allowed_ids = set(allowed_instance_ids)
        model = cls._get_org_scoped_model(object_type)
        if model is not None:
            builtin_ids = model.objects.filter(id__in=object_ids, is_build_in=True).values_list("id", flat=True)
            allowed_ids.update(builtin_ids)

        return [object_id for object_id in object_ids if object_id in allowed_ids]

    @classmethod
    def _get_permission_data(cls, request, permission_key: str, current_team: int | None) -> dict[str, Any]:
        if not current_team:
            return {}
        return get_permission_rules(request.user, current_team, cls.APP_NAME, permission_key, False) or {}

    @classmethod
    def _filter_ids_by_org(
        cls,
        object_type: ObjectType,
        object_ids: list[int],
        current_team: int | None,
        group_ids: list[int] | None = None,
    ) -> list[int]:

        model = cls._get_org_scoped_model(object_type)
        if model is not None:
            queryset = model.objects.filter(id__in=object_ids)
            if current_team is not None:
                required_fields = ["id", "groups"]
                if object_type == ObjectType.DATASOURCE:
                    required_fields.append("is_build_in")
                target_group_ids = {int(group_id) for group_id in group_ids or [current_team]}
                visible_ids = []
                for instance in queryset.only(*required_fields):
                    instance_group_ids = {int(group_id) for group_id in (getattr(instance, "groups", None) or [])}
                    is_global_builtin = (
                        object_type == ObjectType.DATASOURCE and bool(getattr(instance, "is_build_in", False)) and not instance_group_ids
                    )
                    if is_global_builtin or target_group_ids.intersection(instance_group_ids):
                        visible_ids.append(instance.id)
                return visible_ids
            return list(queryset.values_list("id", flat=True))

        if object_type == ObjectType.NAMESPACE:
            return list(NameSpace.objects.filter(id__in=object_ids).values_list("id", flat=True))

        return []

    @staticmethod
    def _get_export_group_ids(request, current_team: int | None) -> list[int]:
        if current_team is None:
            return []
        if request.COOKIES.get("include_children", "0") != "1":
            return [current_team]

        if effective_module_privilege(request.user, "ops-analysis") == "admin":
            from apps.system_mgmt.utils.group_utils import GroupUtils

            return GroupUtils.get_group_with_descendants(current_team)

        from apps.core.utils.viewset_utils import GenericViewSetFun

        child_ids = GenericViewSetFun.extract_child_group_ids(getattr(request.user, "group_tree", []), current_team)
        return child_ids or [current_team]

    @classmethod
    def _get_org_scoped_model(cls, object_type: ObjectType):
        return OBJECT_MODELS.get(object_type) if object_type in cls.ORG_SCOPED_OBJECT_TYPES else None

    @staticmethod
    def _normalize_ids(values: list[Any]) -> set[int]:
        normalized = set()
        if not isinstance(values, list):
            return normalized

        for value in values:
            if isinstance(value, dict):
                value = value.get("id")
            if isinstance(value, str) and value.isdigit():
                value = int(value)
            if isinstance(value, int):
                normalized.add(value)
        return normalized
