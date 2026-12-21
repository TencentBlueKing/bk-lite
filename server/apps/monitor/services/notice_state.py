"""告警通知结果。列表只读汇总，详情才展开渠道；存量空值现算、不回填。"""

from __future__ import annotations

from apps.monitor.models.monitor_policy import MonitorAlert, MonitorAlertCenterDelivery, MonitorPolicy
from apps.system_mgmt.models.channel import Channel

LEGACY_ALERT_CENTER_MAX_ATTEMPTS = 10

NOTICE_ALL_SUCCESS = "all_success"
NOTICE_PARTIAL_FAILED = "partial_failed"
NOTICE_ALL_FAILED = "all_failed"
NOTICE_DISABLED = "disabled"
NOTICE_PENDING = "pending"
NOTICE_FAILURES = (NOTICE_PARTIAL_FAILED, NOTICE_ALL_FAILED)

NEXT_WAIT_RETRY = "等待自动重试"
NEXT_CHECK_CHANNEL = "检查渠道配置和接收人"
NEXT_CHECK_ALERT_CENTER = "检查告警中心渠道配置"
NEXT_WAIT_SEND = "等待发送"


def refresh_notice_states(alert_ids):
    ids = []
    seen = set()
    for alert_id in alert_ids or []:
        # 只重算已落库的整数主键。调用方里的内存替身可能带着字符串 id。
        if isinstance(alert_id, bool) or not isinstance(alert_id, int) or alert_id in seen:
            continue
        seen.add(alert_id)
        ids.append(alert_id)
    if not ids:
        return
    alerts = list(MonitorAlert.objects.filter(id__in=ids))
    if not alerts:
        return
    policies = MonitorPolicy.objects.in_bulk({alert.policy_id for alert in alerts if alert.policy_id})
    deliveries = {alert_id: [] for alert_id in ids}
    for delivery in MonitorAlertCenterDelivery.objects.filter(alert_id__in=ids):
        deliveries.setdefault(delivery.alert_id, []).append(delivery)
    channel_ids = set()
    for alert in alerts:
        channel_ids.update(_channel_ids_from_logs(alert.notice_logs))
        channel_ids.update(delivery.channel_id for delivery in deliveries.get(alert.id, []))
    channels = Channel.objects.in_bulk(list(channel_ids)) if channel_ids else {}
    changed = []
    for alert in alerts:
        result = rollup_notice(
            alert,
            policy=policies.get(alert.policy_id),
            deliveries=deliveries.get(alert.id, []),
            channels_by_id=channels,
        )
        if alert.notice_state != result["state"]:
            alert.notice_state = result["state"]
            changed.append(alert)
    if changed:
        MonitorAlert.objects.bulk_update(changed, ["notice_state"])


def notice_result_for_alert(alert, *, include_channels, policy=None, channels_by_id=None):
    if channels_by_id is None:
        channel_ids = _channel_ids_from_logs(alert.notice_logs)
        channel_ids.update(delivery.channel_id for delivery in alert.alert_center_deliveries.all())
        channels_by_id = Channel.objects.in_bulk(list(channel_ids)) if channel_ids else {}
    result = rollup_notice(
        alert,
        policy=policy,
        deliveries=list(alert.alert_center_deliveries.all()),
        channels_by_id=channels_by_id,
    )
    if not alert.notice_state:
        state = result["state"]
    else:
        state = alert.notice_state
    payload = {
        "state": state,
        "total": result["total"],
        "failed": result["failed"],
        "failed_channels": result["failed_channels"],
    }
    if include_channels:
        payload["channels"] = result["channels"]
    return payload


def rollup_notice(alert, *, policy, deliveries, channels_by_id):
    logs = [entry for entry in (alert.notice_logs or []) if isinstance(entry, dict)]
    last_log = {}
    for entry in logs:
        channel_id = entry.get("channel_id")
        if channel_id in (None, ""):
            continue
        last_log[str(channel_id)] = entry

    latest_delivery = {}
    for delivery in deliveries or []:
        key = str(delivery.channel_id)
        current = latest_delivery.get(key)
        if current is None or delivery.generation >= current.generation:
            latest_delivery[key] = delivery

    rows = []
    consumed = set()
    for key, delivery in latest_delivery.items():
        consumed.add(key)
        rows.append(_delivery_row(delivery, channels_by_id.get(_as_int(key)), last_log.get(key)))

    legacy_alert_center_seen = False
    for key, entry in last_log.items():
        if key in consumed:
            continue
        channel = channels_by_id.get(_as_int(key))
        if _is_alert_center(entry, channel):
            legacy_alert_center_seen = True
            rows.append(_legacy_alert_center_row(alert, entry, channel))
            continue
        rows.append(_log_row(entry, channel))

    if not legacy_alert_center_seen and not latest_delivery and alert.alert_center_notified is False:
        rows.append(_legacy_alert_center_row(alert, None, None))

    state = _aggregate(rows, policy)
    failed_rows = [row for row in rows if row["status"] == "failed"]
    return {
        "state": state,
        "total": len(rows),
        "failed": len(failed_rows),
        "failed_channels": [row["name"] for row in failed_rows],
        "channels": [_public_channel(row) for row in rows],
    }


