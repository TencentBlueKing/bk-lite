"""Monitor built-in toolset backed by Monitor RPC/NATS.

用当前用户身份查询 BK-Lite 监控数据：已纳管对象与实例、指标定义与时序、
主机资源快照，以及监控策略产生的活跃告警与告警历史。
交互会话里还可以查询和修改监控策略；定时和无人值守会话不能修改。
覆盖主机、Kubernetes、中间件等对象上的 CPU/内存/磁盘/业务等指标。

说明：本模块 docstring 仅供 parse_tools_yml 入库与界面展示；
给大模型的调用约束写在各 @tool(description=...) 中，运行时从代码加载。
"""

from apps.opspilot.metis.llm.tools.common.tool_exports import export_tools as _export_tools
from apps.opspilot.metis.llm.tools.monitor import alerts, metrics, objects, policies

CONSTRUCTOR_PARAMS = []

__all__ = _export_tools(
    globals(),
    objects.monitor_list_objects,
    objects.monitor_list_object_instances,
    metrics.monitor_list_object_metrics,
    metrics.monitor_list_instance_metrics,
    metrics.monitor_query_metric_data,
    metrics.monitor_summarize_metric_trend,
    metrics.monitor_get_host_resource_snapshot,
    metrics.monitor_get_host_resource_top_by_time,
    alerts.monitor_list_active_alerts,
    alerts.monitor_query_alert_segments,
    policies.monitor_list_policy_groups,
    policies.monitor_get_policy_group,
    policies.monitor_list_standalone_policies,
    policies.monitor_get_standalone_policy,
    policies.monitor_get_instance_policy,
    policies.monitor_list_condition_metrics,
    policies.monitor_preview_policy_change,
    policies.monitor_apply_policy_change,
)
