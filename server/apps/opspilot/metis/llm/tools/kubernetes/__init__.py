"""Kubernetes工具模块

这个模块包含了所有Kubernetes相关的工具函数，按功能分类到不同的子模块中：
- resources: 基础资源查询工具
- diagnostics: 故障诊断和监控工具
- analysis: 配置分析和策略检查工具
- utils: 通用辅助函数
"""

from apps.opspilot.metis.llm.tools.common.tool_exports import export_tools as _export_tools
from apps.opspilot.metis.llm.tools.kubernetes import (
    analysis,
    batch_operations,
    cluster,
    data_collection,
    diagnostics,
    diagnostics_advanced,
    exec_ops,
    metrics,
    node_diagnostics,
    optimization,
    query,
    remediation,
    resources,
    tracing,
    utils,
)

CONSTRUCTOR_PARAMS = [
    {
        "name": "kubernetes_instances",
        "type": "array",
        "required": False,
        "description": "Kubernetes 实例列表，每个实例包含 id、name、kubeconfig_data",
    },
]


__all__ = _export_tools(
    globals(),
    # 基础资源查询工具
    resources.get_kubernetes_namespaces,
    resources.list_kubernetes_pods,
    resources.list_kubernetes_nodes,
    resources.list_kubernetes_deployments,
    resources.list_kubernetes_services,
    resources.list_kubernetes_events,
    resources.get_kubernetes_resource_yaml,
    resources.get_kubernetes_pod_logs,
    resources.get_kubernetes_previous_pod_logs,
    resources.search_workload_across_namespaces,
    diagnostics.get_failed_kubernetes_pods,
    diagnostics.get_pending_kubernetes_pods,
    diagnostics.get_not_ready_kubernetes_pods,
    diagnostics.get_high_restart_kubernetes_pods,
    diagnostics.get_recently_restarted_kubernetes_pods,
    diagnostics.get_kubernetes_node_capacity,
    diagnostics.get_kubernetes_orphaned_resources,
    diagnostics.diagnose_kubernetes_pod_issues,
    diagnostics.collect_pod_restart_evidence,
    node_diagnostics.diagnose_node_issues,
    # 配置分析和策略检查工具
    analysis.check_kubernetes_resource_quotas,
    analysis.check_kubernetes_network_policies,
    analysis.check_kubernetes_persistent_volumes,
    analysis.check_kubernetes_ingress,
    analysis.check_kubernetes_daemonsets,
    analysis.check_kubernetes_statefulsets,
    analysis.check_kubernetes_jobs,
    analysis.check_kubernetes_endpoints,
    analysis.analyze_deployment_configurations,
    analysis.check_kubernetes_hpa_status,
    # 集群检查和连接工具
    cluster.verify_kubernetes_connection,
    cluster.get_kubernetes_contexts,
    cluster.list_kubernetes_api_resources,
    cluster.explain_kubernetes_resource,
    cluster.describe_kubernetes_resource,
    cluster.kubernetes_troubleshooting_guide,
    # 高级查询工具
    query.kubectl_get_resources,
    query.kubectl_get_all_resources,
    # 链路追踪和关联分析工具 (P0)
    tracing.trace_service_chain,
    tracing.get_resource_events_timeline,
    tracing.analyze_pod_restart_pattern,
    tracing.check_oom_events,
    # 故障自愈工具 (P1)
    remediation.restart_pod,
    remediation.scale_deployment,
    remediation.get_deployment_revision_history,
    remediation.rollback_deployment,
    remediation.delete_kubernetes_resource,
    remediation.wait_for_pod_ready,
    # 配置优化工具 (P2)
    optimization.check_scaling_capacity,
    optimization.check_pod_distribution,
    optimization.validate_probe_configuration,
    optimization.compare_deployment_revisions,
    metrics.get_kubernetes_pods_top,
    metrics.get_kubernetes_nodes_top,
    exec_ops.exec_in_pod,
    # 高级诊断工具 (P0-新增)
    diagnostics_advanced.diagnose_pending_pod_issues,
    diagnostics_advanced.check_network_policies_blocking,
    diagnostics_advanced.check_pvc_capacity,
    # 批量操作工具 (P1-新增)
    batch_operations.batch_restart_pods,
    batch_operations.find_configmap_consumers,
    batch_operations.cleanup_failed_pods,
    # 告警驱动采集编排工具
    data_collection.normalize_alert_event,
    data_collection.resolve_k8s_target_from_alert,
    data_collection.collect_k8s_context_by_target_type,
    data_collection.build_incident_evidence_package,
    # 通用工具函数
    utils.prepare_context,
    utils.format_bytes,
    utils.parse_resource_quantity,
    utils.get_current_cluster_name,
    include_constructor=False,
)


