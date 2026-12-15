"""实例列表卡点。只看当前页，数据库批量查，时序库超时降级成空列。"""

from __future__ import annotations

import time
from collections import defaultdict
from datetime import datetime, timezone

from apps.core.exceptions.base_app_exception import ValidationAppException
from apps.core.logger import monitor_logger as logger
from apps.monitor.models.collect_config import CollectConfig
from apps.monitor.models.monitor_policy import PolicyGroupMembership
from apps.monitor.services.collection_query import _configured_plugin_ids, _plugins_by_object, _report_maps
from apps.monitor.services.generic_query import GenericQueryError
from apps.monitor.services.generic_query_limits import INSTANCE_LIST_MAX
from apps.monitor.services.vault_credential.errors import CLEARED_SYNC_ERRORS
from apps.monitor.utils.instance import list_reporting_status
from apps.node_mgmt.models.sidecar import ChildConfig, CollectorConfiguration, Node, NodeCollectorConfiguration
from apps.node_mgmt.services.node_status_filter import ACTIVE_WINDOW_SECONDS, COLLECTOR_STATUS_NORMAL, apply_display_collector_status

CHAIN_PROBLEM_TOO_MANY = "授权范围内实例超过 500 条，请先按名称或插件缩小范围"
# 时序库总预算（秒）。到点按不可用降级，不拖住列表请求。
PAGE_VM_SECONDS = 8
PROBLEM_FILTER_VM_SECONDS = 15

ABNORMAL_SEVERITY = (2, 12, 3, 4, 11, 10, 1)
COLLECTOR_STATUS_LABELS = {
    1: "未知的",
    2: "异常",
    3: "停止",
    4: "未启动",
    10: "安装中",
    11: "未启动",
    12: "安装失败",
}
# 口令已从节点配置清掉的三种。下发失败仍留着旧口令，不在这里停。
_CREDENTIAL_STOP_ORDER = ("forbidden", "disabled", "not_found")
_CREDENTIAL_BLOCKER = {
    "forbidden": ("collector_credential_forbidden", "没有凭据权限"),
    "disabled": ("collector_credential_disabled", "凭据已停用"),
    "not_found": ("collector_credential_not_found", "凭据找不到"),
}


def restrict_queryset_to_chain_problems(queryset):
    """名称和插件过滤之后再数。超过上限直接拒绝，不截断，也不去查时序库。"""
    total = queryset.count()
    if total > INSTANCE_LIST_MAX:
        raise ValidationAppException(CHAIN_PROBLEM_TOO_MANY)
    if total == 0:
        return queryset.none()
    rows = load_chain_statuses(list(queryset.select_related("monitor_object")), vm_seconds=PROBLEM_FILTER_VM_SECONDS)
    problem_ids = [instance_id for instance_id, row in rows.items() if _is_problem(row)]
    return queryset.filter(id__in=problem_ids)


def load_chain_statuses(instances, *, vm_seconds=PAGE_VM_SECONDS):
    instances = [instance for instance in instances if instance is not None]
    if not instances:
        return {}
    instance_ids = [instance.id for instance in instances]
    config_facts = _config_facts(instance_ids)
    memberships = dict(PolicyGroupMembership.objects.filter(monitor_instance_id__in=instance_ids).values_list("monitor_instance_id", "state"))
    metrics = _metric_facts(instances, deadline=time.monotonic() + vm_seconds)
    rows = {}
    for instance in instances:
        metric = metrics["by_instance"].get(instance.id, {})
        facts = {
            "has_config": instance.id in config_facts["configured"],
            "removed": instance.id in config_facts["removed"],
            "missing": instance.id in config_facts["missing"],
            "node_lost": instance.id in config_facts["node_lost"],
            "abnormal_label": config_facts["abnormal"].get(instance.id),
            "credential_code": config_facts["credential"].get(instance.id, ""),
            "vm_available": metrics["available"],
            "report_status": metric.get("report_status"),
            "collect_status": metric.get("collect_status"),
            "lost_count": len(metric.get("lost_plugins") or []),
            "membership_state": memberships.get(instance.id),
        }
        rows[instance.id] = {
            "instance_id": instance.id,
            "report_status": metric.get("report_status"),
            "collect_status": metric.get("collect_status"),
            "last_sample_at": metric.get("last_sample_at"),
            "lost_plugins": metric.get("lost_plugins") or [],
            "blocker": decide_blocker(facts),
        }
    return rows


