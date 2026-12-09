"""按主机监控实例 ID 列出监控视图可见的 Process，供拓扑圆点使用。"""

from django.db.models import Q

from apps.monitor.models import MonitorInstance
from apps.monitor.utils.dimension import extract_monitor_instance_id, parse_instance_id

HOST_PROCESS_DOT_LIMIT = 12
_PROCESS_OBJECT_NAME = "Process"


def _host_ids(raw_ids) -> list[str]:
    seen = set()
    ordered = []
    for value in raw_ids or []:
        text = str(value or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        ordered.append(text)
    return ordered


def _process_name(storage_id: str, instance_name: str) -> str:
    parsed = parse_instance_id(storage_id)
    if len(parsed) > 1 and str(parsed[1]).strip():
        return str(parsed[1]).strip()
    return str(instance_name or "").strip() or storage_id


def _prefix_for_host(host_id: str) -> str:
    """Process 存储 ID 是 (主机 logical id, process_name)，前缀能对上主机 ID。

    主机监控 ID 是 1 元组 repr：``('logical',)``。去掉最后的 ``)`` 后已经带逗号，
    不能再加一个逗号，否则 ``('logical',,`` 对不上 ``('logical', 'proc')``。
    """
    if host_id.endswith(",)"):
        return host_id[:-1]
    if host_id.endswith(")"):
        return f"{host_id[:-1]},"
    return host_id


def list_processes_for_hosts(host_monitor_ids) -> list[dict]:
    host_ids = _host_ids(host_monitor_ids)
    if not host_ids:
        return []
    prefixes = {host_id: _prefix_for_host(host_id) for host_id in host_ids}
    query = Q()
    for prefix in prefixes.values():
        query |= Q(id__startswith=prefix)
    grouped = {host_id: [] for host_id in host_ids}
    rows = (
        MonitorInstance.objects.filter(
            monitor_object__name=_PROCESS_OBJECT_NAME,
            is_deleted=False,
            is_active=True,
        )
        .filter(query)
        .order_by("name", "id")
        .values_list("id", "name")
    )
    for storage_id, instance_name in rows:
        parent = extract_monitor_instance_id(storage_id)
        if parent not in grouped:
            continue
        grouped[parent].append(
            {
                "id": storage_id,
                "name": _process_name(storage_id, instance_name),
            }
        )
    items = []
    for host_id in host_ids:
        processes = sorted(grouped[host_id], key=lambda item: (item["name"], item["id"]))
        items.append(
            {
                "monitor_id": host_id,
                "processes": processes[:HOST_PROCESS_DOT_LIMIT],
                "overflow": max(0, len(processes) - HOST_PROCESS_DOT_LIMIT),
            }
        )
    return items
