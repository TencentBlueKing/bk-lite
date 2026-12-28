from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.viewsets import ViewSet

from apps.core.utils.team_utils import get_current_team
from apps.operation_analysis.common.audit_log import log_ops_analysis_import_results
from apps.operation_analysis.serializers.import_export_serializers import (
    ExportRequestSerializer,
    ImportPrecheckRequestSerializer,
    ImportSubmitRequestSerializer,
)
from apps.operation_analysis.views.import_export_actions import export_response, precheck_import, submit_response


class ImportExportViewSet(ViewSet):
    @action(detail=False, methods=["post"], url_path="export")
    def export_objects(self, request):
        serializer = ExportRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        return export_response(
            request,
            serializer.validated_data,
            organization_id=getattr(request, "organization_id", 0),
            current_team=self._get_current_team(request),
        )

    @action(detail=False, methods=["post"], url_path="import/precheck")
    def import_precheck(self, request):
        serializer = ImportPrecheckRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        _, result = precheck_import(request, serializer.validated_data, current_team=self._get_current_team(request))
        return Response(result, status=status.HTTP_200_OK)

    @action(detail=False, methods=["post"], url_path="import/submit")
    def import_submit(self, request):
        serializer = ImportSubmitRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        current_team = self._get_current_team(request)
        response = submit_response(
            request, serializer.validated_data, current_team=current_team, groups=[current_team] if current_team else []
        )
        if response.status_code == status.HTTP_200_OK and isinstance(response.data, dict):
            log_ops_analysis_import_results(request, response.data.get("results"))
        return response

    def _get_current_team(self, request) -> int | None:
        current_team = get_current_team(request)
        if current_team:
            try:
                return int(current_team)
            except (ValueError, TypeError):
                pass
        return None
