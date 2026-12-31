"""APM 统一 OpenAPI 网关端点。"""

from functools import partial

from apps.apm import openapi_responses as responses
from apps.apm.openapi_serializers import (
    ApmApplicationCreateSerializer,
    ApmApplicationPageResponseSerializer,
    ApmApplicationQuerySerializer,
    ApmApplicationResponseSerializer,
    ApmInstanceQuerySerializer,
    ApmIntegrationConfigSerializer,
    ApmIntegrationRegionQuerySerializer,
    ApmServiceMetricQuerySerializer,
    ApmServiceQuerySerializer,
    ApmTraceDetailQuerySerializer,
    ApmTraceQuerySerializer,
)
from apps.apm.openapi_service import (
    create_application,
    create_integration_config,
    get_trace,
    list_applications,
    list_instances,
    list_integration_regions,
    list_services,
    list_traces,
    query_service_metrics,
)
from apps.apm.operation_log import describe_create_application
from apps.core.openapi.decorators import OperationLogSpec, openapi_expose
from apps.core.operation_log import OperationAction

expose_apm_api = partial(openapi_expose, inject="team_list_with_user", permission_app="apm")

_ORG_SCOPE = "组织口径：API 令牌绑定组织精确匹配，不级联子组织"


@expose_apm_api(
    path="apm/applications",
    method="GET",
    schema=ApmApplicationQuerySerializer,
    response_schema=ApmApplicationPageResponseSerializer,
    permission="applications-View",
    summary=f"分页查询 APM 应用，不含内置应用（{_ORG_SCOPE}）",
)
def openapi_list_applications(page=1, page_size=20, keyword="", *, team=None, user_info=None):
    del user_info
    return list_applications(team=team, page=page, page_size=page_size, keyword=keyword)


@expose_apm_api(
    path="apm/services",
    method="GET",
    schema=ApmServiceQuerySerializer,
    response_schema=responses.ServicePage,
    permission="services-View",
    summary=f"分页查询 APM 服务（{_ORG_SCOPE}）",
)
def openapi_list_services(
    page=1,
    page_size=20,
    keyword="",
    application_id="",
    *,
    team=None,
    user_info=None,
):
    del user_info
    return list_services(
        team=team,
        page=page,
        page_size=page_size,
        keyword=keyword,
        application_id=application_id,
    )


@expose_apm_api(
    path="apm/instances",
    method="GET",
    schema=ApmInstanceQuerySerializer,
    response_schema=responses.InstancePage,
    permission="integration_instances-View",
    summary=f"分页查询 APM 服务实例（{_ORG_SCOPE}）",
)
def openapi_list_instances(
    page=1,
    page_size=20,
    keyword="",
    application_id="",
    *,
    team=None,
    user_info=None,
):
    del user_info
    return list_instances(
        team=team,
        page=page,
        page_size=page_size,
        keyword=keyword,
        application_id=application_id,
    )


@expose_apm_api(
    path="apm/services/metrics",
    method="GET",
    schema=ApmServiceMetricQuerySerializer,
    response_schema=responses.ServiceMetrics,
    permission="services-View",
    summary=f"查询服务的请求量、错误率和耗时，时间窗最长 7 天（{_ORG_SCOPE}）",
)
def openapi_query_service_metrics(service_id, start, end, environment="", *, team=None, user_info=None):
    del user_info
    return query_service_metrics(
        team=team,
        service_id=service_id,
        start=start,
        end=end,
        environment=environment,
    )


@expose_apm_api(
    path="apm/traces",
    method="GET",
    schema=ApmTraceQuerySerializer,
    response_schema=responses.Traces,
    permission="traces-View",
    summary=f"查询 APM 分布式追踪列表和调用链摘要，时间窗最长 1 小时，单次最多 100 条（{_ORG_SCOPE}）",
)
def openapi_list_traces(
    start,
    end,
    service_id="",
    status=None,
    limit=20,
    cursor="",
    *,
    team=None,
    user_info=None,
):
    del user_info
    return list_traces(
        team=team,
        start=start,
        end=end,
        service_id=service_id,
        status=status,
        limit=limit,
        cursor=cursor,
    )


@expose_apm_api(
    path="apm/traces/detail",
    method="GET",
    schema=ApmTraceDetailQuerySerializer,
    response_schema=responses.TraceDetail,
    permission="traces-View",
    summary=f"按 Trace ID 查询 APM 分布式追踪的链路详情，含 span 的父子关系、操作、状态和耗时。报错位置及耗时可与同窗依赖指标核对。跨组织按不存在处理（{_ORG_SCOPE}）",
)
def openapi_get_trace(trace_id, *, team=None, user_info=None):
    del user_info
    return get_trace(team=team, trace_id=trace_id)


@expose_apm_api(
    path="apm/applications",
    method="POST",
    schema=ApmApplicationCreateSerializer,
    response_schema=ApmApplicationResponseSerializer,
    permission="applications-Operate",
    summary=f"在接入页创建应用，并绑定令牌所在组织（{_ORG_SCOPE}）",
    operation_log=OperationLogSpec(OperationAction.CREATE, "新增 APM 应用", describe=describe_create_application),
)
def openapi_create_application(application_id, name, description="", *, team=None, user_info=None):
    return create_application(
        team=team,
        user_info=user_info,
        application_id=application_id,
        name=name,
        description=description,
    )


@expose_apm_api(
    path="apm/integration-regions",
    method="GET",
    schema=ApmIntegrationRegionQuerySerializer,
    response_schema=responses.Regions,
    permission="integration_add-View",
    summary=f"查询接入页可选云区域（{_ORG_SCOPE}）",
)
def openapi_list_integration_regions(page=None, page_size=None, *, team=None, user_info=None):
    del user_info
    return list_integration_regions(team=team, page=page, page_size=page_size)


@expose_apm_api(
    path="apm/integration-configs",
    method="POST",
    schema=ApmIntegrationConfigSerializer,
    response_schema=responses.Config,
    permission="integration_add-View",
    summary=f"按语言、运行时、服务名和云区域生成接入配置，不保存（{_ORG_SCOPE}）",
)
def openapi_create_integration_config(
    application_id,
    cloud_region_id,
    language,
    runtime,
    service_name,
    environment,
    service_version="",
    sample_rate=100,
    probe_platform="linux",
    process_executable="",
    *,
    team=None,
    user_info=None,
):
    del user_info
    return create_integration_config(
        team=team,
        application_id=application_id,
        cloud_region_id=cloud_region_id,
        language=language,
        runtime=runtime,
        service_name=service_name,
        environment=environment,
        service_version=service_version,
        sample_rate=sample_rate,
        probe_platform=probe_platform,
        process_executable=process_executable,
    )
