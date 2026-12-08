# OCP timeseries query routes verified against the official metric list
# and HKAA OCP v4.5.1 samples. app + groupBy must match metricsWithLabel.
#
# Collection is a compressed official set, not the 778-row catalog:
# 1. Excel Alarm Items pink rows (33) plus XCE five (backup + standby tenant)
#    — must-monitor via active-alarm gauges, except NTP
# 2. Excel Realtime Metrics — official dashboard set, all valued in the zip
# 3. Zip-valued resource gauges that back those pink alarms or the existing
#    display/policy cards (CPU/mem/disk, assigned %, NTP, IO queue, JVM)
# 4. XCE standby tenant timeseries (delay seconds, restore status code)

from __future__ import annotations

CLUSTER_LABELS = ("ob_cluster_name", "ob_cluster_id")

DIMENSIONS: dict[str, tuple[str, tuple[str, ...]]] = {
    "CLUSTER": ("ob", CLUSTER_LABELS),
    "TENANT": ("ob", (*CLUSTER_LABELS, "tenant_name", "tenant_id")),
    "OBSERVER": ("ob", (*CLUSTER_LABELS, "svr_ip", "svr_port")),
    "UNIT": ("ob", (*CLUSTER_LABELS, "tenant_name", "tenant_id", "svr_ip", "svr_port")),
    "LOG_SERVICE": ("ob", (*CLUSTER_LABELS, "tenant_name", "tenant_id")),
    "HOST": ("host", ("svr_ip",)),
    "ODP": ("obproxy", ("obproxy_cluster", "svr_ip")),
    "OCP": ("ocp", ("svr_ip",)),
    "AGENT": ("host", ("svr_ip",)),
    "BINLOG": ("ob", CLUSTER_LABELS),
}

RESOURCE_TYPE = {
    "CLUSTER": "oceanbase_cluster",
    "TENANT": "oceanbase_tenant",
    "OBSERVER": "oceanbase_observer",
    "UNIT": "oceanbase_unit",
    "LOG_SERVICE": "oceanbase_tenant",
    "HOST": "oceanbase_host",
    "ODP": "oceanbase_proxy",
    "OCP": "oceanbase_ocp",
    "AGENT": "oceanbase_host",
    "BINLOG": "oceanbase_cluster",
}

CATALOG_SCOPES = ("CLUSTER", "TENANT", "HOST", "OBPROXY")
METRIC_BATCH = 10

