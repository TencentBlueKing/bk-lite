"""监控统一 OpenAPI 网关端点。"""

from apps.core.openapi.decorators import OperationLogSpec, openapi_expose
from apps.monitor import openapi_policy_responses as policy_responses
from apps.monitor import openapi_responses as responses
from apps.monitor.nats.monitor import (
    get_host_resource_snapshot,
    get_host_resource_top_by_time,
    monitor_instance_metrics,
    query_latest_active_alerts,
    query_monitor_alert_segments,
)
from apps.monitor.nats.policy_admin import (
    get_monitor_instance_policy,
    get_monitor_policy_group,
    get_standalone_monitor_policy,
    list_monitor_condition_metrics,
    list_monitor_policy_groups,
    list_standalone_monitor_policies,
)
from apps.monitor.nats.policy_admin_write import apply_monitor_policy_change, preview_monitor_policy_change
from apps.monitor.openapi_history import MetricHistoryQuerySerializer, MetricHistoryResponseSerializer, query_metric_history
from apps.monitor.openapi_metric_responses import ConditionMetricsResponseSerializer, MetricNameRangeResponseSerializer, MetricRangeResponseSerializer
from apps.monitor.openapi_serializers import (
    MonitorClusterCollectorCreateSerializer,
    MonitorClusterInstallCommandSerializer,
    MonitorClusterStatusQuerySerializer,
    MonitorConditionMetricQuerySerializer,
    MonitorHostSnapshotQuerySerializer,
    MonitorHostTopQuerySerializer,
    MonitorInstanceMetricsQuerySerializer,
    MonitorInstanceQuerySerializer,
    MonitorIntegrationCreateSerializer,
    MonitorIntegrationDeleteSerializer,
    MonitorMetricNameQuerySerializer,
    MonitorMetricNameRangeQuerySerializer,
    MonitorMetricQuerySerializer,
    MonitorMetricRangeQuerySerializer,
    MonitorMetricValueQuerySerializer,
    MonitorObjectQuerySerializer,
    MonitorPluginFormQuerySerializer,
    MonitorPluginQuerySerializer,
    MonitorPolicyAdminApplySerializer,
    MonitorPolicyAdminConditionMetricsSerializer,
    MonitorPolicyAdminGroupListSerializer,
    MonitorPolicyAdminGroupQuerySerializer,
    MonitorPolicyAdminInstanceQuerySerializer,
    MonitorPolicyAdminPreviewSerializer,
    MonitorPolicyAdminStandaloneListSerializer,
    MonitorPolicyAdminStandaloneQuerySerializer,
    MonitorPolicyAlertQuerySerializer,
    MonitorPolicyAlertSegmentQuerySerializer,
    MonitorPolicyChangeApplySerializer,
    MonitorPolicyChangePreviewSerializer,
    MonitorPolicyDeleteApplySerializer,
    MonitorPolicyDeletePreviewSerializer,
    MonitorPolicyGroupQuerySerializer,
    MonitorPolicyQuerySerializer,
    MonitorPolicySearchSerializer,
    MonitorPolicyUpdateApplySerializer,
    MonitorPolicyUpdatePreviewSerializer,
    MonitorStandalonePolicyCreateSerializer,
    MonitorStandalonePolicyGetSerializer,
    MonitorStandalonePolicyListSerializer,
)
from apps.monitor.openapi_service import (
    apply_standalone_policy_change,
    cluster_install_command,
    cluster_status,
    create_cluster_collector,
    create_integration,
    create_standalone_policy,
    delete_integrations,
    get_plugin_form,
    get_standalone_policy,
    list_condition_metrics,
    list_instances,
    list_metrics,
    list_objects,
    list_plugins,
    list_policies,
    list_policy_groups,
    list_standalone_policies,
    preview_standalone_policy_change,
    query_metric_instant,
    query_metric_instant_by_name,
    query_metric_range,
    query_metric_range_by_name,
    search_policies,
)
from apps.monitor.operation_log import (
    describe_cluster_install_command,
    describe_create_cluster_collector,
    describe_create_integration,
    describe_delete_integrations,
)
from apps.system_mgmt.models.operation_log import OperationLog

_ORG_SCOPE = "组织口径：API 令牌绑定组织精确匹配，不级联子组织"
_CATALOG_SCOPE = "监控对象是平台目录，各组织看到同一份可见对象；调用仍须绑定组织"


