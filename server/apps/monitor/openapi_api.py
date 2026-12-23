"""监控统一 OpenAPI 网关端点。"""

from apps.core.openapi.decorators import OperationLogSpec, openapi_expose
from apps.monitor.nats.monitor import (
    get_host_resource_snapshot,
    get_host_resource_top_by_time,
    monitor_instance_metrics,
    query_latest_active_alerts,
    query_monitor_alert_segments,
    summarize_metric_trend,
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
from apps.monitor.openapi_serializers import (
    MonitorClusterCollectorCreateSerializer,
    MonitorClusterInstallCommandSerializer,
    MonitorClusterStatusQuerySerializer,
    MonitorHostSnapshotQuerySerializer,
    MonitorHostTopQuerySerializer,
    MonitorInstanceMetricsQuerySerializer,
    MonitorInstanceQuerySerializer,
    MonitorIntegrationCreateSerializer,
    MonitorIntegrationDeleteSerializer,
    MonitorMetricQuerySerializer,
    MonitorMetricRangeQuerySerializer,
    MonitorMetricTrendQuerySerializer,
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
    MonitorPolicyGroupQuerySerializer,
    MonitorPolicyQuerySerializer,
)
from apps.monitor.openapi_service import (
    cluster_install_command,
    cluster_status,
    create_cluster_collector,
    create_integration,
    delete_integrations,
    get_plugin_form,
    list_instances,
    list_metrics,
    list_objects,
    list_plugins,
    list_policies,
    list_policy_groups,
    query_metric_instant,
    query_metric_range,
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
    step="5m",
    instance_ids=None,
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
    path="monitor/plugins",
    method="GET",
    schema=MonitorPluginQuerySerializer,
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
    )


@openapi_expose(
    path="monitor/integrations",
    method="DELETE",
    schema=MonitorIntegrationDeleteSerializer,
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
    path="monitor/cluster-collectors/status",
    method="GET",
    schema=MonitorClusterStatusQuerySerializer,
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
    path="monitor/metrics/trend",
    method="GET",
    schema=MonitorMetricTrendQuerySerializer,
    inject="team_list_with_user",
    permission="view_list-View",
    permission_app="monitor",
    summary=f"汇总指标趋势，不返回原始点（{_QUERY_SCOPE}）",
)
def openapi_metric_trend(
    monitor_obj_id,
    metric,
    lookback_days=None,
    horizon_days=None,
    threshold=None,
    instance_ids=None,
    *,
    team=None,
    user_info=None,
):
    return summarize_metric_trend(
        _present(
            monitor_obj_id=monitor_obj_id,
            metric=metric,
            lookback_days=lookback_days,
            horizon_days=horizon_days,
            threshold=threshold,
            instance_ids=instance_ids,
        ),
        user_info=_monitor_actor(user_info, team),
    )


@openapi_expose(
    path="monitor/hosts/snapshot",
    method="GET",
    schema=MonitorHostSnapshotQuerySerializer,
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
    del page, page_size
    return query_latest_active_alerts(
        _present(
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
            start=_time_text(start),
            end=_time_text(end),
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
    inject="team_list_with_user",
    permission="strategy_list-View",
    permission_app="monitor",
    summary=f"列出某个监控对象上可以用来编写告警条件的指标，不含查询语句（{_POLICY_ADMIN_SCOPE}）",
)
def openapi_list_policy_admin_condition_metrics(monitor_object_id, *, team=None, user_info=None):
    return _unwrap_nats(list_monitor_condition_metrics(monitor_object_id=monitor_object_id, user_info=_monitor_actor(user_info, team)))


@openapi_expose(
    path="monitor/policy-admin/preview",
    method="POST",
    schema=MonitorPolicyAdminPreviewSerializer,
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
