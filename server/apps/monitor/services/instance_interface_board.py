"""单台网络设备的接口清单。一行一个 ifIndex，不改运营分析的接口当前值契约。"""

from __future__ import annotations

from apps.core.logger import monitor_logger as logger
from apps.monitor.services.interface_metrics_query import build_instance_id_selector, vm_instance_id_labels
from apps.monitor.utils.victoriametrics_api import VictoriaMetricsAPI

INTERFACE_VIEW_OBJECT_NAMES = frozenset({"Switch", "Router", "Firewall", "Loadbalance"})
# 跨实例画布停在 500 条。一台机箱交换机的逻辑口可以超过它，单实例清单另给上限。
_BOARD_ROW_MAX = 2000
_OPER_CODES = frozenset(range(1, 8))
_SORT_FIELDS = frozenset({"in_rate", "out_rate", "error_rate", "discard_rate", "if_descr"})
_QUERIES = (
    ("oper_status", "interface_ifOperStatus{{{selector}}}"),
    ("high_speed", "interface_ifHighSpeed{{{selector}}}"),
    ("speed", "interface_ifSpeed{{{selector}}}"),
    ("hc_in", "rate(interface_ifHCInOctets{{{selector}}}[5m])"),
    ("hc_out", "rate(interface_ifHCOutOctets{{{selector}}}[5m])"),
    ("in_octets", "rate(interface_ifInOctets{{{selector}}}[5m])"),
    ("out_octets", "rate(interface_ifOutOctets{{{selector}}}[5m])"),
    ("in_errors", "rate(interface_ifInErrors{{{selector}}}[5m])"),
    ("out_errors", "rate(interface_ifOutErrors{{{selector}}}[5m])"),
    ("in_discards", "rate(interface_ifInDiscards{{{selector}}}[5m])"),
    ("out_discards", "rate(interface_ifOutDiscards{{{selector}}}[5m])"),
)


class InstanceInterfaceBoardError(ValueError):
    """调用方能直接展示的清单参数或查询错误。"""


def interface_view_allowed(object_name) -> bool:
    return str(object_name or "") in INTERFACE_VIEW_OBJECT_NAMES


def query_instance_interface_board(
    instance_id,
    *,
    keyword=None,
    oper_statuses=None,
    has_error=False,
    has_discard=False,
    order_by=None,
    order_dir=None,
    alerts=(),
    vm_api=None,
):
    """返回一台已授权实例的接口行。alerts 是该实例未结束告警的 dimensions。"""
    filters = _filters(keyword, oper_statuses, has_error, has_discard, order_by, order_dir)
    labels = vm_instance_id_labels([str(instance_id or "").strip()])
    if not labels:
        return []
    api = vm_api or VictoriaMetricsAPI()
    samples = _read_samples(api, labels, str(instance_id))
    rows = _present(_merge(samples))
    rows = _filter_rows(rows, filters)
    if len(rows) > _BOARD_ROW_MAX:
        raise InstanceInterfaceBoardError(f"接口超过 {_BOARD_ROW_MAX} 条，请缩小筛选")
    _attach_alerts(rows, alerts)
    _sort_rows(rows, filters["order_by"], filters["descending"])
    return rows


def _filters(keyword, oper_statuses, has_error, has_discard, order_by, order_dir):
    field = "in_rate" if order_by in (None, "") else str(order_by)
    direction = "desc" if order_dir in (None, "") else str(order_dir)
    if field not in _SORT_FIELDS or direction not in {"asc", "desc"}:
        raise InstanceInterfaceBoardError("排序字段无效")
    return {
        "keyword": str(keyword or "").strip().casefold(),
        "oper_statuses": _oper_filter(oper_statuses),
        "has_error": _flag(has_error, "has_error"),
        "has_discard": _flag(has_discard, "has_discard"),
        "order_by": field,
        "descending": direction == "desc",
    }


def _oper_filter(raw):
    if raw in (None, "", []):
        return None
    if not isinstance(raw, (list, tuple)):
        raise InstanceInterfaceBoardError("oper_statuses 必须是数组")
    codes = []
    for item in raw:
        try:
            code = int(item)
        except (TypeError, ValueError):
            raise InstanceInterfaceBoardError("操作状态无效") from None
        if isinstance(item, bool) or code not in _OPER_CODES:
            raise InstanceInterfaceBoardError("操作状态无效")
        codes.append(code)
    return frozenset(codes)


def _flag(value, name):
    if value in (None, False):
        return False
    if value is True:
        return True
    raise InstanceInterfaceBoardError(f"{name} 必须是布尔值")


def _read_samples(vm_api, labels, instance_id):
    selector = build_instance_id_selector(labels)
    samples = []
    for metric_name, template in _QUERIES:
        query = template.format(selector=selector)
        try:
            payload = vm_api.query(query, step="5m")
        except Exception as exc:
            logger.exception(
                "event=instance_interface_board_failed failed_stage=%s error_type=%s instance_id=%s metric=%s",
                "vm_read",
                type(exc).__name__,
                instance_id,
                metric_name,
            )
            raise InstanceInterfaceBoardError("接口清单查询失败") from exc
        samples.extend(_parse_samples(payload, metric_name))
    return samples


