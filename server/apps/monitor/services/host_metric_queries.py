"""Shared PromQL fragments for Host object metrics across plugins.

Object dashboard, ops-analysis range/Top10, and zombie-host reports must use the
same selectors so Agent Telegraf, Host Remote, Windows WMI, and Unix remote stay
comparable. Frontend copies live in web host dashboard config.ts.

Host diskio util/latency: Windows Telegraf emits win_logicaldisk_{idle_percent,
read_latency_ms, write_latency_ms} (LogicalDisk % Idle Time and Avg. Disk
sec/Read|Write). Linux keeps rate(diskio_io_time)/10 and
rate(diskio_*_time)/rate(diskio_*s). Windows still has diskio_*_time zeros, so
the idle/ms branch is preferred and the zero line is dropped with unless on
(instance_id, name). Existing Windows nodes need Disk IO re-deploy; Host diskio
metric queries must be re-imported so the UI stops using stored PromQL.
"""

from __future__ import annotations

OS = 'instance_type="os"'
WMI = 'config_type="windows_wmi"'
UNIX_REMOTE = 'config_type=~"host_(aix|freebsd|hpux|solaris)_remote"'
UNIX_NOT_REMOTE = 'config_type!~"host_(aix|freebsd|hpux|solaris)_remote"'
CPU_TOTAL = 'cpu="cpu-total"'
WIN_DRIVE = 'instance=~"[A-Z]:"'


def _sel(*parts: str, labels: bool = False) -> str:
    items = [part for part in parts if part]
    if labels:
        items.append("__$labels__")
    return "{" + ", ".join(items) + "}"


def _label_replace_instance_to_name(expr: str) -> str:
    return f'label_replace({expr}, "name", "$1", "instance", "(.*)")'


def _clamp_percent(expr: str) -> str:
    return f"clamp_max(clamp_min({expr}, 0), 100)"


def windows_logicaldisk_idle_query(*, labels: bool = False) -> str:
    return f"win_logicaldisk_idle_percent{_sel(OS, WIN_DRIVE, labels=labels)}"


def windows_diskio_io_util_query(*, labels: bool = False) -> str:
    idle = windows_logicaldisk_idle_query(labels=labels)
    return _label_replace_instance_to_name(f"clamp_max(clamp_min(100 - {idle}, 0), 100)")


def linux_diskio_io_util_query(*, labels: bool = False) -> str:
    # /10 stays: io_time is milliseconds, 1000 ms/s = 100%. Clamp sits outside that conversion.
    return _clamp_percent(f"(rate(diskio_io_time{_sel(OS, labels=labels)}[5m]) / 10)")


def windows_read_latency_query(*, labels: bool = False) -> str:
    return _label_replace_instance_to_name(f"win_logicaldisk_read_latency_ms{_sel(OS, WIN_DRIVE, labels=labels)}")


def windows_write_latency_query(*, labels: bool = False) -> str:
    return _label_replace_instance_to_name(f"win_logicaldisk_write_latency_ms{_sel(OS, WIN_DRIVE, labels=labels)}")


def linux_read_latency_query(*, labels: bool = False) -> str:
    return f"(rate(diskio_read_time{_sel(OS, labels=labels)}[5m])" f" / rate(diskio_reads{_sel(OS, labels=labels)}[5m]))"


def linux_write_latency_query(*, labels: bool = False) -> str:
    return f"(rate(diskio_write_time{_sel(OS, labels=labels)}[5m])" f" / rate(diskio_writes{_sel(OS, labels=labels)}[5m]))"


def _prefer_windows_unless_linux(windows_expr: str, linux_expr: str) -> str:
    return f"{windows_expr} or ({linux_expr} unless on(instance_id, name) {windows_expr})"


def cpu_usage_query(*, labels: bool = False) -> str:
    return (
        f"(100 - cpu_usage_idle{_sel(CPU_TOTAL, OS, labels=labels)})"
        f" or host_cpu_usage_percent_gauge{_sel(OS, labels=labels)}"
        f" or cpu_usage_total_gauge_value{_sel(OS, WMI, labels=labels)}"
        f" or cpu_usage_total_gauge{_sel(OS, UNIX_REMOTE, labels=labels)}"
    )


