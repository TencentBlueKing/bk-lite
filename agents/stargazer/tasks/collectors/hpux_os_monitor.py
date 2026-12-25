"""HP-UX OS 监控：远程 ksh 包装与 Prometheus 映射。"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .unix_metrics import UnixMetrics

HPUX_SCRIPT_PATH = Path(__file__).parent / "scripts" / "hpux" / "os_monitor.ksh"
HPUX_COLLECT_EOF = "STARGAZER_HPUX_COLLECT_EOF"
HPUX_KSH_PREFIX = "LC_ALL=C LANG=C /usr/bin/ksh"

COMMAND_EXECUTE_TIMEOUT = int(os.getenv("COMMAND_EXECUTE_TIMEOUT", "900"))


def load_hpux_monitor_script() -> str:
    return HPUX_SCRIPT_PATH.read_text(encoding="utf-8")


def wrap_ksh_collect(script_body: str | None = None) -> str:
    body = script_body if script_body is not None else load_hpux_monitor_script()
    return f"{HPUX_KSH_PREFIX} <<'{HPUX_COLLECT_EOF}'\n{body.rstrip()}\n{HPUX_COLLECT_EOF}\n"


def parse_hpux_metrics_to_prometheus(
    data: dict[str, Any],
    instance_id: str,
    os_type: str,
    timestamp: int,
    *,
    extra_labels: dict[str, Any] | None = None,
) -> str:
    metrics = UnixMetrics(instance_id, os_type, timestamp, extra_labels)
    metrics.os_info(data.get("os"), "HP-UX")
    metrics.cpu(data.get("cpu"))
    metrics.memory(data.get("mem"), include_available=False)
    metrics.disks(data.get("disk"))
    metrics.network(data.get("net"))
    metrics.disk_io(
        data.get("diskio"),
        interval_help="from sar/iostat interval sample",
        total_help="counter when present",
        busy_help="HP-UX sar -d %busy disk busy",
    )
    metrics.system(data.get("system"))
    return metrics.render()
