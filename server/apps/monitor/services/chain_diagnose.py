"""实例链路排查。打开页签只看接入和采集器；点排查才查数据、扫描和通知。"""

from __future__ import annotations

import hashlib
import re
import time
from datetime import datetime, timedelta

from django.core.cache import cache
from django.utils import timezone

from apps.core.logger import monitor_logger as logger
from apps.monitor.filters.monitor_policy import policy_instance_id_candidates
from apps.monitor.models.monitor_object import MonitorInstanceOrganization
from apps.monitor.models.monitor_policy import MonitorAlert, MonitorPolicy
from apps.monitor.models.plugin import MonitorPlugin
from apps.monitor.services.chain_status import _config_facts, _metric_facts, load_chain_statuses
from apps.monitor.services.notice_state import notice_result_for_alert
from apps.monitor.utils.dimension import normalize_instance_identity, parse_instance_id
from apps.node_mgmt.models.sidecar import Node

DATA_CACHE_SECONDS = 300
MAX_IDENTITY_PLUGINS = 10
MAX_REPORTED_IDS = 5
IDENTITY_VM_SECONDS = 10
SCAN_WARN_LABELS = {"failed": "失败", "locked": "被锁跳过", "zero_hit": "命中 0"}
SCAN_WARN_RESULTS = frozenset(SCAN_WARN_LABELS)
_SELECTOR_RE = re.compile(r"\{([^{}]*)\}")
_TRAILING_BY_RE = re.compile(r"\s+by\s*\([^)]*\)\s*$", re.IGNORECASE)


def chain_payload(instance, *, diagnose, focus=None):
    access, collector, stopped = _access_hops(instance)
    if not diagnose:
        # 从策略或告警进入时，来源那一步直接用排查同一份记录展示，前后结论一致。
        scan = _scan_hop(instance) if focus == "scan" else _pending("scan")
        notice = _notice_hop(instance) if focus == "notice" else _pending("notice")
        return _payload(
            instance,
            [access, collector, _pending("data"), scan, notice],
            diagnosed_at=None,
            data_cached_at=None,
        )
    if stopped:
        return _payload(
            instance,
            [access, collector, _unchecked("data"), _unchecked("scan"), _unchecked("notice")],
            diagnosed_at=_now(),
            data_cached_at=None,
        )
    data_hop, data_cached_at = _cached_data_hop(instance)
    return _payload(
        instance,
        [access, collector, data_hop, _scan_hop(instance), _notice_hop(instance)],
        diagnosed_at=_now(),
        data_cached_at=data_cached_at,
    )


def agent_instance_count_query(status_query, agent_id):
    """把 agent_id 放进第一个选择器，再按 instance_id 统计近 10 分钟。"""
    query = _TRAILING_BY_RE.sub("", str(status_query or "").strip()).strip()
    matcher = f'agent_id="{_promql_quote(agent_id)}"'
    found = _SELECTOR_RE.search(query)
    if found:
        body = found.group(1).strip().strip(",")
        selector = "{" + matcher + ("" if not body else "," + body) + "}"
        query = query[: found.start()] + selector + query[found.end() :]
    elif query:
        query = query + "{" + matcher + "}"
    else:
        query = "{" + matcher + "}"
    return f"count by (instance_id) ({query}[10m])"


def covering_policies(instance):
    aliases = set(policy_instance_id_candidates(instance.id))
    organizations = set(MonitorInstanceOrganization.objects.filter(monitor_instance_id=instance.id).values_list("organization", flat=True))
    matched = []
    policies = MonitorPolicy.objects.filter(monitor_object_id=instance.monitor_object_id, enable=True).order_by("id")
    for policy in policies:
        source = policy.source if isinstance(policy.source, dict) else {}
        values = source.get("values") if isinstance(source.get("values"), list) else []
        if source.get("type") == "instance" and any(str(value) in aliases for value in values):
            matched.append(policy)
            continue
        if source.get("type") == "organization" and organizations.intersection(_org_ids(values)):
            matched.append(policy)
    return matched


