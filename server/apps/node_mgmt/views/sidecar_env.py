from rest_framework import mixins
from rest_framework.decorators import action
from rest_framework.viewsets import GenericViewSet

from apps.core.decorators.api_permission import HasPermission
from apps.core.utils.web_utils import WebUtils
from apps.node_mgmt.filters.sidecar_env import SidecarEnvFilter
from apps.node_mgmt.models.cloud_region import SidecarEnv
from apps.node_mgmt.operation_log import batch_summary, log_node, succeeded
from apps.node_mgmt.serializers.sidecar_env import BulkDeleteEnvVariableSerializer, EnvVariableCreateSerializer, SidecarEnvSerializer
from apps.system_mgmt.models.operation_log import OperationLog


class SidecarEnvViewSet(mixins.CreateModelMixin, mixins.UpdateModelMixin, mixins.DestroyModelMixin, mixins.ListModelMixin, GenericViewSet):
    queryset = SidecarEnv.objects.all()
    serializer_class = SidecarEnvSerializer
    filterset_class = SidecarEnvFilter
    search_fields = ["key", "description"]

    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("cloud_region_env-Edit")
    def create(self, request, *args, **kwargs):
        self.serializer_class = EnvVariableCreateSerializer
        response = super().create(request, *args, **kwargs)
        if succeeded(response):
            _log_env(request, OperationLog.ACTION_CREATE, "新增环境变量", getattr(response, "data", None))
        return response

    @HasPermission("cloud_region_env-Edit")
    def partial_update(self, request, *args, **kwargs):
        return super().partial_update(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        response = super().update(request, *args, **kwargs)
        if succeeded(response):
            _log_env(request, OperationLog.ACTION_UPDATE, "编辑环境变量", getattr(response, "data", None))
        return response

    @HasPermission("cloud_region_env-Delete")
    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        env_id = instance.id
        env_key = instance.key
        response = super().destroy(request, *args, **kwargs)
        if succeeded(response):
            log_node(
                request,
                OperationLog.ACTION_DELETE,
                "删除环境变量",
                target_type="sidecar_env",
                target_id=env_id,
                target_name=env_key,
                detail={"id": env_id, "key": env_key},
            )
        return response

    @HasPermission("cloud_region_env-Delete")
    @action(detail=False, methods=["post"], url_path="bulk_delete")
    def bulk_delete(self, request):
        serializer = BulkDeleteEnvVariableSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ids = serializer.validated_data["ids"]
        deleted_count, _ = SidecarEnv.objects.filter(id__in=ids).delete()
        log_node(
            request,
            OperationLog.ACTION_DELETE,
            batch_summary("批量删除环境变量", len(ids)),
            target_type="sidecar_env",
            detail={"ids": list(ids), "total": len(ids)},
        )
        return WebUtils.response_success({"success": True, "message": f"成功删除数量: {deleted_count}"})


def _log_env(request, action_type, summary, payload):
    data = payload if isinstance(payload, dict) else {}
    log_node(
        request,
        action_type,
        summary,
        target_type="sidecar_env",
        target_id=data.get("id") or "",
        target_name=data.get("key") or "",
        detail={"id": data.get("id"), "key": data.get("key")},
    )