def mem_used_percent_query(*, labels: bool = False) -> str:
    return (
        f"mem_used_percent{_sel(OS, labels=labels)}"
        f" or host_mem_used_percent_gauge{_sel(OS, labels=labels)}"
        f" or mem_used_percent_gauge_value{_sel(OS, WMI, labels=labels)}"
        f" or mem_used_percent_gauge{_sel(OS, UNIX_REMOTE, labels=labels)}"
    )


def disk_used_percent_query(*, labels: bool = False) -> str:
    return (
        f"disk_used_percent{_sel(OS, labels=labels)}"
        f" or host_disk_used_percent_gauge{_sel(OS, labels=labels)}"
        f" or disk_used_percent_gauge_value{_sel(OS, WMI, labels=labels)}"
        f" or disk_used_percent_gauge{_sel(OS, UNIX_REMOTE, labels=labels)}"
    )


def disk_used_bytes_query(*, labels: bool = False) -> str:
    # Host Remote 写 host_disk_used_bytes，Stargazer WMI 同时写 host_disk_used_bytes_gauge。
    # Telegraf Agent 与 Unix remote 只有总量和空闲，按同一组标签相减。
    # Telegraf Windows WMI 写 disk_*_gauge_value，按挂载点相减；调用方再按主机求和。
    # or 在标签相同（忽略指标名）时保留左边，避免再把相减值加一次。
    direct = f"host_disk_used_bytes{_sel(OS, labels=labels)}"
    direct_gauge = f"host_disk_used_bytes_gauge{_sel(OS, labels=labels)}"
    derived = f"(disk_total{_sel(OS, labels=labels)} - disk_free{_sel(OS, labels=labels)})"
    derived_gauge = f"(disk_total_gauge{_sel(OS, labels=labels)} - disk_free_gauge{_sel(OS, labels=labels)})"
    derived_wmi = f"(disk_total_gauge_value{_sel(OS, WMI, labels=labels)}" f" - disk_free_gauge_value{_sel(OS, WMI, labels=labels)})"
    return f"clamp_min({direct} or {direct_gauge} or {derived} or {derived_gauge} or {derived_wmi}, 0)"


def load5_query(*, labels: bool = False) -> str:
    # Windows has no loadavg; do not OR WMI placeholders.
    return (
        f"system_load5{_sel(OS, labels=labels)}"
        f" or system_load5_gauge{_sel(OS, labels=labels)}"
        f" or host_cpu_load_5m_gauge{_sel(OS, labels=labels)}"
    )


def net_bytes_recv_query(*, labels: bool = False, window: str = "5m") -> str:
    return (
        f"rate(net_bytes_recv{_sel(OS, labels=labels)}[{window}])"
        f" or rate(net_bytes_recv_gauge{_sel(OS, labels=labels)}[{window}])"
        f" or rate(net_bytes_recv_gauge_value{_sel(OS, WMI, labels=labels)}[{window}])"
    )


def net_bytes_sent_query(*, labels: bool = False, window: str = "5m") -> str:
    return (
        f"rate(net_bytes_sent{_sel(OS, labels=labels)}[{window}])"
        f" or rate(net_bytes_sent_gauge{_sel(OS, labels=labels)}[{window}])"
        f" or rate(net_bytes_sent_gauge_value{_sel(OS, WMI, labels=labels)}[{window}])"
    )


def diskio_io_util_query(*, labels: bool = False) -> str:
    windows = windows_diskio_io_util_query(labels=labels)
    idle_named = _label_replace_instance_to_name(windows_logicaldisk_idle_query(labels=labels))
    linux = linux_diskio_io_util_query(labels=labels)
    # unless stays outside the cap so a Windows idle series still drops the Linux zero line.
    return (
        f"{windows}"
        f" or ({linux} unless on(instance_id, name) {idle_named})"
        f" or {_clamp_percent(f'(rate(diskio_io_time_ms_gauge{_sel(OS, labels=labels)}[5m]) / 10)')}"
        f" or {_clamp_percent(f'diskio_io_util{_sel(OS, labels=labels)}')}"
        f" or {_clamp_percent(f'diskio_io_util_gauge{_sel(OS, labels=labels)}')}"
        f" or {_clamp_percent(f'diskio_io_util_gauge_value{_sel(OS, WMI, labels=labels)}')}"
        f" or {_clamp_percent(f'disk_tm_act_gauge{_sel(OS, UNIX_REMOTE, labels=labels)}')}"
    )


