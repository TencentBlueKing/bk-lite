from unittest.mock import Mock

from common.cmp.cloud_apis.resource_apis.cw_tce import TCE


def test_tce_monitor_preserves_memory_only_rows_and_legacy_cpu_field():
    driver = TCE.__new__(TCE)
    driver._request_monitor_data = Mock(return_value={"result": True, "data": []})
    driver.format_monitor_data = Mock(side_effect=[{"vm-a": {"cpu_data": [1]}}, {"vm-b": {"memory_data": [2]}}])

    result = driver.get_monitor_data(resourceId="vm-a,vm-b")

    assert list(result) == ["vm-b", "vm-a", "result"]
    assert result["vm-a"] == {"cpu_data": [1], "dick_data": []}
    assert result["vm-b"] == {"memory_data": [2]}


def test_tce_load_query_keeps_partial_results_and_ten_instance_batches():
    driver = TCE.__new__(TCE)
    driver._request_monitor_data = Mock(side_effect=[{"result": False}, {"result": False}, {"result": True, "data": [2]}] * 2)
    driver.format_monitor_data = lambda rows, key: {"vm": {key + "_data": rows}} if rows else {}

    result = driver.get_load_monitor_data(resourceId=[f"vm-{i}" for i in range(11)])

    assert result == {"result": True, "data": {"vm": {"load_data": [2]}}}
    calls = driver._request_monitor_data.call_args_list
    assert [call.args[1] for call in calls] == ["cpu_usage", "mem_usage", "cpu_loadavg"] * 2
    assert [len(call.args[2]) for call in calls] == [10, 10, 10, 1, 1, 1]
