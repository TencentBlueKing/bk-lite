from datetime import datetime, timezone

from django.db import transaction

from apps.core.logger import monitor_logger as logger
from apps.monitor.models import MonitorAlert, MonitorEvent, PolicyInstanceBaseline
from apps.monitor.services.alert_lifecycle_events import record_lifecycle_events

MAX_ALERT_IDS = 100


def _invalid_alert_ids(alert_ids):
    return not isinstance(alert_ids, list) or not alert_ids or len(alert_ids) > MAX_ALERT_IDS


def _coerce_alert_ids(alert_ids):
    ids = []
    for raw in alert_ids:
        try:
            ids.append(int(raw))
        except (TypeError, ValueError):
            continue
    return ids


def query_active_alert_ids(alert_ids):
    if _invalid_alert_ids(alert_ids):
        return {"result": False, "message": "invalid"}
    ids = _coerce_alert_ids(alert_ids)
    active_ids = list(
        MonitorAlert.objects.filter(id__in=ids, status="new").order_by("id").values_list("id", flat=True)
    )
    return {"result": True, "message": "", "data": {"active_ids": active_ids}}


def close_alerts_from_alert_center(alert_ids, operator, reason):
    if _invalid_alert_ids(alert_ids):
        return {"result": False, "message": "invalid"}
    requested = _coerce_alert_ids(alert_ids)
    now = datetime.now(timezone.utc)
    with transaction.atomic():
        locked_alerts = list(
            MonitorAlert.objects.select_for_update().filter(id__in=requested, status="new").order_by("id")
        )
        if locked_alerts:
            operation_log = {
                "action": "closed",
                "reason": reason,
                "operator": operator,
                "time": now.isoformat(),
            }
            for alert in locked_alerts:
                alert.status = "closed"
                alert.end_event_time = now
                alert.operator = operator
                alert.operation_logs = (alert.operation_logs or []) + [operation_log]
                alert.alert_center_notified = True
            MonitorAlert.objects.bulk_update(
                locked_alerts,
                fields=["status", "end_event_time", "operator", "operation_logs", "alert_center_notified"],
            )
            record_lifecycle_events(
                locked_alerts,
                MonitorEvent.Action.CLOSED,
                event_time=now,
                operator=operator,
                reason=reason,
            )
            for alert in locked_alerts:
                if alert.alert_type == "no_data" and alert.metric_instance_id:
                    PolicyInstanceBaseline.objects.filter(
                        policy_id=alert.policy_id,
                        metric_instance_id=alert.metric_instance_id,
                    ).delete()
        closed_ids = {alert.id for alert in locked_alerts}
        skipped_ids = [alert_id for alert_id in dict.fromkeys(requested) if alert_id not in closed_ids]
        logger.info(
            "event=alert_center_writeback_closed closed_count=%s skipped_count=%s",
            len(locked_alerts),
            len(skipped_ids),
        )
        return {"result": True, "closed_count": len(locked_alerts), "skipped_ids": skipped_ids}