def diskio_read_bytes_query(*, labels: bool = False, window: str = "5m") -> str:
    return (
        f"rate(diskio_read_bytes{_sel(OS, labels=labels)}[{window}])"
        f" or rate(diskio_read_bytes_total_gauge{_sel(OS, UNIX_NOT_REMOTE, labels=labels)}[{window}])"
        f" or rate(diskio_read_bytes_gauge_value{_sel(OS, WMI, labels=labels)}[{window}])"
        f" or diskio_read_bytes_gauge{_sel(OS, UNIX_REMOTE, labels=labels)}"
    )


def diskio_write_bytes_query(*, labels: bool = False, window: str = "5m") -> str:
    return (
        f"rate(diskio_write_bytes{_sel(OS, labels=labels)}[{window}])"
        f" or rate(diskio_write_bytes_total_gauge{_sel(OS, UNIX_NOT_REMOTE, labels=labels)}[{window}])"
        f" or rate(diskio_write_bytes_gauge_value{_sel(OS, WMI, labels=labels)}[{window}])"
        f" or diskio_write_bytes_gauge{_sel(OS, UNIX_REMOTE, labels=labels)}"
    )


def disk_write_latency_query(*, labels: bool = False) -> str:
    windows = windows_write_latency_query(labels=labels)
    linux = linux_write_latency_query(labels=labels)
    return (
        f"{_prefer_windows_unless_linux(windows, linux)}"
        f" or disk_write_latency_gauge_value{_sel(OS, WMI, labels=labels)}"
        f" or disk_write_latency_gauge{_sel(OS, labels=labels)}"
        f" or (rate(diskio_write_time_ms_gauge{_sel(OS, labels=labels)}[5m])"
        f" / rate(diskio_writes_total_gauge{_sel(OS, labels=labels)}[5m]))"
    )


def disk_read_latency_query(*, labels: bool = False) -> str:
    windows = windows_read_latency_query(labels=labels)
    linux = linux_read_latency_query(labels=labels)
    return (
        f"{_prefer_windows_unless_linux(windows, linux)}"
        f" or disk_read_latency_gauge_value{_sel(OS, WMI, labels=labels)}"
        f" or disk_read_latency_gauge{_sel(OS, labels=labels)}"
        f" or (rate(diskio_read_time_ms_gauge{_sel(OS, labels=labels)}[5m])"
        f" / rate(diskio_reads_total_gauge{_sel(OS, labels=labels)}[5m]))"
    )


def processes_blocked_query(*, labels: bool = False) -> str:
    return f"processes_blocked{_sel(OS, labels=labels)}" f" or processes_blocked_gauge{_sel(OS, labels=labels)}"


def processes_zombies_query(*, labels: bool = False) -> str:
    return f"processes_zombies{_sel(OS, labels=labels)}" f" or processes_zombies_gauge{_sel(OS, labels=labels)}"


def net_packets_recv_query(*, labels: bool = False, window: str = "5m") -> str:
    return _iface_counter_rate("net_packets_recv", labels=labels, window=window)


def net_packets_sent_query(*, labels: bool = False, window: str = "5m") -> str:
    return _iface_counter_rate("net_packets_sent", labels=labels, window=window)


def net_err_in_query(*, labels: bool = False, window: str = "5m") -> str:
    return _iface_counter_rate("net_err_in", labels=labels, window=window)


def net_err_out_query(*, labels: bool = False, window: str = "5m") -> str:
    return _iface_counter_rate("net_err_out", labels=labels, window=window)


def net_drop_in_query(*, labels: bool = False, window: str = "5m") -> str:
    return _iface_counter_rate("net_drop_in", labels=labels, window=window)