@openapi_expose(
    path="monitor/objects",
    method="GET",
    schema=MonitorObjectQuerySerializer,
    response_schema=responses.Objects,
    inject="team_list_with_user",
    permission="object-View",
    permission_app="monitor",
    summary=f"分页查询可见监控对象（{_CATALOG_SCOPE}）",
)
def openapi_list_objects(page=1, page_size=20, keyword="", *, team=None, user_info=None):
    del user_info
    return list_objects(team=team, page=page, page_size=page_size, keyword=keyword)


@openapi_expose(
    path="monitor/instances",
    method="GET",
    schema=MonitorInstanceQuerySerializer,
    response_schema=responses.Instances,
    inject="team_list_with_user",
    permission="asset-View",
    permission_app="monitor",
    summary=f"分页查询监控实例（{_ORG_SCOPE}）",
)
def openapi_list_instances(
    page=1,
    page_size=20,
    keyword="",
    monitor_object_id=None,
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
        monitor_object_id=monitor_object_id,
    )


@openapi_expose(
    path="monitor/policies",
    method="GET",
    schema=MonitorPolicyQuerySerializer,
    response_schema=responses.Policies,
    inject="team_list_with_user",
    permission="strategy_list-View",
    permission_app="monitor",
    summary=f"分页查询监控策略，不含策略组内规则（{_ORG_SCOPE}）",
)
def openapi_list_policies(
    page=1,
    page_size=20,
    keyword="",
    monitor_object_id=None,
    *,
    team=None,
    user_info=None,
):
    del user_info
    return list_policies(
        team=team,
        page=page,
        page_size=page_size,
        keyword=keyword,
        monitor_object_id=monitor_object_id,
    )


@openapi_expose(
    path="monitor/metrics",
    method="GET",
    schema=MonitorMetricQuerySerializer,
    response_schema=responses.Metrics,
    inject="team_list_with_user",
    permission="view_list-View",
    permission_app="monitor",
    summary=f"分页查询监控对象的指标定义，不含查询语句（{_ORG_SCOPE}）",
)
def openapi_list_metrics(
    page=1,
    page_size=20,
    keyword="",
    monitor_object_id=None,
    *,
    team=None,
    user_info=None,
):
    del user_info
    return list_metrics(
        team=team,
        page=page,
        page_size=page_size,
        keyword=keyword,
        monitor_object_id=monitor_object_id,
    )


@openapi_expose(
    path="monitor/metrics/instant",
    method="GET",
    schema=MonitorMetricValueQuerySerializer,
    response_schema=responses.Instant,
    inject="team_list_with_user",
    permission="view_list-View",
    permission_app="monitor",
    summary=f"查询监控实例的指标当前值（{_ORG_SCOPE}）",
)
def openapi_query_metric_instant(instance_id, metric_id, *, team=None, user_info=None):
    del user_info
    return query_metric_instant(team=team, instance_id=instance_id, metric_id=metric_id)


@openapi_expose(
    path="monitor/metrics/range",
    method="GET",
    schema=MonitorMetricRangeQuerySerializer,
    response_schema=MetricRangeResponseSerializer,
    inject="team_list_with_user",
    permission="view_list-View",
    permission_app="monitor",
    summary=f"查询监控实例的指标曲线，时间窗最长 6 小时（{_ORG_SCOPE}）",
)
def openapi_query_metric_range(
    metric_id,
    start,
    end,
    instance_id=None,
    instance_ids=None,
    step="5m",
    *,
    team=None,
    user_info=None,
):
    del user_info
    return query_metric_range(
        team=team,
        instance_id=instance_id,
        instance_ids=instance_ids,
        metric_id=metric_id,
        start=start,
        end=end,
        step=step,
    )


@openapi_expose(
    path="monitor/metrics/instant-by-name",
    method="GET",
    schema=MonitorMetricNameQuerySerializer,
    response_schema=responses.NamedInstant,
    inject="team_list_with_user",
    permission="view_list-View",
    permission_app="monitor",
    summary=f"按实例名和指标名查询当前值（{_ORG_SCOPE}）",
)
def openapi_query_metric_instant_by_name(instance_name, metric_name, object_name="", *, team=None, user_info=None):
    del user_info
    return query_metric_instant_by_name(
        team=team,
        instance_name=instance_name,
        metric_name=metric_name,
        object_name=object_name,
    )


