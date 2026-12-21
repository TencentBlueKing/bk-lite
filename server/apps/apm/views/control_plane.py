import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from decimal import Decimal

from django.db import transaction
from django.db.models import Count, Prefetch, Q, QuerySet
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response

from apps.apm.adapters import (
    SystemMgmtNotificationDispatcher,
    TelemetryQueryTooLarge,
    TelemetryStoreUnavailable,
    VictoriaTracesTelemetryStore,
    telemetry_error_payload,
)
from apps.apm.adapters.aggregate_red import apm_availability_slo_store, apm_entry_red_store
from apps.apm.adapters.errors import QUERY_TOO_LARGE_CODE, TELEMETRY_UNAVAILABLE_CODE
from apps.apm.models import (
    ApmAlert,
    ApmAlertOutbox,
    ApmApplication,
    ApmApplicationOrganization,
    ApmEventSnapshot,
    ApmPolicy,
    ApmPolicyNotificationTarget,
    ApmPolicyOrganization,
    ApmService,
    ApmServiceInstance,
    ApmServiceInstanceOrganization,
    ApmServiceOrganization,
    ApmSlo,
)
from apps.apm.operation_log import log_apm
from apps.apm.pagination import ApmCatalogPagination
from apps.apm.renderers import ApmRenderer
from apps.apm.serializers import (
    ApmAlertAssignSerializer,
    ApmAlertQuerySerializer,
    ApmApplicationSerializer,
    ApmEventQuerySerializer,
    ApmPolicySerializer,
    ApmServiceInstanceSerializer,
    ApmServiceSerializer,
    ApmSloSerializer,
    ApplicationMutationSerializer,
    CatalogListQuerySerializer,
    IngestSnippetSerializer,
    InstanceCatalogListQuerySerializer,
    NotificationDeliveryQuerySerializer,
    NotificationDeliveryRetrySerializer,
    NotificationRecipientQuerySerializer,
    OrganizationAssignmentSerializer,
    ServiceErrorBreakdownQuerySerializer,
    ServiceMetricBatchSerializer,
    ServiceMetricQuerySerializer,
)
from apps.apm.services import (
    ApmAlertMetricSnapshotStore,
    ApmEventSnapshotStore,
    DeliveryStateConflict,
    DjangoApmAlertService,
    DjangoApmApplicationService,
    DjangoApmEventReader,
    DjangoApmPolicyService,
    DjangoApmReliabilityService,
    DjangoIntegrationConfigurationService,
    DjangoNotificationDeliveryService,
    DjangoTelemetryCatalogService,
    DjangoTelemetryQueryService,
    NotificationChannelDirectory,
)
from apps.apm.services.access import (
    current_organization_id,
    filter_current_organization,
    scope_catalog_queryset,
    validate_assignable_organizations,
    visible_organization_ids,
)
from apps.apm.services.alerts import AlertHandlerConflict, AlertHandlerForbidden, AlertHandlerInvalid
from apps.apm.services.contracts import IngestSnippetRequest, MetricDataState, ServiceErrorBreakdownQuery, ServiceMetricQuery, ServiceRed
from apps.apm.services.integration_configuration import CloudRegionConfigurationError
from apps.apm.services.probe_artifacts import ProbeArtifactNotFound, ProbeSelectionError, resolve_probe_artifact_name
from apps.apm.services.status import ACTIVE_WINDOW, ARCHIVE_WINDOW
from apps.apm.utils.locale_text import public_detail, request_text
from apps.core.decorators.api_permission import HasPermission
from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.logger import apm_logger as logger
from apps.core.utils.user_group import normalize_user_group_ids
from apps.rpc.node_mgmt import NodeMgmt
from apps.system_mgmt.models.operation_log import OperationLog

MAX_CATALOG_KEYWORD_TOKENS = 8
MAX_METRIC_BATCH_TARGETS = 40
METRIC_BATCH_WORKERS = 8


def _service_red_payload(service_id: str, environment: str, started_at, ended_at, red) -> dict:
    return {
        "service_id": str(service_id),
        "environment": environment,
        "started_at": started_at,
        "ended_at": ended_at,
        "data_state": str(MetricDataState.NO_DATA if red.request_rate is None else MetricDataState.AVAILABLE),
        "request_rate": red.request_rate,
        "error_rate": red.error_rate,
        "p95_ms": red.p95_ms,
        "p99_ms": red.p99_ms,
        "request_count": red.request_count,
        "error_count": red.error_count,
        "max_ms": red.max_ms,
        "timeseries": [
            {
                "timestamp": point.timestamp,
                "request_rate": point.request_rate,
                "error_rate": point.error_rate,
                "p95_ms": point.p95_ms,
                "p99_ms": point.p99_ms,
                "max_ms": point.max_ms,
            }
            for point in red.timeseries
        ],
        "top_endpoints": [
            {
                "endpoint": endpoint.endpoint,
                "request_rate": endpoint.request_rate,
                "error_rate": endpoint.error_rate,
                "p95_ms": endpoint.p95_ms,
                "p99_ms": endpoint.p99_ms,
            }
            for endpoint in red.top_endpoints
        ],
    }


def _grouped_metric_batch(request, data, targets, services) -> list[dict] | None:
    """明细关闭且聚合覆盖时，整批只做一次分组读取。未覆盖返回 None，调用方保持逐目标路径。"""
    if bool(data.get("include_breakdown", True)):
        return None
    reader = getattr(apm_entry_red_store(), "grouped_red", None)
    if not callable(reader):
        return None
    items: list[dict | None] = [None] * len(targets)
    visible = []
    for index, target in enumerate(targets):
        service = services.get(str(target["service_id"]))
        if service is None:
            items[index] = {
                "service_id": str(target["service_id"]),
                "environment": target["environment"],
                "ok": False,
                "code": "not_found",
                "detail": request_text(request, "error.service_invisible"),
            }
            continue
        if not str(service.name).strip():
            items[index] = {
                "service_id": str(service.id),
                "environment": target["environment"],
                "ok": False,
                "code": "invalid_query",
                "detail": "service.name 不能为空",
            }
            continue
        visible.append((index, service, target))
    if not visible:
        return items
    try:
        grouped = reader(
            [(service.namespace, service.name) for _index, service, _target in visible],
            data["started_at"],
            data["ended_at"],
            include_overview=False,
            overview_points=0,
        )
    except TelemetryStoreUnavailable as exc:
        payload = telemetry_error_payload(exc)
        for index, service, target in visible:
            items[index] = {
                "service_id": str(service.id),
                "environment": target["environment"],
                "ok": False,
                **payload,
            }
        return items
    if grouped is None:
        return None
    for index, service, target in visible:
        environment = target["environment"] or "unknown"
        red = grouped.by_target.get((service.namespace, service.name, environment))
        if red is None:
            red = ServiceRed(None, None, None, None)
        payload = _service_red_payload(service.id, target["environment"], data["started_at"], data["ended_at"], red)
        payload["ok"] = True
        payload["entry_truncated"] = (service.namespace, service.name) in grouped.truncated_services
        items[index] = payload
    return items


