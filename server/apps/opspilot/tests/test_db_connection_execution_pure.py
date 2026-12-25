from unittest.mock import Mock, call

import pytest

from apps.opspilot.metis.llm.tools.common.credentials import execute_with_connection, run_connection_operation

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


def test_connection_operation_formats_only_driver_errors_and_closes_once():
    conn = Mock()
    driver_error = OSError("internal detail")
    operation = Mock(side_effect=driver_error)
    format_error = Mock(return_value="查询执行失败")

    result = run_connection_operation({}, lambda _: conn, operation, OSError, format_error)

    assert result == {"error": "查询执行失败"}
    operation.assert_called_once_with(conn)
    format_error.assert_called_once_with(driver_error)
    conn.close.assert_called_once_with()


@pytest.mark.parametrize("stage", ["connect", "operation", "close"])
def test_connection_operation_preserves_unhandled_exception_identity(stage):
    error = ValueError("operation") if stage == "operation" else OSError(stage)
    conn = Mock()
    connect = Mock(return_value=conn)
    operation = Mock(return_value={})
    formatter = Mock()
    {"connect": connect, "operation": operation, "close": conn.close}[stage].side_effect = error

    with pytest.raises(type(error)) as caught:
        run_connection_operation({}, connect, operation, OSError, formatter)

    assert caught.value is error
    formatter.assert_not_called()
    assert conn.close.call_count == (0 if stage == "connect" else 1)
