"""运营分析页面与 Open API 共用的 YAML 导入导出流程。"""

from django.db import transaction
from rest_framework import status
from rest_framework.response import Response

from apps.operation_analysis.schemas.import_export_schema import ImportExportValidationError
from apps.operation_analysis.services.import_export import ExportService, ImportService, PrecheckService
from apps.operation_analysis.services.import_export.authorization_service import ImportExportAuthorizationService
from apps.operation_analysis.services.user_messages import oa_message


def export_response(request, data, *, organization_id, current_team, on_authorized=None):
    scope, object_type, object_ids = data["scope"], data["object_type"], data["object_ids"]
    try:
        with transaction.atomic():
            filtered_ids = ImportExportAuthorizationService.filter_export_object_ids(
                request,
                object_type,
                object_ids,
                current_team=current_team,
                allow_partial=ImportExportAuthorizationService.is_legacy_export_dependency_permission_mode(),
            )
            dependencies = ImportExportAuthorizationService.validate_export_dependencies(
                request, scope, object_type, filtered_ids, current_team=current_team
            )
            if on_authorized is not None:
                on_authorized()
            result = ExportService.export_objects(
                scope_type=scope,
                object_type=object_type,
                object_ids=filtered_ids,
                organization_id=organization_id,
                authorized_dependencies=dependencies,
            )
        return Response(result, status=status.HTTP_200_OK)
    except ImportExportValidationError as exc:
        return Response({"result": False, "message": exc.message, "code": exc.code}, status=status.HTTP_400_BAD_REQUEST)


def precheck_import(request, data, *, current_team):
    result = PrecheckService.precheck(
        yaml_content=data["yaml_content"],
        target_directory_id=data.get("target_directory_id"),
        current_team=current_team,
    )
    doc = result.pop("_doc")
    if result["valid"]:
        result = ImportExportAuthorizationService.apply_precheck_permissions(request, doc, result, current_team=current_team)
    return doc, result


def _rejected(errors, message):
    return Response({"success": False, "errors": errors, "message": message}, status=status.HTTP_400_BAD_REQUEST)


def submit_response(request, data, *, current_team, groups, username=None):
    doc, result = precheck_import(request, data, current_team=current_team)
    if not result["valid"]:
        return _rejected(result["errors"], oa_message("messages.precheck_failed", "预检失败，无法执行导入"))

    decisions = {item["object_key"]: item["action"] for item in data.get("conflict_decisions", [])}
    conflicts = result["conflicts"]
    invalid = ImportExportAuthorizationService.validate_conflict_decisions(conflicts, decisions)
    if invalid:
        return _rejected(invalid, oa_message("messages.conflict_decision_invalid", "冲突决策无效"))

    supplements = {}
    for item in data.get("secret_supplements", []):
        supplements.setdefault(item["object_key"], {})[item["field"]] = item["value"]

    ImportExportAuthorizationService.validate_import_submit_permissions(request, doc, conflicts, decisions, current_team=current_team)
    if username is None:
        username = getattr(request.user, "username", "system")
    service = ImportService(
        doc=doc,
        target_directory_id=data.get("target_directory_id"),
        conflict_decisions=decisions,
        secret_supplements=supplements,
        created_by=username,
        updated_by=username,
        groups=groups,
        current_team=current_team,
        is_superuser=bool(getattr(request.user, "is_superuser", False)),
    )
    return Response(service.execute(), status=status.HTTP_200_OK)