def _catalog_list_params(view) -> dict:
    if view.action != "list":
        return {}
    serializer_class = getattr(view, "list_query_serializer", CatalogListQuerySerializer)
    serializer = serializer_class(data=view.request.query_params, context={"request": view.request})
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def _filter_catalog_keyword(queryset, keyword: str, fields: tuple[str, ...]):
    for token in keyword.split()[:MAX_CATALOG_KEYWORD_TOKENS]:
        token_query = Q()
        for field in fields:
            token_query |= Q(**{f"{field}__icontains": token})
        queryset = queryset.filter(token_query)
    return queryset


def _filter_catalog_status(queryset, requested_status: str | None, include_archived: bool):
    now = timezone.now()
    if requested_status == "active":
        return queryset.filter(archived_at__isnull=True, last_seen_at__gte=now - ACTIVE_WINDOW)
    if requested_status == "silent":
        return queryset.filter(
            archived_at__isnull=True,
            last_seen_at__lt=now - ACTIVE_WINDOW,
            last_seen_at__gt=now - ARCHIVE_WINDOW,
        )
    if requested_status == "archived":
        return queryset.filter(archived_at__isnull=False)
    if not include_archived:
        return queryset.filter(archived_at__isnull=True)
    return queryset


def _filter_instance_status(queryset, requested_status: str | None):
    cutoff = timezone.now() - ACTIVE_WINDOW
    if requested_status == "active":
        return queryset.filter(last_seen_at__gte=cutoff)
    if requested_status == "silent":
        return queryset.filter(last_seen_at__lt=cutoff)
    return queryset


def _notification_actor_context(request, organization_id: int) -> dict:
    include_children = request.COOKIES.get("include_children", "0") == "1"
    return {
        "app": "apm",
        "username": request.user.username,
        "domain": request.user.domain,
        "current_team": organization_id,
        "include_children": include_children,
        "is_superuser": request.user.is_superuser,
        "group_list": normalize_user_group_ids(getattr(request.user, "group_list", [])),
    }