# Excel Alarm Items, theme-5 pink = "alerts we recommend prioritizing".
# (alarm_type, name_zh, name_en, object, weopsx_level)
RECOMMENDED_ALARMS: tuple[tuple[str, str, str, str, str], ...] = (
    ("os_kernel_ntp_delay", "服务器NTP不同步", "Excessive offset between host and the clock source", "OceanBase Host", "critical"),
    ("obagent_dead", "agent服务不可用", "agent service dead", "OceanBase Host", "critical"),
    ("ob_cannot_connected", "OceanBase服务器无法连接", "Cannot connect to OBServer", "OceanBase Host", "critical"),
    ("ob_server_stopped", "OceanBase服务器停止服务", "OceanBase service stopped", "OceanBase Host", "critical"),
    (
        "ob_host_connection_percent_over_threshold",
        "OceanBase服务器连接数百分比超限",
        "OceanBase host connection percent over threshold",
        "OceanBase Host",
        "error",
    ),
    (
        "ob_cpu_assigned_percent_over_threshold",
        "OceanBase已经分配给租户的CPU占比超限",
        "Share of CPU allocated to tenants exceeds the threshold",
        "OceanBase Host",
        "warning",
    ),
    (
        "ob_mem_assigned_percent_over_threshold",
        "OceanBase已经分配给租户的内存占比超限",
        "Share of memory allocated to tenants exceeds the threshold",
        "OceanBase Host",
        "warning",
    ),
    ("ob_cluster_exists_inactive_server", "OceanBase集群存在不工作 OBServer", "OceanBase cluster exists inactive OBServer", "OceanBase Cluster", "error"),
    ("ob_cluster_merge_timeout", "OceanBase集群合并超时", "OceanBase cluster merge timeout", "OceanBase Cluster", "error"),
    ("ob_cluster_merge_error", "OceanBase集群合并出错", "OceanBase cluster merge error", "OceanBase Cluster", "error"),
    ("ob_cluster_no_frozen", "OceanBase集群长时间未冻结", "OceanBase cluster has not frozen for a long time", "OceanBase Cluster", "error"),
    ("ob_cluster_no_merge", "OceanBase集群长时间未合并", "OceanBase cluster has not compacted for a long time", "OceanBase Cluster", "error"),
    (
        "ob_server_cannot_connect_arbitration",
        "OceanBase集群存在无法与仲裁服务通信的节点",
        "OceanBase cluster servers arbitration status inactive",
        "OceanBase Cluster",
        "error",
    ),
    ("standby_cluster_sync_status_error", "备集群同步状态异常", "Standby cluster sync status error", "OceanBase Cluster", "warning"),
    ("ob_tenant_compaction_error", "OceanBase租户合并出错", "OceanBase tenant compaction error", "OceanBase Tenant", "error"),
    ("ob_tenant_no_frozen", "OceanBase租户长时间未冻结", "OceanBase tenant has not frozen for a long time", "OceanBase Tenant", "error"),
    ("ob_tenant_no_compaction", "OceanBase租户长时间未合并", "OceanBase tenant has not compacted for a long time", "OceanBase Tenant", "error"),
    ("ob_tenant_log_stream_degraded", "OceanBase租户存在已降级的日志流", "OceanBase tenant have degraded log stream", "OceanBase Tenant", "error"),
    ("ob_tenant_partition_leader_absent", "OceanBase 租户分区无主", "OceanBase tenant partition leader absent", "OceanBase Tenant", "error"),
    ("ob_tenant_partition_replica_absent", "OceanBase 租户分区缺副本", "OceanBase tenant partition replica absent", "OceanBase Tenant", "error"),
    ("ob_tenant_log_stream_replica_absent", "OceanBase 租户日志流缺副本", "OceanBase tenant log stream replica absent", "OceanBase Tenant", "error"),
    ("ob_tenant_log_stream_leader_absent", "OceanBase 租户日志流无主", "OceanBase tenant log stream leader absent", "OceanBase Tenant", "error"),
    ("tenant_all_unit_server_not_connectable", "OceanBase租户无法连接", "OceanBase tenant is not connectable", "OceanBase Tenant", "warning"),
    ("ob_host_disk_readonly", "OceanBase服务器磁盘只读", "OceanBase host disk readonly", "OceanBase Host", "error"),
    ("ob_host_invalid_disk_exists", "OBServer存在坏盘", "OBServer contains invalid disk", "OceanBase Host", "error"),
    ("os_kernel_io_hang", "OceanBase server 服务器 IO Hang", "OceanBase server IO Hang", "OceanBase Host", "error"),
    ("os_observer_not_exist", "OceanBase server 进程不存在", "OceanBase server process not exist", "OceanBase Host", "error"),
    ("os_observer_core_dump", "OceanBase server Core Dump", "OceanBase server Core Dump", "OceanBase Host", "error"),
    ("obproxy_process_stop", "OBProxy 进程停止", "OBProxy process stopped", "OceanBase Proxy", "error"),
    ("obproxy_process_dead", "OBProxy进程不存在", "OBProxy process is dead", "OceanBase Proxy", "critical"),
    ("obproxy_cannot_connected", "OBProxy无法连接", "Cannot connect to OBProxy", "OceanBase Proxy", "critical"),
    ("obproxy_core_dump", "OBProxy server Core Dump", "OBProxy server Core Dump", "OceanBase Proxy", "error"),
    ("ssl_certificate_is_expired", "SSL 证书过期告警", "SSL Certificate expired alarm", "OceanBase OCP", "critical"),
    ("base_backup_fail", "数据备份任务失败", "data backup task fail", "OceanBase Tenant", "error"),
    ("inc_backup_delay", "日志备份延迟", "log backup latency", "OceanBase Tenant", "error"),
    (
        "base_backup_too_long_time_no_one_success_task",
        "数据备份较长时间没有成功的备份",
        "data backup no successful tasks for too long time",
        "OceanBase Tenant",
        "error",
    ),
    (
        "standby_tenant_sync_delay_too_long",
        "备租户同步延迟超出配置",
        "Standby tenant synchronization latency exceeds configured recovery delay",
        "OceanBase Tenant",
        "warning",
    ),
    ("standby_tenant_sync_status_error", "备租户同步状态异常", "Standby tenant sync status error", "OceanBase Tenant", "warning"),
)

RECOMMENDED_ALARM_TYPES: tuple[str, ...] = tuple(item[0] for item in RECOMMENDED_ALARMS)
RECOMMENDED_ALARM_OBJECT: dict[str, str] = {item[0]: item[3] for item in RECOMMENDED_ALARMS}
RECOMMENDED_ALARM_LEVEL: dict[str, str] = {item[0]: item[4] for item in RECOMMENDED_ALARMS}

