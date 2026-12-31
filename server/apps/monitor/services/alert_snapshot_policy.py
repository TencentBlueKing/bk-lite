"""告警快照降频规则。纯函数，不访问数据库。"""

from datetime import timedelta

_FIRST_STAGE = timedelta(minutes=30)
_SECOND_STAGE = timedelta(days=1)
_TEN_MINUTES = 600
_ONE_HOUR = 3600


def should_record_point(*, alert_id, started_at, scan_time, last_point_time, last_level, level) -> bool:
    if last_point_time is None:
        return True
    if scan_time <= last_point_time:
        return False
    if level and level != last_level:
        return True
    duration = scan_time - started_at
    if duration < _FIRST_STAGE:
        return True
    interval = _TEN_MINUTES if duration < _SECOND_STAGE else _ONE_HOUR
    scan_bucket = (int(scan_time.timestamp()) + int(alert_id)) // interval
    last_bucket = (int(last_point_time.timestamp()) + int(alert_id)) // interval
    return scan_bucket != last_bucket
