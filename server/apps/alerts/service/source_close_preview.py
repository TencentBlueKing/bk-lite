"""告警中心关闭前预览：所选告警是否关联 WeOpsX 监控 / 日志领域告警。

只做本地事件关联判断，不查询源侧是否仍活跃，也不关单。
关单弹窗据此决定是否展示「一起关闭 / 只关闭告警 / 取消」。
"""

from apps.alerts.service.source_targets import collect_source_targets_for_alerts


def preview_source_close(alert_ids) -> dict:
    """返回各中心是否关联领域告警。

    :param alert_ids: 告警中心告警 ID 列表
    :return: {"monitor_involved": bool, "log_involved": bool}
    """
    targets = collect_source_targets_for_alerts(alert_ids)
    return {
        "monitor_involved": bool(targets["monitor_ids"]),
        "log_involved": bool(targets["log_ids"]),
    }
