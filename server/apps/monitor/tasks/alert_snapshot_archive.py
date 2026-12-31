"""已结束告警的快照归档：事务外上传，短事务切换路径并删除已归档 PG 点。"""

import time
from datetime import timedelta

from celery import shared_task
from celery_singleton import Singleton
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from minio.error import S3Error

from apps.core.logger import celery_logger as logger
from apps.core.logger import safe_exception_info
from apps.monitor.models import MonitorAlertMetricSnapshot, MonitorAlertSnapshotPoint
from apps.monitor.services.alert_snapshots import _merge_snapshots

ARCHIVE_BATCH_SIZE = 100
ARCHIVE_TIME_LIMIT_SECONDS = 240
ARCHIVE_END_DELAY = timedelta(minutes=5)
ARCHIVE_MAX_CONSECUTIVE_FAILURES = 5
ARCHIVE_OK = "ok"
ARCHIVE_SKIP = "skip"
ARCHIVE_STORAGE = "storage"


class AlertSnapshotArchiveSingleton(Singleton):
    lock_expiry = 10 * 60


@shared_task(base=AlertSnapshotArchiveSingleton)
def archive_ended_alert_snapshots():
    started = time.monotonic()
    archived = 0
    failed = 0
    consecutive_failures = 0
    unfinished = False
    last_id = 0
    cutoff = timezone.now() - ARCHIVE_END_DELAY

    while True:
        if time.monotonic() - started >= ARCHIVE_TIME_LIMIT_SECONDS:
            unfinished = True
            break
        header_ids = list(_ended_snapshot_candidates(cutoff).filter(id__gt=last_id).values_list("id", flat=True)[:ARCHIVE_BATCH_SIZE])
        if not header_ids:
            break
        for header_id in header_ids:
            last_id = header_id
            if time.monotonic() - started >= ARCHIVE_TIME_LIMIT_SECONDS:
                unfinished = True
                break
            outcome = archive_ended_alert_snapshot(header_id)
            if outcome == ARCHIVE_OK:
                archived += 1
                consecutive_failures = 0
            elif outcome == ARCHIVE_STORAGE:
                failed += 1
                consecutive_failures += 1
                if consecutive_failures >= ARCHIVE_MAX_CONSECUTIVE_FAILURES:
                    unfinished = True
                    break
            else:
                failed += 1
        else:
            if len(header_ids) < ARCHIVE_BATCH_SIZE:
                break
            continue
        break

    logger.info(
        "event=alert_snapshot_archive_finished archived=%s failed=%s unfinished=%s",
        archived,
        failed,
        unfinished,
    )
    return {"archived": archived, "failed": failed, "unfinished": unfinished}


def archive_ended_alert_snapshot(header_id):
    header = MonitorAlertMetricSnapshot.objects.filter(pk=header_id).values("id", "alert_id", "snapshots", "last_point_time").first()
    if header is None or header["last_point_time"] is None:
        return ARCHIVE_OK

    points = list(MonitorAlertSnapshotPoint.objects.filter(alert_id=header["alert_id"]).order_by("snapshot_time", "id").values("id", "data"))
    if not points:
        MonitorAlertMetricSnapshot.objects.filter(pk=header_id, last_point_time=header["last_point_time"]).update(
            last_point_time=None,
            last_point_level="",
        )
        return ARCHIVE_OK

    old_path = header["snapshots"] or ""
    archived, outcome = _load_existing_archive(header_id, header["alert_id"], old_path)
    if outcome != ARCHIVE_OK:
        return outcome

    merged = _merge_snapshots([row["data"] for row in points if isinstance(row["data"], dict)], archived)
    field = MonitorAlertMetricSnapshot._meta.get_field("snapshots")
    dummy = MonitorAlertMetricSnapshot(pk=header_id, alert_id=header["alert_id"])
    try:
        new_path = field._upload_to_s3(dummy, merged)
    except Exception as exc:
        # S3JSONField 上传失败已经带 traceback 记过 ERROR，这里只记本条归档终态。
        logger.warning(
            "event=alert_snapshot_archive_failed alert_id=%s snapshot_id=%s failed_stage=snapshot_upload error_type=%s",
            header["alert_id"],
            header_id,
            type(exc).__name__,
        )
        return ARCHIVE_STORAGE

    point_ids = [row["id"] for row in points]
    try:
        committed = _commit_archive(header_id, old_path, new_path, point_ids)
    except Exception as exc:
        _delete_snapshot_object(new_path)
        logger.error(
            "event=alert_snapshot_archive_failed alert_id=%s snapshot_id=%s failed_stage=snapshot_commit error_type=%s",
            header["alert_id"],
            header_id,
            type(exc).__name__,
            exc_info=safe_exception_info(exc),
        )
        return ARCHIVE_SKIP

    if not committed:
        _delete_snapshot_object(new_path)
        return ARCHIVE_SKIP

    if old_path and old_path != new_path:
        _delete_snapshot_object(old_path)
    logger.debug(
        "event=alert_snapshot_archived alert_id=%s snapshot_id=%s point_count=%s",
        header["alert_id"],
        header_id,
        len(point_ids),
    )
    return ARCHIVE_OK