# ---------------------------------------------------------------------------
# 执行后验证元数据（附加到操作类工具）
# ---------------------------------------------------------------------------

_VERIFICATION_TOOLS = [
    (
        remediation.restart_pod,
        {
            "verify_tool": "list_kubernetes_pods",
            "args_mapping": {"namespace": "namespace"},
            "delay_seconds": 5.0,
            "description": "验证 Pod 重启后状态是否恢复为 Running",
        },
    ),
    (
        remediation.scale_deployment,
        {
            "verify_tool": "list_kubernetes_deployments",
            "args_mapping": {"namespace": "namespace"},
            "delay_seconds": 5.0,
            "description": "验证 Deployment 副本数是否已调整到目标值",
        },
    ),
    (
        remediation.delete_kubernetes_resource,
        {
            "verify_tool": "kubectl_get_resources",
            "args_mapping": {"namespace": "namespace"},
            "delay_seconds": 3.0,
            "description": "验证资源是否已被成功删除",
        },
    ),
    (
        remediation.rollback_deployment,
        {
            "verify_tool": "list_kubernetes_deployments",
            "args_mapping": {"namespace": "namespace"},
            "delay_seconds": 5.0,
            "description": "验证 Deployment 是否已成功回滚到指定版本",
        },
    ),
]

for _tool_obj, _verify_spec in _VERIFICATION_TOOLS:
    if not hasattr(_tool_obj, "metadata") or _tool_obj.metadata is None:
        _tool_obj.metadata = {}
    _tool_obj.metadata["verification"] = _verify_spec


# ---------------------------------------------------------------------------
# 操作回滚元数据（附加到操作类工具）
# ---------------------------------------------------------------------------

_ROLLBACK_TOOLS = [
    (
        remediation.scale_deployment,
        {
            "snapshot_tool": "list_kubernetes_deployments",
            "snapshot_args_mapping": {"namespace": "namespace"},
            "rollback_tool": "scale_deployment",
            "rollback_args_mapping": {"deployment_name": "deployment_name", "namespace": "namespace"},
            "rollback_snapshot_args": {},
            "strategy": "prompt",
            "description": "回滚 Deployment 副本数到操作前的值",
        },
    ),
    (
        remediation.rollback_deployment,
        {
            "snapshot_tool": "get_deployment_revision_history",
            "snapshot_args_mapping": {"deployment_name": "deployment_name", "namespace": "namespace"},
            "rollback_tool": "rollback_deployment",
            "rollback_args_mapping": {"deployment_name": "deployment_name", "namespace": "namespace"},
            "rollback_snapshot_args": {},
            "strategy": "prompt",
            "description": "回滚操作可通过再次回滚到之前的 revision 来撤销",
        },
    ),
    (
        remediation.restart_pod,
        {
            "strategy": "none",
            "description": "Pod 重启由控制器重建，不可回滚",
        },
    ),
    (
        remediation.delete_kubernetes_resource,
        {
            "strategy": "none",
            "description": "资源删除不可自动回滚，需手动重新创建",
        },
    ),
]

for _tool_obj, _rb_spec in _ROLLBACK_TOOLS:
    if not hasattr(_tool_obj, "metadata") or _tool_obj.metadata is None:
        _tool_obj.metadata = {}
    _tool_obj.metadata["rollback"] = _rb_spec


_APPROVAL_TOOLS = [
    (
        exec_ops.exec_in_pod,
        {
            "required": True,
            "description": "在 Pod 内执行白名单诊断命令，需人工审批",
        },
    ),
]

for _tool_obj, _approval_spec in _APPROVAL_TOOLS:
    if not hasattr(_tool_obj, "metadata") or _tool_obj.metadata is None:
        _tool_obj.metadata = {}
    _tool_obj.metadata["approval"] = _approval_spec