class ApmApplicationViewSet(viewsets.GenericViewSet):
    renderer_classes = (ApmRenderer,)
    serializer_class = ApmApplicationSerializer
    service = DjangoApmApplicationService()

    def get_queryset(self) -> QuerySet[ApmApplication]:
        queryset = (
            ApmApplication.objects.prefetch_related("organization_links")
            .annotate(service_count=Count("services", distinct=True))
            .filter(is_builtin=False)
        )
        return scope_catalog_queryset(
            queryset,
            self.request,
            "organization_links",
            ApmApplicationOrganization,
            fk_name="application_id",
            for_list=self.action == "list",
        )

    @HasPermission("applications-View,integration_add-View,services-View,integration_instances-View")
    def list(self, request, *args, **kwargs):
        return Response(self.get_serializer(self.get_queryset(), many=True).data)

    @HasPermission("applications-View,integration_add-View")
    def retrieve(self, request, *args, **kwargs):
        return Response(self.get_serializer(self.get_object()).data)

    @HasPermission("applications-Operate")
    def create(self, request, *args, **kwargs):
        serializer = ApplicationMutationSerializer(data=request.data, context={"creating": True, "request": request})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            validate_assignable_organizations(request, data["organization_ids"])
        except PermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        application = self.service.create(
            application_id=data["application_id"],
            name=data["name"],
            description=data.get("description", ""),
            organization_ids=data["organization_ids"],
            actor=request.user.username,
        )
        log_apm(
            request,
            OperationLog.ACTION_CREATE,
            "新增 APM 应用",
            target_type="apm_application",
            target_id=application.id,
            target_name=application.name,
            detail={"application_id": application.application_id},
        )
        return Response(self.get_serializer(application).data, status=status.HTTP_201_CREATED)

    @HasPermission("applications-Operate")
    def update(self, request, *args, **kwargs):
        application = self.get_object()
        payload = {key: value for key, value in request.data.items() if key != "application_id"}
        serializer = ApplicationMutationSerializer(data=payload, context={"request": request})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            validate_assignable_organizations(request, data["organization_ids"])
        except PermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        updated = self.service.update(
            application.id,
            name=data["name"],
            description=data.get("description", ""),
            organization_ids=data["organization_ids"],
            actor=request.user.username,
        )
        log_apm(
            request,
            OperationLog.ACTION_UPDATE,
            "编辑 APM 应用",
            target_type="apm_application",
            target_id=updated.id,
            target_name=updated.name,
            detail={"application_id": updated.application_id},
        )
        return Response(self.get_serializer(updated).data)

    partial_update = update

    @HasPermission("applications-Operate")
    def destroy(self, request, *args, **kwargs):
        application = self.get_object()
        application_id = application.application_id
        application_name = application.name
        target_id = application.id
        try:
            self.service.delete(application.id, actor=request.user.username)
        except ValueError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        log_apm(
            request,
            OperationLog.ACTION_DELETE,
            "删除 APM 应用",
            target_type="apm_application",
            target_id=target_id,
            target_name=application_name,
            detail={"application_id": application_id},
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class ApmIntegrationConfigurationViewSet(viewsets.GenericViewSet):
    renderer_classes = (ApmRenderer,)
    service = DjangoIntegrationConfigurationService()

    @action(methods=("get",), detail=False)
    @HasPermission("integration_add-View")
    def regions(self, request, *args, **kwargs):
        try:
            return Response(self.service.list_regions(NodeMgmt()))
        except CloudRegionConfigurationError as exc:
            return Response({"code": exc.code, "detail": public_detail(exc, request)}, status=status.HTTP_502_BAD_GATEWAY)
        except Exception as exc:
            logger.warning("APM cloud region listing failed: %s", type(exc).__name__)
            return Response(
                {"code": "cloud_region_unavailable", "detail": request_text(request, "error.cloud_region_catalog_unavailable")},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

    @HasPermission("integration_add-View")
    def create(self, request, *args, **kwargs):
        serializer = IngestSnippetSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        organization_id = current_organization_id(request)
        if organization_id is None:
            return Response({"detail": request_text(request, "error.organization_out_of_scope")}, status=status.HTTP_403_FORBIDDEN)
        applications = filter_current_organization(
            ApmApplication.objects.filter(is_builtin=False),
            request,
            "organization_links",
        )
        application = get_object_or_404(applications, application_id=data["application_id"])
        probe_artifact_name = resolve_probe_artifact_name(
            data["language"],
            data.get("probe_platform", "linux"),
        )
        try:
            endpoints = self.service.resolve_region(
                NodeMgmt(),
                data["cloud_region_id"],
                organization_ids=[organization_id],
                include_probe_download=bool(probe_artifact_name),
                probe_artifact_name=probe_artifact_name,
            )
        except CloudRegionConfigurationError as exc:
            response_status = (
                status.HTTP_404_NOT_FOUND
                if exc.code in {"cloud_region_not_found", "cloud_region_receiver_unavailable", "probe_download_unavailable"}
                else status.HTTP_400_BAD_REQUEST
            )
            return Response({"code": exc.code, "detail": public_detail(exc, request)}, status=response_status)
        except Exception as exc:
            logger.warning("APM cloud region endpoint resolution failed: %s", type(exc).__name__)
            return Response(
                {"code": "cloud_region_unavailable", "detail": request_text(request, "error.cloud_region_config_unavailable")},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        try:
            snippet = self.service.render_snippet(
                IngestSnippetRequest(
                    language=data["language"],
                    runtime=data["runtime"],
                    endpoint=endpoints.http_endpoint,
                    service_namespace=application.application_id,
                    service_name=data["service_name"],
                    service_version=data.get("service_version", ""),
                    environment=data["environment"],
                    probe_download_url=endpoints.probe_download_url,
                    sample_rate=data.get("sample_rate", 100),
                    probe_platform=data.get("probe_platform", "linux"),
                    process_executable=data.get("process_executable", ""),
                )
            )
        except ProbeSelectionError as exc:
            return Response(
                {"code": exc.code, "detail": request_text(request, f"error.{exc.code}")},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except ProbeArtifactNotFound:
            return Response(
                {
                    "code": "probe_artifact_not_found",
                    "detail": request_text(request, "error.probe_artifact_missing"),
                },
                status=status.HTTP_404_NOT_FOUND,
            )
        except Exception as exc:
            logger.warning("APM ingest snippet rendering failed: %s", type(exc).__name__)
            return Response(
                {
                    "code": "probe_artifact_unavailable",
                    "detail": request_text(request, "error.probe_artifact_unavailable"),
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response(
            {
                "application_id": application.application_id,
                "application_name": application.name,
                "cloud_region": {"id": endpoints.region_id, "name": endpoints.region_name},
                "http_endpoint": f"{endpoints.http_endpoint}/v1/traces",
                "environment": snippet.environment,
                "code": snippet.code,
            }
        )


class ApmServiceViewSet(viewsets.ReadOnlyModelViewSet):
    renderer_classes = (ApmRenderer,)
    serializer_class = ApmServiceSerializer
    catalog = DjangoTelemetryCatalogService()
    pagination_class = ApmCatalogPagination

    def get_queryset(self) -> QuerySet[ApmService]:
        params = _catalog_list_params(self)
        queryset = (
            ApmService.objects.filter(application__isnull=False)
            .select_related("application")
            .prefetch_related(
                "organization_links",
                Prefetch("instances", queryset=ApmServiceInstance.objects.order_by("environment", "id")),
            )
        )
        if self.action == "list":
            queryset = _filter_catalog_status(queryset, params.get("status"), params["include_archived"])
            if params.get("application"):
                queryset = queryset.filter(application__application_id=params["application"])
            if params.get("environment"):
                queryset = queryset.filter(instances__environment=params["environment"])
            if params.get("started_at"):
                queryset = queryset.filter(last_seen_at__gte=params["started_at"])
            if params.get("ended_at"):
                queryset = queryset.filter(last_seen_at__lte=params["ended_at"])
            if params.get("keyword"):
                queryset = _filter_catalog_keyword(
                    queryset,
                    params["keyword"],
                    ("namespace", "name", "application__application_id", "application__name"),
                )
        elif self.action != "restore" and self.request.query_params.get("include_archived") != "true":
            queryset = queryset.filter(archived_at__isnull=True)
        return scope_catalog_queryset(
            queryset,
            self.request,
            "organization_links",
            ApmServiceOrganization,
            fk_name="service_id",
            for_list=self.action == "list",
        ).order_by("-last_seen_at", "id")

    @HasPermission("services-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("services-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @action(methods=("put",), detail=True, url_path="organizations")
    @HasPermission("services-Operate")
    def organizations(self, request, *args, **kwargs):
        service = self.get_object()
        serializer = OrganizationAssignmentSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        organization_ids = serializer.validated_data["organization_ids"]
        try:
            validate_assignable_organizations(request, organization_ids)
        except PermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        updated = self.catalog.set_service_organizations(
            service.id,
            organization_ids,
            actor=request.user.username,
        )
        log_apm(
            request,
            OperationLog.ACTION_UPDATE,
            "修改 APM 服务组织",
            target_type="apm_service",
            target_id=service.id,
            target_name=service.name,
            detail={"organization_ids": organization_ids},
        )
        return Response(self.get_serializer(updated).data)

    @action(methods=("post",), detail=True)
    @HasPermission("services-Operate")
    def archive(self, request, *args, **kwargs):
        service = self.get_object()
        archived = self.catalog.archive_service(
            service.id,
            reason=str(request.data.get("reason", "manual")),
            actor=request.user.username,
        )
        log_apm(
            request,
            OperationLog.ACTION_UPDATE,
            "归档 APM 服务",
            target_type="apm_service",
            target_id=service.id,
            target_name=service.name,
            detail={"id": str(service.id)},
        )
        return Response(self.get_serializer(archived).data)

    @action(methods=("post",), detail=True)
    @HasPermission("services-Operate")
    def restore(self, request, *args, **kwargs):
        service = self.get_object()
        restored = self.catalog.restore_service(service.id, actor=request.user.username)
        log_apm(
            request,
            OperationLog.ACTION_UPDATE,
            "恢复 APM 服务",
            target_type="apm_service",
            target_id=service.id,
            target_name=service.name,
            detail={"id": str(service.id)},
        )
        return Response(self.get_serializer(restored).data)

    @action(methods=("get",), detail=True)
    @HasPermission("services-View")
    def metrics(self, request, *args, **kwargs):
        service = self.get_object()
        serializer = ServiceMetricQuerySerializer(data=request.query_params, context={"request": request})
        if not serializer.is_valid():
            return Response(
                {"code": "invalid_query", "detail": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )
        data = serializer.validated_data
        query = ServiceMetricQuery(
            service_namespace=service.namespace,
            service_name=service.name,
            environment=data["environment"],
            started_at=data["started_at"],
            ended_at=data["ended_at"],
            include_breakdown=bool(data.get("include_breakdown", True)),
            endpoint=data["endpoint"],
        )
        try:
            red = DjangoTelemetryQueryService(apm_entry_red_store()).service_red(query)
        except ValueError as exc:
            return Response(
                {"code": "invalid_query", "detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except TelemetryStoreUnavailable as exc:
            return Response(telemetry_error_payload(exc), status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(_service_red_payload(service.id, data["environment"], data["started_at"], data["ended_at"], red))

    @action(methods=("post",), detail=False, url_path="metrics/batch")
    @HasPermission("services-View")
    def metrics_batch(self, request, *args, **kwargs):
        serializer = ServiceMetricBatchSerializer(data=request.data, context={"request": request})
        if not serializer.is_valid():
            return Response(
                {"code": "invalid_query", "detail": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )
        data = serializer.validated_data
        targets = data["targets"][:MAX_METRIC_BATCH_TARGETS]
        service_ids = [target["service_id"] for target in targets]
        services = {str(service.id): service for service in self.get_queryset().filter(id__in=service_ids)}
        grouped_items = _grouped_metric_batch(request, data, targets, services)
        if grouped_items is not None:
            return Response({"items": grouped_items})

        def query_one(target: dict):
            service = services.get(str(target["service_id"]))
            if service is None:
                return {
                    "service_id": str(target["service_id"]),
                    "environment": target["environment"],
                    "ok": False,
                    "code": "not_found",
                    "detail": request_text(self.request, "error.service_invisible"),
                }
            query = ServiceMetricQuery(
                service_namespace=service.namespace,
                service_name=service.name,
                environment=target["environment"],
                started_at=data["started_at"],
                ended_at=data["ended_at"],
                include_breakdown=bool(data.get("include_breakdown", True)),
            )
            try:
                red = DjangoTelemetryQueryService(apm_entry_red_store()).service_red(query)
            except ValueError as exc:
                return {
                    "service_id": str(service.id),
                    "environment": target["environment"],
                    "ok": False,
                    "code": "invalid_query",
                    "detail": str(exc),
                }
            except TelemetryStoreUnavailable as exc:
                return {
                    "service_id": str(service.id),
                    "environment": target["environment"],
                    "ok": False,
                    **telemetry_error_payload(exc),
                }
            payload = _service_red_payload(service.id, target["environment"], data["started_at"], data["ended_at"], red)
            payload["ok"] = True
            payload["entry_truncated"] = False
            return payload

        items: list[dict | None] = [None] * len(targets)
        workers = min(METRIC_BATCH_WORKERS, len(targets)) or 1
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(query_one, target): index for index, target in enumerate(targets)}
            for future in as_completed(futures):
                items[futures[future]] = future.result()
        return Response({"items": items})

    @action(methods=("get",), detail=True, url_path="error-breakdown")
    @HasPermission("services-View")
    def error_breakdown(self, request, *args, **kwargs):
        service = self.get_object()
        serializer = ServiceErrorBreakdownQuerySerializer(data=request.query_params, context={"request": request})
        if not serializer.is_valid():
            return Response(
                {"code": "invalid_query", "detail": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )
        data = serializer.validated_data
        query = ServiceErrorBreakdownQuery(
            service_namespace=service.namespace,
            service_name=service.name,
            environment=data["environment"],
            started_at=data["started_at"],
            ended_at=data["ended_at"],
            sample_limit=data["sample_limit"],
        )
        store = VictoriaTracesTelemetryStore()
        try:
            breakdown = DjangoTelemetryQueryService(metric_store=store, trace_store=store).service_error_breakdown(query)
        except ValueError as exc:
            return Response(
                {"code": "invalid_query", "detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except TelemetryStoreUnavailable as exc:
            return Response(telemetry_error_payload(exc), status=status.HTTP_503_SERVICE_UNAVAILABLE)
        from apps.apm.views.spans import _span_summary_data

        return Response(
            {
                "service_id": str(service.id),
                "environment": data["environment"],
                "started_at": data["started_at"],
                "ended_at": data["ended_at"],
                "data_state": str(breakdown.data_state),
                "request_count": breakdown.request_count,
                "error_count": breakdown.error_count,
                "error_rate": breakdown.error_rate,
                "failed_endpoints": [
                    {
                        "endpoint": item.endpoint,
                        "error_count": item.error_count,
                        "request_count": item.request_count,
                        "error_rate": item.error_rate,
                    }
                    for item in breakdown.failed_endpoints
                ],
                "other_error_count": breakdown.other_error_count,
                "error_types": [
                    {
                        "error_type": item.error_type,
                        "message": item.message,
                        "count": item.count,
                        "location": item.location,
                        "last_seen_at": item.last_seen_at,
                        "sample_traces": [
                            {
                                "trace_id": sample.trace_id,
                                "span_id": sample.span_id,
                                "endpoint": sample.endpoint,
                                "started_at": sample.started_at,
                            }
                            for sample in item.sample_traces
                        ],
                    }
                    for item in breakdown.error_types
                ],
                "recent_failures": [_span_summary_data(item) for item in breakdown.recent_failures],
            }
        )

    @action(methods=("get",), detail=True, url_path="client-rollups")
    @HasPermission("services-View")
    def client_rollups(self, request, *args, **kwargs):
        service = self.get_object()
        serializer = ServiceMetricQuerySerializer(data=request.query_params, context={"request": request})
        if not serializer.is_valid():
            return Response(
                {"code": "invalid_query", "detail": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )
        data = serializer.validated_data
        try:
            rows = VictoriaTracesTelemetryStore().client_db_rollups(
                service.namespace,
                service.name,
                data["environment"],
                data["started_at"],
                data["ended_at"],
            )
        except ValueError:
            return Response(
                {"code": "invalid_query", "detail": "invalid_query"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except TelemetryQueryTooLarge:
            return Response(
                {"code": QUERY_TOO_LARGE_CODE, "detail": "query_too_large"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except TelemetryStoreUnavailable:
            return Response(
                {"code": TELEMETRY_UNAVAILABLE_CODE, "detail": "telemetry_unavailable"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response(
            {
                "service_id": str(service.id),
                "environment": data["environment"],
                "started_at": data["started_at"],
                "ended_at": data["ended_at"],
                "rows": rows,
            }
        )


class ApmServiceInstanceViewSet(viewsets.ReadOnlyModelViewSet):
    renderer_classes = (ApmRenderer,)
    serializer_class = ApmServiceInstanceSerializer
    catalog = DjangoTelemetryCatalogService()
    pagination_class = ApmCatalogPagination
    list_query_serializer = InstanceCatalogListQuerySerializer

    def get_queryset(self) -> QuerySet[ApmServiceInstance]:
        params = _catalog_list_params(self)
        queryset = (
            ApmServiceInstance.objects.filter(service__application__isnull=False)
            .select_related("service", "service__application")
            .prefetch_related("organization_links")
        )
        if self.action == "list":
            queryset = _filter_instance_status(queryset, params.get("status"))
            if params.get("application"):
                queryset = queryset.filter(service__application__application_id=params["application"])
            if params.get("environment"):
                queryset = queryset.filter(environment=params["environment"])
            if params.get("started_at"):
                queryset = queryset.filter(last_seen_at__gte=params["started_at"])
            if params.get("ended_at"):
                queryset = queryset.filter(last_seen_at__lte=params["ended_at"])
            if params.get("keyword"):
                queryset = _filter_catalog_keyword(
                    queryset,
                    params["keyword"],
                    (
                        "service__namespace",
                        "service__name",
                        "service__application__application_id",
                        "service__application__name",
                        "instance_id",
                        "environment",
                        "version",
                    ),
                )
        return scope_catalog_queryset(
            queryset,
            self.request,
            "organization_links",
            ApmServiceInstanceOrganization,
            fk_name="instance_id",
            for_list=self.action == "list",
        ).order_by("-created_at", "id")

    @HasPermission("integration_instances-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("integration_instances-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @action(methods=("put",), detail=True, url_path="organizations")
    @HasPermission("integration_instances-Operate")
    def organizations(self, request, *args, **kwargs):
        instance = self.get_object()
        serializer = OrganizationAssignmentSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        organization_ids = serializer.validated_data["organization_ids"]
        try:
            validate_assignable_organizations(request, organization_ids)
        except PermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        updated = self.catalog.set_instance_organizations(
            instance.id,
            organization_ids,
            actor=request.user.username,
        )
        log_apm(
            request,
            OperationLog.ACTION_UPDATE,
            "修改 APM 服务实例组织",
            target_type="apm_service_instance",
            target_id=instance.id,
            target_name=instance.instance_id,
            detail={"organization_ids": organization_ids},
        )
        return Response(self.get_serializer(updated).data)


class ApmSloViewSet(viewsets.GenericViewSet):
    renderer_classes = (ApmRenderer,)
    serializer_class = ApmSloSerializer

    @staticmethod
    def _service():
        traces = VictoriaTracesTelemetryStore()
        return DjangoApmReliabilityService(apm_availability_slo_store(traces=traces))

    def get_queryset(self):
        queryset = ApmSlo.objects.select_related("service").prefetch_related("service__organization_links")
        return filter_current_organization(queryset, self.request, "service__organization_links")

    def _visible_service(self, service_id):
        queryset = filter_current_organization(
            ApmService.objects.all(),
            self.request,
            "organization_links",
        )
        return get_object_or_404(queryset, id=service_id)

    def _serialize(self, slo, *, evaluation=None, evaluated_at=None, service=None):
        data = self.get_serializer(slo).data
        evaluated_at = evaluated_at or timezone.now()
        try:
            if evaluation is None:
                evaluation = (service or self._service()).evaluate(slo, evaluated_at=evaluated_at)
            if isinstance(evaluation, Exception):
                raise evaluation
            data.update(asdict(evaluation))
        except (TelemetryStoreUnavailable, ValueError) as exc:
            data.update(
                {
                    "current_rate": None,
                    "budget_remaining": None,
                    "data_state": "unavailable",
                    "started_at": None,
                    "ended_at": evaluated_at,
                    "reason": str(exc),
                }
            )
        return data

    @HasPermission("services-View")
    def list(self, request, *args, **kwargs):
        slos = list(self.get_queryset()[:200])
        service = self._service()
        evaluated_at = timezone.now()
        evaluations = service.evaluate_many(slos, evaluated_at=evaluated_at)
        return Response([self._serialize(slo, evaluation=evaluations.get(slo.id), evaluated_at=evaluated_at, service=service) for slo in slos])

    @HasPermission("services-View")
    def retrieve(self, request, *args, **kwargs):
        return Response(self._serialize(self.get_object()))

    @HasPermission("services-Operate")
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        service = self._visible_service(data.pop("service_id"))
        slo = ApmSlo.objects.create(
            service=service,
            created_by=request.user.username,
            updated_by=request.user.username,
            **data,
        )
        log_apm(
            request,
            OperationLog.ACTION_CREATE,
            "新增 SLO",
            target_type="apm_slo",
            target_id=slo.id,
            target_name=slo.name,
            detail={"id": str(slo.id), "sli_type": slo.sli_type},
        )
        return Response(self._serialize(slo), status=status.HTTP_201_CREATED)

    def _update(self, request, *, partial):
        slo = self.get_object()
        serializer = self.get_serializer(slo, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        service_id = data.pop("service_id", None)
        if service_id is not None:
            slo.service = self._visible_service(service_id)
        for field, value in data.items():
            setattr(slo, field, value)
        slo.updated_by = request.user.username
        slo.save()
        log_apm(
            request,
            OperationLog.ACTION_UPDATE,
            "编辑 SLO",
            target_type="apm_slo",
            target_id=slo.id,
            target_name=slo.name,
            detail={"id": str(slo.id), "sli_type": slo.sli_type},
        )
        return Response(self._serialize(slo))

    @HasPermission("services-Operate")
    def update(self, request, *args, **kwargs):
        return self._update(request, partial=False)

    @HasPermission("services-Operate")
    def partial_update(self, request, *args, **kwargs):
        return self._update(request, partial=True)

    @HasPermission("services-Operate")
    def destroy(self, request, *args, **kwargs):
        slo = self.get_object()
        slo_id = slo.id
        slo_name = slo.name
        with transaction.atomic():
            DjangoApmPolicyService(None, None).retire_policies_for_slo(slo, evaluated_at=timezone.now())
            slo.delete()
        log_apm(
            request,
            OperationLog.ACTION_DELETE,
            "删除 SLO",
            target_type="apm_slo",
            target_id=slo_id,
            target_name=slo_name,
            detail={"id": str(slo_id)},
        )
        return Response(status=status.HTTP_204_NO_CONTENT)

    def _set_enabled(self, request, *, enabled):
        slo = self.get_object()
        slo.is_enabled = enabled
        slo.updated_by = request.user.username
        slo.save(update_fields=("is_enabled", "updated_by", "updated_at"))
        log_apm(
            request,
            OperationLog.ACTION_EXECUTE,
            "启用 SLO" if enabled else "停用 SLO",
            target_type="apm_slo",
            target_id=slo.id,
            target_name=slo.name,
            detail={"id": str(slo.id)},
        )
        return Response(self._serialize(slo))

    @action(methods=("post",), detail=True)
    @HasPermission("services-Operate")
    def enable(self, request, *args, **kwargs):
        return self._set_enabled(request, enabled=True)

    @action(methods=("post",), detail=True)
    @HasPermission("services-Operate")
    def disable(self, request, *args, **kwargs):
        return self._set_enabled(request, enabled=False)


class ApmPolicyDryRunError(BaseAppException):
    """试算失败。日志由视图持有，构造时不再写第二条。"""

    ERROR_CODE = "5001601"
    MESSAGE = "试算失败"
    STATUS_CODE = 500
    LOG_LEVEL = logging.WARNING

    def __init__(self):
        self.message = self.MESSAGE
        self.data = None
        Exception.__init__(self, self.message)


def _metric_text(value):
    if value is None:
        return None
    if isinstance(value, Decimal):
        return DjangoApmPolicyService._decimal_text(value)
    return str(value)


def _series_payload(series):
    return [
        {
            "timestamp": point.timestamp,
            "request_rate": point.request_rate,
            "error_rate": point.error_rate,
            "p95_ms": point.p95_ms,
            "p99_ms": point.p99_ms,
            "avg_ms": point.avg_ms,
            "max_ms": point.max_ms,
            "p50_ms": point.p50_ms,
            "p75_ms": point.p75_ms,
            "p90_ms": point.p90_ms,
            "slow_count": point.slow_count,
            "satisfied_count": point.satisfied_count,
            "tolerating_count": point.tolerating_count,
            "error_count": point.error_count,
            "request_count": point.request_count,
        }
        for point in series or ()
    ]


def _policy_query_payload(result) -> dict:
    return {
        "value": _metric_text(getattr(result, "value", None)),
        "breached": result.breached,
        "evaluated_at": result.evaluated_at,
        "data_state": str(result.data_state),
        "threshold": getattr(result, "threshold", None),
        "series": _series_payload(getattr(result, "series", ())),
        "current_value": _metric_text(getattr(result, "current_value", None)),
        "baseline_value": _metric_text(getattr(result, "baseline_value", None)),
        "baseline_series": _series_payload(getattr(result, "baseline_series", ())),
        "result_unit": getattr(result, "result_unit", "") or "",
        "reason": getattr(result, "reason", "") or "",
    }


class ApmPolicyViewSet(viewsets.GenericViewSet):
    renderer_classes = (ApmRenderer,)
    serializer_class = ApmPolicySerializer
    notification_directory = NotificationChannelDirectory()

    @staticmethod
    def _service():
        return DjangoApmPolicyService(VictoriaTracesTelemetryStore(), SystemMgmtNotificationDispatcher())

    def get_queryset(self):
        queryset = ApmPolicy.objects.select_related("service").prefetch_related(
            "organization_links",
            "notification_targets",
            "target_states",
        )
        return filter_current_organization(queryset, self.request, "organization_links")

    def _authorize_policy_organizations(self, organizations, *, required):
        if organizations is None:
            if required:
                raise ValidationError({"organizations": request_text(self.request, "error.field_required")})
            return None
        try:
            validate_assignable_organizations(self.request, organizations)
        except ValueError as exc:
            raise ValidationError({"organizations": str(exc)}) from exc
        except PermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        return organizations

    @staticmethod
    def _replace_organizations(policy, organizations, *, actor):
        policy.organization_links.all().delete()
        ApmPolicyOrganization.objects.bulk_create(
            [
                ApmPolicyOrganization(
                    policy=policy,
                    organization=organization,
                    created_by=actor,
                    updated_by=actor,
                )
                for organization in organizations
            ]
        )

    def _visible_service(self, service_id):
        queryset = filter_current_organization(
            ApmService.objects.all(),
            self.request,
            "organization_links",
        )
        return get_object_or_404(queryset, id=service_id)

    def _validate_notification_channels(self, serializer, policy=None):
        data = serializer.validated_data
        if "notification_targets" not in data:
            if policy is None:
                return []
            return None
        requested_targets = data.get("notification_targets")
        if not requested_targets:
            return []
        organization_id = current_organization_id(self.request)
        if organization_id is None:
            raise ValidationError({"notification_targets": request_text(self.request, "error.organization_missing")})
        actor_context = _notification_actor_context(self.request, organization_id)
        try:
            channels = self.notification_directory.list_available(
                actor_context=actor_context,
                organization_id=organization_id,
                include_children=actor_context["include_children"],
            )
        except RuntimeError as exc:
            return Response(
                {"detail": str(exc), "code": "notification_channels_unavailable"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        allowed = {channel.id: channel for channel in channels if channel.availability == "available"}
        normalized_targets = []
        for target in requested_targets:
            channel = allowed.get(int(target["channel_id"]))
            if channel is None:
                raise ValidationError({"notification_targets": request_text(self.request, "error.channel_unavailable")})
            recipients = [str(value).strip() for value in target.get("recipients", [])]
            if channel.recipient_mode == "none" and recipients:
                raise ValidationError({"notification_targets": request_text(self.request, "error.channel_rejects_recipients", name=channel.name)})
            if channel.recipient_mode != "none" and not recipients:
                raise ValidationError({"notification_targets": request_text(self.request, "error.channel_requires_recipients", name=channel.name)})
            if channel.recipient_mode == "system_user" and not all(value.isdigit() for value in recipients):
                raise ValidationError({"notification_targets": request_text(self.request, "error.channel_user_ids_only", name=channel.name)})
            if channel.recipient_mode == "system_user":
                requested_recipient_ids = {int(value) for value in recipients}
                try:
                    valid_recipient_ids = self.notification_directory.validate_recipient_ids(
                        actor_context=actor_context,
                        organization_id=organization_id,
                        include_children=actor_context["include_children"],
                        recipient_ids=requested_recipient_ids,
                    )
                except RuntimeError as exc:
                    return Response(
                        {"detail": str(exc), "code": "notification_recipients_unavailable"},
                        status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    )
                if valid_recipient_ids != requested_recipient_ids:
                    raise ValidationError({"notification_targets": request_text(self.request, "error.channel_users_unavailable", name=channel.name)})
            normalized_targets.append(
                {
                    "channel_id": channel.id,
                    "channel_name": channel.name,
                    "channel_type": channel.channel_type,
                    "delivery_mode": channel.delivery_mode,
                    "recipient_mode": channel.recipient_mode,
                    "recipients": recipients,
                }
            )
        return normalized_targets

    @staticmethod
    def _replace_notification_targets(policy, targets, *, actor):
        policy.notification_targets.all().delete()
        ApmPolicyNotificationTarget.objects.bulk_create(
            [
                ApmPolicyNotificationTarget(
                    policy=policy,
                    created_by=actor,
                    updated_by=actor,
                    **target,
                )
                for target in targets
            ]
        )

    @HasPermission("policies-View")
    def list(self, request, *args, **kwargs):
        return Response(self.get_serializer(self.get_queryset(), many=True).data)

    @HasPermission("policies-View")
    def retrieve(self, request, *args, **kwargs):
        return Response(self.get_serializer(self.get_object()).data)

    @HasPermission("policies-Operate")
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        targets = self._validate_notification_channels(serializer)
        if isinstance(targets, Response):
            return targets
        organizations = self._authorize_policy_organizations(
            serializer.validated_data.pop("organizations", None),
            required=True,
        )
        if isinstance(organizations, Response):
            return organizations
        service_id = serializer.validated_data.pop("service_id")
        serializer.validated_data.pop("notification_targets", None)
        with transaction.atomic():
            policy = serializer.save(
                service=self._visible_service(service_id),
                created_by=request.user.username,
                updated_by=request.user.username,
            )
            self._replace_organizations(policy, organizations, actor=request.user.username)
            self._replace_notification_targets(policy, targets or [], actor=request.user.username)
            self._service().save_policy(policy)
        log_apm(
            request,
            OperationLog.ACTION_CREATE,
            "新增 APM 策略",
            target_type="apm_policy",
            target_id=policy.id,
            target_name=policy.name,
            detail={"id": str(policy.id)},
        )
        return Response(self.get_serializer(policy).data, status=status.HTTP_201_CREATED)

    @HasPermission("policies-Operate")
    def update(self, request, *args, **kwargs):
        policy = self.get_object()
        serializer = self.get_serializer(policy, data=request.data, partial=kwargs.get("partial", False))
        serializer.is_valid(raise_exception=True)
        targets = self._validate_notification_channels(serializer, policy)
        if isinstance(targets, Response):
            return targets
        organizations = None
        if "organizations" in request.data:
            organizations = self._authorize_policy_organizations(
                serializer.validated_data.pop("organizations", None),
                required=True,
            )
            if isinstance(organizations, Response):
                return organizations
        else:
            serializer.validated_data.pop("organizations", None)
        service_id = serializer.validated_data.pop("service_id", None)
        serializer.validated_data.pop("notification_targets", None)
        save_kwargs = {"updated_by": request.user.username}
        if service_id is not None:
            save_kwargs["service"] = self._visible_service(service_id)
        with transaction.atomic():
            policy = serializer.save(**save_kwargs)
            if organizations is not None:
                self._replace_organizations(policy, organizations, actor=request.user.username)
            if targets is not None:
                self._replace_notification_targets(policy, targets, actor=request.user.username)
            policy.target_states.all().delete()
        log_apm(
            request,
            OperationLog.ACTION_UPDATE,
            "编辑 APM 策略",
            target_type="apm_policy",
            target_id=policy.id,
            target_name=policy.name,
            detail={"id": str(policy.id)},
        )
        return Response(self.get_serializer(policy).data)

    @HasPermission("policies-Operate")
    def partial_update(self, request, *args, **kwargs):
        kwargs["partial"] = True
        return self.update(request, *args, **kwargs)

    @HasPermission("policies-Operate")
    def destroy(self, request, *args, **kwargs):
        policy = self.get_object()
        policy_id = policy.id
        policy_name = policy.name
        policy.delete()
        log_apm(
            request,
            OperationLog.ACTION_DELETE,
            "删除 APM 策略",
            target_type="apm_policy",
            target_id=policy_id,
            target_name=policy_name,
            detail={"id": str(policy_id)},
        )
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(methods=("post",), detail=True)
    @HasPermission("policies-Operate")
    def enable(self, request, *args, **kwargs):
        policy = self.get_object()
        policy.is_enabled = True
        policy.updated_by = request.user.username
        policy.save(update_fields=("is_enabled", "updated_by", "updated_at"))
        log_apm(
            request,
            OperationLog.ACTION_EXECUTE,
            "启用 APM 策略",
            target_type="apm_policy",
            target_id=policy.id,
            target_name=policy.name,
            detail={"id": str(policy.id)},
        )
        return Response(self.get_serializer(policy).data)

    @action(methods=("post",), detail=True)
    @HasPermission("policies-Operate")
    def disable(self, request, *args, **kwargs):
        policy = self.get_object()
        policy.is_enabled = False
        policy.updated_by = request.user.username
        policy.save(update_fields=("is_enabled", "updated_by", "updated_at"))
        log_apm(
            request,
            OperationLog.ACTION_EXECUTE,
            "停用 APM 策略",
            target_type="apm_policy",
            target_id=policy.id,
            target_name=policy.name,
            detail={"id": str(policy.id)},
        )
        return Response(self.get_serializer(policy).data)

    @action(methods=("post",), detail=True, url_path="test-query")
    @HasPermission("policies-Operate")
    def test_query(self, request, *args, **kwargs):
        policy = self.get_object()
        try:
            result = self._service().test_query(policy, evaluated_at=timezone.now())
        except TelemetryStoreUnavailable as exc:
            return Response(telemetry_error_payload(exc), status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(_policy_query_payload(result))

    @action(methods=("post",), detail=False)
    @HasPermission("policies-Operate")
    def preview(self, request, *args, **kwargs):
        payload = dict(request.data)
        payload["notification_targets"] = []
        serializer = self.get_serializer(data=payload)
        serializer.is_valid(raise_exception=True)
        values = dict(serializer.validated_data)
        service_id = values.pop("service_id")
        values.pop("notification_targets", None)
        values.pop("organizations", None)
        policy = ApmPolicy(service=self._visible_service(service_id), **values)
        try:
            result = self._service().test_query(policy, evaluated_at=timezone.now())
        except TelemetryStoreUnavailable as exc:
            return Response(telemetry_error_payload(exc), status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(_policy_query_payload(result))

    @action(methods=("post",), detail=False, url_path="dry-run")
    @HasPermission("policies-Operate")
    def dry_run(self, request, *args, **kwargs):
        payload = dict(request.data)
        policy_id = payload.pop("policy_id", None) or None
        payload["notification_targets"] = []
        serializer = self.get_serializer(data=payload)
        serializer.is_valid(raise_exception=True)
        values = dict(serializer.validated_data)
        service_id = values.pop("service_id")
        values.pop("notification_targets", None)
        values.pop("organizations", None)
        service = self._visible_service(service_id)
        saved_policy = get_object_or_404(self.get_queryset(), id=policy_id) if policy_id else None
        try:
            policy = ApmPolicy(service=service, **values)
            organizations = payload.get("organizations")
            if organizations is not None:
                policy._scope_organization_ids = organizations
            elif saved_policy is not None:
                policy._scope_organization_ids = list(saved_policy.organization_links.values_list("organization", flat=True))
            result = self._service().dry_run(
                policy,
                evaluated_at=timezone.now(),
                saved_policy=saved_policy,
                replay_hours=int(payload.get("replay_hours") or 0),
            )
        except TelemetryStoreUnavailable as exc:
            return Response(telemetry_error_payload(exc), status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except Exception as exc:
            proxy = RuntimeError(type(exc).__name__)
            logger.warning(
                "event=apm_policy_dry_run_failed policy_id=%s failed_stage=%s error_type=%s",
                "" if policy_id is None else str(policy_id),
                "dry_run",
                type(exc).__name__,
                exc_info=(type(proxy), proxy, exc.__traceback__),
            )
            failure = ApmPolicyDryRunError()
            return Response(
                {"data": failure.render_data() or {}, "result": False, "message": failure.message},
                status=failure.STATUS_CODE,
            )
        return Response(result)


class ApmEventViewSet(viewsets.GenericViewSet):
    renderer_classes = (ApmRenderer,)
    reader = DjangoApmEventReader()

    @HasPermission("events-View")
    def list(self, request, *args, **kwargs):
        organization_ids = visible_organization_ids(request)
        if not organization_ids:
            return Response([])
        serializer = ApmEventQuerySerializer(data=request.query_params, context={"request": request})
        serializer.is_valid(raise_exception=True)
        return Response(self.reader.list(organization_ids=organization_ids, **serializer.validated_data))


class ApmAlertViewSet(viewsets.GenericViewSet):
    renderer_classes = (ApmRenderer,)
    alert_service = DjangoApmAlertService()

    def get_queryset(self):
        organization_ids = visible_organization_ids(self.request)
        if not organization_ids:
            return ApmAlert.objects.none()
        return self.alert_service.queryset(organization_ids=organization_ids)

    @HasPermission("events-View")
    def list(self, request, *args, **kwargs):
        organization_ids = visible_organization_ids(request)
        if not organization_ids:
            return Response([])
        serializer = ApmAlertQuerySerializer(data=request.query_params, context={"request": request})
        serializer.is_valid(raise_exception=True)
        return Response(
            self.alert_service.list(
                organization_ids=organization_ids,
                actor=request.user,
                **serializer.validated_data,
            )
        )

    @HasPermission("events-View")
    def retrieve(self, request, *args, **kwargs):
        return Response(self.alert_service.serialize(self.get_object()))

    @action(methods=("get",), detail=False)
    @HasPermission("events-View")
    def distribution(self, request, *args, **kwargs):
        organization_ids = visible_organization_ids(request)
        if not organization_ids:
            return Response([])
        serializer = ApmAlertQuerySerializer(data=request.query_params, context={"request": request})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        return Response(
            self.alert_service.distribution(
                organization_ids=organization_ids,
                started_at=data["started_at"],
                ended_at=data["ended_at"],
                status_group=data.get("status_group"),
                my_alert=data.get("my_alert", False),
                actor=request.user,
            )
        )

    @action(methods=("post",), detail=True)
    @HasPermission("policies-Operate")
    def close(self, request, *args, **kwargs):
        alert = self.get_object()
        try:
            closed = self.alert_service.close(
                alert,
                actor=request.user.username,
                actor_user=request.user,
                occurred_at=timezone.now(),
            )
        except AlertHandlerConflict as exc:
            return Response(
                {"code": "handler_conflict", "detail": str(exc)},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(self.alert_service.serialize(closed))

    @action(methods=("post",), detail=True)
    @HasPermission("policies-Operate")
    def claim(self, request, *args, **kwargs):
        alert = self.get_object()
        try:
            claimed = self.alert_service.claim(
                alert,
                actor=request.user,
                operable_qs=self.get_queryset(),
            )
        except AlertHandlerForbidden as exc:
            return Response(
                {"code": "handler_forbidden", "detail": str(exc)},
                status=status.HTTP_403_FORBIDDEN,
            )
        except AlertHandlerConflict as exc:
            return Response(
                {"code": "handler_conflict", "detail": str(exc)},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(self.alert_service.serialize(claimed))

    @action(methods=("post",), detail=True)
    @HasPermission("policies-Operate")
    def assign(self, request, *args, **kwargs):
        alert = self.get_object()
        serializer = ApmAlertAssignSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        try:
            assigned = self.alert_service.assign(
                alert,
                handlers=serializer.validated_data["handlers"],
                actor=request.user,
                operable_qs=self.get_queryset(),
            )
        except AlertHandlerForbidden as exc:
            return Response(
                {"code": "handler_forbidden", "detail": str(exc)},
                status=status.HTTP_403_FORBIDDEN,
            )
        except AlertHandlerInvalid as exc:
            return Response(
                {"code": "handler_invalid", "detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except AlertHandlerConflict as exc:
            return Response(
                {"code": "handler_conflict", "detail": str(exc)},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(self.alert_service.serialize(assigned))

    @action(methods=("post",), detail=True)
    @HasPermission("policies-Operate")
    def reassign(self, request, *args, **kwargs):
        alert = self.get_object()
        serializer = ApmAlertAssignSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        try:
            reassigned = self.alert_service.reassign(
                alert,
                handlers=serializer.validated_data["handlers"],
                actor=request.user,
                operable_qs=self.get_queryset(),
            )
        except AlertHandlerForbidden as exc:
            return Response(
                {"code": "handler_forbidden", "detail": str(exc)},
                status=status.HTTP_403_FORBIDDEN,
            )
        except AlertHandlerInvalid as exc:
            return Response(
                {"code": "handler_invalid", "detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except AlertHandlerConflict as exc:
            return Response(
                {"code": "handler_conflict", "detail": str(exc)},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(self.alert_service.serialize(reassigned))

    @action(methods=("get",), detail=True)
    @HasPermission("events-View")
    def snapshots(self, request, *args, **kwargs):
        alert = self.get_object()
        snapshot = getattr(alert, "metric_snapshot", None)
        if snapshot is None:
            return Response({"snapshots": []})
        return Response(ApmAlertMetricSnapshotStore.serialize(snapshot))

    @action(methods=("get",), detail=True, url_path="event-evidence")
    @HasPermission("events-View")
    def event_evidence(self, request, *args, **kwargs):
        alert = self.get_object()
        event_id = request.query_params.get("event_id", "").strip()
        queryset = ApmEventSnapshot.objects.filter(alert=alert).select_related("payload", "event")
        if event_id:
            queryset = queryset.filter(source_event_id=event_id)
        return Response([ApmEventSnapshotStore.serialize(snapshot) for snapshot in queryset.order_by("occurred_at", "id")[:100]])


class ApmNotificationChannelViewSet(viewsets.GenericViewSet):
    renderer_classes = (ApmRenderer,)
    directory = NotificationChannelDirectory()

    @HasPermission("policies-View")
    def list(self, request, *args, **kwargs):
        organization_id = current_organization_id(request)
        if organization_id is None:
            return Response([])
        actor_context = _notification_actor_context(request, organization_id)
        try:
            channels = self.directory.list_available(
                actor_context=actor_context,
                organization_id=organization_id,
                include_children=actor_context["include_children"],
            )
        except RuntimeError as exc:
            return Response(
                {"detail": str(exc), "code": "notification_channels_unavailable"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response([asdict(channel) for channel in channels])


class ApmNotificationDeliveryViewSet(viewsets.GenericViewSet):
    renderer_classes = (ApmRenderer,)
    delivery_service = DjangoNotificationDeliveryService()

    def get_queryset(self):
        organization_ids = visible_organization_ids(self.request)
        if not organization_ids:
            return ApmAlertOutbox.objects.none()
        return self.delivery_service.queryset(organization_ids=organization_ids)

    @HasPermission("events-View")
    def list(self, request, *args, **kwargs):
        serializer = NotificationDeliveryQuerySerializer(data=request.query_params, context={"request": request})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        queryset = self.get_queryset()
        if data.get("event_id"):
            queryset = queryset.filter(event__event_id=data["event_id"])
        if data.get("status"):
            queryset = queryset.filter(delivery_status=data["status"])
        deliveries = queryset.order_by("-created_at", "-id")[: data["limit"]]
        return Response([self.delivery_service.serialize(delivery) for delivery in deliveries])

    @action(methods=("post",), detail=True)
    @HasPermission("policies-Operate")
    def retry(self, request, *args, **kwargs):
        delivery = self.get_object()
        serializer = NotificationDeliveryRetrySerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        try:
            retried = self.delivery_service.retry(
                delivery,
                actor=request.user.username,
                recipients=serializer.validated_data.get("recipients"),
            )
        except DeliveryStateConflict as exc:
            return Response(
                {"code": "state_conflict", "detail": str(exc)},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(self.delivery_service.serialize(retried))


class ApmNotificationRecipientViewSet(viewsets.GenericViewSet):
    renderer_classes = (ApmRenderer,)
    directory = NotificationChannelDirectory()

    @HasPermission("policies-View")
    def list(self, request, *args, **kwargs):
        organization_id = current_organization_id(request)
        if organization_id is None:
            return Response([])
        serializer = NotificationRecipientQuerySerializer(data=request.query_params, context={"request": request})
        serializer.is_valid(raise_exception=True)
        organization_ids = serializer.validated_data.pop("organization_ids", [])
        if organization_ids:
            try:
                validate_assignable_organizations(request, organization_ids)
            except ValueError as exc:
                raise ValidationError({"organization_ids": str(exc)}) from exc
            except PermissionError as exc:
                return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        actor_context = _notification_actor_context(request, organization_id)
        try:
            recipients = self.directory.search_recipients(
                actor_context=actor_context,
                organization_id=organization_id,
                include_children=actor_context["include_children"],
                organization_ids=organization_ids or None,
                **serializer.validated_data,
            )
        except RuntimeError as exc:
            return Response(
                {"detail": str(exc), "code": "notification_recipients_unavailable"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response([asdict(recipient) for recipient in recipients])
