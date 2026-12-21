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
from apps.monitor.models.monitor_object import MonitorInstance, MonitorInstanceOrganization
from apps.monitor.models.monitor_policy import MonitorAlert, MonitorPolicy
from apps.monitor.models.plugin import MonitorPlugin
from apps.monitor.services.chain_status import (
    ABNORMAL_SEVERITY,
    _collector_names,
    _config_facts,
    _metric_facts,
    _node_alive,
    _telegraf_abnormal_code,
    credential_stop,
    load_chain_statuses,
)
from apps.monitor.services.notice_state import NEXT_CHECK_ALERT_CENTER, NEXT_CHECK_CHANNEL, notice_result_for_alert
from apps.monitor.utils.dimension import normalize_instance_identity, parse_instance_id
from apps.node_mgmt.models.sidecar import Node

DATA_CACHE_SECONDS = 300
MAX_IDENTITY_PLUGINS = 10
MAX_REPORTED_IDS = 5
IDENTITY_VM_SECONDS = 10
SCAN_WARN_LABELS = {"failed": "失败", "locked": "被锁跳过", "zero_hit": "命中 0"}
SCAN_WARN_RESULTS = frozenset(SCAN_WARN_LABELS)
# 采集器状态名来自 chain_status.COLLECTOR_STATUS_LABELS。
# advice 是 (kind, *items)。kind：action 先做一句，check 按顺序核对，wait 先等。
_COLLECTOR_ADVICE = {
    "异常": ("action", "打开该节点的 Telegraf 日志，看最近的错误"),
    "停止": ("action", "到节点管理启动 Telegraf"),
    "未启动": ("action", "到节点管理启动 Telegraf"),
    "安装失败": ("action", "到节点管理重装 Telegraf"),
    "安装中": ("wait", "等安装完成后再看"),
    "未知的": ("check", "刷新节点状态", "仍是未知就看采集器日志"),
}
_COLLECTOR_ADVICE_FALLBACK = ("action", "到节点管理查看该采集器状态")
_SCAN_ADVICE = {
    "failed": ("action", "看该策略最近一次扫描的失败原因"),
    "locked": ("wait", "等占用的那轮结束"),
    "zero_hit": ("action", "核对策略实例范围是否包含本实例"),
}
_SCAN_ADVICE_ORDER = ("failed", "locked", "zero_hit")
_CHANNEL_LINK_STEPS = frozenset({NEXT_CHECK_CHANNEL, NEXT_CHECK_ALERT_CENTER})
# 采集器状态名来自 chain_status。没列入的状态链到采集器详情；安装中没有页面。
_COLLECTOR_NODE_PURPOSES = {
    "异常": ("log",),
    "停止": ("start",),
    "未启动": ("start",),
    "安装失败": ("reinstall",),
    "未知的": ("refresh", "log"),
}
_K8S_OBJECT_TYPE = "K8S"
_K8S_ACCESS_SUMMARY = "采集器装在集群里，不经过节点采集配置"
_K8S_COLLECTOR_SUMMARY = "平台看不到集群内采集器是否在跑"
_K8S_NO_DATA_ADVICE = ("check", "看集群里的采集器是否在运行", "看它能否连上该云区域的 NATS")
_NO_NODE_DATA_ADVICE = ("check", "确认推送方还在上报", "核对推送里的实例标识和本实例一致")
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
    if data_hop["state"] == "stop":
        return _payload(
            instance,
            [access, collector, data_hop, _unchecked("scan"), _unchecked("notice")],
            diagnosed_at=_now(),
            data_cached_at=data_cached_at,
        )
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


def _is_k8s_instance(instance):
    monitor_object = getattr(instance, "monitor_object", None)
    return getattr(monitor_object, "type_id", None) == _K8S_OBJECT_TYPE