def decide_blocker(facts):
    """命中第一条就停。时序库不可用时，只有不依赖上报的接入/采集器卡点仍然有效。"""
    if facts["has_config"] and facts["removed"]:
        return _blocker("access_node_removed", "access", "停在 接入 · 采集节点已删除")
    if facts["has_config"] and facts["missing"]:
        return _blocker("access_config_missing", "access", "停在 接入 · 节点上没有这份配置")
    if facts["has_config"] and facts["node_lost"]:
        return _blocker("collector_node_lost", "collector", "停在 采集器 · 节点失联")
    if facts["has_config"] and facts["abnormal_label"]:
        return _blocker("collector_abnormal", "collector", f"停在 采集器 · {facts['abnormal_label']}")
    credential = credential_stop(facts.get("credential_code"))
    if facts["has_config"] and credential:
        blocker_code, label = credential
        return _blocker(blocker_code, "collector", f"停在 采集器 · {label}")
    if not facts["vm_available"]:
        return None
    if facts["report_status"] == "normal" and facts["collect_status"] == "lost":
        return _blocker("collector_partial", "data", f"采集器部分异常 · {facts['lost_count']} 个插件无上报")
    if facts["report_status"] != "normal":
        return _blocker("no_data", "data", "无本实例数据 · 点排查看原因")
    if facts["membership_state"] != PolicyGroupMembership.STATE_MEMBER:
        label = "未入组 · 加入失败" if facts["membership_state"] == PolicyGroupMembership.STATE_FAILED else "未入组"
        return _blocker("not_in_group", "scan", label)
    return _blocker("ok", "ok", "采集正常")


def credential_stop(code):
    """口令已清掉时返回 (blocker code, 短结论)。下发失败和空码返回 None。"""
    return _CREDENTIAL_BLOCKER.get(code or "")


def _blocker(code, hop, label):
    return {"code": code, "hop": hop, "label": label, "detail": ""}


def _is_problem(row):
    blocker = row.get("blocker") or None
    return bool(blocker) and blocker.get("code") != "ok"


def _metric_facts(instances, *, deadline=None):
    plugins_by_object = _plugins_by_object(_object_ids(instances))
    configured = _configured_plugin_ids(instances, plugins_by_object)
    if deadline is None:
        deadline = time.monotonic() + PAGE_VM_SECONDS
    try:
        report_maps = _report_maps(instances, plugins_by_object, _vm_api(), configured, deadline)
    except GenericQueryError as exc:
        logger.warning(
            "event=chain_status_metrics_unavailable failed_stage=%s error_type=%s",
            "status_query",
            type(exc).__name__,
        )
        return {"available": False, "by_instance": {}}
    names = _plugin_names(plugins_by_object)
    by_instance = {}
    for instance in instances:
        object_id = instance.monitor_object_id
        configured_ids = configured.get(instance.id, set())
        reported = []
        lost_names = []
        for plugin in plugins_by_object.get(object_id, []):
            stamp = report_maps.get((object_id, plugin.id), {}).get(instance.id)
            if plugin.id not in configured_ids:
                if stamp is not None:
                    reported.append(stamp)
                continue
            if stamp is None:
                lost_names.append(names.get(plugin.id) or plugin.name)
                continue
            reported.append(stamp)
        last_sample = max(reported) if reported else None
        raw_report = list_reporting_status(last_sample)
        by_instance[instance.id] = {
            "report_status": "normal" if raw_report == "normal" else "lost",
            "collect_status": "lost" if lost_names else "normal",
            "last_sample_at": _iso(last_sample),
            "lost_plugins": lost_names,
        }
    return {"available": True, "by_instance": by_instance}


