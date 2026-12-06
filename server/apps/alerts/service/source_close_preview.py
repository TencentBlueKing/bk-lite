"""告警中心关闭前预览：对应的 WeOpsX 监控 / 日志领域告警是否仍活跃。

只查询状态，不关单。源侧查询失败视为该中心无活跃告警，前端据此不出提示。
"""

from apps.alerts.service.source_targets import collect_source_targets_for_alerts
from apps.core.logger import alert_logger as logger

# 单次 RPC 的 ID 上限，与源侧 handler 的批量上限一致。
RPC_ID_CHUNK_SIZE = 100


def _chunk(items, chunk_size):
    for index in range(0, len(items), chunk_size):
        yield items[index : index + chunk_size]


def _query_active(client, method_name, alert_ids):
    """查询源侧仍活跃的告警 ID；失败时返回空列表。"""
    active = []
    for chunk in _chunk(alert_ids, RPC_ID_CHUNK_SIZE):
        try:
            response = getattr(client, method_name)(list(chunk))
        except Exception as exc:
            logger.warning(
                "event=alert_center_source_preview_failed source=%s failed_stage=query error_type=%s",
                method_name,
                type(exc).__name__,
            )
            return []
        if not isinstance(response, dict) or not response.get("result"):
            logger.warning(
                "event=alert_center_source_preview_failed source=%s failed_stage=query error_type=%s",
                method_name,
                "channel_result",
            )
            return []
        data = response.get("data") or {}
        for item in data.get("active_ids") or []:
            if item not in active:
                active.append(item)
    return active


def preview_source_close(alert_ids) -> dict:
    """返回各中心是否还有活跃领域告警。

    :param alert_ids: 告警中心告警 ID 列表
    :return: {"monitor_active": bool, "log_active": bool, "monitor_involved": bool, "log_involved": bool}
    """
    targets = collect_source_targets_for_alerts(alert_ids)
    monitor_ids = targets["monitor_ids"]
    log_ids = targets["log_ids"]

    monitor_active = False
    log_active = False

    if monitor_ids:
        from apps.rpc.monitor import Monitor

        monitor_active = bool(_query_active(Monitor(), "query_active_alerts_from_alert_center", monitor_ids))

    if log_ids:
        from apps.rpc.log import Log

        log_active = bool(_query_active(Log(), "query_active_alerts_from_alert_center", log_ids))

    return {
        "monitor_active": monitor_active,
        "log_active": log_active,
        "monitor_involved": bool(monitor_ids),
        "log_involved": bool(log_ids),
    }
