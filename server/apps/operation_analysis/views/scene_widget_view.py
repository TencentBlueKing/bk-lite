from django.apps import apps
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.viewsets import ViewSet

from apps.core.decorators.api_permission import HasPermission
from apps.operation_analysis.serializers.scene_widget_serializers import (
    Application3DAlarmDetailRequestSerializer,
    Application3DApplicationDetailRequestSerializer,
    Application3DArchitectureRequestSerializer,
    Application3DMetricRequestSerializer,
    Application3DWallRequestSerializer,
    ApplicationTopologyRequestSerializer,
    DashboardScenePermissionBatchSerializer,
    NetworkStatusTopologyRequestSerializer,
    RelatedTopologyRequestSerializer,
    Room3DLayoutRequestSerializer,
    Room3DRoomsRequestSerializer,
)
from apps.operation_analysis.services.application3d.errors import Application3DError, Application3DSourceFailure
from apps.operation_analysis.services.application_topology import ApplicationTopologyError, ApplicationTopologyService
from apps.operation_analysis.services.dashboard_scene_permission import batch_check_dashboard_scene_permissions
from apps.operation_analysis.services.network_status_topology import NetworkStatusTopologyService
from apps.operation_analysis.services.related_topology import RelatedTopologyError, RelatedTopologyService
from apps.operation_analysis.services.room3d import Room3DError, Room3DService


class SceneWidgetViewSet(ViewSet):
    _APPLICATION3D_ERROR_STATUS = {
        "invalid_request": status.HTTP_400_BAD_REQUEST,
        "permission_denied": status.HTTP_403_FORBIDDEN,
        "not_found": status.HTTP_404_NOT_FOUND,
        "scope_changed": status.HTTP_409_CONFLICT,
        "unsupported_model": status.HTTP_400_BAD_REQUEST,
        "source_failure": status.HTTP_502_BAD_GATEWAY,
        "cmdb_relation_expand_failed": status.HTTP_502_BAD_GATEWAY,
        "capacity_exceeded": status.HTTP_422_UNPROCESSABLE_ENTITY,
    }

    @classmethod
    def application3d_error_response(cls, exc: Application3DError):
        return Response(
            {"code": exc.code, "detail": exc.message, **exc.extra},
            status=cls._APPLICATION3D_ERROR_STATUS.get(exc.code, status.HTTP_500_INTERNAL_SERVER_ERROR),
        )

    @HasPermission("view-View")
    @action(detail=False, methods=["post"], url_path="network_status_topology")
    def network_status_topology(self, request):
        serializer = NetworkStatusTopologyRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        result = NetworkStatusTopologyService.build(
            request=request,
            inst_uuids=[str(value) for value in data["inst_uuids"]],
            node_limit=data["node_limit"],
            depth=data.get("depth"),
        )
        return Response(result)

    def _query_application3d(self, request, serializer_class, operation):
        wall = operation == "wall"
        serializer = serializer_class(data=(request.data or {}) if wall else request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if not apps.is_installed("apps.cmdb") or not apps.is_installed("apps.monitor"):
            return self.application3d_error_response(Application3DSourceFailure())

        from apps.operation_analysis.services.application3d import Application3DQueryService

        application_id = data.get("application_id")
        params = {"application_id": str(application_id) if application_id else None}
        if wall:
            params["applied_filters"] = data.get("applied_filters")
        if "alarm_id" in data:
            params["alarm_id"] = data["alarm_id"]
        try:
            return Response(getattr(Application3DQueryService, operation)(request, **params))
        except Application3DError as exc:
            return self.application3d_error_response(exc)

    @HasPermission("view-View")
    @action(detail=False, methods=["post"], url_path="application3d/wall")
    def application3d_wall(self, request):
        return self._query_application3d(request, Application3DWallRequestSerializer, "wall")

    @HasPermission("view-View")
    @action(detail=False, methods=["post"], url_path="application3d/application_detail")
    def application3d_application_detail(self, request):
        return self._query_application3d(request, Application3DApplicationDetailRequestSerializer, "application_detail")

    @HasPermission("view-View")
    @action(detail=False, methods=["post"], url_path="application3d/architecture")
    def application3d_architecture(self, request):
        return self._query_application3d(request, Application3DArchitectureRequestSerializer, "architecture")

    @HasPermission("view-View")
    @action(detail=False, methods=["post"], url_path="application3d/alarm_detail")
    def application3d_alarm_detail(self, request):
        return self._query_application3d(request, Application3DAlarmDetailRequestSerializer, "alarm_detail")

    @action(detail=False, methods=["post"], url_path="dashboard_scene_permissions")
    def dashboard_scene_permissions(self, request):
        serializer = DashboardScenePermissionBatchSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        results = batch_check_dashboard_scene_permissions(request, serializer.validated_data["checks"])
        return Response({"results": results})

    @action(detail=False, methods=["post"], url_path="related_topology")
    def related_topology(self, request):
        """只读关联拓扑拼图。对象读权限走 CMDB NATS user_info，不绑运营分析 view-View。"""
        serializer = RelatedTopologyRequestSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        try:
            return Response(
                RelatedTopologyService.build(
                    request,
                    inst_uuid=serializer.validated_data["inst_uuid"],
                )
            )
        except RelatedTopologyError as exc:
            return Response(
                {"code": exc.code, "detail": exc.message},
                status=self._APPLICATION3D_ERROR_STATUS.get(exc.code, status.HTTP_500_INTERNAL_SERVER_ERROR),
            )

    @action(detail=False, methods=["post"], url_path="application_topology")
    def application_topology(self, request):
        """只读应用拓扑。对象读权限走 CMDB NATS user_info，不绑运营分析 view-View。"""
        serializer = ApplicationTopologyRequestSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        try:
            return Response(
                ApplicationTopologyService.build(
                    request,
                    inst_uuid=serializer.validated_data["inst_uuid"],
                    depth=serializer.validated_data["depth"],
                )
            )
        except ApplicationTopologyError as exc:
            return Response(
                {"code": exc.code, "detail": exc.message},
                status=self._APPLICATION3D_ERROR_STATUS.get(exc.code, status.HTTP_500_INTERNAL_SERVER_ERROR),
            )

    def _room3d_error_response(self, exc: Room3DError):
        return Response(
            {"code": exc.code, "detail": exc.message},
            status=self._APPLICATION3D_ERROR_STATUS.get(exc.code, status.HTTP_500_INTERNAL_SERVER_ERROR),
        )

    @HasPermission("view-View")
    @action(detail=False, methods=["post"], url_path="room3d/rooms")
    def room3d_rooms(self, request):
        serializer = Room3DRoomsRequestSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        try:
            return Response(Room3DService.list_rooms(request))
        except Room3DError as exc:
            return self._room3d_error_response(exc)

    @HasPermission("view-View")
    @action(detail=False, methods=["post"], url_path="room3d/layout")
    def room3d_layout(self, request):
        serializer = Room3DLayoutRequestSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)
        try:
            return Response(
                Room3DService.layout(
                    request,
                    server_room_id=str(serializer.validated_data["server_room_id"]),
                )
            )
        except Room3DError as exc:
            return self._room3d_error_response(exc)

    @HasPermission("view-View")
    @action(detail=False, methods=["post"], url_path="application3d/metric")
    def application3d_metric(self, request):
        return self._query_application3d(request, Application3DMetricRequestSerializer, "metric_series")