def _config_facts(instance_ids):
    configs = list(CollectConfig.objects.filter(monitor_instance_id__in=instance_ids))
    removed = set()
    missing = set()
    node_ids_by_instance = defaultdict(set)
    configured = set()
    credential = {}
    child_ids = []
    parent_ids = []
    for config in configs:
        _remember_credential(credential, config)
        configured.add(config.monitor_instance_id)
        if config.executor_node_removed:
            removed.add(config.monitor_instance_id)
            continue
        if config.is_child:
            child_ids.append(config.id)
        else:
            parent_ids.append(config.id)

    child_parent = {}
    if child_ids:
        for child_id, parent_id in ChildConfig.objects.filter(id__in=child_ids).values_list("id", "collector_config_id"):
            child_parent[child_id] = parent_id
    existing_parents = set(CollectorConfiguration.objects.filter(id__in=parent_ids).values_list("id", flat=True)) if parent_ids else set()
    collector_config_ids = set(child_parent.values()) | existing_parents
    nodes_by_config = defaultdict(set)
    if collector_config_ids:
        for config_id, node_id in NodeCollectorConfiguration.objects.filter(collector_config_id__in=collector_config_ids).values_list(
            "collector_config_id", "node_id"
        ):
            nodes_by_config[config_id].add(node_id)

    for config in configs:
        if config.executor_node_removed:
            continue
        if config.is_child:
            parent_id = child_parent.get(config.id)
        else:
            parent_id = config.id if config.id in existing_parents else None
        node_ids = nodes_by_config.get(parent_id, set()) if parent_id else set()
        if parent_id is None or not node_ids:
            missing.add(config.monitor_instance_id)
            continue
        node_ids_by_instance[config.monitor_instance_id].update(node_ids)

    nodes = list(Node.objects.filter(id__in=_flat(node_ids_by_instance)).only("id", "updated_at", "status")) if node_ids_by_instance else []
    nodes_by_id = {node.id: node for node in nodes}
    collector_names = _collector_names(nodes)
    node_lost = set()
    abnormal = {}
    now = datetime.now(timezone.utc)
    for instance_id, node_ids in node_ids_by_instance.items():
        if instance_id in missing:
            continue
        worst = None
        for node_id in node_ids:
            node = nodes_by_id.get(node_id)
            if node is None or not _node_alive(node, now):
                node_lost.add(instance_id)
                worst = None
                break
            code = _telegraf_abnormal_code(node.status, collector_names)
            if code is None:
                continue
            if worst is None or ABNORMAL_SEVERITY.index(code) < ABNORMAL_SEVERITY.index(worst):
                worst = code
        if instance_id not in node_lost and worst is not None:
            abnormal[instance_id] = COLLECTOR_STATUS_LABELS.get(worst, str(worst))
    return {
        "configured": configured,
        "removed": removed,
        "missing": missing,
        "node_lost": node_lost,
        "abnormal": abnormal,
        "credential": credential,
        "node_ids": {instance_id: sorted(node_ids) for instance_id, node_ids in node_ids_by_instance.items() if instance_id not in missing},
    }


def _remember_credential(credential, config):
    code = config.vault_sync_error or ""
    if code not in CLEARED_SYNC_ERRORS or code not in _CREDENTIAL_BLOCKER:
        return
    current = credential.get(config.monitor_instance_id)
    if current is None or _CREDENTIAL_STOP_ORDER.index(code) < _CREDENTIAL_STOP_ORDER.index(current):
        credential[config.monitor_instance_id] = code


def _node_alive(node, now):
    updated_at = node.updated_at
    if updated_at is None:
        return False
    if updated_at.tzinfo is None:
        updated_at = updated_at.replace(tzinfo=timezone.utc)
    return (now - updated_at).total_seconds() <= ACTIVE_WINDOW_SECONDS


def _telegraf_abnormal_code(status, collector_names):
    collectors = status.get("collectors") if isinstance(status, dict) else None
    if not isinstance(collectors, list):
        return None
    worst = None
    for item in collectors:
        if not isinstance(item, dict):
            continue
        name = item.get("collector_name") or item.get("name") or collector_names.get(str(item.get("collector_id") or ""))
        if str(name or "").strip().lower() != "telegraf":
            continue
        code = apply_display_collector_status(item.get("status"), "Telegraf", item.get("verbose_message") or "")
        if code == COLLECTOR_STATUS_NORMAL or code not in ABNORMAL_SEVERITY:
            continue
        if worst is None or ABNORMAL_SEVERITY.index(code) < ABNORMAL_SEVERITY.index(worst):
            worst = code
    return worst


def _collector_names(nodes):
    wanted = set()
    for node in nodes:
        collectors = node.status.get("collectors") if isinstance(node.status, dict) else None
        if not isinstance(collectors, list):
            continue
        for item in collectors:
            if isinstance(item, dict) and item.get("collector_id") not in (None, ""):
                wanted.add(str(item["collector_id"]))
    if not wanted:
        return {}
    from apps.node_mgmt.models.sidecar import Collector

    return {collector.id: collector.name for collector in Collector.objects.filter(id__in=wanted).only("id", "name")}


def _plugin_names(plugins_by_object):
    names = {}
    for plugins in plugins_by_object.values():
        for plugin in plugins:
            names[plugin.id] = (plugin.display_name or "").strip() or plugin.name
    return names


def _object_ids(instances):
    found = []
    seen = set()
    for instance in instances:
        object_id = instance.monitor_object_id
        if object_id in seen:
            continue
        seen.add(object_id)
        found.append(object_id)
    return found


def _flat(node_ids_by_instance):
    found = set()
    for node_ids in node_ids_by_instance.values():
        found.update(node_ids)
    return found


def _iso(timestamp):
    if timestamp is None:
        return None
    return datetime.fromtimestamp(float(timestamp), tz=timezone.utc).isoformat()


def _vm_api():
    from apps.monitor.utils.victoriametrics_api import VictoriaMetricsAPI

    return VictoriaMetricsAPI()