def _ended_snapshot_candidates(cutoff):
    return (
        MonitorAlertMetricSnapshot.objects.filter(last_point_time__isnull=False)
        .exclude(alert__status="new")
        .filter(Q(alert__end_event_time__lt=cutoff) | Q(alert__end_event_time__isnull=True))
        .order_by("id")
    )


def _load_existing_archive(header_id, alert_id, old_path):
    if not old_path:
        return [], ARCHIVE_OK
    field = MonitorAlertMetricSnapshot._meta.get_field("snapshots")
    loaded = field._load_from_s3(old_path)
    if isinstance(loaded, list):
        return loaded, ARCHIVE_OK
    try:
        _stat_snapshot_object(old_path)
    except S3Error as exc:
        if exc.code == "NoSuchKey":
            logger.warning(
                "event=alert_snapshot_archive_missing_object alert_id=%s snapshot_id=%s failed_stage=snapshot_stat error_type=NoSuchKey",
                alert_id,
                header_id,
            )
            return [], ARCHIVE_OK
        logger.warning(
            "event=alert_snapshot_archive_retry alert_id=%s snapshot_id=%s failed_stage=snapshot_stat error_type=%s",
            alert_id,
            header_id,
            exc.code,
        )
        return [], ARCHIVE_STORAGE
    except Exception as exc:
        logger.warning(
            "event=alert_snapshot_archive_retry alert_id=%s snapshot_id=%s failed_stage=snapshot_stat error_type=%s",
            alert_id,
            header_id,
            type(exc).__name__,
        )
        return [], ARCHIVE_STORAGE
    logger.warning(
        "event=alert_snapshot_archive_skip alert_id=%s snapshot_id=%s failed_stage=snapshot_load error_type=content_unreadable",
        alert_id,
        header_id,
    )
    return [], ARCHIVE_SKIP


def _commit_archive(header_id, old_path, new_path, point_ids):
    with transaction.atomic():
        locked = MonitorAlertMetricSnapshot.objects.select_for_update().filter(pk=header_id).values("id", "alert_id", "snapshots").first()
        if locked is None:
            return False
        current_path = locked["snapshots"] or ""
        if current_path != (old_path or ""):
            return False
        MonitorAlertMetricSnapshot.objects.filter(pk=header_id).update(snapshots=new_path)
        MonitorAlertSnapshotPoint.objects.filter(id__in=point_ids).delete()
        remaining = (
            MonitorAlertSnapshotPoint.objects.filter(alert_id=locked["alert_id"])
            .order_by("-snapshot_time", "-id")
            .values("snapshot_time", "data")
            .first()
        )
        if remaining is None:
            MonitorAlertMetricSnapshot.objects.filter(pk=header_id).update(last_point_time=None, last_point_level="")
        else:
            remaining_level = ""
            if isinstance(remaining["data"], dict):
                remaining_level = remaining["data"].get("level") or ""
            MonitorAlertMetricSnapshot.objects.filter(pk=header_id).update(
                last_point_time=remaining["snapshot_time"],
                last_point_level=remaining_level,
            )
    return True


def _stat_snapshot_object(path):
    field = MonitorAlertMetricSnapshot._meta.get_field("snapshots")
    storage = field.storage
    return storage.client.stat_object(storage.bucket, object_name=path)


def _delete_snapshot_object(path):
    if not path:
        return
    field = MonitorAlertMetricSnapshot._meta.get_field("snapshots")
    try:
        field.storage.delete(path)
    except Exception as exc:
        logger.error(
            "event=alert_snapshot_object_delete_failed failed_stage=snapshot_delete error_type=%s path=%s",
            type(exc).__name__,
            path,
            exc_info=safe_exception_info(exc),
        )
