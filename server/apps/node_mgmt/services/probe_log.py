import re
from datetime import datetime
from datetime import timezone as dt_timezone

from django.utils import timezone
from nats.errors import NoRespondersError

from apps.core.logger import node_logger as logger
from apps.core.logger import safe_exception_info, safe_log_value
from apps.node_mgmt.models.sidecar import CollectorConfiguration
from apps.node_mgmt.services.node import NodeService
from apps.rpc.exceptions import RpcTimeoutError
from apps.rpc.executor import Executor
from apps.rpc.sensitive import sanitize_sensitive_data

PROBE_LOG_MIN_MINUTES = 1
PROBE_LOG_MAX_MINUTES = 60
PROBE_LOG_COLLECTORS = frozenset(
    {
        "Telegraf",
        "Filebeat",
        "Auditbeat",
        "Packetbeat",
        "Winlogbeat",
        "Vector",
        "Ansible-Executor",
        "NATS-Executor",
        "OTel-Collector",
        "Snmptrapd",
    }
)
PROBE_LOG_OFFLINE_SECONDS = 60
PROBE_LOG_MAX_CONFIGS = 5
PROBE_LOG_MAX_GROUPS = 50
PROBE_LOG_MAX_PLUGIN_CHARS = 128
PROBE_LOG_MAX_MESSAGE_BYTES = 1024
PROBE_LOG_TIMEOUT_SECONDS = 15

_URL_USERINFO_RE = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*://)([^/\s@:]+:[^/\s@]+)@")
_ASSIGNMENT_RE = re.compile(r"(?i)(?<![A-Za-z0-9_])(token|secret|passwd|pwd)(?![A-Za-z0-9_])(\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|\S+)")


def parse_probe_log_minutes(raw):
    text = str(raw or "").strip()
    if not text.isdigit():
        return None
    minutes = int(text)
    if minutes < PROBE_LOG_MIN_MINUTES or minutes > PROBE_LOG_MAX_MINUTES:
        return None
    return minutes


def build_probe_log_payload(node, collector, minutes):
    payload, group_count = _build_probe_log_payload(node, collector, minutes)
    logger.info(
        "event=probe_log_finished node_id=%s collector_id=%s minutes=%s status=%s groups=%s",
        safe_log_value(node.id),
        safe_log_value(collector.id),
        minutes,
        payload.get("status"),
        group_count,
    )
    return payload


def mask_probe_log_message(message):
    if not isinstance(message, str):
        return ""
    masked = sanitize_sensitive_data(message)
    if not isinstance(masked, str):
        return ""
    masked = _URL_USERINFO_RE.sub(r"\1***@", masked)
    return _ASSIGNMENT_RE.sub(r"\1\2***", masked)


def _build_probe_log_payload(node, collector, minutes):
    if collector.name not in PROBE_LOG_COLLECTORS:
        return {"status": "unsupported"}, 0
    if _node_offline(node, timezone.now()):
        return {"status": "offline"}, 0
    if not NodeService._nats_executor_online(node.status):
        return {"status": "executor_stopped"}, 0

    config_ids = _configuration_ids(node, collector.id)
    if not config_ids:
        return {"status": "not_configured"}, 0
    if len(config_ids) > PROBE_LOG_MAX_CONFIGS:
        return {"status": "read_failed"}, 0

    try:
        raw = Executor(node.id).read_probe_log(
            collector=collector.name,
            configuration_ids=config_ids,
            minutes=minutes,
            timeout=PROBE_LOG_TIMEOUT_SECONDS,
        )
        return _interpret_probe_log(raw)
    except Exception as exc:
        status, stage = _exception_status(exc)
        _log_probe_log_failure(node.id, stage, exc)
        return {"status": status}, 0


def _configuration_ids(node, collector_id):
    return list(CollectorConfiguration.objects.filter(nodes=node, collector_id=collector_id).order_by("id").values_list("id", flat=True).distinct())


def _node_offline(node, now):
    updated_at = node.updated_at
    if updated_at is None:
        return True
    if timezone.is_naive(updated_at):
        updated_at = timezone.make_aware(updated_at, dt_timezone.utc)
    return int(now.timestamp()) - int(updated_at.timestamp()) >= PROBE_LOG_OFFLINE_SECONDS


def _exception_status(exc):
    if isinstance(exc, NoRespondersError):
        return "executor_no_response", "executor_request"
    if isinstance(exc, RpcTimeoutError):
        return "timeout", "executor_request"
    return "read_failed", "read_probe_log"


def _log_probe_log_failure(node_id, failed_stage, exc):
    logger.error(
        "event=probe_log_failed node_id=%s failed_stage=%s error_type=%s",
        safe_log_value(node_id),
        failed_stage,
        type(exc).__name__,
        exc_info=safe_exception_info(exc),
    )


def _interpret_probe_log(raw):
    if not isinstance(raw, dict):
        raise ValueError("unparsed_probe_log")
    if raw.get("success") is not True:
        code = raw.get("code")
        if code in {"no_file", "read_failed"}:
            return {"status": code}, 0
        if isinstance(code, str) and code:
            return {"status": "read_failed"}, 0
        raise ValueError("unparsed_probe_log")

    result = raw.get("result")
    if not isinstance(result, dict):
        raise ValueError("unparsed_probe_log")
    read_at = _required_time(result.get("read_at"))
    window_start = _required_time(result.get("window_start"))
    covered_from = _required_time(result.get("covered_from"))
    truncated = result.get("truncated")
    groups = result.get("groups")
    if type(truncated) is not bool or not isinstance(groups, list):
        raise ValueError("unparsed_probe_log")

    accepted = []
    for item in groups:
        cleaned = _accept_group(item)
        if cleaned is not None:
            accepted.append(cleaned)
    truncated = truncated or len(accepted) > PROBE_LOG_MAX_GROUPS
    accepted = accepted[:PROBE_LOG_MAX_GROUPS]
    return {
        "status": "ready",
        "read_at": read_at,
        "window_start": window_start,
        "covered_from": covered_from,
        "truncated": truncated,
        "groups": accepted,
    }, len(accepted)


def _required_time(value):
    if _parse_rfc3339(value) is None:
        raise ValueError("unparsed_probe_log")
    return value


def _accept_group(item):
    if not isinstance(item, dict):
        return None
    level = item.get("level")
    plugin = item.get("plugin")
    message = item.get("message")
    count = item.get("count")
    if level not in {"E", "W"} or not isinstance(plugin, str) or len(plugin) > PROBE_LOG_MAX_PLUGIN_CHARS:
        return None
    if type(count) is not int or count <= 0:
        return None
    if _parse_rfc3339(item.get("first_at")) is None or _parse_rfc3339(item.get("last_at")) is None:
        return None
    if not isinstance(message, str):
        return None
    masked = mask_probe_log_message(message)
    if len(masked.encode("utf-8")) > PROBE_LOG_MAX_MESSAGE_BYTES:
        return None
    return {
        "level": level,
        "plugin": plugin,
        "message": masked,
        "count": count,
        "first_at": item["first_at"],
        "last_at": item["last_at"],
    }


def _parse_rfc3339(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed
