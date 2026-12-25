from __future__ import annotations

from rest_framework import status, viewsets
from rest_framework.response import Response

from apps.core.decorators.api_permission import HasPermission
from apps.core.operation_log import OperationAction
from apps.core.utils.drf_response import drf_coded_message
from apps.rum.operation_log import log_rum
from apps.rum.services.compliance import ComplianceService
from apps.rum.services.control import ControlError
from apps.rum.services.validation import ValidationError
from apps.rum.views.http import actor_from_request, control_error_response, with_revision


def _service() -> ComplianceService:
    return ComplianceService()


class RumComplianceViewSet(viewsets.ViewSet):
    @HasPermission("compliance-View")
    def list(self, request):
        try:
            return Response(_service().list_jobs(request.query_params, actor=actor_from_request(request)))
        except ValidationError as exc:
            return drf_coded_message("invalid_argument", str(exc), status=status.HTTP_400_BAD_REQUEST)
        except ControlError as exc:
            return control_error_response(exc)

    @HasPermission("compliance-Operate")
    def create(self, request):
        try:
            revision, data = _service().erase(actor_from_request(request), request.data)
            ledger = data.get("ledger") if isinstance(data, dict) and isinstance(data.get("ledger"), dict) else {}
            application = request.data.get("application")
            log_rum(
                request,
                OperationAction.EXECUTE,
                "创建 RUM 合规擦除任务",
                target_type="rum_compliance",
                target_id=ledger.get("id") or application,
                target_name=application,
                detail={"application": application, "id": ledger.get("id")},
            )
            return with_revision(Response(data), revision)
        except ValidationError as exc:
            return drf_coded_message("invalid_argument", str(exc), status=status.HTTP_400_BAD_REQUEST)
        except ControlError as exc:
            return control_error_response(exc)
