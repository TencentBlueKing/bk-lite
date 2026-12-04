"""告警中心回写关闭的目标收集。

从告警中心告警已关联的事件里，找出 WeOpsX 监控 / 日志领域告警的主键。
只认创建事件、只认这两个推送源；外部事件 ID 是源侧领域告警主键的字符串形式。

监控告警主键是整数，日志告警主键是 uuid 字符串，这里按来源各自保留原样，
由源侧自行按自己的主键类型解析。
"""

from django.core.signing import BadSignature, Signer

from apps.alerts.constants.constants import AlertsSourceTypes, EventAction
from apps.alerts.models.models import Event

MONITOR_PUSH_SOURCE_ID = "lite-monitor"
LOG_PUSH_SOURCE_ID = "lite-log"

SOURCE_PUSH_SOURCE_IDS = (MONITOR_PUSH_SOURCE_ID, LOG_PUSH_SOURCE_ID)


def _normalize_source_id(value):
    """外部事件 ID 是源侧主键的字符串形式；空值丢弃。"""
    text = str(value or "").strip()
    return text or None


def collect_source_targets_for_alerts(alert_ids) -> dict:
    """收集一批告警中心告警对应的监控 / 日志领域告警 ID。

    :param alert_ids: 告警中心告警 ID 列表
    :return: {"monitor_ids": [...], "log_ids": [...]}，同一来源内去重且顺序稳定
    """
    normalized_ids = [str(alert_id) for alert_id in (alert_ids or []) if str(alert_id or "").strip()]
    if not normalized_ids:
        return {"monitor_ids": [], "log_ids": []}

    events = (
        Event.objects.filter(
            alert__alert_id__in=normalized_ids,
            push_source_id__in=SOURCE_PUSH_SOURCE_IDS,
            action=EventAction.CREATED,
            source__source_type=AlertsSourceTypes.NATS,
        )
        .exclude(external_id__isnull=True)
        .exclude(external_id="")
        .order_by("pk")
        .values_list("push_source_id", "external_id", "event_id", "team", "raw_data")
    )

    monitor_ids = []
    log_ids = []
    seen_monitor = set()
    seen_log = set()
    signer = Signer(salt="alerts.source-close")
    for push_source_id, external_id, event_id, team, raw_data in events.iterator():
        marker = raw_data.get("_verified_source_close_pusher") if isinstance(raw_data, dict) else None
        if not isinstance(marker, str):
            continue
        try:
            if signer.unsign_object(marker) != [event_id, push_source_id, external_id, team]:
                continue
        except (BadSignature, ValueError):
            continue
        source_id = _normalize_source_id(external_id)
        if source_id is None:
            continue
        if push_source_id == MONITOR_PUSH_SOURCE_ID:
            if not source_id.isascii() or not source_id.isdecimal() or len(source_id) > 19 or int(source_id) >= 2**63:
                continue
            source_id = str(int(source_id))
            if source_id == "0":
                continue
            if source_id in seen_monitor:
                continue
            seen_monitor.add(source_id)
            monitor_ids.append(source_id)
        else:
            if len(source_id) > 50:
                continue
            if source_id in seen_log:
                continue
            seen_log.add(source_id)
            log_ids.append(source_id)

    return {"monitor_ids": monitor_ids, "log_ids": log_ids}


def collect_source_targets(alert) -> dict:
    """收集单个告警中心告警对应的监控 / 日志领域告警 ID。"""
    alert_id = getattr(alert, "alert_id", None)
    if not alert_id:
        return {"monitor_ids": [], "log_ids": []}
    return collect_source_targets_for_alerts([alert_id])
