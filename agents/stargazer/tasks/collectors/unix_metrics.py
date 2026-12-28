"""AIX、FreeBSD、HP-UX、Solaris 的主机指标换算。采集器选择指标及其输出顺序。"""

from collections.abc import Iterator
from typing import Any

from .metric_exposition import (
    append_gauge,
    format_prometheus_labels,
    group_metric_exposition,
    metric_value,
)


def _as_float(value: Any) -> float:
    try:
        return 0.0 if value is None or value == "" else float(value)
    except (TypeError, ValueError):
        return 0.0


def _records(rows: Any) -> Iterator[dict[str, Any]]:
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict):
                yield row


def _disk_bytes(row: dict[str, Any], key: str) -> tuple[Any, Any]:
    # 兼容两种脚本输出。显式提供区间值时，原字段表示累计值。
    if key + "_interval" in row:
        return row[key + "_interval"], row.get(key, 0)
    return row.get(key, 0), row.get(key + "_total")


class UnixMetrics:
    def __init__(self, instance_id: str, os_type: str, timestamp: int, extra_labels: dict[str, Any] | None):
        labels = {"instance_id": instance_id, "os_type": os_type}
        if extra_labels:
            labels.update({k: v for k, v in extra_labels.items() if v not in (None, "")})
        self.base_labels = format_prometheus_labels(**labels)
        self.timestamp = timestamp
        self.lines: list[str] = []

    def labels(self, **dimensions: Any) -> str:
        return f"{self.base_labels},{format_prometheus_labels(**dimensions)}"

    def gauge(self, name: str, value: Any, help_text: str, labels: str | None = None) -> None:
        append_gauge(self.lines, name, labels or self.base_labels, value, self.timestamp, help_text)

    def render(self) -> str:
        return "\n".join(group_metric_exposition(self.lines)) + ("\n" if self.lines else "")

    def os_info(self, info: Any, system_name: str) -> None:
        if not isinstance(info, dict) or not info:
            return
        labels = self.labels(
            os_version=info.get("version") or info.get("release") or "",
            arch=info.get("arch") or "",
            machine=info.get("machine") or "",
        )
        self.gauge("os_info", 1, f"{system_name} uname version and architecture", labels)

    def cpu(self, cpu: Any, *, host_usage: bool = True) -> None:
        if not isinstance(cpu, dict) or not cpu:
            return
        usage = _as_float(cpu.get("usage_user_percent")) + _as_float(cpu.get("usage_system_percent")) + _as_float(cpu.get("usage_iowait_percent"))
        if usage <= 0:
            usage = _as_float(cpu.get("usage_percent"))
        if usage < 0:
            usage = 0.0
        if usage > 100:
            usage = 100.0
        self.gauge("cpu_usage_total", usage, "CPU usage percentage (user+sys+iowait)")
        if host_usage:
            self.gauge("host_cpu_usage_percent", usage, "CPU usage percentage")
        self.gauge("cpu_usage_user_total", cpu.get("usage_user_percent", 0), "CPU user usage percentage")
        self.gauge("cpu_usage_system_total", cpu.get("usage_system_percent", 0), "CPU system usage percentage")
        self.gauge("cpu_usage_iowait_total", cpu.get("usage_iowait_percent", 0), "CPU iowait usage percentage")

    def memory(self, mem: Any, *, include_available: bool = True, paging_space: bool = False) -> None:
        if not isinstance(mem, dict) or not mem:
            return
        total = _as_float(mem.get("total_bytes"))
        used = _as_float(mem.get("used_bytes"))
        percent = mem.get("used_percent")
        if percent is None:
            percent = round((used / total) * 100, 2) if total > 0 else 0
        swap_total = _as_float(mem.get("swap_total_bytes"))
        swap_free = metric_value(mem, "swap_free_bytes", default=max(swap_total - _as_float(mem.get("swap_used_bytes")), 0))
        self.gauge("mem_total", mem.get("total_bytes", 0), "Memory total bytes")
        self.gauge("mem_used_percent", percent, "Memory used percent")
        self.gauge("host_mem_used_percent", percent, "Memory used percent")
        if include_available:
            available = metric_value(mem, "available_bytes", "free_bytes", default=None)
            if available is not None:
                self.gauge("mem_available", available, "Memory available bytes")
        if paging_space:
            self.gauge("mem_swap_free", swap_free, "Paging space free bytes")
        else:
            self.gauge("mem_swap_free", swap_free, "Swap free bytes")
            self.gauge("mem_swap_total", swap_total, "Swap total bytes")

    def disks(self, disks: Any, *, include_fstype: bool = True) -> None:
        for disk in _records(disks):
            mount = disk.get("mount", "unknown")
            dimensions = {"mount": mount, "path": disk.get("path") or mount}
            if include_fstype and disk.get("fstype"):
                dimensions["fstype"] = disk["fstype"]
            labels = self.labels(**dimensions)
            used = _as_float(disk.get("used_bytes", 0))
            free = _as_float(metric_value(disk, "free_bytes", "available_bytes", default=0))
            total = _as_float(disk.get("total_bytes", 0))
            if total <= 0:
                total = used + free
            if free <= 0 and total > used:
                free = total - used
            self.gauge("disk_total", total, "Disk total bytes", labels)
            self.gauge("disk_free", free, "Disk free bytes", labels)
            self.gauge("disk_used_percent", disk.get("used_percent", 0), "Disk used percent", labels)
            self.gauge("host_disk_used_percent", disk.get("used_percent", 0), "Disk used percent", labels)
            self.gauge("disk_inodes_used_percent", disk.get("inodes_used_percent", 0), "Disk inode used percent", labels)
            self.gauge("disk_iused", disk.get("iused", 0), "Used inode count", labels)
            self.gauge("disk_ifree", disk.get("ifree", 0), "Free inode count", labels)

    def network(self, nets: Any) -> None:
        for net in _records(nets):
            labels = self.labels(interface=net.get("interface", "unknown"))
            self.gauge("net_bytes_recv", net.get("rx_bytes", 0), "Network received bytes counter", labels)
            self.gauge("net_bytes_sent", net.get("tx_bytes", 0), "Network transmitted bytes counter", labels)
            self.gauge("net_err_in", net.get("rx_errors", 0), "Network receive errors counter", labels)
            self.gauge("net_err_out", net.get("tx_errors", 0), "Network transmit errors counter", labels)

    def disk_io(
        self,
        diskios: Any,
        *,
        interval_help: str = "from iostat interval sample",
        total_help: str = "from iostat since-boot report",
        busy_help: str = "Disk busy percent from iostat %b",
    ) -> None:
        for diskio in _records(diskios):
            labels = self.labels(device=diskio.get("device", "unknown"))
            read, read_total = _disk_bytes(diskio, "read_bytes")
            write, write_total = _disk_bytes(diskio, "write_bytes")
            self.gauge("diskio_read_bytes", read, f"Disk read bytes {interval_help}", labels)
            self.gauge("diskio_write_bytes", write, f"Disk write bytes {interval_help}", labels)
            if read_total is not None:
                self.gauge("diskio_read_bytes_total", read_total, f"Disk read bytes {total_help}", labels)
            if write_total is not None:
                self.gauge("diskio_write_bytes_total", write_total, f"Disk write bytes {total_help}", labels)
            self.gauge("disk_tm_act", diskio.get("tm_act", 0), busy_help, labels)

    def system(self, system: Any) -> None:
        if not isinstance(system, dict) or not system:
            return
        self.gauge("system_uptime", system.get("uptime_seconds", 0), "System uptime seconds")
        self.gauge("system_load1", system.get("load1", 0), "System load 1 minute")
        self.gauge("system_load5", system.get("load5", 0), "System load 5 minutes")
        self.gauge("system_load15", system.get("load15", 0), "System load 15 minutes")
