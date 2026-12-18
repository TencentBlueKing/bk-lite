"""一台无线设备下的 AP 子对象概况。只读，不创建实例。"""

from apps.core.logger import monitor_logger as logger
from apps.monitor.models.monitor_object import MonitorInstance, MonitorInstanceOrganization, MonitorObject
from apps.monitor.utils.dimension import parse_instance_id
from apps.monitor.utils.victoriametrics_api import VictoriaMetricsAPI

PER_AP_COLLECT_TYPES = ("snmp_huawei_ac", "snmp_aruba_instant")
UNSUPPORTED_COLLECT_TYPES = ("snmp_cisco_wireless", "snmp_aruba_wireless", "snmp_h3c")
HUAWEI_NORMAL = 8
HUAWEI_FAULT = 4
ARUBA_NORMAL = 1
ARUBA_FAULT = 2


def _candidates(raw):
    text = str(raw or "").strip()
    if not text:
        return []
    found = [text]
    parsed = parse_instance_id(text)
    if len(parsed) == 1:
        found.append(str((parsed[0],)))
        found.append(str(parsed[0]))
    elif not parsed:
        found.append(str((text,)))
    deduped = []
    for item in found:
        if item and item not in deduped:
            deduped.append(item)
    return deduped


def _escape_label(value):
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "")


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _classify(metric_name, value):
    number = _number(value)
    if number is None:
        return "other"
    if metric_name == "wlan_ap_run_state":
        if number == HUAWEI_NORMAL:
            return "normal"
        if number == HUAWEI_FAULT:
            return "fault"
        return "other"
    if metric_name == "wireless_ap_state":
        if number == ARUBA_NORMAL:
            return "normal"
        if number == ARUBA_FAULT:
            return "fault"
        return "other"
    return "other"


def _state_counts(parent_label):
    escaped = _escape_label(parent_label)
    selector = f'instance_type="wireless",resource_type="wireless_ap",instance_id="{escaped}"'
    queries = (
        ("wlan_ap_run_state", f"wlan_ap_run_state{{{selector}}}"),
        ("wireless_ap_state", f"wireless_ap_state{{{selector}}}"),
    )
    api = VictoriaMetricsAPI()
    seen = {}
    for metric_name, query in queries:
        payload = api.query(query, step="10m")
        for item in payload.get("data", {}).get("result", []):
            labels = item.get("metric") or {}
            resource_id = str(labels.get("resource_id") or "")
            if not resource_id or resource_id in seen:
                continue
            value = item.get("value") or [None, None]
            seen[resource_id] = _classify(metric_name, value[1] if len(value) > 1 else None)
    counts = {"normal": 0, "fault": 0, "other": 0}
    for kind in seen.values():
        counts[kind] = counts.get(kind, 0) + 1
    return counts, True


def _child_rows(parent):
    parsed = parse_instance_id(parent.id)
    if not parsed:
        return []
    primary = str(parsed[0])
    rows = MonitorInstance.objects.filter(
        monitor_object__name="Wireless AP",
        is_deleted=False,
        id__startswith=f"('{primary}',",
    )
    organizations = list(
        MonitorInstanceOrganization.objects.filter(monitor_instance_id=parent.id).values_list(
            "organization",
            flat=True,
        )
    )
    if organizations:
        rows = rows.filter(monitorinstanceorganization__organization__in=organizations)
    else:
        rows = rows.filter(monitorinstanceorganization__isnull=True)
    matched = []
    for instance_id in rows.values_list("id", flat=True).distinct():
        child = parse_instance_id(instance_id)
        if child and str(child[0]) == primary:
            matched.append(instance_id)
    return matched


def summarize(raw_parent_id, visible_instances):
    ap_object = MonitorObject.objects.filter(name="Wireless AP").only("id").first()
    hidden = {
        "mode": "hidden",
        "parent_instance_id": "",
        "instance_id": "",
        "ap_object_id": ap_object.id if ap_object else None,
        "total": 0,
        "normal": 0,
        "fault": 0,
        "other": 0,
        "nodata": 0,
        "states_available": False,
    }
    parent = (
        visible_instances.filter(
            id__in=_candidates(raw_parent_id),
            is_deleted=False,
            monitor_object__name="Wireless",
        )
        .order_by("id")
        .first()
    )
    if parent is None:
        return hidden
    parsed = parse_instance_id(parent.id)
    label = str(parsed[0]) if parsed else parent.id
    child_ids = _child_rows(parent)
    total = len(child_ids)
    counts = {"normal": 0, "fault": 0, "other": 0}
    states_available = False
    try:
        counts, states_available = _state_counts(label)
    except Exception as exc:
        logger.warning(
            "无线AP概况状态查询失败: parent_instance_id=%s error_type=%s",
            parent.id,
            type(exc).__name__,
        )
    reporting = counts["normal"] + counts["fault"] + counts["other"]
    per_ap = any(token in label for token in PER_AP_COLLECT_TYPES)
    unsupported = any(token in label for token in UNSUPPORTED_COLLECT_TYPES)
    if reporting or total:
        mode = "summary"
    elif unsupported and not per_ap:
        mode = "unsupported"
    elif per_ap and not parent.is_active:
        mode = "ac_no_data"
    elif per_ap:
        mode = "empty"
    else:
        mode = "hidden"
    return {
        "mode": mode,
        "parent_instance_id": parent.id,
        "instance_id": label,
        "ap_object_id": ap_object.id if ap_object else None,
        "total": total,
        "normal": counts["normal"],
        "fault": counts["fault"],
        "other": counts["other"],
        "nodata": max(0, total - reporting) if states_available else 0,
        "states_available": states_available,
    }
