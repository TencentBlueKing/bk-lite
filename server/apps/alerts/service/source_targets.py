"""从中心告警事件收集源域告警主键，供后续查询/关闭回写。"""

from apps.alerts.constants.constants import EventAction
from apps.alerts.models.models import Event
from apps.core.logger import alert_logger as logger

MONITOR_PUSHER = "lite-monitor"
LOG_PUSHER = "lite-log"

_SOURCE_PUSHERS = (MONITOR_PUSHER, LOG_PUSHER)


def collect_source_targets(alert):
    return collect_source_targets_for_alerts([alert.alert_id])


def collect_source_targets_for_alerts(alert_ids):
    monitor_ids = []
    log_ids = []
    if not alert_ids:
        return {"monitor_ids": monitor_ids, "log_ids": log_ids}

    events = (
        Event.objects.filter(
            alert__alert_id__in=alert_ids,
            push_source_id__in=_SOURCE_PUSHERS,
            action=EventAction.CREATED,
        )
        .exclude(external_id="")
        .exclude(external_id__isnull=True)
        .order_by("id")
        .distinct()
    )

    seen = set()
    for event in events:
        try:
            parsed_id = int(event.external_id)
        except (TypeError, ValueError):
            logger.warning(
                "skip non-integer source external_id event_id=%s push_source_id=%s",
                event.event_id,
                event.push_source_id,
            )
            continue
        key = (event.push_source_id, parsed_id)
        if key in seen:
            continue
        seen.add(key)
        if event.push_source_id == MONITOR_PUSHER:
            monitor_ids.append(parsed_id)
        else:
            log_ids.append(parsed_id)

    return {"monitor_ids": monitor_ids, "log_ids": log_ids}
