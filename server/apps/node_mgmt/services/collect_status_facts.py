from collections import defaultdict
from datetime import timedelta, timezone

from django.utils import timezone as dj_timezone

from apps.core.utils.time_util import format_rfc3339_utc
from apps.node_mgmt.models import ChildConfig, Collector, CollectorConfiguration, Node, NodeCollectorConfiguration, NodeCollectorInstallStatus
from apps.node_mgmt.services.node_status_filter import (
    ACTIVE_WINDOW_SECONDS,
    apply_display_collector_status,
    collector_name_matches,
    install_row_display_status,
)


def nodes_by_config_id(child_ids, base_ids):
    """反查配置绑定的节点。子配置通过父配置关联，直接配置必须仍在库中。"""
    parents = dict(ChildConfig.objects.filter(id__in=child_ids).values_list("id", "collector_config_id"))
    for config_id in CollectorConfiguration.objects.filter(id__in=base_ids).values_list("id", flat=True):
        parents[config_id] = config_id
    by_parent = defaultdict(set)
    bindings = NodeCollectorConfiguration.objects.filter(collector_config_id__in=set(parents.values()))
    for config_id, node_id in bindings.values_list("collector_config_id", "node_id"):
        by_parent[config_id].add(node_id)
    return {key: by_parent[parent] for key, parent in parents.items() if parent}


def get_config_updated_at_by_ids(ids):
    """只返回仍存在的节点配置 id 与 updated_at，不带配置正文或环境变量。"""
    normalized = _normalize_ids(ids)
    if not normalized:
        return []

    rows = [
        {"id": config.id, "updated_at": format_rfc3339_utc(config.updated_at)}
        for config in ChildConfig.objects.filter(id__in=normalized).only("id", "updated_at")
    ]
    found = {row["id"] for row in rows}
    remaining = [config_id for config_id in normalized if config_id not in found]
    if remaining:
        rows.extend(
            {"id": config.id, "updated_at": format_rfc3339_utc(config.updated_at)}
            for config in CollectorConfiguration.objects.filter(id__in=remaining).only("id", "updated_at")
        )
    return rows


def get_collector_process_fact(node_id, collector_name):
    """返回某个节点上指定采集器的展示状态，以及心跳是否超出在线窗口。"""
    rows = get_collector_process_facts([{"node_id": node_id, "collector_name": collector_name}])
    if not rows:
        return _absent_process()
    return {key: rows[0][key] for key in ("node_exists", "collector_found", "status", "report_stale")}


def get_collector_process_facts(pairs):
    """按节点一次读取本页要看的采集器展示状态，不返回配置正文。"""
    normalized = _normalize_pairs(pairs)
    if not normalized:
        return []

    node_ids = list({node_id for node_id, _collector_name in normalized})
    nodes = node_heartbeats(node_ids)
    install_by_node = {}
    for row in NodeCollectorInstallStatus.objects.filter(node_id__in=node_ids).select_related("collector"):
        install_by_node.setdefault(row.node_id, []).append(row)

    reported_by_node = {key: _reports(node) for key, node in nodes.items()}
    names = _collector_names(reported_by_node, install_by_node)

    return [
        {
            "node_id": node_id,
            "collector_name": collector_name,
            **_fact_for_loaded_node(
                nodes.get(node_id),
                collector_name,
                reported_by_node.get(node_id, []),
                install_by_node.get(node_id, []),
                names,
            ),
        }
        for node_id, collector_name in normalized
    ]


def _fact_for_loaded_node(node, collector_name, reported, install_rows, names):
    if node is None:
        return _absent_process()

    report_stale = _heartbeat_stale(node.updated_at)
    wanted = str(collector_name or "").strip()
    status = _process_status(wanted, reported, install_rows, names) if wanted else None
    return {
        "node_exists": True,
        "collector_found": status is not None,
        "status": status,
        "report_stale": report_stale,
    }


def _process_status(wanted, reported, install_rows, names):
    """只匹配有 ID 的上报，优先目录名称。没有上报的采集器才使用安装记录。"""
    seen_ids = set()
    for item in reported:
        collector_id = item.get("collector_id")
        if collector_id in (None, ""):
            continue
        collector_id = str(collector_id)
        seen_ids.add(collector_id)
        name = names.get(collector_id) or item.get("collector_name") or ""
        if collector_name_matches(name, wanted):
            return apply_display_collector_status(item.get("status"), name, item.get("verbose_message") or "")

    for row in install_rows:
        collector_id = str(row.collector_id)
        if collector_id in seen_ids:
            continue
        name = names.get(collector_id) or getattr(row.collector, "name", "") or ""
        if collector_name_matches(name, wanted):
            return install_row_display_status(row.status)
    return None


def _normalize_pairs(pairs):
    if not isinstance(pairs, (list, tuple)):
        return []
    normalized = []
    seen = set()
    for item in pairs:
        if not isinstance(item, dict):
            continue
        node_id = str(item.get("node_id") or "").strip()
        if not node_id:
            continue
        collector_name = str(item.get("collector_name") or "").strip()
        key = (node_id, collector_name)
        if key in seen:
            continue
        seen.add(key)
        normalized.append(key)
    return normalized


def _normalize_ids(ids):
    if not isinstance(ids, (list, tuple, set)):
        return []
    return list(dict.fromkeys(str(raw) for raw in ids if raw not in (None, "")))


def node_heartbeats(node_ids):
    return {node.id: node for node in Node.objects.filter(id__in=node_ids).only("id", "updated_at", "status")}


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
        stamp = stamp.replace(tzinfo=timezone.utc)
    return (now - stamp).total_seconds() <= ACTIVE_WINDOW_SECONDS


def _reports(node):
    items = node.status.get("collectors") if isinstance(node.status, dict) else None
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def _collector_names(reports, installs):
    collector_ids = {str(item["collector_id"]) for items in reports.values() for item in items if item.get("collector_id") not in (None, "")}
    collector_ids.update(str(row.collector_id) for rows in installs.values() for row in rows)
    if not collector_ids:
        return {}
    return {str(collector.id): collector.name for collector in Collector.objects.filter(id__in=collector_ids).only("id", "name")}


def reported_statuses(nodes, collector_name):
    """只看心跳，优先使用上报名称。保留同名进程的全部状态，由调用方决定优先级。"""
    reports = {node.id: _reports(node) for node in nodes}
    names = _collector_names(reports, {})
    result = defaultdict(list)
    for node_id, items in reports.items():
        for item in items:
            name = item.get("collector_name") or item.get("name") or names.get(str(item.get("collector_id") or ""))
            if collector_name_matches(name, collector_name):
                result[node_id].append(apply_display_collector_status(item.get("status"), collector_name, item.get("verbose_message") or ""))
    return result


def _heartbeat_stale(updated_at):
    if updated_at is None:
        return True
    cutoff = dj_timezone.now() - timedelta(seconds=ACTIVE_WINDOW_SECONDS)
    return updated_at <= cutoff


def _absent_process():
    return {
        "node_exists": False,
        "collector_found": False,
        "status": None,
        "report_stale": False,
    }