@openapi_expose(
    path="monitor/metrics/range-by-name",
    method="GET",
    schema=MonitorMetricNameRangeQuerySerializer,
    response_schema=MetricNameRangeResponseSerializer,
    inject="team_list_with_user",
    permission="view_list-View",
    permission_app="monitor",
    summary=f"按实例名和指标名查询曲线，时间窗最长 6 小时（{_ORG_SCOPE}）",
)
def openapi_query_metric_range_by_name(
    instance_name,
    metric_name,
    start,
    end,
    object_name="",
    step="5m",
    *,
    team=None,
    user_info=None,
):
    del user_info
    return query_metric_range_by_name(
        team=team,
        instance_name=instance_name,
        metric_name=metric_name,
        object_name=object_name,
        start=start,
        end=end,
        step=step,
    )


@openapi_expose(
    path="monitor/plugins",
    method="GET",
    schema=MonitorPluginQuerySerializer,
    response_schema=responses.Plugins,
    inject="team_list_with_user",
    permission="integration_list-View",
    permission_app="monitor",
    summary=f"分页查询监控对象下可接入的插件（{_CATALOG_SCOPE}）",
)
def openapi_list_plugins(page=1, page_size=20, keyword="", monitor_object_id=None, *, team=None, user_info=None):
    del user_info
    return list_plugins(team=team, page=page, page_size=page_size, keyword=keyword, monitor_object_id=monitor_object_id)


@openapi_expose(
    path="monitor/plugins/form",
    method="GET",
    schema=MonitorPluginFormQuerySerializer,
    response_schema=responses.PluginForm,
    inject="team_list_with_user",
    permission="integration_configure-View",
    permission_app="monitor",
    summary=f"查询插件接入配置页要填写的采集参数，不含查询语句（{_CATALOG_SCOPE}）",
)
def openapi_get_plugin_form(plugin_id, *, team=None, user_info=None):
    del user_info
    return get_plugin_form(team=team, plugin_id=plugin_id)


@openapi_expose(
    path="monitor/policy-groups",
    method="GET",
    schema=MonitorPolicyGroupQuerySerializer,
    response_schema=responses.PolicyGroups,
    inject="team_list_with_user",
    permission="strategy_list-View",
    permission_app="monitor",
    summary=f"分页查询监控对象在本组织下的策略组，只读且不创建默认组（{_ORG_SCOPE}）",
)
def openapi_list_policy_groups(
    page=1,
    page_size=20,
    keyword="",
    monitor_object_id=None,
    plugin_id=None,
    *,
    team=None,
    user_info=None,
):
    del user_info
    return list_policy_groups(
        team=team,
        page=page,
        page_size=page_size,
        keyword=keyword,
        monitor_object_id=monitor_object_id,
        plugin_id=plugin_id,
    )


@openapi_expose(
    path="monitor/integrations",
    method="POST",
    schema=MonitorIntegrationCreateSerializer,
    response_schema=responses.CreatedIntegrations,
    inject="team_list_with_user",
    permission="integration_configure-Add",
    permission_app="monitor",
    summary=f"保存主机、SNMP 或脚本接入：创建实例、写入采集参数、按选择加入策略组并下发（{_ORG_SCOPE}）",
    operation_log=OperationLogSpec(OperationLog.ACTION_CREATE, "创建监控接入", describe=describe_create_integration),
)
def openapi_create_integration(
    monitor_object_id,
    monitor_plugin_id,
    instances,
    configs=None,
    policy_group=None,
    credential=None,
    organization_id=None,
    *,
    team=None,
    user_info=None,
):
    return create_integration(
        team=team,
        user_info=user_info,
        monitor_object_id=monitor_object_id,
        monitor_plugin_id=monitor_plugin_id,
        instances=instances,
        configs=configs,
        policy_group=policy_group,
        credential=credential,
        organization_id=organization_id,
    )


@openapi_expose(
    path="monitor/integrations",
    method="DELETE",
    schema=MonitorIntegrationDeleteSerializer,
    response_schema=responses.IntegrationResult,
    inject="team_list_with_user",
    permission="asset-Delete",
    permission_app="monitor",
    summary=f"删除本组织的监控接入实例及其采集配置（{_ORG_SCOPE}）",
    operation_log=OperationLogSpec(OperationLog.ACTION_DELETE, "删除监控实例", describe=describe_delete_integrations),
)
def openapi_delete_integrations(instance_ids, *, team=None, user_info=None):
    return delete_integrations(team=team, user_info=user_info, instance_ids=instance_ids)