def _access_hops(instance):
    facts = _config_facts([instance.id])
    if instance.id not in facts["configured"]:
        if _is_k8s_instance(instance):
            return (
                _hop("access", "na", _K8S_ACCESS_SUMMARY),
                _hop("collector", "na", _K8S_COLLECTOR_SUMMARY),
                False,
            )
        return (
            _hop("access", "na", "没有采集配置"),
            _hop("collector", "na", "没有采集配置"),
            False,
        )
    if instance.id in facts["removed"]:
        return (
            _hop(
                "access",
                "stop",
                "停在 接入 · 采集节点已删除",
                advice=("action", "重新指定采集节点并下发"),
                links=[_link(instance, kind="asset_reassign")],
            ),
            _unchecked("collector"),
            True,
        )
    if instance.id in facts["missing"]:
        return (
            _hop(
                "access",
                "stop",
                "停在 接入 · 节点上没有这份配置",
                advice=("action", "重新下发这份采集配置"),
                links=[_link(instance, kind="asset_config")],
            ),
            _unchecked("collector"),
            True,
        )
    if instance.id in facts["node_lost"]:
        nodes = _nodes_in_order(facts["node_ids"].get(instance.id) or [])
        return (
            _hop("access", "pass", "配置已在节点上"),
            _hop(
                "collector",
                "stop",
                "停在 采集器 · 节点失联",
                advice=("action", "先恢复节点心跳"),
                links=_lost_node_links(instance, nodes),
            ),
            True,
        )
    abnormal = facts["abnormal"].get(instance.id)
    if abnormal:
        nodes = _nodes_in_order(facts["node_ids"].get(instance.id) or [])
        return (
            _hop("access", "pass", "配置已在节点上"),
            _hop(
                "collector",
                "stop",
                f"停在 采集器 · {abnormal}",
                advice=_COLLECTOR_ADVICE.get(abnormal, _COLLECTOR_ADVICE_FALLBACK),
                links=_collector_node_links(instance, nodes, abnormal),
            ),
            True,
        )
    credential = credential_stop((facts.get("credential") or {}).get(instance.id))
    if credential:
        label = credential[1]
        return (
            _hop("access", "pass", "配置已在节点上"),
            _hop(
                "collector",
                "stop",
                f"停在 采集器 · {label}",
                advice=("action", "重新绑定凭据并下发"),
                links=[_link(instance, kind="asset_config")],
            ),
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
        return _hop("data", "warn", "时序库暂时不可用", advice=("wait", "稍后重试")), False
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
                advice=("check", "在 Telegraf 日志里搜这些插件的报错", "核对它们的目标和凭据"),
                links=_node_links(instance, _bound_nodes(instance), purpose="log", item_index=0),
            ),
            True,
        )
    nodes = _bound_nodes(instance)
    if not nodes:
        advice = _K8S_NO_DATA_ADVICE if _is_k8s_instance(instance) else _NO_NODE_DATA_ADVICE
        return (
            _hop(
                "data",
                "stop",
                "近 10 分钟无本实例数据",
                advice=advice,
            ),
            True,
        )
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
                return _hop("data", "warn", "暂时无法核对节点数据", advice=("wait", "稍后重试")), False
            try:
                payload = query_promql(promql, timeout=remaining)
            except Exception as exc:
                logger.warning(
                    "event=chain_diagnose_query_failed failed_stage=%s error_type=%s",
                    "identity_query",
                    type(exc).__name__,
                )
                return _hop("data", "warn", "暂时无法核对节点数据", advice=("wait", "稍后重试")), False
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
                _identity_mismatch_summary(instance, shown),
                advice=("action", "把采集配置里的实例标识改成和上报一致"),
                evidence={"reported_instance_ids": shown},
                links=[_link(instance, kind="asset_config")],
            ),
            True,
        )
    if matched:
        return (
            _hop(
                "data",
                "warn",
                "节点近 10 分钟有本实例数据，上报状态可能刚恢复",
                advice=("wait", "稍后再排查"),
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
            advice=("check", "看采集器日志里的报错", "查采集目标是否通", "核对账号和凭据"),
            evidence={"empty_plugins": empty_plugins},
            links=[
                *_node_links(instance, nodes, purpose="log", item_index=0),
                _link(instance, kind="asset_config", item_index=2),
            ],
        ),
        True,
    )


def query_promql(promql, timeout=None):
    from apps.monitor.utils.victoriametrics_api import VictoriaMetricsAPI

    return VictoriaMetricsAPI().query(promql, step="10m", timeout=timeout)


