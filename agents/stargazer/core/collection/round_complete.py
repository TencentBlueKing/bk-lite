"""轮次完成标记：全部数据批次 NATS 发布成功后追加一条稳定标签指标。"""

from __future__ import annotations

import time
from typing import Any, Mapping

from core.collection.runtime import CollectionRequest
from core.logger import logger, safe_exception_info, safe_log_value

ROUND_COMPLETE_METRIC = "cmdb_round_complete"
ROUND_COMPLETE_GAUGE = f"{ROUND_COMPLETE_METRIC}_gauge"
SNAPSHOT_CONTRACT_LABEL = "snapshot_contract_version"
SNAPSHOT_CONTRACT_VERSION = "2"
ROUND_COMPLETE_EXTRA_LABELS = frozenset(
    {
        "collection_role",
        "channel_config_version",
        "collect_task_id",
        "round_key",
    }
)


def new_round_ts() -> int:
    return int(time.time())


def build_round_complete_labels(params: Mapping[str, Any]) -> dict[str, Any]:
    """从请求构造完成标记的稳定通道标签。"""
    labels = {
        "collection_role": params.get("collection_role") or "device",
        "channel_config_version": params.get("channel_config_version"),
        "collect_task_id": params.get("collect_task_id"),
        "round_key": params.get("round_key"),
        SNAPSHOT_CONTRACT_LABEL: SNAPSHOT_CONTRACT_VERSION,
    }
    return {key: value for key, value in labels.items() if value not in (None, "")}


def resolve_round_marker_identity(params: Mapping[str, Any]) -> tuple[str, str] | None:
    """返回 (instance_id, model_id)；非 CMDB VictoriaMetrics 对账任务返回 None。"""
    tags = params.get("tags") if isinstance(params.get("tags"), Mapping) else {}
    instance_id = str(tags.get("instance_id") or "").strip()
    if not instance_id:
        collect_task_id = params.get("collect_task_id")
        if collect_task_id not in (None, ""):
            instance_id = f"cmdb_{collect_task_id}"
    if not instance_id.startswith("cmdb_"):
        return None
    if str(params.get("callback_subject") or "").strip():
        # NATS 直推结果链路（如 config_file）不走 VictoriaMetrics 对账。
        return None
    model_id = str(params.get("model_id") or tags.get("config_type") or params.get("plugin_name") or "unknown").strip()
    return instance_id, model_id


def build_round_complete_prometheus(
    *,
    round_ts: int,
    completed_at_ms: int | None = None,
    instance_id: str,
    model_id: str,
    extra_labels: Mapping[str, Any] | None = None,
    include_snapshot_contract: bool = True,
) -> str:
    labels = {
        "instance_id": instance_id,
        "model_id": model_id,
    }
    if include_snapshot_contract:
        labels[SNAPSHOT_CONTRACT_LABEL] = SNAPSHOT_CONTRACT_VERSION
    if extra_labels:
        for key, value in extra_labels.items():
            if key not in ROUND_COMPLETE_EXTRA_LABELS or value in (None, ""):
                continue
            labels[str(key)] = str(value)
    label_str = ",".join(f'{key}="{_escape_label(value)}"' for key, value in labels.items())
    sample_timestamp = f" {int(completed_at_ms)}" if completed_at_ms is not None else ""
    return f"# TYPE {ROUND_COMPLETE_METRIC} gauge\n" f"{ROUND_COMPLETE_METRIC}{{{label_str}}} {int(round_ts)}{sample_timestamp}\n"


def is_complete_round(summary) -> bool:
    """至少一条实际数据发布成功，且所有目标完成时才是完整快照。"""
    return bool(
        summary.total > 0
        and summary.publish_succeeded > 0
        and summary.collection_succeeded == summary.total
        and summary.collection_failed == 0
        and summary.unreachable == 0
        and summary.deferred == 0
        and summary.skipped == 0
        and summary.publish_succeeded + summary.publish_not_applicable == summary.total
        and summary.publish_failed == 0
        and summary.publish_unknown == 0
        and summary.publish_event_failed == 0
        and summary.publish_permanent_failed == 0
    )


