"""屏蔽时间窗口列表的解释、写入归一和或关系判断。"""

import datetime
from zoneinfo import ZoneInfo

import pytest

from apps.alerts.utils.suppression_windows import (
    SuppressionTimeError,
    normalize_suppression_time_for_storage,
    parse_suppression_windows,
    serialize_suppression_time,
    suppression_in_range,
)
from apps.alerts.utils.time_range_checker import TimeRangeChecker

SHANGHAI = ZoneInfo("Asia/Shanghai")
SATURDAY = datetime.datetime(2026, 10, 3, 10, 0, 0, tzinfo=SHANGHAI)
HOLIDAY_MONDAY = datetime.datetime(2026, 10, 5, 10, 0, 0, tzinfo=SHANGHAI)
WORK_MONDAY = datetime.datetime(2026, 10, 12, 10, 0, 0, tzinfo=SHANGHAI)

WEEKEND = {"type": "week", "week_month": [6, 7], "start_time": "00:00:00", "end_time": "23:59:59"}
NATIONAL_DAY = {"type": "one", "start_time": "2026-10-01 00:00:00", "end_time": "2026-10-07 23:59:59"}
MULTI = {"windows": [WEEKEND, NATIONAL_DAY]}


def test_legacy_shapes_become_windows_or_always_on():
    assert parse_suppression_windows({}) is None
    assert parse_suppression_windows({"type": "day", "start_time": "00:00:00", "end_time": "23:59:59"}) == [
        {"type": "day", "start_time": "00:00:00", "end_time": "23:59:59"}
    ]
    assert parse_suppression_windows(MULTI) == [WEEKEND, NATIONAL_DAY]


def test_empty_object_stays_always_on():
    assert suppression_in_range({}, SATURDAY, "Asia/Shanghai") is True
    assert suppression_in_range({}, WORK_MONDAY, "Asia/Shanghai") is True


def test_any_window_hit_is_in_range():
    assert suppression_in_range(MULTI, SATURDAY, "Asia/Shanghai") is True
    assert suppression_in_range(MULTI, HOLIDAY_MONDAY, "Asia/Shanghai") is True
    assert suppression_in_range(MULTI, WORK_MONDAY, "Asia/Shanghai") is False


def test_passing_windows_object_to_single_checker_would_fail_open():
    assert TimeRangeChecker(MULTI, WORK_MONDAY, "Asia/Shanghai").is_in_range() is True
    assert suppression_in_range(MULTI, WORK_MONDAY, "Asia/Shanghai") is False


def test_storage_keeps_legacy_object_and_unwraps_one_window():
    legacy = {"type": "day", "start_time": "00:00:00", "end_time": "23:59:59"}
    assert normalize_suppression_time_for_storage(legacy) == legacy
    assert normalize_suppression_time_for_storage({}) == {}
    assert normalize_suppression_time_for_storage({"windows": [legacy]}) == {
        "type": "day",
        "start_time": "00:00:00",
        "end_time": "23:59:59",
    }
    stored = normalize_suppression_time_for_storage(MULTI)
    assert stored["windows"][0]["type"] == "week"
    assert stored["windows"][1]["start_time"] == "2026-10-01 00:00:00"


def test_storage_rejects_array_empty_windows_and_too_many():
    with pytest.raises(SuppressionTimeError):
        normalize_suppression_time_for_storage([WEEKEND])
    with pytest.raises(SuppressionTimeError):
        normalize_suppression_time_for_storage({"windows": []})
    with pytest.raises(SuppressionTimeError):
        normalize_suppression_time_for_storage({"windows": [WEEKEND] * 21})
    with pytest.raises(SuppressionTimeError):
        normalize_suppression_time_for_storage({"foo": 1})
    with pytest.raises(SuppressionTimeError):
        normalize_suppression_time_for_storage({"type": "bogus", "start_time": "00:00:00", "end_time": "23:59:59"})


def test_invalid_window_does_not_fail_open():
    broken = {"windows": [{}, WEEKEND]}
    assert suppression_in_range(broken, SATURDAY, "Asia/Shanghai") is True
    assert suppression_in_range(broken, WORK_MONDAY, "Asia/Shanghai") is False
    assert suppression_in_range({"windows": [{}]}, WORK_MONDAY, "Asia/Shanghai") is False
    assert suppression_in_range({"foo": 1}, WORK_MONDAY, "Asia/Shanghai") is True


def test_serialize_keeps_single_object_and_multi_windows():
    legacy = {"type": "day", "start_time": "00:00:00", "end_time": "23:59:59"}
    assert serialize_suppression_time(legacy) == legacy
    assert serialize_suppression_time({"windows": [legacy]}) == legacy
    assert serialize_suppression_time(MULTI)["windows"] == [WEEKEND, NATIONAL_DAY]