def net_drop_out_query(*, labels: bool = False, window: str = "5m") -> str:
    return _iface_counter_rate("net_drop_out", labels=labels, window=window)


def diskio_reads_query(*, labels: bool = False, window: str = "5m") -> str:
    return (
        f"rate(diskio_reads{_sel(OS, labels=labels)}[{window}])"
        f" or rate(diskio_reads_total_gauge{_sel(OS, labels=labels)}[{window}])"
        f" or rate(diskio_reads_gauge_value{_sel(OS, WMI, labels=labels)}[{window}])"
    )


def diskio_writes_query(*, labels: bool = False, window: str = "5m") -> str:
    return (
        f"rate(diskio_writes{_sel(OS, labels=labels)}[{window}])"
        f" or rate(diskio_writes_total_gauge{_sel(OS, labels=labels)}[{window}])"
        f" or rate(diskio_writes_gauge_value{_sel(OS, WMI, labels=labels)}[{window}])"
    )


def _iface_counter_rate(metric: str, *, labels: bool = False, window: str = "5m") -> str:
    return (
        f"rate({metric}{_sel(OS, labels=labels)}[{window}])"
        f" or rate({metric}_gauge{_sel(OS, labels=labels)}[{window}])"
        f" or rate({metric}_gauge_value{_sel(OS, WMI, labels=labels)}[{window}])"
    )


def _load_query(metric: str, remote_gauge: str, *, labels: bool = False) -> str:
    # Windows has no loadavg; do not OR WMI placeholders.
    return f"{metric}{_sel(OS, labels=labels)}" f" or {metric}_gauge{_sel(OS, labels=labels)}" f" or {remote_gauge}{_sel(OS, labels=labels)}"


def load1_query(*, labels: bool = False) -> str:
    return _load_query("system_load1", "host_cpu_load_1m_gauge", labels=labels)


def load15_query(*, labels: bool = False) -> str:
    return _load_query("system_load15", "host_cpu_load_15m_gauge", labels=labels)


def cpu_user_query(*, labels: bool = False) -> str:
    return _cpu_total_or_gauge("cpu_usage_user", "cpu_usage_user_total_gauge", labels=labels)


def cpu_system_query(*, labels: bool = False) -> str:
    return _cpu_total_or_gauge("cpu_usage_system", "cpu_usage_system_total_gauge", labels=labels)


def cpu_irq_query(*, labels: bool = False) -> str:
    return _cpu_total_or_gauge("cpu_usage_irq", "cpu_usage_irq_total_gauge", labels=labels)


def cpu_steal_query(*, labels: bool = False) -> str:
    return _cpu_total_or_gauge("cpu_usage_steal", "cpu_usage_steal_total_gauge", labels=labels)


def _cpu_total_or_gauge(metric: str, gauge: str, *, labels: bool = False) -> str:
    return f"{metric}{_sel(CPU_TOTAL, OS, labels=labels)} or {gauge}{_sel(OS, labels=labels)}"


def uptime_query(*, labels: bool = False) -> str:
    return (
        f"system_uptime{_sel(OS, labels=labels)}"
        f" or system_uptime_gauge{_sel(OS, labels=labels)}"
        f" or system_uptime_gauge_value{_sel(OS, WMI, labels=labels)}"
    )


def processes_total_query(*, labels: bool = False) -> str:
    return (
        f"processes_total{_sel(OS, labels=labels)}"
        f" or processes_total_gauge{_sel(OS, labels=labels)}"
        f" or processes_total_gauge_value{_sel(OS, WMI, labels=labels)}"
    )


def processes_running_query(*, labels: bool = False) -> str:
    return f"processes_running{_sel(OS, labels=labels)} or processes_running_gauge{_sel(OS, labels=labels)}"


def processes_sleeping_query(*, labels: bool = False) -> str:
    return f"processes_sleeping{_sel(OS, labels=labels)} or processes_sleeping_gauge{_sel(OS, labels=labels)}"


def mem_total_query(*, labels: bool = False) -> str:
    remote = 'config_type=~"host_(aix|freebsd|hpux|solaris)_remote"'
    return (
        f"mem_total{_sel(OS, labels=labels)}"
        f" or host_mem_total_bytes_gauge{_sel(OS, labels=labels)}"
        f" or mem_total_gauge_value{_sel(OS, WMI, labels=labels)}"
        f" or mem_total_gauge{_sel(OS, remote, labels=labels)}"
    )


def mem_available_query(*, labels: bool = False) -> str:
    # HP-UX remote does not emit available bytes.
    remote = 'config_type=~"host_(aix|freebsd|solaris)_remote"'
    return (
        f"mem_available{_sel(OS, labels=labels)}"
        f" or host_mem_available_bytes_gauge{_sel(OS, labels=labels)}"
        f" or mem_available_gauge_value{_sel(OS, WMI, labels=labels)}"
        f" or mem_available_gauge{_sel(OS, remote, labels=labels)}"
    )


def mem_buffered_query(*, labels: bool = False) -> str:
    return f"mem_buffered{_sel(OS, labels=labels)} or mem_buffered_gauge{_sel(OS, labels=labels)}"


def mem_cached_query(*, labels: bool = False) -> str:
    return f"mem_cached{_sel(OS, labels=labels)} or mem_cached_gauge{_sel(OS, labels=labels)}"


def mem_shared_query(*, labels: bool = False) -> str:
    return f"mem_shared{_sel(OS, labels=labels)} or mem_shared_gauge{_sel(OS, labels=labels)}"


def mem_used_query(*, labels: bool = False) -> str:
    # Telegraf 写 mem_used。HTTP 写 host_mem_used_bytes，WMI 写带 _gauge 的同名序列。
    return (
        f"mem_used{_sel(OS, labels=labels)}"
        f" or mem_used_gauge{_sel(OS, labels=labels)}"
        f" or host_mem_used_bytes{_sel(OS, labels=labels)}"
        f" or host_mem_used_bytes_gauge{_sel(OS, labels=labels)}"
    )


def _swap_percent(numerator: str, total: str) -> str:
    return f"((100 * (({numerator}) / ({total}))) and (({total}) > 0))"


def swap_used_percent_query(*, labels: bool = False) -> str:
    # 没有单独的占比序列。有已用字节时用已用/总量，否则用总量减空闲。
    used = f"host_mem_swap_used_bytes{_sel(OS, labels=labels)}"
    used_gauge = f"host_mem_swap_used_bytes_gauge{_sel(OS, labels=labels)}"
    total_http = f"host_mem_swap_total_bytes{_sel(OS, labels=labels)}"
    total_http_gauge = f"host_mem_swap_total_bytes_gauge{_sel(OS, labels=labels)}"
    total = f"mem_swap_total{_sel(OS, labels=labels)}"
    total_gauge = f"mem_swap_total_gauge{_sel(OS, labels=labels)}"
    free = f"mem_swap_free{_sel(OS, labels=labels)}"
    free_gauge = f"mem_swap_free_gauge{_sel(OS, labels=labels)}"
    return _clamp_percent(
        "("
        f"{_swap_percent(used, total_http)}"
        f" or {_swap_percent(used_gauge, total_http_gauge)}"
        f" or {_swap_percent(f'{total_http} - {free}', total_http)}"
        f" or {_swap_percent(f'{total_http_gauge} - {free_gauge}', total_http_gauge)}"
        f" or {_swap_percent(f'{total} - {free}', total)}"
        f" or {_swap_percent(f'{total_gauge} - {free_gauge}', total_gauge)}"
        ")"
    )


def swap_total_query(*, labels: bool = False) -> str:
    return (
        f"host_mem_swap_total_bytes{_sel(OS, labels=labels)}"
        f" or host_mem_swap_total_bytes_gauge{_sel(OS, labels=labels)}"
        f" or mem_swap_total{_sel(OS, labels=labels)}"
        f" or mem_swap_total_gauge{_sel(OS, labels=labels)}"
    )


def swap_free_query(*, labels: bool = False) -> str:
    return f"mem_swap_free{_sel(OS, labels=labels)} or mem_swap_free_gauge{_sel(OS, labels=labels)}"