def scan_instance_page(policy, authorized_queryset):
    queryset = authorized_queryset.filter(monitor_object_id=policy.monitor_object_id, is_deleted=False, is_active=True)
    source = policy.source if isinstance(policy.source, dict) else {}
    values = source.get("values") if isinstance(source.get("values"), list) else []
    if source.get("type") == "instance":
        queryset = queryset.filter(id__in=_instance_source_keys(values))
    elif source.get("type") == "organization":
        queryset = queryset.filter(monitorinstanceorganization__organization__in=list(_org_ids(values))).distinct()
    else:
        queryset = queryset.none()
    total = queryset.count()
    instances = list(queryset.order_by("id").select_related("monitor_object")[:50])
    rows = load_chain_statuses(instances)
    return {
        "total": total,
        "results": [{**rows[instance.id], "instance_name": instance.name} for instance in instances if instance.id in rows],
    }


def _instance_source_keys(values):
    """与扫描器一致：页面常给 prod-cluster，库中主键却是 ('prod-cluster',)。"""
    keys = set()
    for value in values:
        if value in (None, ""):
            continue
        keys.add(str(value))
        try:
            keys.add(normalize_instance_identity(value)["storage_instance_key"])
        except ValueError:
            pass
    return list(keys)


def _access_hops(instance):
    facts = _config_facts([instance.id])
    if instance.id not in facts["configured"]:
        return (
            _hop("access", "na", "没有采集配置"),
            _hop("collector", "na", "没有采集配置"),
            False,
        )
    if instance.id in facts["removed"]:
        return (
            _hop("access", "stop", "停在 接入 · 采集节点已删除"),
            _unchecked("collector"),
            True,
        )
    if instance.id in facts["missing"]:
        return (
            _hop("access", "stop", "停在 接入 · 节点上没有这份配置"),
            _unchecked("collector"),
            True,
        )
    if instance.id in facts["node_lost"]:
        return (
            _hop("access", "pass", "配置已在节点上"),
            _hop("collector", "stop", "停在 采集器 · 节点失联"),
            True,
        )
    abnormal = facts["abnormal"].get(instance.id)
    if abnormal:
        return (
            _hop("access", "pass", "配置已在节点上"),
            _hop("collector", "stop", f"停在 采集器 · {abnormal}"),
            True,
        )
    return (
        _hop("access", "pass", "配置已在节点上"),
        _hop("collector", "pass", "节点在线，Telegraf 正常"),
        False,
    )


def _cached_data_hop(instance):
    key = "monitor-chain-data:" + hashlib.sha256(f"{instance.monitor_object_id}:{instance.id}".encode()).hexdigest()
    cached = cache.get(key)
    if isinstance(cached, dict) and isinstance(cached.get("hop"), dict):
        return cached["hop"], cached.get("cached_at")
    hop, cacheable = _data_hop(instance)
    cached_at = _now() if cacheable else None
    if cacheable:
        cache.set(key, {"hop": hop, "cached_at": cached_at}, DATA_CACHE_SECONDS)
    return hop, cached_at


def _data_hop(instance):
    metrics = _metric_facts([instance])
    if not metrics["available"]:
        return _hop("data", "warn", "时序库暂时不可用", next_step="稍后重试"), False
    metric = metrics["by_instance"].get(instance.id, {})
    if metric.get("report_status") == "normal" and metric.get("collect_status") == "normal":
        return (
            _hop(
                "data",
                "pass",
                f"最近样本 {_sample_clock(metric.get('last_sample_at'))}",
                evidence={"last_sample_at": metric.get("last_sample_at")},
            ),
            True,
        )
    lost = metric.get("lost_plugins") or []
    if metric.get("report_status") == "normal" and metric.get("collect_status") == "lost":
        return (
            _hop(
                "data",
                "warn",
                f"采集器部分异常 · {len(lost)} 个插件无上报",
                reason="、".join(lost),
                evidence={"lost_plugins": lost},
            ),
            True,
        )
    nodes = _bound_nodes(instance)
    if not nodes:
        return _hop("data", "stop", "近 10 分钟无本实例数据", next_step="检查推送方和实例标识"), True
    return _identity_hop(instance, nodes)


