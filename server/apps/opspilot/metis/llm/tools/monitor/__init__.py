"""Monitor built-in toolset backed by Monitor RPC/NATS.

用当前用户身份查询 BK-Lite 监控数据：已纳管对象与实例、指标定义与时序、
主机资源快照，以及监控策略产生的活跃告警与告警历史。
交互会话里还可以查询和修改监控策略；定时和无人值守会话不能修改。
覆盖主机、Kubernetes、中间件等对象上的 CPU/内存/磁盘/业务等指标。

说明：本模块 docstring 仅供 parse_tools_yml 入库与界面展示；
给大模型的调用约束写在各 @tool(description=...) 中，运行时从代码加载。
"""

from apps.opspilot.metis.llm.tools.monitor.alerts import monitor_list_active_alerts, monitor_query_alert_segments
from apps.opspilot.metis.llm.tools.monitor.metrics import (
    monitor_get_host_resource_snapshot,
    monitor_get_host_resource_top_by_time,
    monitor_list_instance_metrics,
    monitor_list_object_metrics,
    monitor_query_metric_data,
    monitor_summarize_metric_trend,
)
from apps.opspilot.metis.llm.tools.monitor.objects import monitor_list_object_instances, monitor_list_objects
from apps.opspilot.metis.llm.tools.monitor.policies import (
    monitor_apply_policy_change,
    monitor_get_instance_policy,
    monitor_get_policy_group,
    monitor_get_standalone_policy,
    monitor_list_condition_metrics,
    monitor_list_policy_groups,
    monitor_list_standalone_policies,
    monitor_preview_policy_change,
)

CONSTRUCTOR_PARAMS = []

for _query in (
    monitor_list_objects,
    monitor_list_object_instances,
    monitor_list_object_metrics,
    monitor_list_instance_metrics,
    monitor_query_metric_data,
    monitor_summarize_metric_trend,
    monitor_get_host_resource_snapshot,
    monitor_get_host_resource_top_by_time,
    monitor_list_active_alerts,
    monitor_query_alert_segments,
    monitor_list_policy_groups,
    monitor_get_policy_group,
    monitor_list_standalone_policies,
    monitor_get_standalone_policy,
    monitor_get_instance_policy,
    monitor_list_condition_metrics,
):
    _query.metadata = {"readOnlyHint": True}
del _query

__all__ = [
    "CONSTRUCTOR_PARAMS",
    "monitor_list_objects",
    "monitor_list_object_instances",
    "monitor_list_object_metrics",
    "monitor_list_instance_metrics",
    "monitor_query_metric_data",
    "monitor_summarize_metric_trend",
    "monitor_get_host_resource_snapshot",
    "monitor_get_host_resource_top_by_time",
    "monitor_list_active_alerts",
    "monitor_query_alert_segments",
    "monitor_list_policy_groups",
    "monitor_get_policy_group",
    "monitor_list_standalone_policies",
    "monitor_get_standalone_policy",
    "monitor_get_instance_policy",
    "monitor_list_condition_metrics",
    "monitor_preview_policy_change",
    "monitor_apply_policy_change",
]
