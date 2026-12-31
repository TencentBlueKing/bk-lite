"""告警快照降频规则。不断言内部实现，只锁记录/跳过结果。"""

from datetime import datetime, timedelta, timezone

from apps.monitor.services.alert_snapshot_policy import should_record_point

START = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)


def _at(**kwargs):
    return START + timedelta(**kwargs)


class TestShouldRecordPoint:
    def test_records_when_no_previous_point(self):
        assert should_record_point(
            alert_id=7,
            started_at=START,
            scan_time=START,
            last_point_time=None,
            last_level=None,
            level="critical",
        )

    def test_skips_retry_or_out_of_order_scan(self):
        last = _at(minutes=5)
        assert not should_record_point(
            alert_id=7,
            started_at=START,
            scan_time=last,
            last_point_time=last,
            last_level="critical",
            level="critical",
        )
        assert not should_record_point(
            alert_id=7,
            started_at=START,
            scan_time=last - timedelta(seconds=1),
            last_point_time=last,
            last_level="critical",
            level="critical",
        )

    def test_records_immediately_when_level_changes(self):
        last = _at(hours=2)
        scan = last + timedelta(minutes=1)
        assert should_record_point(
            alert_id=7,
            started_at=START,
            scan_time=scan,
            last_point_time=last,
            last_level="warning",
            level="critical",
        )
        assert should_record_point(
            alert_id=7,
            started_at=START,
            scan_time=scan + timedelta(minutes=1),
            last_point_time=scan,
            last_level="critical",
            level="warning",
        )

    def test_unknown_level_does_not_count_as_level_change(self):
        last = _at(hours=2)
        scan = last + timedelta(minutes=1)
        assert not should_record_point(
            alert_id=7,
            started_at=START,
            scan_time=scan,
            last_point_time=last,
            last_level="critical",
            level=None,
        )

    def test_first_thirty_minutes_records_every_scan(self):
        last = _at(minutes=10)
        assert should_record_point(
            alert_id=7,
            started_at=START,
            scan_time=_at(minutes=11),
            last_point_time=last,
            last_level="critical",
            level="critical",
        )
        # 持续刚好 30 分钟进入下一档，不再每次都记
        last_at_boundary = _at(minutes=30)
        assert not should_record_point(
            alert_id=0,
            started_at=START,
            scan_time=last_at_boundary + timedelta(minutes=1),
            last_point_time=last_at_boundary,
            last_level="critical",
            level="critical",
        )

    def test_ten_minute_bucket_ignores_second_jitter(self):
        # 差值只有 9 分 58 秒，但跨过 600 秒桶，应记录
        last = datetime(2026, 1, 1, 1, 0, 3, tzinfo=timezone.utc)
        scan = datetime(2026, 1, 1, 1, 10, 1, tzinfo=timezone.utc)
        started = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
        assert (scan - last) < timedelta(minutes=10)
        assert should_record_point(
            alert_id=0,
            started_at=started,
            scan_time=scan,
            last_point_time=last,
            last_level="critical",
            level="critical",
        )
        # 同一桶内即使接近 10 分钟也不记
        same_bucket_scan = datetime(2026, 1, 1, 1, 9, 59, tzinfo=timezone.utc)
        assert not should_record_point(
            alert_id=0,
            started_at=started,
            scan_time=same_bucket_scan,
            last_point_time=last,
            last_level="critical",
            level="critical",
        )

    def test_hourly_bucket_after_one_day(self):
        started = START
        last = _at(days=1, minutes=1)
        assert not should_record_point(
            alert_id=0,
            started_at=started,
            scan_time=last + timedelta(minutes=10),
            last_point_time=last,
            last_level="critical",
            level="critical",
        )
        assert should_record_point(
            alert_id=0,
            started_at=started,
            scan_time=_at(days=1, hours=1, minutes=1),
            last_point_time=last,
            last_level="critical",
            level="critical",
        )

    def test_alert_id_offsets_periodic_buckets(self):
        started = START
        last = _at(minutes=30)
        scan = last + timedelta(minutes=1)
        recorded = {
            alert_id: should_record_point(
                alert_id=alert_id,
                started_at=started,
                scan_time=scan,
                last_point_time=last,
                last_level="critical",
                level="critical",
            )
            for alert_id in range(0, 600)
        }
        assert any(recorded.values())
        assert not all(recorded.values())