def _is_topology_role(params: Mapping[str, Any]) -> bool:
    return str(params.get("collection_role") or "") == "topology"


def _topology_round_complete_skip_reason(summary) -> str | None:
    """拓扑通道按已发布的数据计算。个别目标超时或失败不挡完成标记。"""
    if summary.publish_succeeded <= 0:
        return "no_publishable_metrics"
    if summary.publish_unknown:
        return "delivery_unknown"
    if (
        summary.publish_failed
        or summary.publish_event_failed
        or summary.publish_permanent_failed
        or summary.publish_succeeded + summary.publish_not_applicable != summary.total
    ):
        return "delivery_incomplete"
    return None


def round_complete_skip_reason(request: CollectionRequest, summary) -> str | None:
    """返回完成标记不能发布的稳定原因；None 表示满足发布契约。"""
    if resolve_round_marker_identity(request.params) is None:
        return "not_applicable"
    if _is_topology_role(request.params):
        return _topology_round_complete_skip_reason(summary)
    if (
        summary.total <= 0
        or summary.collection_succeeded != summary.total
        or summary.collection_failed
        or summary.unreachable
        or summary.deferred
        or summary.skipped
    ):
        return "collection_incomplete"
    if summary.publish_unknown:
        return "delivery_unknown"
    if (
        summary.publish_failed
        or summary.publish_event_failed
        or summary.publish_permanent_failed
        or summary.publish_succeeded + summary.publish_not_applicable != summary.total
    ):
        return "delivery_incomplete"
    if summary.publish_succeeded <= 0:
        return "no_publishable_metrics"
    return None


def _escape_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ").replace("\r", " ")


async def publish_round_complete_marker(
    request: CollectionRequest,
    round_ts: int,
    *,
    metrics_publish=None,
    extra_labels: Mapping[str, Any] | None = None,
    completed_at_ms: int | None = None,
    snapshot_complete: bool = True,
) -> bool:
    """发布成功返回 True；不适用或发布失败返回 False（失败不抛，由调用方记日志）。"""
    identity = resolve_round_marker_identity(request.params)
    if identity is None:
        return False
    instance_id, model_id = identity
    marker_labels = build_round_complete_labels(request.params)
    if extra_labels:
        marker_labels.update(extra_labels)
    if snapshot_complete:
        marker_labels[SNAPSHOT_CONTRACT_LABEL] = SNAPSHOT_CONTRACT_VERSION
    else:
        # 部分成功的拓扑轮次只计算已返回的数据，不声明可做破坏性清理的完整快照。
        marker_labels.pop(SNAPSHOT_CONTRACT_LABEL, None)
    payload = build_round_complete_prometheus(
        round_ts=round_ts,
        completed_at_ms=completed_at_ms or int(time.time() * 1000),
        instance_id=instance_id,
        model_id=model_id,
        extra_labels=marker_labels,
        include_snapshot_contract=snapshot_complete,
    )
    params = dict(request.params)
    params.setdefault("tags", {})
    if isinstance(params["tags"], Mapping):
        params["tags"] = dict(params["tags"])
    else:
        params["tags"] = {}
    params["tags"]["instance_id"] = instance_id
    params["tags"].update(marker_labels)
    params["model_id"] = model_id
    # 标记走与任务相同的 metrics subject，便于 VM 按 instance_id 查询。
    if metrics_publish is None:
        from tasks.utils.nats_helper import publish_metrics_to_nats

        metrics_publish = publish_metrics_to_nats
    try:
        await metrics_publish({}, payload, params, request.task_id)
    except Exception as error:  # noqa: BLE001 - 标记失败不得改写已发布数据结果
        logger.error(
            "event=round_complete_marker_failed instance_id=%s model_id=%s round_ts=%s failed_stage=%s error_type=%s",
            safe_log_value(instance_id),
            safe_log_value(model_id),
            round_ts,
            "round_complete_marker_publish",
            type(error).__name__,
            exc_info=safe_exception_info(error),
        )
        return False
    logger.info(
        "event=round_complete_marker_published instance_id=%s model_id=%s round_ts=%s",
        instance_id,
        model_id,
        round_ts,
    )
    return True
