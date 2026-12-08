from datetime import datetime, timedelta, timezone

import requests

from apps.core.logger import log_logger as logger
from apps.core.utils.time_util import format_rfc3339_utc, parse_rfc3339_utc
from apps.log.constants.victoriametrics import VictoriaLogsConstants
from apps.log.models import CollectConfig
from apps.log.services.syslog_source_device import _parse_seen_time, quote_logsql_value
from apps.log.utils.query_log import LogScanTimeout, LogTimeRangeRejected, VictoriaMetricsAPI, _time_range_rejected
from apps.rpc.node_mgmt import NodeMgmt

LAST_LOG_FAILED = "event=collect_instance_last_log_failed instance_id=%s failed_stage=%s error_type=%s"
PAGE_LAST_LOG_FAILED = "event=collect_instance_last_log_failed instance_ids=%s failed_stage=%s error_type=%s"
PAGE_STATUS_LIMIT = 100
_SAFE_FAILURE_MESSAGE = "collect instance last log query failed"
_KUBERNETES = "kubernetes"
_INSTANCE_ID_IN_LOGS = frozenset(
    {
        ("Vector", "file"),
        ("Vector", "docker"),
        ("Vector", "kafka_subscribe"),
        ("Vector", "kubernetes"),
        ("Filebeat", "apache"),
        ("Filebeat", "elasticsearch"),
        ("Filebeat", "mysql"),
        ("Filebeat", "kafka"),
        ("Filebeat", "nginx"),
        ("Filebeat", "mongodb"),
        ("Filebeat", "rabbitmq"),
        ("Filebeat", "redis"),
        ("Filebeat", "postgresql"),
        ("Winlogbeat", "winlogbeat"),
        ("Auditbeat", "file_integrity"),
        ("Packetbeat", "http"),
        ("Packetbeat", "flows"),
    }
)


class _LastLogScan(VictoriaMetricsAPI):
    """最后一条入库时间的失败日志由采集状态这一处边界持有。"""

    def _call_scan(self, stage, request_fn):
        try:
            response = request_fn()
        except requests.Timeout:
            raise LogScanTimeout(stage) from None
        try:
            response.raise_for_status()
        except requests.HTTPError:
            if response.status_code == 400 and _time_range_rejected(response):
                raise LogTimeRangeRejected(stage) from None
            raise
        return response


def build_collect_instance_status(instance, *, now=None):
    collect_type = instance.collect_type
    if collect_type.name == _KUBERNETES:
        config_publish = _not_applicable_publish()
        collector_process = _not_applicable_process()
    else:
        config_publish = _config_publish(instance)
        collector_process = _collector_process(instance)
    return {
        "config_publish": config_publish,
        "collector_process": collector_process,
        "last_log": _last_log(instance, now=now),
    }


def _config_publish(instance):
    config_ids = list(CollectConfig.objects.filter(collect_instance_id=instance.id).values_list("id", flat=True))
    if not config_ids:
        return {"state": "unpublished", "published_at": None}
    rows = NodeMgmt().get_config_updated_at_by_ids(config_ids) or []
    latest = None
    for row in rows:
        if not isinstance(row, dict) or not row.get("updated_at"):
            continue
        parsed = parse_rfc3339_utc(row["updated_at"])
        if latest is None or parsed > latest:
            latest = parsed
    if latest is None:
        return {"state": "unpublished", "published_at": None}
    return {"state": "published", "published_at": format_rfc3339_utc(latest)}


def _collector_process(instance):
    if instance.collector_node_removed:
        return {
            "state": "node_removed",
            "status": None,
            "report_stale": False,
            "removed_node_name": instance.removed_collector_node_name or "",
        }
    if not instance.node_id:
        return _unknown_process()
    fact = NodeMgmt().get_collector_process_fact(instance.node_id, instance.collect_type.collector) or {}
    if not fact.get("node_exists") or not fact.get("collector_found"):
        return _unknown_process()
    status = fact.get("status")
    try:
        status = int(status)
    except (TypeError, ValueError):
        status = None
    return {
        "state": "reported",
        "status": status,
        "report_stale": bool(fact.get("report_stale")),
        "removed_node_name": "",
    }


def _last_log(instance, *, now=None):
    collect_type = instance.collect_type
    if (collect_type.collector, collect_type.name) not in _INSTANCE_ID_IN_LOGS:
        return {"state": "unsupported", "ingested_at": None}
    return query_instance_last_ingested_at(instance.id, now=now)


def query_instance_last_ingested_at(instance_id, *, now=None):
    end = now or datetime.now(timezone.utc)
    if end.tzinfo is None or end.utcoffset() is None:
        end = end.replace(tzinfo=timezone.utc)
    end = end.astimezone(timezone.utc)
    start = end - timedelta(minutes=VictoriaLogsConstants.QUERY_MAX_WINDOW_MINUTES)
    query = _last_log_query(instance_id)
    try:
        rows = _query_rows(query, format_rfc3339_utc(start), format_rfc3339_utc(end))
    except Exception as exc:
        _log_last_log_failure(exc, instance_id)
        return {"state": "unavailable", "ingested_at": None}
    state, error = _ingested_state(rows)
    if error is not None:
        _log_last_log_failure(error, instance_id)
    return state


def build_collect_instance_status_page(instances, *, now=None):
    ordered = list(instances)
    publishable = [instance for instance in ordered if instance.collect_type.name != _KUBERNETES]
    config_ids_by_instance = _config_ids_by_instance([instance.id for instance in publishable])
    config_ids = []
    seen_config_ids = set()
    for instance in publishable:
        for config_id in config_ids_by_instance.get(str(instance.id), []):
            if config_id in seen_config_ids:
                continue
            seen_config_ids.add(config_id)
            config_ids.append(config_id)
    updated_at_by_config = {}
    if config_ids:
        for row in NodeMgmt().get_config_updated_at_by_ids(config_ids) or []:
            if isinstance(row, dict) and row.get("id") and row.get("updated_at"):
                updated_at_by_config[str(row["id"])] = row["updated_at"]

    pairs = []
    seen_pairs = set()
    for instance in ordered:
        if instance.collect_type.name == _KUBERNETES or instance.collector_node_removed or not instance.node_id:
            continue
        pair = (str(instance.node_id), str(instance.collect_type.collector))
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        pairs.append({"node_id": pair[0], "collector_name": pair[1]})
    facts_by_pair = {}
    if pairs:
        for row in NodeMgmt().get_collector_process_facts(pairs) or []:
            if not isinstance(row, dict):
                continue
            facts_by_pair[(str(row.get("node_id") or ""), str(row.get("collector_name") or ""))] = row

    last_logs = _page_last_logs(ordered, now=now)
    items = []
    for instance in ordered:
        if instance.collect_type.name == _KUBERNETES:
            config_publish = _not_applicable_publish()
            collector_process = _not_applicable_process()
        else:
            config_publish = _publish_from_times(config_ids_by_instance.get(str(instance.id), []), updated_at_by_config)
            if instance.collector_node_removed:
                collector_process = {
                    "state": "node_removed",
                    "status": None,
                    "report_stale": False,
                    "removed_node_name": instance.removed_collector_node_name or "",
                }
            elif not instance.node_id:
                collector_process = _unknown_process()
            else:
                fact = facts_by_pair.get((str(instance.node_id), str(instance.collect_type.collector)))
                collector_process = _process_from_fact(fact)
        items.append(
            {
                "instance_id": str(instance.id),
                "config_publish": config_publish,
                "collector_process": collector_process,
                "last_log": last_logs[str(instance.id)],
            }
        )
    return {"items": items}


def _config_ids_by_instance(instance_ids):
    grouped = {str(instance_id): [] for instance_id in instance_ids}
    if not instance_ids:
        return grouped
    rows = CollectConfig.objects.filter(collect_instance_id__in=instance_ids).values_list("id", "collect_instance_id")
    for config_id, instance_id in rows:
        grouped.setdefault(str(instance_id), []).append(str(config_id))
    return grouped


def _publish_from_times(config_ids, updated_at_by_config):
    latest = None
    for config_id in config_ids:
        raw = updated_at_by_config.get(str(config_id))
        if not raw:
            continue
        parsed = parse_rfc3339_utc(raw)
        if latest is None or parsed > latest:
            latest = parsed
    if latest is None:
        return {"state": "unpublished", "published_at": None}
    return {"state": "published", "published_at": format_rfc3339_utc(latest)}