def _scan_hop(instance):
    policies = covering_policies(instance)
    if not policies:
        return _hop(
            "scan",
            "stop",
            "没有策略覆盖",
            advice=("action", "把实例加入已有策略组，或新建一条覆盖它的策略"),
            links=[_link(instance, kind="policy_group"), _link(instance, kind="policy_create")],
        )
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
    result = _scan_advice_result(warned)
    policy_links = []
    if result in ("failed", "zero_hit"):
        policy_links = [
            _link(instance, kind="policy", policy_id=policy.id, policy_name=policy.name or "")
            for policy in warned
            if policy.last_scan_result == result
        ]
    return _hop("scan", "warn", "；".join(reasons), evidence=evidence, advice=_scan_advice(warned), links=policy_links)


def _notice_hop(instance):
    since = timezone.now() - timedelta(hours=24)
    alerts = list(MonitorAlert.objects.filter(monitor_instance_id=instance.id, created_at__gte=since).order_by("-created_at", "-id")[:20])
    if not alerts:
        return _hop("notice", "na", "近 24 小时无告警")
    results = []
    for alert in alerts:
        result = notice_result_for_alert(alert, include_channels=True)
        results.append(
            {
                "alert_id": alert.id,
                "title": _alert_title(alert),
                "notice_state": result["state"],
                "notice_result": result,
            }
        )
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
    return _hop("notice", state, summary, evidence={"alerts": results}, links=_notice_links(instance, results))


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


def _visible_name(name, raw_id=""):
    text = str(name or "").strip()
    raw = str(raw_id or "").strip()
    if not text or text == raw:
        return ""
    return text


def _storage_candidates(value):
    """按精确程度排列：原文、解析后的存储键、第一段拼成的存储键。"""
    text = str(value)
    parsed = parse_instance_id(text)
    ordered = []
    for item in (text, str(parsed)):
        if item not in ordered:
            ordered.append(item)
    if parsed and parsed[0] not in (None, ""):
        parent = str((parsed[0],))
        if parent not in ordered:
            ordered.append(parent)
    return ordered


def _reported_instance_names(reported_ids):
    candidates = []
    for item in reported_ids:
        for key in _storage_candidates(item):
            if key not in candidates:
                candidates.append(key)
    rows = {inst.id: _visible_name(inst.name, inst.id) for inst in MonitorInstance.objects.filter(id__in=candidates).only("id", "name")}
    names = []
    for item in reported_ids:
        name = ""
        for key in _storage_candidates(item):
            visible = rows.get(key) or ""
            if visible:
                name = visible
                break
        if name and name not in names:
            names.append(name)
        if len(names) == MAX_REPORTED_IDS:
            break
    return names


def _identity_mismatch_summary(instance, reported_ids):
    reported_names = _reported_instance_names(reported_ids)
    own = _visible_name(getattr(instance, "name", ""), getattr(instance, "id", ""))
    if reported_names and own:
        return f"身份不一致：节点上报的是 {'、'.join(reported_names)}，本实例是 {own}"
    if reported_names:
        return f"身份不一致：节点上报的是 {'、'.join(reported_names)}，不是本实例"
    if own:
        return f"身份不一致：节点上报的标识和本实例「{own}」对不上"
    return "身份不一致：节点上报的标识和本实例对不上"


def _alert_title(alert):
    content = " ".join(str(getattr(alert, "content", "") or "").split())
    if content:
        return content[:80]
    return _visible_name(getattr(alert, "monitor_instance_name", ""), getattr(alert, "monitor_instance_id", ""))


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


def _scan_advice(warned):
    result = _scan_advice_result(warned)
    if result is None:
        return None
    return _SCAN_ADVICE[result]


def _scan_advice_result(warned):
    present = {policy.last_scan_result for policy in warned}
    for result in _SCAN_ADVICE_ORDER:
        if result in present:
            return result
    return None


