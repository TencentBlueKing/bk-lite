"""告警中心回写关闭：日志侧的系统关闭与活跃查询。

告警中心人工关闭中心副本后，通过 NATS RPC 让日志侧结束对应的领域告警。
等价于策略删除这类系统关闭：不校验领域处理人，不回推告警中心。
"""

from datetime import datetime, timezone

from django.db import transaction

from apps.core.logger import log_logger as logger
from apps.log.constants.alert_policy import AlertConstants
from apps.log.models.policy import Alert
from apps.log.services.alert_handlers import record_closed_events

MAX_ALERT_IDS = 100
SOURCE_CLOSE_REASON = "alert_center_manual_close"


def _normalize_alert_ids(alert_ids):
    """校验并归一领域告警 ID；非法或超限返回 None。

    日志告警主键是 uuid 字符串；线上传输的是字符串，这里原样保留。
    """
    if not isinstance(alert_ids, list) or not alert_ids:
        return None
    if len(alert_ids) > MAX_ALERT_IDS:
        return None
    normalized = []
    for raw in alert_ids:
        if isinstance(raw, bool):
            return None
        text = str(raw or "").strip()
        if not text:
            return None
        normalized.append(text)
    return normalized


def query_active_alert_ids(alert_ids) -> list:
    """返回仍为活跃的领域告警 ID。已关闭 / 已恢复 / 不存在都不算活跃。"""
    normalized = _normalize_alert_ids(alert_ids)
    if normalized is None:
        return []
    return list(Alert.objects.filter(id__in=normalized, status=AlertConstants.STATUS_NEW).order_by("created_at").values_list("id", flat=True))


def close_alerts_from_alert_center(alert_ids, operator="", reason=SOURCE_CLOSE_REASON) -> dict:
    """系统关闭仍为活跃的领域告警。

    不校验领域处理人，不向告警中心回推 closed。已关闭或不存在视为跳过。
    """
    normalized = _normalize_alert_ids(alert_ids)
    if normalized is None:
        return {"result": False, "message": "invalid alert ids", "data": {"closed_count": 0, "closed_ids": []}}

    closed_at = datetime.now(timezone.utc)
    with transaction.atomic():
        locked_alerts = list(Alert.objects.select_for_update().filter(id__in=normalized, status=AlertConstants.STATUS_NEW).order_by("created_at"))
        if not locked_alerts:
            return {"result": True, "message": "", "data": {"closed_count": 0, "closed_ids": []}}

        changed = Alert.objects.filter(
            id__in=[alert.id for alert in locked_alerts],
            status=AlertConstants.STATUS_NEW,
        ).update(
            status=AlertConstants.STATUS_CLOSED,
            operator=operator or "",
            end_event_time=closed_at,
            notice=True,
        )
        if not changed:
            return {"result": True, "message": "", "data": {"closed_count": 0, "closed_ids": []}}

        record_closed_events(
            locked_alerts,
            operator=operator,
            event_time=closed_at,
            reason=SOURCE_CLOSE_REASON,
        )

    closed_ids = [alert.id for alert in locked_alerts]
    logger.info(
        "event=alert_center_source_close log_alerts=%s closed_count=%s operator=%s",
        len(normalized),
        len(closed_ids),
        operator,
    )
    return {"result": True, "message": "", "data": {"closed_count": len(closed_ids), "closed_ids": closed_ids}}
