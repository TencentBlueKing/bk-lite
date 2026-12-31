"""Header 声明需要回查任务目标时，经 NATS 取回与 Server get_hosts 相同的列表。"""

from __future__ import annotations

import json
import os
from typing import Any

from core.logger import logger, safe_log_value

ALLOWED_HOST_FIELDS = frozenset({"hosts", "hostname", "host"})
QUERY_FLAG_VALUES = frozenset({"1", "true"})


class TaskHostsLookupError(Exception):
    """任务目标回查失败。调用方应拒绝本次请求。"""


def needs_query_task_hosts(params: dict[str, Any] | None) -> bool:
    if not isinstance(params, dict):
        return False
    return str(params.get("query_task_hosts") or "").strip().lower() in QUERY_FLAG_VALUES


async def resolve_query_task_hosts(params: dict[str, Any]) -> dict[str, Any]:
    resolved = dict(params)
    if not needs_query_task_hosts(resolved):
        return resolved

    collect_task_id = str(resolved.get("collect_task_id") or "").strip()
    if not collect_task_id:
        logger.warning(
            "event=collect_task_hosts_lookup_failed collect_task_id=%s failed_stage=validate error_type=%s",
            "",
            "missing_collect_task_id",
        )
        raise TaskHostsLookupError("missing_collect_task_id")

    from core.infra.nats_utils import nats_request

    namespace = os.getenv("NATS_NAMESPACE", "bklite")
    payload = json.dumps({"args": [{"collect_task_id": collect_task_id}], "kwargs": {}}).encode()
    try:
        response = await nats_request(f"{namespace}.cmdb_get_collect_task_hosts", payload=payload, timeout=15)
    except Exception as error:
        logger.warning(
            "event=collect_task_hosts_lookup_failed collect_task_id=%s failed_stage=nats_lookup error_type=%s",
            safe_log_value(collect_task_id),
            type(error).__name__,
        )
        raise TaskHostsLookupError("nats_lookup_failed") from error

    if not isinstance(response, dict) or not response.get("success"):
        logger.warning(
            "event=collect_task_hosts_lookup_failed collect_task_id=%s failed_stage=nats_lookup error_type=%s",
            safe_log_value(collect_task_id),
            "unsuccessful_reply",
        )
        raise TaskHostsLookupError("nats_lookup_failed")

    result = response.get("result") or {}
    host_field = str(result.get("host_field") or "").strip()
    hosts = result.get("hosts")
    hosts_text = "" if hosts is None else str(hosts)
    if host_field not in ALLOWED_HOST_FIELDS or not hosts_text.strip():
        logger.warning(
            "event=collect_task_hosts_lookup_failed collect_task_id=%s failed_stage=validate_reply error_type=%s",
            safe_log_value(collect_task_id),
            "invalid_hosts_payload",
        )
        raise TaskHostsLookupError("invalid_hosts_payload")

    resolved[host_field] = hosts_text
    resolved.pop("query_task_hosts", None)
    return resolved