@openapi_expose(
    path="monitor/cluster-collectors",
    method="POST",
    schema=MonitorClusterCollectorCreateSerializer,
    response_schema=responses.Collector,
    inject="team_list_with_user",
    permission="integration_configure-Add",
    permission_app="monitor",
    summary=f"在 Kubernetes 或 K3s 接入向导中创建采集实例，collector_type 取 kubernetes 或 k3s（{_ORG_SCOPE}）",
    operation_log=OperationLogSpec(OperationLog.ACTION_CREATE, "新建集群采集实例", describe=describe_create_cluster_collector),
)
def openapi_create_cluster_collector(
    collector_type,
    monitor_object_id,
    name,
    instance_id,
    interval=None,
    *,
    team=None,
    user_info=None,
):
    return create_cluster_collector(
        team=team,
        user_info=user_info,
        collector_type=collector_type,
        monitor_object_id=monitor_object_id,
        name=name,
        instance_id=instance_id,
        interval=interval,
    )


@openapi_expose(
    path="monitor/cluster-collectors/install-command",
    method="POST",
    schema=MonitorClusterInstallCommandSerializer,
    response_schema=responses.InstallCommand,
    inject="team_list_with_user",
    permission="integration_configure-Add",
    permission_app="monitor",
    summary=f"生成复制到集群执行的安装命令；k3s 同时返回卸载命令，且不接受镜像仓库前缀和容忍度（{_ORG_SCOPE}）",
    operation_log=OperationLogSpec(OperationLog.ACTION_EXECUTE, "生成集群安装命令", describe=describe_cluster_install_command),
)
def openapi_cluster_install_command(
    collector_type,
    instance_id,
    cloud_region_id,
    image_registry_prefix=None,
    tolerations=None,
    *,
    team=None,
    user_info=None,
):
    del user_info
    return cluster_install_command(
        team=team,
        collector_type=collector_type,
        instance_id=instance_id,
        cloud_region_id=cloud_region_id,
        image_registry_prefix=image_registry_prefix,
        tolerations=tolerations,
    )


@openapi_expose(
    path="monitor/standalone-policies",
    method="POST",
    schema=MonitorStandalonePolicyCreateSerializer,
    response_schema=responses.CreatedPolicy,
    inject="team_list_with_user",
    permission="strategy_list-Add",
    permission_app="monitor",
    summary=f"给当前组织的一台主机创建单告警策略，指标必须已存在，其余检测项使用产品默认值（{_ORG_SCOPE}）",
)
def openapi_create_standalone_policy(
    name,
    host,
    metric_name="CPU使用率",
    threshold=None,
    organization_id=None,
    *,
    team=None,
    user_info=None,
):
    return create_standalone_policy(
        team=team,
        user_info=user_info,
        name=name,
        host=host,
        metric_name=metric_name,
        threshold=threshold,
        organization_id=organization_id,
    )


@openapi_expose(
    path="monitor/cluster-collectors/status",
    method="GET",
    schema=MonitorClusterStatusQuerySerializer,
    response_schema=responses.CollectorStatus,
    inject="team_list_with_user",
    permission="integration_configure-View",
    permission_app="monitor",
    summary=f"检查 Kubernetes 或 K3s 采集是否已经上报；kubernetes 要带监控对象（{_ORG_SCOPE}）",
)
def openapi_cluster_status(collector_type, instance_id, monitor_object_id=None, *, team=None, user_info=None):
    del user_info
    return cluster_status(
        team=team,
        collector_type=collector_type,
        instance_id=instance_id,
        monitor_object_id=monitor_object_id,
    )


@openapi_expose(
    path="monitor/standalone-policies",
    method="GET",
    schema=MonitorStandalonePolicyListSerializer,
    response_schema=policy_responses.StandalonePage,
    inject="team_list_with_user",
    permission="strategy_list-View",
    permission_app="monitor",
    summary=f"分页查询单策略，不含策略组内规则（{_ORG_SCOPE}）",
)
def openapi_list_standalone_policies(
    page=1,
    page_size=20,
    name="",
    monitor_object_id=None,
    instance_id="",
    organization_id=None,
    *,
    team=None,
    user_info=None,
):
    return list_standalone_policies(
        team=team,
        user_info=user_info,
        page=page,
        page_size=page_size,
        name=name,
        monitor_object_id=monitor_object_id,
        instance_id=instance_id,
        organization_id=organization_id,
    )


@openapi_expose(
    path="monitor/standalone-policies/detail",
    method="GET",
    schema=MonitorStandalonePolicyGetSerializer,
    response_schema=policy_responses.StandaloneDetail,
    inject="team_list_with_user",
    permission="strategy_list-View",
    permission_app="monitor",
    summary=f"按 policy_id 查询单策略告警条件（{_ORG_SCOPE}）",
)
def openapi_get_standalone_policy(policy_id, organization_id=None, *, team=None, user_info=None):
    return get_standalone_policy(
        team=team,
        user_info=user_info,
        policy_id=policy_id,
        organization_id=organization_id,
    )


@openapi_expose(
    path="monitor/policies/search",
    method="GET",
    schema=MonitorPolicySearchSerializer,
    response_schema=policy_responses.PolicySearch,
    inject="team_list_with_user",
    permission="strategy_list-View",
    permission_app="monitor",
    summary=f"按精确名称查询监控策略，同名返回多条（{_ORG_SCOPE}）",
)
def openapi_search_policies(name, organization_id=None, *, page=None, page_size=None, team=None, user_info=None):
    return search_policies(team=team, user_info=user_info, name=name, organization_id=organization_id, page=page, page_size=page_size)


@openapi_expose(
    path="monitor/condition-metrics",
    method="GET",
    schema=MonitorConditionMetricQuerySerializer,
    response_schema=ConditionMetricsResponseSerializer,
    inject="team_list_with_user",
    permission="strategy_list-View",
    permission_app="monitor",
    summary=f"查询监控对象上可用来编写告警条件的指标，不含查询语句（{_ORG_SCOPE}）",
)
def openapi_list_condition_metrics(monitor_object_id, organization_id=None, *, page=None, page_size=None, team=None, user_info=None):
    return list_condition_metrics(
        team=team,
        user_info=user_info,
        monitor_object_id=monitor_object_id,
        organization_id=organization_id,
        page=page,
        page_size=page_size,
    )


def _preview_change(action, payload, organization_id, team, user_info):
    return preview_standalone_policy_change(
        team=team,
        user_info=user_info,
        action=action,
        payload=payload,
        organization_id=organization_id,
    )


def _apply_change(action, payload, confirm_token, organization_id, team, user_info):
    return apply_standalone_policy_change(
        team=team,
        user_info=user_info,
        action=action,
        payload=payload,
        confirm_token=confirm_token,
        organization_id=organization_id,
    )


@openapi_expose(
    path="monitor/standalone-policies/preview-create",
    method="POST",
    schema=MonitorPolicyChangePreviewSerializer,
    response_schema=policy_responses.PreviewCreate,
    inject="team_list_with_user",
    permission="strategy_list-Add",
    permission_app="monitor",
    summary=f"预览新建单策略，返回一次性 confirm_token，不落库（{_ORG_SCOPE}）",
)
def openapi_preview_create_standalone(payload, organization_id=None, *, team=None, user_info=None):
    return _preview_change("create_standalone", payload, organization_id, team, user_info)


@openapi_expose(
    path="monitor/standalone-policies/apply-create",
    method="POST",
    schema=MonitorPolicyChangeApplySerializer,
    response_schema=policy_responses.Applied,
    inject="team_list_with_user",
    permission="strategy_list-Add",
    permission_app="monitor",
    summary=f"用预览令牌新建单策略（{_ORG_SCOPE}）",
)
def openapi_apply_create_standalone(payload, confirm_token, organization_id=None, *, team=None, user_info=None):
    return _apply_change("create_standalone", payload, confirm_token, organization_id, team, user_info)


@openapi_expose(
    path="monitor/standalone-policies/preview-update",
    method="POST",
    schema=MonitorPolicyUpdatePreviewSerializer,
    response_schema=policy_responses.Preview,
    inject="team_list_with_user",
    permission="strategy_list-Edit",
    permission_app="monitor",
    summary=f"预览修改单策略，返回一次性 confirm_token，不落库（{_ORG_SCOPE}）",
)
def openapi_preview_update_standalone(payload, organization_id=None, *, team=None, user_info=None):
    return _preview_change("update_standalone", payload, organization_id, team, user_info)


@openapi_expose(
    path="monitor/standalone-policies/apply-update",
    method="POST",
    schema=MonitorPolicyUpdateApplySerializer,
    response_schema=policy_responses.Applied,
    inject="team_list_with_user",
    permission="strategy_list-Edit",
    permission_app="monitor",
    summary=f"用预览令牌修改单策略（{_ORG_SCOPE}）",
)
def openapi_apply_update_standalone(payload, confirm_token, organization_id=None, *, team=None, user_info=None):
    return _apply_change("update_standalone", payload, confirm_token, organization_id, team, user_info)