def _parse_samples(payload, metric_name):
    if not isinstance(payload, dict) or payload.get("status") != "success":
        return []
    series = (payload.get("data") or {}).get("result") or []
    if not isinstance(series, list):
        return []
    found = []
    for item in series:
        if not isinstance(item, dict):
            continue
        labels = item.get("metric") or {}
        if not isinstance(labels, dict):
            continue
        if_index = str(labels.get("ifIndex") or labels.get("index") or "").strip()
        if_descr = str(labels.get("ifDescr") or "").strip()
        if not if_index or not if_descr:
            continue
        value_pair = item.get("value") or []
        if not isinstance(value_pair, (list, tuple)) or len(value_pair) < 2:
            continue
        try:
            numeric = float(value_pair[1])
        except (TypeError, ValueError):
            continue
        if numeric != numeric:
            continue
        found.append(
            {
                "if_index": if_index,
                "if_descr": if_descr,
                "metric": metric_name,
                "value": numeric,
            }
        )
    return found


def _merge(samples):
    grouped = {}
    for sample in samples:
        item = grouped.setdefault(
            sample["if_index"],
            {"if_index": sample["if_index"], "if_descr": sample["if_descr"], "metrics": {}},
        )
        if not item["if_descr"]:
            item["if_descr"] = sample["if_descr"]
        item["metrics"][sample["metric"]] = sample["value"]
    return list(grouped.values())


def _present(grouped):
    rows = []
    for item in grouped:
        metrics = item["metrics"]
        rows.append(
            {
                "if_index": item["if_index"],
                "if_descr": item["if_descr"],
                "bandwidth_bps": _bandwidth(metrics.get("high_speed"), metrics.get("speed")),
                "oper_status": _status_code(metrics.get("oper_status")),
                "in_rate": _preferred(metrics, "hc_in", "in_octets"),
                "out_rate": _preferred(metrics, "hc_out", "out_octets"),
                "in_errors": _number(metrics.get("in_errors")),
                "out_errors": _number(metrics.get("out_errors")),
                "in_discards": _number(metrics.get("in_discards")),
                "out_discards": _number(metrics.get("out_discards")),
                "active_alert_count": 0,
            }
        )
    return rows


def _bandwidth(high_speed, speed):
    if high_speed is not None and high_speed > 0:
        return high_speed * 1_000_000
    return _number(speed)


def _preferred(metrics, primary, fallback):
    if primary in metrics:
        return _number(metrics.get(primary))
    if fallback in metrics:
        return _number(metrics.get(fallback))
    return None


def _number(value):
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    return number


def _status_code(value):
    number = _number(value)
    if number is None or isinstance(value, bool):
        return None
    code = int(number)
    if code != number or code not in _OPER_CODES:
        return None
    return code


def _filter_rows(rows, filters):
    keyword = filters["keyword"]
    statuses = filters["oper_statuses"]
    kept = []
    for row in rows:
        if keyword and keyword not in row["if_descr"].casefold():
            continue
        if statuses is not None and row["oper_status"] not in statuses:
            continue
        if filters["has_error"] and not _positive(_sum_pair(row, "in_errors", "out_errors")):
            continue
        if filters["has_discard"] and not _positive(_sum_pair(row, "in_discards", "out_discards")):
            continue
        kept.append(row)
    return kept


def _positive(value):
    return value is not None and value > 0


def _sum_pair(row, left_key, right_key):
    left = row[left_key]
    right = row[right_key]
    if left is None and right is None:
        return None
    return (left or 0) + (right or 0)


def _attach_alerts(rows, alerts):
    by_index = {}
    descr_only = {}
    for dimensions in alerts or ():
        if not isinstance(dimensions, dict):
            continue
        if_descr = str(dimensions.get("ifDescr") or "").strip()
        if_index = str(dimensions.get("ifIndex") or "").strip()
        if if_index:
            by_index[if_index] = by_index.get(if_index, 0) + 1
        elif if_descr:
            descr_only[if_descr] = descr_only.get(if_descr, 0) + 1
    for row in rows:
        row["active_alert_count"] = by_index.get(row["if_index"], 0) + descr_only.get(row["if_descr"], 0)


def _sort_rows(rows, field, descending):
    def value(row):
        if field == "error_rate":
            return _sum_pair(row, "in_errors", "out_errors")
        if field == "discard_rate":
            return _sum_pair(row, "in_discards", "out_discards")
        if field == "if_descr":
            return row["if_descr"].casefold()
        return row[field]

    present = []
    missing = []
    for row in rows:
        bucket = missing if value(row) is None else present
        bucket.append(row)
    present.sort(key=value, reverse=descending)
    rows[:] = present + missing