def _process_from_fact(fact):
    if not fact or not fact.get("node_exists") or not fact.get("collector_found"):
        return _unknown_process()
    status = fact.get("status")
    try:
        status = int(status)
    except (TypeError, ValueError):
        status = None
    return {
        "state": "reported",
        "status": status,
        "report_stale": bool(fact.get("report_stale")),
        "removed_node_name": "",
    }


def _page_last_logs(instances, *, now=None):
    result = {}
    queryable_ids = []
    seen = set()
    for instance in instances:
        instance_id = str(instance.id)
        if (instance.collect_type.collector, instance.collect_type.name) not in _INSTANCE_ID_IN_LOGS:
            result[instance_id] = {"state": "unsupported", "ingested_at": None}
            continue
        if instance_id in seen:
            continue
        seen.add(instance_id)
        queryable_ids.append(instance_id)
    if not queryable_ids:
        return result
    end = now or datetime.now(timezone.utc)
    if end.tzinfo is None or end.utcoffset() is None:
        end = end.replace(tzinfo=timezone.utc)
    end = end.astimezone(timezone.utc)
    start_text = format_rfc3339_utc(end - timedelta(minutes=VictoriaLogsConstants.QUERY_MAX_WINDOW_MINUTES))
    end_text = format_rfc3339_utc(end)
    parsed = {}
    parse_error = None
    parse_failed = []
    try:
        for instance_id in queryable_ids:
            rows = _query_rows(_last_log_query(instance_id), start_text, end_text, limit=1)
            state, error = _ingested_state(rows)
            if error is not None:
                if parse_error is None:
                    parse_error = error
                parse_failed.append(instance_id)
            parsed[instance_id] = state
    except Exception as exc:
        _log_page_last_log_failure(exc, queryable_ids)
        for instance_id in queryable_ids:
            result[instance_id] = {"state": "unavailable", "ingested_at": None}
        return result
    if parse_error is not None:
        _log_page_last_log_failure(parse_error, parse_failed)
    result.update(parsed)
    return result


def _last_log_query(instance_id):
    return f"instance_id:{quote_logsql_value(instance_id)} | stats max(_time) as ingested_at"


def _query_rows(query, start, end, limit=1):
    return _LastLogScan().query(query, start, end, limit)


def _ingested_state(rows):
    if not isinstance(rows, list) or not rows:
        return {"state": "empty", "ingested_at": None}, None
    latest = None
    saw_value = False
    for row in rows:
        if not isinstance(row, dict):
            continue
        value = row.get("ingested_at")
        if value in (None, ""):
            continue
        saw_value = True
        try:
            parsed = _parse_seen_time(value)
        except (TypeError, ValueError, OverflowError, OSError) as exc:
            return {"state": "unavailable", "ingested_at": None}, exc
        if latest is None or parsed > latest:
            latest = parsed
    if not saw_value or latest is None:
        return {"state": "empty", "ingested_at": None}, None
    return {"state": "found", "ingested_at": format_rfc3339_utc(latest)}, None


def _log_page_last_log_failure(exc, instance_ids):
    proxy = RuntimeError(_SAFE_FAILURE_MESSAGE)
    proxy.__traceback__ = exc.__traceback__
    logger.error(
        PAGE_LAST_LOG_FAILED,
        _log_instance_ids(instance_ids),
        "query",
        type(exc).__name__,
        exc_info=(type(proxy), proxy, proxy.__traceback__),
    )


def _log_instance_ids(instance_ids):
    return ",".join(_log_instance_id(instance_id) for instance_id in list(instance_ids)[:PAGE_STATUS_LIMIT])


def _log_last_log_failure(exc, instance_id):
    proxy = RuntimeError(_SAFE_FAILURE_MESSAGE)
    proxy.__traceback__ = exc.__traceback__
    logger.error(
        LAST_LOG_FAILED,
        _log_instance_id(instance_id),
        "query",
        type(exc).__name__,
        exc_info=(type(proxy), proxy, proxy.__traceback__),
    )


def _log_instance_id(instance_id):
    return str(instance_id).replace("\r", " ").replace("\n", " ")[:200]


def _not_applicable_publish():
    return {"state": "not_applicable", "published_at": None}


def _not_applicable_process():
    return {
        "state": "not_applicable",
        "status": None,
        "report_stale": False,
        "removed_node_name": "",
    }


def _unknown_process():
    return {
        "state": "unknown",
        "status": None,
        "report_stale": False,
        "removed_node_name": "",
    }