def _identity_hop(instance, nodes):
    plugins = _configured_plugins(instance)[:MAX_IDENTITY_PLUGINS]
    aliases = _identity_aliases(instance.id)
    mismatched = []
    empty_plugins = []
    matched = False
    queried = False
    deadline = time.monotonic() + IDENTITY_VM_SECONDS
    for plugin in plugins:
        query_text = (plugin.status_query or "").strip()
        if not query_text:
            continue
        plugin_mismatch = []
        plugin_empty = True
        for node in nodes:
            promql = agent_instance_count_query(query_text, f"{node.ip}-{node.cloud_region_id}")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                logger.warning(
                    "event=chain_diagnose_query_failed failed_stage=%s error_type=%s",
                    "identity_query",
                    "DeadlineExceeded",
                )
                return _hop("data", "warn", "暂时无法核对节点数据", next_step="稍后重试"), False
            try:
                payload = query_promql(promql, timeout=remaining)
            except Exception as exc:
                logger.warning(
                    "event=chain_diagnose_query_failed failed_stage=%s error_type=%s",
                    "identity_query",
                    type(exc).__name__,
                )
                return _hop("data", "warn", "暂时无法核对节点数据", next_step="稍后重试"), False
            queried = True
            reported = _instance_ids_from_payload(payload)
            if any(item in aliases for item in reported):
                plugin_mismatch = []
                plugin_empty = False
                matched = True
                break
            if reported:
                plugin_empty = False
                plugin_mismatch.extend(reported)
        if plugin_mismatch:
            mismatched.extend(plugin_mismatch)
        elif plugin_empty and queried:
            empty_plugins.append((plugin.display_name or "").strip() or plugin.name)
    if mismatched:
        shown = []
        for item in mismatched:
            if item not in shown:
                shown.append(item)
            if len(shown) == MAX_REPORTED_IDS:
                break
        return (
            _hop(
                "data",
                "stop",
                f"身份不一致：节点上报的是 {'、'.join(shown)}，本实例是 {instance.id}",
                next_step="核对采集配置里的实例标识",
                evidence={"reported_instance_ids": shown},
            ),
            True,
        )
    if matched:
        return (
            _hop(
                "data",
                "warn",
                "节点近 10 分钟有本实例数据，上报状态可能刚恢复",
                next_step="稍后再排查",
            ),
            False,
        )
    node = nodes[0]
    plugin_text = "、".join(empty_plugins) or "已配置插件"
    return (
        _hop(
            "data",
            "stop",
            f"节点 {node.name} 近 10 分钟没有{plugin_text}的数据",
            next_step="看采集器日志、目标连通性和凭据",
            evidence={"empty_plugins": empty_plugins},
        ),
        True,
    )


def query_promql(promql, timeout=None):
    from apps.monitor.utils.victoriametrics_api import VictoriaMetricsAPI

    return VictoriaMetricsAPI().query(promql, step="10m", timeout=timeout)


def _scan_hop(instance):
    policies = covering_policies(instance)
    if not policies:
        return _hop("scan", "stop", "没有策略覆盖", next_step="加入策略组或新建策略")
    warned = [policy for policy in policies if policy.last_scan_result in SCAN_WARN_RESULTS]
    evidence = {"policies": [_policy_evidence(policy) for policy in policies]}
    if not warned:
        return _hop("scan", "pass", "覆盖策略最近一次扫描没有失败、锁跳过或零命中", evidence=evidence)
    reasons = []
    for policy in warned:
        detail = policy.last_scan_detail if isinstance(policy.last_scan_detail, dict) else {}
        rounds = detail.get("locked_rounds")
        extra = f"，已连续跳过 {rounds} 轮" if policy.last_scan_result == "locked" and rounds else ""
        label = SCAN_WARN_LABELS.get(policy.last_scan_result, policy.last_scan_result)
        reasons.append(f"{policy.name}：{label}{extra}")
    return _hop("scan", "warn", "；".join(reasons), evidence=evidence)