# Covered by Host ntp_offset_milliseconds >= 50ms, not an OCP-count proxy.
TIMESERIES_ALARM_TYPES: frozenset[str] = frozenset({"os_kernel_ntp_delay"})
RELAY_ALARM_TYPES: tuple[str, ...] = tuple(item for item in RECOMMENDED_ALARM_TYPES if item not in TIMESERIES_ALARM_TYPES)

OBJECT_RESOURCE_TYPE: dict[str, str] = {
    "OceanBase OCP": "oceanbase_ocp",
    "OceanBase Cluster": "oceanbase_cluster",
    "OceanBase Tenant": "oceanbase_tenant",
    "OceanBase Observer": "oceanbase_observer",
    "OceanBase Host": "oceanbase_host",
    "OceanBase Unit": "oceanbase_unit",
    "OceanBase Proxy": "oceanbase_proxy",
}

ALERT_NAME_BY_OBJECT: dict[str, str] = {
    "OceanBase Host": "OceanBase 主机 ${instance_id} {name}",
    "OceanBase Cluster": "OceanBase 集群 ${instance_id} {name}",
    "OceanBase Tenant": "OceanBase 租户 ${instance_id} {name}",
    "OceanBase Proxy": "OceanBase Proxy ${instance_id} {name}",
    "OceanBase OCP": "OceanBase ${instance_id} {name}",
}


def alert_name_for(object_name: str, name: str) -> str:
    return ALERT_NAME_BY_OBJECT[object_name].replace("{name}", name)


def alarm_metric_key(alarm_type: str) -> str:
    return f"oceanbase_alarm_{alarm_type}"


# Zip-valued unless noted. OVERVIEW assigned % were empty on site but remain
# because they back two pink Excel alarms; collector skips them if OCP catalog
# does not expose the key.
PRIORITY_METRICS: dict[str, frozenset[str]] = {
    "CLUSTER": frozenset(
        {
            "sql_all_count",
            "sql_all_rt",
            "tps",
            "active_session",
            "all_session",
            "primary_leaders_cnt",
            "tablet_count",
            "cpu_percent",
            "memory_percent",
            "ob_cpu_assigned_percentage",
            "ob_memory_assigned_percentage",
        }
    ),
    "TENANT": frozenset(
        {
            "sql_all_count",
            "sql_all_rt",
            "tps",
            "active_session",
            "all_session",
            "primary_leaders_cnt",
            "tablet_count",
            "ob_tenant_cpu_percent",
            "ob_tenant_thread_percent",
            "ob_tenant_request_queue_size",
            "request_queue_time",
            "ob_memory_percent",
            "ob_tenant_disk_used_percentage",
            "ob_tenant_log_disk_used_percentage",
            "memstore_percent",
            "standby_tenant_delay_seconds",
            "standby_tenant_restore_status_code",
        }
    ),
    "HOST": frozenset(
        {
            "cpu_percent",
            "memory_percent",
            "host_disk_used_percent",
            "io_util",
            "io_qusize",
            "ntp_offset_milliseconds",
            "net_recv",
            "net_send",
            "tcp_retrans_percent",
        }
    ),
    "OBSERVER": frozenset(
        {
            "sql_all_count",
            "tps",
            "active_session",
            "all_session",
            "primary_leaders_cnt",
            "tablet_count",
            "observer_process_cpu_percent",
        }
    ),
    "UNIT": frozenset(
        {
            "sql_all_count",
            "sql_all_rt",
            "tps",
            "active_session",
            "all_session",
            "primary_leaders_cnt",
            "tablet_count",
            "ob_tenant_cpu_percent",
            "ob_tenant_thread_percent",
            "ob_tenant_request_queue_size",
            "request_queue_time",
        }
    ),
    "ODP": frozenset(
        {
            "current_session_client",
            "error_response",
            "request_cost",
            "request_total",
            "transaction_total",
            "client_connection_used_percent",
            "server_connection_used_percent",
            "obproxy_process_cpu_percent",
        }
    ),
    "OCP": frozenset({"ocp_jvm_heap_memory_used_percent"}),
}


def filter_priority_catalog(catalog: dict[str, set[str]]) -> dict[str, set[str]]:
    filtered: dict[str, set[str]] = {}
    for dimension, keys in catalog.items():
        allowed = PRIORITY_METRICS.get(dimension)
        if not allowed:
            continue
        kept = {key for key in keys if key in allowed}
        if kept:
            filtered[dimension] = kept
    return filtered
