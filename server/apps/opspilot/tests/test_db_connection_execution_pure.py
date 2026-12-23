from unittest.mock import Mock, call

import pytest

from apps.opspilot.metis.llm.tools.common.credentials import execute_with_connection

pytestmark = pytest.mark.unit


def test_driver_error_is_a_result_but_connect_and_close_errors_fail_the_target():
    events = Mock()
    names = ["connect", "query", "close", "ok"]
    items = [{"index": i, "name": name, "raw": {}, "config": {}} for i, name in enumerate(names)]

    def connect(item):
        name = item["name"]
        events.open(name)
        if name == "connect":
            raise OSError("offline")
        conn = Mock()
        conn.close.side_effect = lambda: events.close(name)
        return conn

    def close(name):
        if name == "close":
            raise OSError("close failed")

    def operation(conn, item):
        if item["name"] == "query":
            raise OSError("query failed")
        return item["name"]

    events.close.side_effect = close
    result = execute_with_connection({"mode": "multi", "legacy_single": False, "items": items}, connect, operation, OSError)
    assert result["results"] == [
        {"target": "connect", "ok": False, "error": "offline"},
        {"target": "query", "ok": True, "data": {"error": "query failed"}},
        {"target": "close", "ok": False, "error": "close failed"},
        {"target": "ok", "ok": True, "data": "ok"},
    ]
    assert (result["succeeded"], result["failed"]) == (2, 2)
    assert events.mock_calls == [
        call.open("connect"), call.open("query"), call.close("query"), call.open("close"), call.close("close"), call.open("ok"), call.close("ok")
    ]