def _notice_links(instance, results):
    for item in results:
        result = item.get("notice_result") if isinstance(item, dict) else None
        channels = result.get("channels") if isinstance(result, dict) else None
        if not isinstance(channels, list):
            continue
        for channel in channels:
            if isinstance(channel, dict) and channel.get("next_step") in _CHANNEL_LINK_STEPS:
                return [_link(instance, kind="channel")]
    return []


def _collector_node_links(instance, nodes, label):
    if label == "安装中":
        return []
    purposes = _COLLECTOR_NODE_PURPOSES.get(label) or ("status",)
    matched = _nodes_with_worst_code(nodes)
    links = []
    for index, purpose in enumerate(purposes):
        links.extend(_node_links(instance, matched, purpose=purpose, item_index=index))
    return links


def _lost_node_links(instance, nodes):
    now = datetime.now(timezone.utc)
    lost = [node for node in nodes if not _node_alive(node, now)]
    return _node_links(instance, lost, purpose="locate", item_index=0)


def _nodes_with_worst_code(nodes):
    names = _collector_names(nodes)
    now = datetime.now(timezone.utc)
    codes = {}
    worst = None
    for node in nodes:
        if not _node_alive(node, now):
            continue
        code = _telegraf_abnormal_code(node.status, names)
        codes[node.id] = code
        if code is None:
            continue
        if worst is None or ABNORMAL_SEVERITY.index(code) < ABNORMAL_SEVERITY.index(worst):
            worst = code
    if worst is None:
        return []
    return [node for node in nodes if codes.get(node.id) == worst]


def _nodes_in_order(node_ids):
    if not node_ids:
        return []
    found = {node.id: node for node in Node.objects.filter(id__in=node_ids).only("id", "name", "ip", "cloud_region_id", "updated_at", "status")}
    return [found[node_id] for node_id in node_ids if node_id in found]


def _node_links(instance, nodes, *, purpose, item_index):
    links = []
    for node in nodes:
        link = _link(instance, kind="node", item_index=item_index, purpose=purpose, node=node)
        if link:
            links.append(link)
    return links


def _node_title(node):
    name = str(getattr(node, "name", "") or "").strip()
    ip = str(getattr(node, "ip", "") or "").strip()
    if name and ip:
        return f"{name} · {ip}"
    return name or ip


def _object_name(instance):
    monitor_object = getattr(instance, "monitor_object", None)
    if monitor_object is None:
        return ""
    display = str(getattr(monitor_object, "display_name", "") or "").strip()
    if display:
        return display
    return str(getattr(monitor_object, "name", "") or "").strip()


def _link(instance, *, kind, item_index=0, purpose="", title="", node=None, policy_id=None, policy_name=""):
    node_id = None
    node_ip = ""
    region_id = None
    if node is not None:
        region_id = getattr(node, "cloud_region_id", None)
        node_id = getattr(node, "id", None) or None
        if region_id in (None, "") or not node_id:
            return None
        node_ip = str(getattr(node, "ip", "") or "")
        title = title or _node_title(node)
    return {
        "item_index": item_index,
        "kind": kind,
        "purpose": purpose if kind == "node" else "",
        "title": title or "",
        "node_id": node_id,
        "node_ip": node_ip,
        "cloud_region_id": region_id,
        "policy_id": policy_id,
        "policy_name": policy_name or "",
        "instance_id": getattr(instance, "id", "") or "",
        "instance_name": str(getattr(instance, "name", "") or ""),
        "monitor_object_id": getattr(instance, "monitor_object_id", None),
        "monitor_object_name": _object_name(instance),
    }


def _hop(key, state, summary, reason="", evidence=None, advice=None, links=None):
    kind = ""
    items = []
    if advice:
        kind = advice[0]
        items = [item for item in advice[1:] if item]
    return {
        "key": key,
        "state": state,
        "summary": summary,
        "reason": reason,
        "next_step": items[0] if len(items) == 1 else "",
        "advice_kind": kind if items else "",
        "advice_items": items,
        "advice_links": [link for link in (links or []) if link],
        "evidence": evidence or {},
    }


def _pending(key):
    return _hop(key, "pending", "尚未排查")


def _unchecked(key):
    return _hop(key, "unchecked", "前面已经停住")


def _now():
    return timezone.now().isoformat()
