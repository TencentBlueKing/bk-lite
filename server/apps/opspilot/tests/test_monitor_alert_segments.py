from datetime import datetime
from zoneinfo import ZoneInfo

import pytest


@pytest.fixture
def alert_query(mocker):
    from apps.opspilot.metis.llm.tools.monitor import monitor_query_alert_segments, utils

    rpc = mocker.patch.object(utils, "MonitorOperationAnaRpc").return_value.query_monitor_alert_segments
    rpc.return_value = {"result": True, "data": {"count": 0, "items": []}}
    config = {
        "configurable": {
            "user_timezone": "Asia/Kathmandu",
            "caller_identity": {"username": "reader", "domain": "tenant-a", "team_id": 12, "include_children": False},
        }
    }

    def query(start, end):
        return monitor_query_alert_segments.invoke(
            {"monitor_obj_id": "25", "start": start, "end": end, "instance_ids": ["node-a"], "status": "closed", "page": 3},
            config=config,
        )

    return query, rpc


@pytest.mark.parametrize(
    "start,expected",
    [
        ("2025-07-03 12:57:09", 1_751_526_729),
        ("2025-07-03T00:12:09-07:00", 1_751_526_729),
        ("2025-07-03T07:12:09.125Z", 1_751_526_729.125),
        (datetime(2025, 7, 3, 7, 12, 9, tzinfo=ZoneInfo("UTC")), 1_751_526_729),
        (1_751_526_729, 1_751_526_729),
        (1_751_526_729.25, 1_751_526_729.25),
        ("1751526729125", 1_751_526_729.125),
        (1_751_526_729_125, 1_751_526_729.125),
        ("1970-01-02T00:00:00Z", 86_400),
        ("-60", -60),
        (100, 100),
    ],
)
def test_alert_window_reaches_monitor_as_the_same_instants(alert_query, start, expected):
    from apps.monitor.services.nats_query_contract import normalize_time_value

    query, rpc = alert_query
    assert query(start, 1_751_526_789_625)["success"] is True
    rpc.assert_called_once()
    kwargs = rpc.call_args.kwargs
    assert kwargs["user_info"] == {"user": "reader", "domain": "tenant-a", "team": 12, "include_children": False}
    payload = kwargs["query_data"]
    assert payload["instance_ids"] == ["node-a"]
    assert payload["status"] == "closed"
    assert payload["page"] == 3
    assert normalize_time_value(payload["start"], "start").timestamp() == expected
    assert normalize_time_value(payload["end"], "end").timestamp() == 1_751_526_789.625


@pytest.mark.parametrize("invalid", [True, "  ", "not-a-date", {}, float("inf"), 1_751_526_729_000_000])
def test_invalid_alert_time_is_rejected_without_rpc(alert_query, invalid):
    query, rpc = alert_query
    assert query(100, invalid)["success"] is False
    rpc.assert_not_called()
