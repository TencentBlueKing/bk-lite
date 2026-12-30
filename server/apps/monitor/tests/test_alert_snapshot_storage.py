"""活跃期 PG 快照、读取合并与结束后归档。"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.monitor.models import MonitorAlert, MonitorAlertMetricSnapshot
from apps.monitor.services.alert_snapshots import load_alert_snapshots
from apps.monitor.tasks.alert_snapshot_archive import archive_ended_alert_snapshot, archive_ended_alert_snapshots
from apps.monitor.tasks.services.policy_scan.snapshot_recorder import SnapshotRecorder

pytestmark = pytest.mark.django_db

START = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def memory_s3(mocker):
    store = {}
    uploads = []
    deletes = []
    stats = {}

    def upload(self, instance, json_data, *args, **kwargs):
        path = f"mem/{len(uploads) + 1}.json.gz"
        store[path] = json_data
        uploads.append(path)
        return path

    def load(self, file_path, *args, **kwargs):
        if file_path not in store:
            return None
        return store[file_path]

    def delete(self, path, *args, **kwargs):
        deletes.append(path)
        store.pop(path, None)

    def stat_object(bucket, object_name=None, **kwargs):
        path = object_name or kwargs.get("object_name")
        if path in stats:
            raise stats[path]
        if path not in store:
            from minio.error import S3Error

            raise S3Error("NoSuchKey", "missing", path, "req", "host", None, bucket_name="bucket", object_name=path)
        return SimpleNamespace(object_name=path)

    mocker.patch("apps.core.fields.s3_json_field.S3JSONField._upload_to_s3", upload)
    mocker.patch("apps.core.fields.s3_json_field.S3JSONField._load_from_s3", load)
    mocker.patch("apps.core.fields.s3_json_field.MinioBackend.delete", delete)
    mocker.patch(
        "apps.monitor.tasks.alert_snapshot_archive._stat_snapshot_object",
        side_effect=lambda path: stat_object("bucket", object_name=path),
    )
    return SimpleNamespace(store=store, uploads=uploads, deletes=deletes, stats=stats)


def _policy(**kwargs):
    base = dict(
        id=1,
        group_by=["instance_id"],
        algorithm="max",
        period={"type": "min", "value": 5},
        last_run_time=START,
        query_condition={},
        compare_mode="",
    )
    base.update(kwargs)
    return SimpleNamespace(**base)


def _mq():
    return SimpleNamespace(
        query_policy_window_metrics=lambda *args, **kwargs: {"data": {"result": []}},
        get_result_group_by=lambda: ["instance_id"],
        query_overlay_last_values=lambda: ({}, {}),
        get_effective_calculation_unit=lambda: "",
    )


def _alert(**kwargs):
    defaults = dict(
        policy_id=1,
        monitor_instance_id="h1",
        metric_instance_id="('h1',)",
        alert_type="alert",
        status="new",
        start_event_time=START,
    )
    defaults.update(kwargs)
    return MonitorAlert.objects.create(**defaults)


def _info(metric_id="('h1',)", level="critical"):
    return [{"metric_instance_id": metric_id, "raw_data": {"values": [[1, "75"]]}, "level": level}]


class TestActiveScanWritesPostgresOnly:
    def test_scan_does_not_upload_or_read_minio(self, memory_s3, mocker):
        alert = _alert()
        load = mocker.patch("apps.core.fields.s3_json_field.S3JSONField._load_from_s3", side_effect=AssertionError("scan read minio"))
        rec = SnapshotRecorder(_policy(), {}, [alert], _mq())
        rec.record_snapshots_for_active_alerts(info_events=_info())
        assert memory_s3.uploads == []
        load.assert_not_called()
        header = MonitorAlertMetricSnapshot.objects.get(alert_id=alert.id)
        raw_path = MonitorAlertMetricSnapshot.objects.filter(pk=header.pk).values_list("snapshots", flat=True).get()
        assert raw_path in ("", None)
        assert header.last_point_time == START
        result = load_alert_snapshots(alert.id, policy_id=1)
        assert result.status == "ok"
        assert [item["type"] for item in result.snapshots] == ["info"]

    def test_sql_count_does_not_grow_with_alert_count(self, memory_s3):
        def scan(count):
            alerts = [_alert(monitor_instance_id=f"h{index}", metric_instance_id=f"('h{index}',)") for index in range(count)]
            rec = SnapshotRecorder(_policy(), {}, alerts, _mq())
            events = []
            for alert in alerts:
                events.extend(_info(alert.metric_instance_id))
            with CaptureQueriesContext(connection) as captured:
                rec.record_snapshots_for_active_alerts(info_events=events)
            return len(captured)

        one = scan(1)
        many = scan(200)
        # SQLite 单条 INSERT 变量上限会把 200 行拆成少量批次，次数仍不随告警数线性增长。
        assert many <= one + 4
        assert many < 20

    def test_twenty_four_day_scan_uploads_nothing(self, memory_s3):
        alert = _alert(start_event_time=datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc))
        policy = _policy(last_run_time=alert.start_event_time)
        rec = SnapshotRecorder(policy, {}, [alert], _mq())
        started = alert.start_event_time
        for index in range(24 * 24 * 60):
            policy.last_run_time = started + timedelta(minutes=index)
            rec.record_snapshots_for_active_alerts(info_events=_info())
        result = load_alert_snapshots(alert.id, policy_id=1)
        non_event = [item for item in result.snapshots if item["type"] != "event"]
        expected = 30 + 141 + 23 * 24
        assert abs(len(non_event) - expected) <= 5
        assert memory_s3.uploads == []


class TestLoadAlertSnapshots:
    def test_reads_points_then_header_and_dedupes(self, memory_s3):
        alert = _alert()
        header = MonitorAlertMetricSnapshot.objects.create(
            alert=alert,
            policy_id=1,
            monitor_instance_id="h1",
            snapshots="",
        )
        from apps.monitor.models import MonitorAlertSnapshotPoint

        MonitorAlertSnapshotPoint.objects.create(
            alert=alert,
            point_type="info",
            snapshot_time=START,
            event_id="",
            data={"type": "info", "snapshot_time": START.isoformat(), "raw_data": {"v": 1}, "level": "critical"},
        )
        path = "mem/old.json.gz"
        memory_s3.store[path] = [
            {"type": "info", "snapshot_time": START.isoformat(), "raw_data": {"v": 1}, "level": "critical"},
            {"type": "event", "snapshot_time": (START - timedelta(minutes=5)).isoformat(), "event_id": "e1", "raw_data": {}},
        ]
        MonitorAlertMetricSnapshot.objects.filter(pk=header.pk).update(snapshots=path)
        result = load_alert_snapshots(alert.id, policy_id=1)
        keys = [(item.get("type"), item.get("snapshot_time"), item.get("event_id") or "") for item in result.snapshots]
        assert keys == [
            ("event", (START - timedelta(minutes=5)).isoformat(), "e1"),
            ("info", START.isoformat(), ""),
        ]

    def test_minio_failure_returns_postgres_points(self, memory_s3):
        alert = _alert()
        header = MonitorAlertMetricSnapshot.objects.create(alert=alert, policy_id=1, monitor_instance_id="h1", snapshots="")
        from apps.monitor.models import MonitorAlertSnapshotPoint

        MonitorAlertSnapshotPoint.objects.create(
            alert=alert,
            point_type="info",
            snapshot_time=START,
            event_id="",
            data={"type": "info", "snapshot_time": START.isoformat(), "raw_data": {"v": 2}},
        )
        MonitorAlertMetricSnapshot.objects.filter(pk=header.pk).update(snapshots="mem/missing.json.gz")
        result = load_alert_snapshots(alert.id, policy_id=1)
        assert result.status == "ok"
        assert result.snapshots[0]["raw_data"]["v"] == 2

    def test_minio_failure_without_points_is_unreadable(self, memory_s3):
        alert = _alert()
        header = MonitorAlertMetricSnapshot.objects.create(alert=alert, policy_id=1, monitor_instance_id="h1", snapshots="")
        MonitorAlertMetricSnapshot.objects.filter(pk=header.pk).update(snapshots="mem/missing.json.gz")
        result = load_alert_snapshots(alert.id, policy_id=1)
        assert result.status == "unreadable"
        assert result.snapshots is None

    def test_minio_is_read_only_when_an_archive_exists(self, memory_s3, mocker):
        """活跃和待归档只读 PG，归档后才读 MinIO，且每次查看只读一次。"""
        from apps.core.fields.s3_json_field import S3JSONField
        from apps.monitor.models import MonitorAlertSnapshotPoint

        load = mocker.patch.object(S3JSONField, "_load_from_s3", autospec=True, side_effect=lambda field, path: memory_s3.store.get(path))
        alert = _alert()
        SnapshotRecorder(_policy(), {}, [alert], _mq()).record_snapshots_for_active_alerts(info_events=_info())

        active = load_alert_snapshots(alert.id, policy_id=1)
        MonitorAlert.objects.filter(pk=alert.pk).update(status="recovered", end_event_time=START)
        waiting = load_alert_snapshots(alert.id, policy_id=1)
        assert load.call_count == 0

        archive_ended_alert_snapshot(active.header["id"])
        assert not MonitorAlertSnapshotPoint.objects.filter(alert_id=alert.id).exists()
        load.reset_mock()
        archived = load_alert_snapshots(alert.id, policy_id=1)
        assert load.call_count == 1
        assert len(active.snapshots) == 1
        assert active.snapshots == waiting.snapshots == archived.snapshots

    def test_active_alert_from_before_upgrade_reads_archive_once_and_merges(self, memory_s3, mocker):
        from apps.core.fields.s3_json_field import S3JSONField

        alert = _alert()
        header = MonitorAlertMetricSnapshot.objects.create(alert=alert, policy_id=1, monitor_instance_id="h1", snapshots="")
        memory_s3.store["mem/legacy.json.gz"] = [
            {"type": "event", "event_id": "old", "snapshot_time": (START - timedelta(hours=1)).isoformat(), "raw_data": {}}
        ]
        MonitorAlertMetricSnapshot.objects.filter(pk=header.pk).update(snapshots="mem/legacy.json.gz")
        SnapshotRecorder(_policy(), {}, [alert], _mq()).record_snapshots_for_active_alerts(info_events=_info())

        load = mocker.patch.object(S3JSONField, "_load_from_s3", autospec=True, side_effect=lambda field, path: memory_s3.store.get(path))
        result = load_alert_snapshots(alert.id, policy_id=1)
        assert load.call_count == 1
        assert [item["type"] for item in result.snapshots] == ["event", "info"]


class TestArchiveEndedAlertSnapshots:
    def _ended_alert_with_point(self, memory_s3, old_snapshots=None, old_path=""):
        alert = _alert(status="recovered", end_event_time=START - timedelta(minutes=10))
        header = MonitorAlertMetricSnapshot.objects.create(
            alert=alert,
            policy_id=1,
            monitor_instance_id="h1",
            snapshots="",
            last_point_time=START,
            last_point_level="critical",
        )
        from apps.monitor.models import MonitorAlertSnapshotPoint

        point = MonitorAlertSnapshotPoint.objects.create(
            alert=alert,
            point_type="info",
            snapshot_time=START,
            event_id="",
            data={"type": "info", "snapshot_time": START.isoformat(), "raw_data": {"v": 3}, "level": "critical"},
        )
        if old_path:
            memory_s3.store[old_path] = old_snapshots or []
            MonitorAlertMetricSnapshot.objects.filter(pk=header.pk).update(snapshots=old_path)
        return alert, header, point

    def test_archives_points_and_clears_pg(self, memory_s3):
        alert, header, point = self._ended_alert_with_point(memory_s3)
        archive_ended_alert_snapshot(header.id)
        header.refresh_from_db()
        raw_path = MonitorAlertMetricSnapshot.objects.filter(pk=header.pk).values_list("snapshots", flat=True).get()
        assert raw_path
        assert header.last_point_time is None
        from apps.monitor.models import MonitorAlertSnapshotPoint

        assert not MonitorAlertSnapshotPoint.objects.filter(alert_id=alert.id).exists()
        result = load_alert_snapshots(alert.id, policy_id=1)
        assert result.snapshots[0]["raw_data"]["v"] == 3
        archive_ended_alert_snapshot(header.id)
        assert MonitorAlertMetricSnapshot.objects.filter(pk=header.pk).values_list("snapshots", flat=True).get() == raw_path

    def test_upload_failure_keeps_pg_points(self, memory_s3, mocker):
        alert, header, point = self._ended_alert_with_point(memory_s3)
        mocker.patch(
            "apps.core.fields.s3_json_field.S3JSONField._upload_to_s3",
            side_effect=RuntimeError("minio down"),
        )
        archive_ended_alert_snapshot(header.id)
        from apps.monitor.models import MonitorAlertSnapshotPoint

        assert MonitorAlertSnapshotPoint.objects.filter(pk=point.pk).exists()
        header.refresh_from_db()
        assert header.last_point_time == START

    def test_new_points_during_archive_are_kept(self, memory_s3, mocker):
        alert, header, point = self._ended_alert_with_point(memory_s3)
        from apps.monitor.models import MonitorAlertSnapshotPoint

        original_upload = memory_s3.uploads

        def upload_and_insert(self, instance, json_data, *args, **kwargs):
            path = f"mem/{len(original_upload) + 1}.json.gz"
            memory_s3.store[path] = json_data
            memory_s3.uploads.append(path)
            MonitorAlertSnapshotPoint.objects.create(
                alert=alert,
                point_type="info",
                snapshot_time=START + timedelta(minutes=1),
                event_id="",
                data={"type": "info", "snapshot_time": (START + timedelta(minutes=1)).isoformat(), "raw_data": {"v": 4}},
            )
            MonitorAlertMetricSnapshot.objects.filter(pk=header.pk).update(
                last_point_time=START + timedelta(minutes=1),
                last_point_level="critical",
            )
            return path

        mocker.patch("apps.core.fields.s3_json_field.S3JSONField._upload_to_s3", upload_and_insert)
        archive_ended_alert_snapshot(header.id)
        remaining = list(MonitorAlertSnapshotPoint.objects.filter(alert_id=alert.id))
        assert len(remaining) == 1
        assert remaining[0].data["raw_data"]["v"] == 4
        header.refresh_from_db()
        assert header.last_point_time == START + timedelta(minutes=1)

    def test_merges_legacy_minio_content(self, memory_s3):
        old = [{"type": "event", "event_id": "old", "snapshot_time": (START - timedelta(hours=1)).isoformat(), "raw_data": {}}]
        alert, header, point = self._ended_alert_with_point(memory_s3, old_snapshots=old, old_path="mem/legacy.json.gz")
        archive_ended_alert_snapshot(header.id)
        result = load_alert_snapshots(alert.id, policy_id=1)
        assert [item.get("event_id") or item["type"] for item in result.snapshots] == ["old", "info"]
        assert "mem/legacy.json.gz" in memory_s3.deletes

    def test_missing_legacy_object_archives_pg_points_only(self, memory_s3, caplog):
        import logging

        alert, header, point = self._ended_alert_with_point(memory_s3, old_path="mem/gone.json.gz")
        memory_s3.store.pop("mem/gone.json.gz", None)
        with caplog.at_level(logging.WARNING, logger="celery"):
            archive_ended_alert_snapshot(header.id)
        result = load_alert_snapshots(alert.id, policy_id=1)
        assert result.snapshots[0]["raw_data"]["v"] == 3
        assert any("event=alert_snapshot_archive_missing_object" in record.getMessage() for record in caplog.records)

    def test_transient_storage_error_retries_later(self, memory_s3):
        from minio.error import S3Error

        alert, header, point = self._ended_alert_with_point(memory_s3, old_path="mem/legacy.json.gz")
        memory_s3.store.pop("mem/legacy.json.gz", None)
        memory_s3.stats["mem/legacy.json.gz"] = S3Error(
            "InternalError", "temp", "mem/legacy.json.gz", "req", "host", None, bucket_name="bucket", object_name="mem/legacy.json.gz"
        )
        archive_ended_alert_snapshot(header.id)
        from apps.monitor.models import MonitorAlertSnapshotPoint

        assert MonitorAlertSnapshotPoint.objects.filter(pk=point.pk).exists()
        raw_path = MonitorAlertMetricSnapshot.objects.filter(pk=header.pk).values_list("snapshots", flat=True).get()
        assert raw_path == "mem/legacy.json.gz"

    def test_task_logs_bounded_summary(self, memory_s3, caplog):
        import logging

        self._ended_alert_with_point(memory_s3)
        with caplog.at_level(logging.INFO, logger="celery"):
            archive_ended_alert_snapshots()
        summaries = [record for record in caplog.records if "event=alert_snapshot_archive_finished" in record.getMessage()]
        assert len(summaries) == 1
        assert summaries[0].levelno == logging.INFO
        rendered = summaries[0].getMessage()
        assert "archived=" in rendered
        assert "failed=" in rendered
        assert "raw_data" not in rendered

    def _ended_alert_with_legacy(self, memory_s3, index, payload):
        alert = _alert(
            monitor_instance_id=f"h{index}",
            metric_instance_id=f"('h{index}',)",
            status="recovered",
            end_event_time=START - timedelta(minutes=10),
        )
        header = MonitorAlertMetricSnapshot.objects.create(
            alert=alert,
            policy_id=1,
            monitor_instance_id=f"h{index}",
            snapshots="",
            last_point_time=START,
            last_point_level="critical",
        )
        from apps.monitor.models import MonitorAlertSnapshotPoint

        point = MonitorAlertSnapshotPoint.objects.create(
            alert=alert,
            point_type="info",
            snapshot_time=START,
            event_id="",
            data={"type": "info", "snapshot_time": START.isoformat(), "raw_data": {"v": index}, "level": "critical"},
        )
        path = f"mem/legacy-{index}.json.gz"
        memory_s3.store[path] = payload
        MonitorAlertMetricSnapshot.objects.filter(pk=header.pk).update(snapshots=path)
        return alert, header, point

    def test_corrupt_legacy_objects_do_not_block_later_archives(self, memory_s3):
        from apps.monitor.models import MonitorAlertSnapshotPoint

        corrupt = [self._ended_alert_with_legacy(memory_s3, index, {"broken": True}) for index in range(6)]
        healthy = [self._ended_alert_with_legacy(memory_s3, index, []) for index in range(6, 16)]
        result = archive_ended_alert_snapshots()
        assert result["archived"] == 10
        for alert, header, point in healthy:
            header.refresh_from_db()
            assert header.last_point_time is None
            assert not MonitorAlertSnapshotPoint.objects.filter(pk=point.pk).exists()
            loaded = load_alert_snapshots(alert.id, policy_id=1)
            assert loaded.snapshots[0]["raw_data"]["v"] == int(alert.monitor_instance_id[1:])
        for alert, header, point in corrupt:
            header.refresh_from_db()
            assert header.last_point_time == START
            assert MonitorAlertSnapshotPoint.objects.filter(pk=point.pk).exists()
            raw_path = MonitorAlertMetricSnapshot.objects.filter(pk=header.pk).values_list("snapshots", flat=True).get()
            assert raw_path == f"mem/legacy-{alert.monitor_instance_id[1:]}.json.gz"

    def test_storage_unavailable_stops_the_round_early(self, memory_s3):
        from minio.error import S3Error

        from apps.monitor.models import MonitorAlertSnapshotPoint

        blocked = []
        for index in range(6):
            alert, header, point = self._ended_alert_with_legacy(memory_s3, index, [])
            memory_s3.store.pop(f"mem/legacy-{index}.json.gz", None)
            memory_s3.stats[f"mem/legacy-{index}.json.gz"] = S3Error(
                "InternalError",
                "temp",
                f"mem/legacy-{index}.json.gz",
                "req",
                "host",
                None,
                bucket_name="bucket",
                object_name=f"mem/legacy-{index}.json.gz",
            )
            blocked.append((alert, header, point))
        healthy = self._ended_alert_with_legacy(memory_s3, 6, [])
        result = archive_ended_alert_snapshots()
        assert result["archived"] == 0
        assert result["failed"] == 5
        assert result["unfinished"] is True
        for alert, header, point in blocked:
            assert MonitorAlertSnapshotPoint.objects.filter(pk=point.pk).exists()
        assert MonitorAlertSnapshotPoint.objects.filter(pk=healthy[2].pk).exists()

    def test_archive_lock_expires_after_ten_minutes(self):
        assert archive_ended_alert_snapshots.lock_expiry == 10 * 60

    def test_crash_before_commit_keeps_pg_points_and_deletes_new_object(self, memory_s3, mocker):
        alert, header, point = self._ended_alert_with_point(memory_s3)
        original_update = MonitorAlertMetricSnapshot.objects.filter(pk=header.pk).update

        def boom(*args, **kwargs):
            if "snapshots" in kwargs:
                raise RuntimeError("crash before commit")
            return original_update(*args, **kwargs)

        def update_side_effect(self, **kwargs):
            if self.model is MonitorAlertMetricSnapshot:
                return boom(**kwargs)
            return original_update(**kwargs)

        mocker.patch("django.db.models.query.QuerySet.update", side_effect=update_side_effect)
        archive_ended_alert_snapshot(header.id)
        from apps.monitor.models import MonitorAlertSnapshotPoint

        assert MonitorAlertSnapshotPoint.objects.filter(pk=point.pk).exists()
        header.refresh_from_db()
        assert header.last_point_time == START
        raw_path = MonitorAlertMetricSnapshot.objects.filter(pk=header.pk).values_list("snapshots", flat=True).get()
        assert raw_path in ("", None)
        assert memory_s3.uploads
        assert memory_s3.uploads[-1] in memory_s3.deletes
        assert memory_s3.uploads[-1] not in memory_s3.store


class TestReadArchiveInterleaving:
    def test_read_keeps_points_when_archive_happens_between_point_and_header_reads(self, memory_s3, mocker):
        alert = _alert(status="recovered", end_event_time=START - timedelta(minutes=10))
        header = MonitorAlertMetricSnapshot.objects.create(
            alert=alert,
            policy_id=1,
            monitor_instance_id="h1",
            snapshots="",
            last_point_time=START,
            last_point_level="critical",
        )
        from apps.monitor.models import MonitorAlertSnapshotPoint

        MonitorAlertSnapshotPoint.objects.create(
            alert=alert,
            point_type="info",
            snapshot_time=START,
            event_id="",
            data={"type": "info", "snapshot_time": START.isoformat(), "raw_data": {"v": 9}, "level": "critical"},
        )

        original = load_alert_snapshots.__globals__["_load_header_row"]

        def archive_then_load(alert_id, policy_id=None):
            archive_ended_alert_snapshot(header.id)
            return original(alert_id, policy_id)

        mocker.patch("apps.monitor.services.alert_snapshots._load_header_row", side_effect=archive_then_load)
        result = load_alert_snapshots(alert.id, policy_id=1)
        assert result.status == "ok"
        assert result.snapshots[0]["raw_data"]["v"] == 9
