"""按主机监控实例 ID 列出监控视图可见的 Process，供拓扑圆点使用。"""

from django.db.models import Q

from apps.monitor.models import MonitorInstance
from apps.monitor.utils.dimension import extract_monitor_instance_id, parse_instance_id

HOST_PROCESS_DOT_LIMIT = 12
HOST_PROCESS_HOST_ID_LIMIT = 200
_PROCESS_OBJECT_NAME = "Process"


def parse_host_monitor_ids(raw_ids) -> list[str]:
    """NATS 入参：只要列表，数量封顶，字符串不当成可迭代字符。"""
    if raw_ids is None:
        return []
    if isinstance(raw_ids, (str, bytes)) or not isinstance(raw_ids, (list, tuple)):
        raise ValueError("host_monitor_ids 必须是列表")
    if len(raw_ids) > HOST_PROCESS_HOST_ID_LIMIT:
        raise ValueError(f"host_monitor_ids 不能超过 {HOST_PROCESS_HOST_ID_LIMIT}")
    return _host_ids(raw_ids)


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


def process_instance_ids_for_host(host_monitor_id: str) -> list[str]:
    """一台主机下全部监控视图可见的 Process 实例 ID，不受圆点 12 槽位限制。"""
    host_id = str(host_monitor_id or "").strip()
    if not host_id:
        return []
    prefix = _prefix_for_host(host_id)
    rows = (
        MonitorInstance.objects.filter(
            monitor_object__name=_PROCESS_OBJECT_NAME,
            is_deleted=False,
            is_active=True,
            id__startswith=prefix,
        )
        .order_by("id")
        .values_list("id", flat=True)
    )
    return [storage_id for storage_id in rows if extract_monitor_instance_id(storage_id) == host_id]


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
        visible, overflow = _dot_window(processes)
        items.append(
            {
                "monitor_id": host_id,
                "processes": visible,
                "overflow": overflow,
            }
        )
    return items


def _dot_window(processes: list[dict]) -> tuple[list[dict], int]:
    """超过 12 个时留 11 个点，第 12 格给 +N，overflow 是未画出的数量。"""
    if len(processes) > HOST_PROCESS_DOT_LIMIT:
        shown = HOST_PROCESS_DOT_LIMIT - 1
        return processes[:shown], len(processes) - shown
    return processes, 0