def _aggregate(rows, policy):
    notice_on = True if policy is None else bool(getattr(policy, "notice", True))
    if not rows:
        return NOTICE_PENDING if notice_on else NOTICE_DISABLED
    statuses = [row["status"] for row in rows]
    failed = sum(status == "failed" for status in statuses)
    success = sum(status == "success" for status in statuses)
    if failed and failed == len(rows):
        return NOTICE_ALL_FAILED
    if failed:
        return NOTICE_PARTIAL_FAILED
    if success == len(rows):
        return NOTICE_ALL_SUCCESS
    return NOTICE_PENDING


def _delivery_row(delivery, channel, log_entry):
    if delivery.status == MonitorAlertCenterDelivery.Status.DELIVERED:
        status = "success"
    elif delivery.status == MonitorAlertCenterDelivery.Status.FAILED or delivery.attempts >= delivery.max_attempts:
        status = "failed"
    elif delivery.attempts > 0:
        status = "retrying"
    else:
        status = "pending"
    name = _channel_name(channel, log_entry, delivery.channel_id)
    message = ""
    if status == "failed":
        message = _public_message(delivery.last_error or (log_entry or {}).get("error"))
    return {
        "channel_id": delivery.channel_id,
        "name": name,
        "type": getattr(channel, "channel_type", "") or "",
        "status": status,
        "retrying": status == "retrying",
        "attempts": delivery.attempts,
        "message": message,
        "next_step": _next_step(status, alert_center=True),
        "is_alert_center": True,
    }


def _legacy_alert_center_row(alert, entry, channel):
    attempts = int(alert.alert_center_retry_count or 0)
    if alert.alert_center_notified:
        status = "success"
    elif attempts >= LEGACY_ALERT_CENTER_MAX_ATTEMPTS:
        status = "failed"
    else:
        status = "retrying"
    message = ""
    if status == "failed":
        message = _public_message((entry or {}).get("error"))
    return {
        "channel_id": (entry or {}).get("channel_id") or getattr(channel, "id", None),
        "name": _channel_name(channel, entry, (entry or {}).get("channel_id")),
        "type": getattr(channel, "channel_type", "") or "nats",
        "status": status,
        "retrying": status == "retrying",
        "attempts": attempts,
        "message": message,
        "next_step": _next_step(status, alert_center=True),
        "is_alert_center": True,
    }


def _log_row(entry, channel):
    status = "success" if entry.get("success") is True else "failed"
    return {
        "channel_id": entry.get("channel_id"),
        "name": _channel_name(channel, entry, entry.get("channel_id")),
        "type": getattr(channel, "channel_type", "") or "",
        "status": status,
        "retrying": False,
        "attempts": 1,
        "message": "" if status == "success" else _public_message(entry.get("error")),
        "next_step": _next_step(status, alert_center=False),
        "is_alert_center": False,
    }


def _public_channel(row):
    return {
        "channel_id": row["channel_id"],
        "name": row["name"],
        "type": row["type"],
        "status": row["status"],
        "retrying": row["retrying"],
        "attempts": row["attempts"],
        "message": row["message"],
        "next_step": row["next_step"],
    }


def _next_step(status, *, alert_center):
    if status == "retrying":
        return NEXT_WAIT_RETRY
    if status == "pending":
        return NEXT_WAIT_SEND
    if status != "failed":
        return ""
    if alert_center:
        return NEXT_CHECK_ALERT_CENTER
    return NEXT_CHECK_CHANNEL


def _channel_name(channel, entry, fallback):
    if channel is not None and getattr(channel, "name", ""):
        return channel.name
    if isinstance(entry, dict) and entry.get("channel_name"):
        return str(entry["channel_name"])
    if fallback in (None, ""):
        return "告警中心"
    return str(fallback)


def _is_alert_center(entry, channel):
    if isinstance(entry, dict) and entry.get("is_alert_center"):
        return True
    return bool(channel and channel.channel_type == "nats" and (channel.config or {}).get("method_name") == "receive_alert_events")


def _channel_ids_from_logs(logs):
    found = set()
    for entry in logs or []:
        if not isinstance(entry, dict):
            continue
        channel_id = _as_int(entry.get("channel_id"))
        if channel_id is not None:
            found.add(channel_id)
    return found


def _as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _public_message(value):
    text = " ".join(str(value or "").split())
    if not text:
        return ""
    lowered = text.lower()
    if any(token in lowered for token in ("password=", "token=", "secret=", "authorization")):
        return "投递失败"
    return text[:180]