@openapi_expose(
    path="monitor/standalone-policies/preview-delete",
    method="POST",
    schema=MonitorPolicyDeletePreviewSerializer,
    response_schema=policy_responses.PreviewDelete,
    inject="team_list_with_user",
    permission="strategy_list-Delete",
    permission_app="monitor",
    summary=f"预览删除单策略，返回一次性 confirm_token，不落库（{_ORG_SCOPE}）",
)
def openapi_preview_delete_standalone(payload, organization_id=None, *, team=None, user_info=None):
    return _preview_change("delete_standalone", payload, organization_id, team, user_info)


@openapi_expose(
    path="monitor/standalone-policies/apply-delete",
    method="POST",
    schema=MonitorPolicyDeleteApplySerializer,
    response_schema=policy_responses.Applied,
    inject="team_list_with_user",
    permission="strategy_list-Delete",
    permission_app="monitor",
    summary=f"用预览令牌删除单策略（{_ORG_SCOPE}）",
)
def openapi_apply_delete_standalone(payload, confirm_token, organization_id=None, *, team=None, user_info=None):
    return _apply_change("delete_standalone", payload, confirm_token, organization_id, team, user_info)


def _monitor_actor(user_info, team):
    payload = dict(user_info or {})
    ids = list(team or [])
    payload["team"] = ids[0] if ids else None
    payload["include_children"] = bool(payload.get("include_children", False))
    return payload


def _time_text(value):
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def _present(**fields):
    return {key: value for key, value in fields.items() if value is not None}


_QUERY_SCOPE = "组织口径：按调用人的活动组织和包含子组织标记过滤"


@openapi_expose(
    path="monitor/metrics/history",
    method="GET",
    schema=MetricHistoryQuerySerializer,
    response_schema=MetricHistoryResponseSerializer,
    inject="team_list_with_user",
    permission="view_list-View",
    permission_app="monitor",
    summary=f"按时间窗口和授权实例分页查询指标历史采样点（{_QUERY_SCOPE}）",
)
def openapi_metric_history(monitor_obj_id, metric, start, end, step, instance_ids=None, page=1, page_size=20, *, team=None, user_info=None):
    return query_metric_history(
        monitor_obj_id=monitor_obj_id,
        metric=metric,
        start=start,
        end=end,
        step=step,
        instance_ids=instance_ids,
        page=page,
        page_size=page_size,
        team=team,
        actor=_monitor_actor(user_info, team),
    )


@openapi_expose(
    path="monitor/hosts/snapshot",
    method="GET",
    schema=MonitorHostSnapshotQuerySerializer,
    response_schema=responses.HostSnapshot,
    inject="team_list_with_user",
    permission="view_list-View",
    permission_app="monitor",
    summary=f"查询主机资源快照（{_QUERY_SCOPE}）",
)
def openapi_host_snapshot(scope="", instance_ids=None, start=None, end=None, *, team=None, user_info=None):
    window = [_time_text(start), _time_text(end)] if start is not None and end is not None else None
    return get_host_resource_snapshot(
        scope=scope,
        instance_ids=instance_ids or [],
        time=window,
        user_info=_monitor_actor(user_info, team),
    )


@openapi_expose(
    path="monitor/hosts/top",
    method="GET",
    schema=MonitorHostTopQuerySerializer,
    response_schema=responses.HostTop,
    inject="team_list_with_user",
    permission="view_list-View",
    permission_app="monitor",
    summary=f"按明确起止时间排主机资源（{_QUERY_SCOPE}）",
)
def openapi_host_top(metric_type, start, end, aggregation="", limit=None, *, team=None, user_info=None):
    return get_host_resource_top_by_time(
        metric_type,
        start=_time_text(start),
        end=_time_text(end),
        aggregation=aggregation or None,
        limit=limit,
        user_info=_monitor_actor(user_info, team),
    )


