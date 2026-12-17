from django.core.cache import cache
from rest_framework import status
from rest_framework.response import Response
from rest_framework.viewsets import ModelViewSet

from apps.core.decorators.api_permission import HasPermission
from apps.core.utils.loader import LanguageLoader
from apps.node_mgmt.constants.collector import CollectorConstants
from apps.node_mgmt.constants.language import LanguageConstants
from apps.node_mgmt.filters.collector import CollectorFilter
from apps.node_mgmt.models.sidecar import Collector
from apps.node_mgmt.operation_log import log_node, succeeded
from apps.node_mgmt.serializers.collector import CollectorSerializer
from apps.node_mgmt.utils.architecture import display_cpu_architecture
from apps.system_mgmt.models.operation_log import OperationLog


class CollectorViewSet(ModelViewSet):
    queryset = Collector.objects.exclude(id__in=CollectorConstants.IGNORE_COLLECTORS)
    serializer_class = CollectorSerializer
    filterset_class = CollectorFilter

    @HasPermission("collector_list-View")
    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        serializer = self.get_serializer(queryset, many=True)
        results = serializer.data

        lan = LanguageLoader(app=LanguageConstants.APP, default_lang=request.user.locale)
        for result in results:
            self._decorate_result(result, lan)
        from apps.node_mgmt.services.collector_release.service import CollectorReleaseService

        results = CollectorReleaseService.annotate_collectors(results)

        page = self.paginate_queryset(results)
        if page is not None:
            return self.get_paginated_response(page)

        return Response(results)

    @HasPermission("collector_list-View")
    def retrieve(self, request, *args, **kwargs):
        response = super().retrieve(request, *args, **kwargs)
        lan = LanguageLoader(app=LanguageConstants.APP, default_lang=request.user.locale)
        self._decorate_result(response.data, lan)
        from apps.node_mgmt.services.collector_release.service import CollectorReleaseService

        CollectorReleaseService.annotate_collectors([response.data])
        return response

    @staticmethod
    def _decorate_result(result, lan):
        collector_key = result.get("id", "")
        name_key = f"{LanguageConstants.COLLECTOR}.{collector_key}.name"
        desc_key = f"{LanguageConstants.COLLECTOR}.{collector_key}.description"
        arch_display = display_cpu_architecture(result.get("cpu_architecture") or "")

        base_display_name = lan.get(name_key) or result.get("name", "")
        if arch_display != "--":
            result["display_name"] = f"{base_display_name}（{arch_display}）"
        else:
            result["display_name"] = base_display_name
        result["display_introduction"] = lan.get(desc_key) or result.get("introduction", "")
        result["architecture_display"] = arch_display

    @staticmethod
    def _invalidate_collectors_etag():
        cache.delete("collectors_etag")

    @HasPermission("collector_list-Add")
    def create(self, request, *args, **kwargs):
        data = request.data
        data.update(is_pre=False)
        serializer = self.get_serializer(data=data)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)

        self._invalidate_collectors_etag()

        headers = self.get_success_headers(serializer.data)
        _log_collector(request, OperationLog.ACTION_CREATE, "新增采集器", serializer.data)
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)

    @HasPermission("collector_list-Edit")
    def update(self, request, *args, **kwargs):
        response = super().update(request, *args, **kwargs)
        self._invalidate_collectors_etag()
        if succeeded(response):
            _log_collector(request, OperationLog.ACTION_UPDATE, "编辑采集器", getattr(response, "data", None))
        return response

    @HasPermission("collector_list-Delete")
    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        collector_id = instance.id
        collector_name = instance.name
        response = super().destroy(request, *args, **kwargs)
        self._invalidate_collectors_etag()
        if succeeded(response):
            log_node(
                request,
                OperationLog.ACTION_DELETE,
                "删除采集器",
                target_type="collector",
                target_id=collector_id,
                target_name=collector_name,
                detail={"id": collector_id},
            )
        return response


def _log_collector(request, action_type, summary, payload):
    data = payload if isinstance(payload, dict) else {}
    log_node(
        request,
        action_type,
        summary,
        target_type="collector",
        target_id=data.get("id") or "",
        target_name=data.get("name") or "",
        detail={"id": data.get("id")},
    )