def _notice_hop(instance):
    since = timezone.now() - timedelta(hours=24)
    alerts = list(MonitorAlert.objects.filter(monitor_instance_id=instance.id, created_at__gte=since).order_by("-created_at", "-id")[:20])
    if not alerts:
        return _hop("notice", "na", "近 24 小时无告警")
    results = []
    for alert in alerts:
        result = notice_result_for_alert(alert, include_channels=True)
        results.append({"alert_id": alert.id, "notice_state": result["state"], "notice_result": result})
    active = {item["notice_state"] for item in results} - {"disabled"}
    if not active:
        state = "na"
        summary = "未开通知"
    elif active & {"partial_failed", "all_failed"}:
        state = "warn"
        summary = "有通知失败"
    elif active == {"all_success"}:
        state = "pass"
        summary = "通知全部成功"
    else:
        state = "warn"
        summary = "有通知待发送或等待重试"
    return _hop("notice", state, summary, evidence={"alerts": results})


def _configured_plugins(instance):
    from apps.monitor.models.collect_config import CollectConfig

    plugin_ids = list(
        CollectConfig.objects.filter(monitor_instance_id=instance.id, monitor_plugin_id__isnull=False)
        .order_by("monitor_plugin_id")
        .values_list("monitor_plugin_id", flat=True)
        .distinct()
    )
    plugins = {plugin.id: plugin for plugin in MonitorPlugin.objects.filter(id__in=plugin_ids)}
    return [plugins[plugin_id] for plugin_id in plugin_ids if plugin_id in plugins]


def _bound_nodes(instance):
    facts = _config_facts([instance.id])
    node_ids = facts["node_ids"].get(instance.id) or []
    if not node_ids:
        return []
    nodes = {node.id: node for node in Node.objects.filter(id__in=node_ids).only("id", "name", "ip", "cloud_region_id")}
    return [nodes[node_id] for node_id in node_ids if node_id in nodes]


def _identity_aliases(instance_id):
    aliases = {str(instance_id)}
    parsed = parse_instance_id(instance_id)
    aliases.add(str(parsed))
    for value in parsed:
        if value not in (None, ""):
            aliases.add(str(value))
    return aliases


def _instance_ids_from_payload(payload):
    found = []
    for metric in (payload or {}).get("data", {}).get("result", []) or []:
        labels = metric.get("metric") or {}
        value = labels.get("instance_id")
        if value in (None, ""):
            continue
        found.append(str(value))
    return found


def _policy_evidence(policy):
    return {
        "id": policy.id,
        "name": policy.name,
        "last_scan_result": policy.last_scan_result,
        "last_scan_at": None if policy.last_scan_at is None else policy.last_scan_at.isoformat(),
        "last_scan_detail": policy.last_scan_detail or {},
    }


def _org_ids(values):
    found = set()
    for value in values:
        try:
            found.add(int(value))
        except (TypeError, ValueError):
            continue
    return found


def _sample_clock(value):
    if not value:
        return "--:--"
    text = str(value).replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return "--:--"
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return timezone.localtime(parsed).strftime("%H:%M")


def _promql_quote(value):
    return str(value).replace("\\", "\\\\").replace('"', '\\"')


def _payload(instance, hops, *, diagnosed_at, data_cached_at):
    return {
        "instance_id": instance.id,
        "diagnosed_at": diagnosed_at,
        "data_cached_at": data_cached_at,
        "hops": hops,
    }


def _hop(key, state, summary, reason="", next_step="", evidence=None):
    return {
        "key": key,
        "state": state,
        "summary": summary,
        "reason": reason,
        "next_step": next_step,
        "evidence": evidence or {},
    }


def _pending(key):
    return _hop(key, "pending", "尚未排查")


def _unchecked(key):
    return _hop(key, "unchecked", "前面已经停住")


def _now():
    return timezone.now().isoformat()