@openapi_expose(
    path="monitor/instances/metrics",
    method="GET",
    schema=MonitorInstanceMetricsQuerySerializer,
    response_schema=responses.InstanceMetrics,
    inject="team_list_with_user",
    permission="view_list-View",
    permission_app="monitor",
    summary=f"查询一个监控实例上的指标（{_QUERY_SCOPE}）",
)
def openapi_instance_metrics(
    monitor_obj_id,
    instance_id,
    page=1,
    page_size=20,
    only_with_data=False,
    lookback="1h",
    *,
    team=None,
    user_info=None,
):
    return monitor_instance_metrics(
        _present(
            monitor_obj_id=monitor_obj_id,
            instance_id=instance_id,
            page=page,
            page_size=page_size,
            only_with_data=only_with_data,
            lookback=lookback,
        ),
        user_info=_monitor_actor(user_info, team),
    )


@openapi_expose(
    path="monitor/policy-alerts/active",
    method="GET",
    schema=MonitorPolicyAlertQuerySerializer,
    response_schema=responses.ActiveAlerts,
    inject="team_list_with_user",
    permission="view_list-View",
    permission_app="monitor",
    summary=f"查询仍在活动的策略告警（{_QUERY_SCOPE}）",
)
def openapi_active_policy_alerts(
    page=1,
    page_size=20,
    monitor_obj_id=None,
    instance_ids=None,
    level=None,
    alert_type=None,
    order="",
    limit=None,
    *,
    team=None,
    user_info=None,
):
    return query_latest_active_alerts(
        _present(
            page=page,
            page_size=page_size,
            monitor_obj_id=monitor_obj_id,
            instance_ids=instance_ids,
            level=level,
            alert_type=alert_type,
            order=order or None,
            limit=limit,
        ),
        user_info=_monitor_actor(user_info, team),
    )


@openapi_expose(
    path="monitor/policy-alerts/segments",
    method="GET",
    schema=MonitorPolicyAlertSegmentQuerySerializer,
    response_schema=responses.AlertSegments,
    inject="team_list_with_user",
    permission="view_list-View",
    permission_app="monitor",
    summary=f"查询策略告警时间段（{_QUERY_SCOPE}）",
)
def openapi_policy_alert_segments(
    monitor_obj_id,
    start,
    end,
    page=1,
    page_size=20,
    instance_ids=None,
    level=None,
    alert_type=None,
    order="",
    limit=None,
    instance_id="",
    status=None,
    *,
    team=None,
    user_info=None,
):
    del order, limit
    return query_monitor_alert_segments(
        _present(
            monitor_obj_id=monitor_obj_id,
            start=start,
            end=end,
            page=page,
            page_size=page_size,
            instance_ids=instance_ids,
            instance_id=instance_id or None,
            status=status,
            level=level,
            alert_type=alert_type,
        ),
        user_info=_monitor_actor(user_info, team),
    )


_POLICY_ADMIN_SCOPE = "组织口径：按调用人的活动组织和包含子组织标记过滤。子组织只读"


_POLICY_WRITE_PERMISSION = "strategy_list-Add,strategy_list-Edit,strategy_list-Delete"


def _unwrap_nats(result):
    if isinstance(result, dict) and result.get("result") is False:
        return result
    if isinstance(result, dict) and "data" in result:
        return result["data"]
    return result


@openapi_expose(
    path="monitor/policy-admin/groups",
    method="GET",
    schema=MonitorPolicyAdminGroupListSerializer,
    response_schema=policy_responses.GroupPage,
    inject="team_list_with_user",
    permission="strategy_list-View",
    permission_app="monitor",
    summary=f"列出当前组织可见的监控策略组，不含规则正文（{_POLICY_ADMIN_SCOPE}）",
)
def openapi_list_policy_admin_groups(
    page=1,
    page_size=20,
    name="",
    monitor_object_id=None,
    *,
    team=None,
    user_info=None,
):
    return _unwrap_nats(
        list_monitor_policy_groups(
            monitor_object_id=monitor_object_id,
            name=name or None,
            page=page,
            page_size=page_size,
            user_info=_monitor_actor(user_info, team),
        )
    )


@openapi_expose(
    path="monitor/policy-admin/group",
    method="GET",
    schema=MonitorPolicyAdminGroupQuerySerializer,
    response_schema=policy_responses.GroupDetail,
    inject="team_list_with_user",
    permission="strategy_list-View",
    permission_app="monitor",
    summary=f"查看一个策略组的规则、检测频率和通知（{_POLICY_ADMIN_SCOPE}）",
)
def openapi_get_policy_admin_group(group_id, *, team=None, user_info=None):
    return _unwrap_nats(get_monitor_policy_group(group_id=group_id, user_info=_monitor_actor(user_info, team)))


