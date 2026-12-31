"""告警快照读取入口：先 PG 点，再快照头和 MinIO，最后去重排序。"""

from collections import namedtuple
from datetime import datetime, timezone

from apps.monitor.models import MonitorAlertMetricSnapshot, MonitorAlertSnapshotPoint

AlertSnapshotLoad = namedtuple("AlertSnapshotLoad", ("status", "snapshots", "header"))


def load_alert_snapshots(alert_id, policy_id=None):
    points = _load_pg_points(alert_id)
    header = _load_header_row(alert_id, policy_id)
    if header is None:
        return AlertSnapshotLoad("missing", None, None)

    archived, unreadable = _load_archived_snapshots(header.get("snapshots") or "")
    if unreadable and not points:
        return AlertSnapshotLoad("unreadable", None, header)

    merged = _merge_snapshots(points, archived or [])
    return AlertSnapshotLoad("ok", merged, header)


def _load_pg_points(alert_id):
    rows = MonitorAlertSnapshotPoint.objects.filter(alert_id=alert_id).order_by("snapshot_time", "id").values_list("data", flat=True)
    return [row for row in rows if isinstance(row, dict)]


def _load_header_row(alert_id, policy_id=None):
    queryset = MonitorAlertMetricSnapshot.objects.filter(alert_id=alert_id)
    if policy_id is not None:
        queryset = queryset.filter(policy_id=policy_id)
    return queryset.values("id", "alert_id", "policy_id", "monitor_instance_id", "snapshots", "last_point_time", "last_point_level").first()


def _load_archived_snapshots(path):
    if not path:
        return [], False
    field = MonitorAlertMetricSnapshot._meta.get_field("snapshots")
    loaded = field._load_from_s3(path)
    if loaded is None or not isinstance(loaded, list):
        return None, True
    return loaded, False


def _merge_snapshots(points, archived):
    merged = []
    seen = set()
    for item in list(points) + list(archived):
        if not isinstance(item, dict):
            continue
        key = (item.get("type"), item.get("snapshot_time"), item.get("event_id") or "")
        if key in seen:
            continue
        seen.add(key)
        merged.append(item)
    merged.sort(key=_snapshot_sort_key)
    return merged


def _snapshot_sort_key(item):
    parsed = _parse_snapshot_time(item.get("snapshot_time"))
    if parsed is None:
        return (1, datetime.min.replace(tzinfo=timezone.utc), item.get("type") or "", item.get("event_id") or "")
    return (0, parsed, item.get("type") or "", item.get("event_id") or "")


def _parse_snapshot_time(value):
    if not value:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed
