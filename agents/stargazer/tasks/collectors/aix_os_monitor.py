"""AIX OS 监控：原始 ksh 包装与允许清单内的 Prometheus 映射。"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .unix_metrics import UnixMetrics

AIX_SCRIPT_PATH = Path(__file__).parent / "scripts" / "aix" / "os_monitor.ksh"
AIX_COLLECT_EOF = "STARGAZER_AIX_COLLECT_EOF"
# 与 Linux 采集一致：quoted heredoc。Ansible adhoc `-a` 的引号拆分由
# encode_ansible_raw_module_args 的 JSON `_raw_params` 绕过。
AIX_KSH_PREFIX = "LC_ALL=C LANG=C /usr/bin/ksh"

COMMAND_EXECUTE_TIMEOUT = int(os.getenv("COMMAND_EXECUTE_TIMEOUT", "900"))


def load_aix_monitor_script() -> str:
    return AIX_SCRIPT_PATH.read_text(encoding="utf-8")


def wrap_ksh_collect(script_body: str | None = None) -> str:
    body = script_body if script_body is not None else load_aix_monitor_script()
    return f"{AIX_KSH_PREFIX} <<'{AIX_COLLECT_EOF}'\n{body.rstrip()}\n{AIX_COLLECT_EOF}\n"


def parse_aix_metrics_to_prometheus(
    data: dict[str, Any],
    instance_id: str,
    os_type: str,
    timestamp: int,
    *,
    extra_labels: dict[str, Any] | None = None,
) -> str:
    metrics = UnixMetrics(instance_id, os_type, timestamp, extra_labels)
    metrics.cpu(data.get("cpu"), host_usage=False)
    metrics.memory(data.get("mem"), paging_space=True)

    svmon = data.get("svmon")
    if isinstance(svmon, dict) and svmon:
        metrics.gauge("svmon_work", svmon.get("work", 0), "AIX svmon work segment bytes")
        metrics.gauge("svmon_pers", svmon.get("pers", 0), "AIX svmon persistent segment bytes")
        metrics.gauge("svmon_clnt", svmon.get("clnt", 0), "AIX svmon client segment bytes")
        metrics.gauge("svmon_pin", svmon.get("pin", 0), "AIX svmon pinned pages bytes")

    lpar = data.get("lpar")
    if isinstance(lpar, dict) and lpar:
        metrics.gauge("lpar_entitled_capacity", lpar.get("entitled_capacity", 0), "AIX entitled capacity")
        metrics.gauge("lpar_virtual_cpus", lpar.get("virtual_cpus", 0), "AIX virtual CPUs")

    metrics.disks(data.get("disk"), include_fstype=False)
    metrics.network(data.get("net"))
    metrics.disk_io(
        data.get("diskio"),
        total_help="counter from iostat since-boot report",
        busy_help="AIX disk tm_act busy percent",
    )

    processes = data.get("processes")
    states = processes.get("states") if isinstance(processes, dict) else None
    if isinstance(states, dict):
        for state, count in states.items():
            letter = str(state).strip()
            if len(letter) == 1 and letter.isalpha():
                metrics.gauge("processes_state", count, "AIX process state letter count", metrics.labels(state=letter.upper()))

    metrics.system(data.get("system"))
    return metrics.render()