@openapi_expose(
    path="monitor/policy-admin/standalone-policies",
    method="GET",
    schema=MonitorPolicyAdminStandaloneListSerializer,
    response_schema=policy_responses.StandalonePage,
    inject="team_list_with_user",
    permission="strategy_list-View",
    permission_app="monitor",
    summary=f"列出单策略。组内规则不在这里（{_POLICY_ADMIN_SCOPE}）",
)
def openapi_list_policy_admin_standalone(
    page=1,
    page_size=20,
    name="",
    monitor_object_id=None,
    instance_id=None,
    *,
    team=None,
    user_info=None,
):
    return _unwrap_nats(
        list_standalone_monitor_policies(
            monitor_object_id=monitor_object_id,
            name=name or None,
            instance_id=instance_id or None,
            page=page,
            page_size=page_size,
            user_info=_monitor_actor(user_info, team),
        )
    )


@openapi_expose(
    path="monitor/policy-admin/standalone-policy",
    method="GET",
    schema=MonitorPolicyAdminStandaloneQuerySerializer,
    response_schema=policy_responses.StandaloneDetail,
    inject="team_list_with_user",
    permission="strategy_list-View",
    permission_app="monitor",
    summary=f"查看一条单策略的告警条件。组内规则拒绝并带回策略组编号（{_POLICY_ADMIN_SCOPE}）",
)
def openapi_get_policy_admin_standalone(policy_id, *, team=None, user_info=None):
    return _unwrap_nats(get_standalone_monitor_policy(policy_id=policy_id, user_info=_monitor_actor(user_info, team)))


@openapi_expose(
    path="monitor/policy-admin/instance-policy",
    method="GET",
    schema=MonitorPolicyAdminInstanceQuerySerializer,
    response_schema=policy_responses.InstancePolicy,
    inject="team_list_with_user",
    permission="strategy_list-View",
    permission_app="monitor",
    summary=f"查看一台实例所在的策略组和覆盖它的单策略（{_POLICY_ADMIN_SCOPE}）",
)
def openapi_get_policy_admin_instance(instance_id, *, team=None, user_info=None):
    return _unwrap_nats(get_monitor_instance_policy(instance_id=instance_id, user_info=_monitor_actor(user_info, team)))


@openapi_expose(
    path="monitor/policy-admin/condition-metrics",
    method="GET",
    schema=MonitorPolicyAdminConditionMetricsSerializer,
    response_schema=ConditionMetricsResponseSerializer,
    inject="team_list_with_user",
    permission="strategy_list-View",
    permission_app="monitor",
    summary=f"列出某个监控对象上可以用来编写告警条件的指标，不含查询语句（{_POLICY_ADMIN_SCOPE}）",
)
def openapi_list_policy_admin_condition_metrics(monitor_object_id, *, page=None, page_size=None, team=None, user_info=None):
    return _unwrap_nats(
        list_monitor_condition_metrics(monitor_object_id=monitor_object_id, page=page, page_size=page_size, user_info=_monitor_actor(user_info, team))
    )


@openapi_expose(
    path="monitor/policy-admin/preview",
    method="POST",
    schema=MonitorPolicyAdminPreviewSerializer,
    response_schema=policy_responses.Preview,
    inject="team_list_with_user",
    permission=_POLICY_WRITE_PERMISSION,
    permission_app="monitor",
    summary=f"预览一次监控策略修改，不保存，并返回 confirm_token（{_POLICY_ADMIN_SCOPE}）",
)
def openapi_preview_policy_admin_change(action, payload, *, team=None, user_info=None):
    return _unwrap_nats(preview_monitor_policy_change(action=action, payload=payload, user_info=_monitor_actor(user_info, team)))


@openapi_expose(
    path="monitor/policy-admin/apply",
    method="POST",
    schema=MonitorPolicyAdminApplySerializer,
    response_schema=policy_responses.Applied,
    inject="team_list_with_user",
    permission=_POLICY_WRITE_PERMISSION,
    permission_app="monitor",
    summary=f"按预览时的同一份 action、payload 和 confirm_token 保存监控策略（{_POLICY_ADMIN_SCOPE}）",
)
def openapi_apply_policy_admin_change(action, payload, confirm_token, *, team=None, user_info=None):
    return _unwrap_nats(
        apply_monitor_policy_change(
            action=action,
            payload=payload,
            confirm_token=confirm_token,
            user_info=_monitor_actor(user_info, team),
        )
    )
