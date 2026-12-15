from rest_framework import status
from rest_framework.response import Response

from apps.core.decorators.api_permission import HasPermission
from apps.core.utils.viewset_utils import MaintainerViewSet
from apps.node_mgmt.filters.child_config import ChildConfigFilter
from apps.node_mgmt.models import ChildConfig
from apps.node_mgmt.operation_log import log_node, succeeded
from apps.node_mgmt.serializers.child_config import ChildConfigSerializer
from apps.node_mgmt.utils.permission import (
    authorize_mutable_child_config_ids,
    authorize_mutable_collector_configuration_ids,
    get_authorized_child_config_queryset,
    get_mutable_child_config_queryset,
)
from apps.system_mgmt.models.operation_log import OperationLog


class ChildConfigViewSet(MaintainerViewSet):
    queryset = ChildConfig.objects.all()
    serializer_class = ChildConfigSerializer
    filterset_class = ChildConfigFilter

    def get_queryset(self):
        if self.action in {"update", "partial_update", "destroy"}:
            return get_mutable_child_config_queryset(self.request)
        return get_authorized_child_config_queryset(self.request)

    @HasPermission("cloud_region_node-EditMainConfiguration")
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        collector_config = serializer.validated_data["collector_config"]
        _, error_response = authorize_mutable_collector_configuration_ids(request, [collector_config.id])
        if error_response:
            return error_response
        self.perform_create(serializer)
        headers = self.get_success_headers(serializer.data)
        _log_child_config(request, OperationLog.ACTION_CREATE, "新增子配置", serializer.data)
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)

    @HasPermission("cloud_region_node-EditMainConfiguration")
    def update(self, request, *args, **kwargs):
        return self._update(request, partial=False, *args, **kwargs)

    @HasPermission("cloud_region_node-EditMainConfiguration")
    def partial_update(self, request, *args, **kwargs):
        return self._update(request, partial=True, *args, **kwargs)

    @HasPermission("cloud_region_node-EditMainConfiguration")
    def destroy(self, request, *args, **kwargs):
        _, error_response = authorize_mutable_child_config_ids(request, [kwargs["pk"]])
        if error_response:
            return error_response
        instance = self.get_object()
        child_id = instance.id
        collect_type = instance.collect_type
        config_type = instance.config_type
        response = super().destroy(request, *args, **kwargs)
        if succeeded(response):
            log_node(
                request,
                OperationLog.ACTION_DELETE,
                "删除子配置",
                target_type="child_config",
                target_id=child_id,
                target_name=collect_type,
                detail={"id": child_id, "collect_type": collect_type, "config_type": config_type},
            )
        return response

    def _update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)

        collector_config = serializer.validated_data.get("collector_config")
        if collector_config and collector_config.id != instance.collector_config_id:
            return Response({"result": False, "message": "collector_config cannot be modified"}, status=status.HTTP_400_BAD_REQUEST)

        self.perform_update(serializer)

        if getattr(instance, "_prefetched_objects_cache", None):
            instance._prefetched_objects_cache = {}

        _log_child_config(request, OperationLog.ACTION_UPDATE, "编辑子配置", serializer.data)
        return Response(serializer.data)


def _log_child_config(request, action_type, summary, payload):
    data = payload if isinstance(payload, dict) else {}
    log_node(
        request,
        action_type,
        summary,
        target_type="child_config",
        target_id=data.get("id") or "",
        target_name=data.get("collect_type") or "",
        detail={
            "id": data.get("id"),
            "collect_type": data.get("collect_type"),
            "config_type": data.get("config_type"),
        },
    )
