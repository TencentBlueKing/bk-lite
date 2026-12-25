"""监控节点链路与旧版节点包的只读联动。"""

from collections import defaultdict
from datetime import UTC

from apps.node_mgmt.models import Node
from apps.node_mgmt.services import collect_status_facts as node_facts
from apps.node_mgmt.services.node_status_filter import ACTIVE_WINDOW_SECONDS, apply_display_collector_status, collector_name_matches


if hasattr(node_facts, "node_heartbeats") and hasattr(node_facts, "collector_reports"):
    node_heartbeats = node_facts.node_heartbeats
    collector_reports = node_facts.collector_reports
else:
    from apps.node_mgmt.models import Collector

    def node_heartbeats(node_ids):
        return {node.id: node for node in Node.objects.filter(id__in=node_ids).only("id", "updated_at", "status")}

    def collector_reports(nodes, installs):
        reports = {}
        for node in nodes:
            items = node.status.get("collectors") if isinstance(node.status, dict) else None
            reports[node.id] = [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []
        collector_ids = {str(item["collector_id"]) for items in reports.values() for item in items if item.get("collector_id") not in (None, "")}
        collector_ids.update(str(row.collector_id) for rows in installs.values() for row in rows)
        names = {str(collector.id): collector.name for collector in Collector.objects.filter(id__in=collector_ids).only("id", "name")}
        return reports, names


def ordered_node_addresses(node_ids, *, with_status):
    fields = ("updated_at", "status") if with_status else ()
    found = {node.id: node for node in Node.objects.filter(id__in=node_ids).only("id", "name", "ip", "cloud_region_id", *fields)}
    return [found[node_id] for node_id in node_ids if node_id in found]


def heartbeat_current(node, now):
    """链路诊断包含窗口左端点，进程查询的 _heartbeat_stale 在端点已过期。"""
    stamp = node.updated_at
    if stamp is None:
        return False
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=UTC)
    return (now - stamp).total_seconds() <= ACTIVE_WINDOW_SECONDS


def reported_statuses(nodes, collector_name):
    """只看心跳，优先使用上报名称。保留同名进程的全部状态，由调用方决定优先级。"""
    reports, names = collector_reports(nodes, {})
    result = defaultdict(list)
    for node_id, items in reports.items():
        for item in items:
            name = item.get("collector_name") or item.get("name") or names.get(str(item.get("collector_id") or ""))
            if collector_name_matches(name, collector_name):
                result[node_id].append(apply_display_collector_status(item.get("status"), collector_name, item.get("verbose_message") or ""))
    return result
