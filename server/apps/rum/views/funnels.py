from __future__ import annotations

from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.decorators.api_permission import HasPermission
from apps.rum.operation_log import log_rum
from apps.rum.services.control import ControlError
from apps.rum.services.funnels import FunnelsService
from apps.rum.services.validation import ValidationError
from apps.rum.views.http import actor_from_request, control_error_response
from apps.system_mgmt.models.operation_log import OperationLog


def _service() -> FunnelsService:
    return FunnelsService()


class RumFunnelViewSet(viewsets.ViewSet):
    lookup_value_regex = r"[^/]+"

    @HasPermission("funnels-View")
    def list(self, request):
        return Response(_service().list_funnels())

    @HasPermission("funnels-Operate")
    def create(self, request):
        try:
            saved = _service().create_funnel(actor_from_request(request), request.data)
            log_rum(
                request,
                OperationLog.ACTION_CREATE,
                "新增漏斗",
                target_type="rum_funnel",
                target_id=(saved or {}).get("id"),
                target_name=(saved or {}).get("name"),
                detail={"id": (saved or {}).get("id"), "application": (saved or {}).get("application")},
            )
            return Response(saved)
        except ValidationError as exc:
            return Response({"code": "invalid_argument", "message": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except ControlError as exc:
            return control_error_response(exc)

    @HasPermission("funnels-Operate")
    def update(self, request, pk=None):
        try:
            saved = _service().update_funnel(actor_from_request(request), pk, request.data)
            log_rum(
                request,
                OperationLog.ACTION_UPDATE,
                "编辑漏斗",
                target_type="rum_funnel",
                target_id=pk,
                target_name=(saved or {}).get("name"),
                detail={"id": pk, "application": (saved or {}).get("application")},
            )
            return Response(saved)
        except ValidationError as exc:
            return Response({"code": "invalid_argument", "message": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except ControlError as exc:
            return control_error_response(exc)

    @HasPermission("funnels-Operate")
    def destroy(self, request, pk=None):
        try:
            _service().delete_funnel(pk)
            log_rum(
                request,
                OperationLog.ACTION_DELETE,
                "删除漏斗",
                target_type="rum_funnel",
                target_id=pk,
                detail={"id": pk},
            )
            return Response(status=status.HTTP_204_NO_CONTENT)
        except ControlError as exc:
            return control_error_response(exc)

    @action(methods=["get"], detail=True, url_path="reach")
    @HasPermission("funnels-View")
    def reach(self, request, pk=None):
        try:
            return Response(_service().funnel_reach(actor_from_request(request), pk, request.query_params))
        except ValidationError as exc:
            return Response({"code": "invalid_argument", "message": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except ControlError as exc:
            return control_error_response(exc)
