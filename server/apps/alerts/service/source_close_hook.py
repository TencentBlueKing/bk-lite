"""告警中心人工关闭后回写关闭监控 / 日志领域告警。

告警中心关的是中心副本；这里额外发一次内部关闭请求，结束已对应上的
WeOpsX 监控 / 日志领域告警当前的生命周期。检测继续，条件仍命中可再开。

失败不回滚中心关单：中心状态已提交，这里只记录失败日志。
"""

from apps.alerts.service.source_targets import collect_source_targets_for_alerts
from apps.core.logger import alert_logger as logger
from apps.core.logger import safe_exception_info

SOURCE_CLOSE_REASON = "alert_center_manual_close"
# 单次 RPC 的 ID 上限，与源侧 handler 的批量上限一致。
RPC_ID_CHUNK_SIZE = 100


def _chunk(items, chunk_size):
    for index in range(0, len(items), chunk_size):
        yield items[index : index + chunk_size]


def close_source_alerts(alert_id: str, operator: str = "") -> dict:
    """回写关闭告警中心告警对应的监控 / 日志领域告警。

    :param alert_id: 告警中心告警 ID
    :param operator: 告警中心关单人
    :return: 统计结果；源侧失败不抛出，只记录失败日志
    """
    targets = collect_source_targets_for_alerts([alert_id])
    monitor_ids = targets["monitor_ids"]
    log_ids = targets["log_ids"]

    summary = {"monitor_count": len(monitor_ids), "log_count": len(log_ids)}
    if not monitor_ids and not log_ids:
        logger.info(
            "event=alert_center_source_close_skipped alert_id=%s reason=no_source_target",
            alert_id,
        )
        return summary

    from apps.rpc.log import Log
    from apps.rpc.monitor import Monitor

    for source, alert_ids, client_type in (
        ("monitor", monitor_ids, Monitor),
        ("log", log_ids, Log),
    ):
        if not alert_ids:
            continue
        client = client_type()
        for chunk in _chunk(alert_ids, RPC_ID_CHUNK_SIZE):
            try:
                result = client.close_alerts_from_alert_center(chunk, operator=operator, reason=SOURCE_CLOSE_REASON)
            except Exception as exc:
                logger.error(
                    "event=alert_center_source_close_failed alert_id=%s source=%s failed_stage=close error_type=%s",
                    alert_id,
                    source,
                    type(exc).__name__,
                    exc_info=safe_exception_info(exc),
                )
            else:
                if not isinstance(result, dict) or result.get("result") is not True:
                    logger.warning(
                        "event=alert_center_source_close_failed alert_id=%s source=%s failed_stage=close error_type=rpc_result",
                        alert_id,
                        source,
                    )

    logger.info(
        "event=alert_center_source_close alert_id=%s monitor_count=%s log_count=%s operator=%s",
        alert_id,
        summary["monitor_count"],
        summary["log_count"],
        operator,
    )
    return summary
