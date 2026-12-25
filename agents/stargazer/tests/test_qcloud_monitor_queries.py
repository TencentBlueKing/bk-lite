from unittest.mock import Mock

from common.cmp.cloud_apis.resource_apis.cw_qcloud import Qcloud

WINDOW = {"StartTime": "2025-04-04 00:00:00", "EndTime": "2025-04-04 00:10:00"}


def test_cvm_full_batch_keeps_trailing_requests_and_timed_precision():
    driver = Qcloud.__new__(Qcloud)
    sample = {"Dimensions": [{"Value": "vm-1"}], "Timestamps": [30], "Values": [1.246]}
    driver.monitor_data = Mock(side_effect=[{"data": [sample]}, {"data": [sample]}, {"data": []}, {"data": []}])
    ids = ",".join(f"vm-{i}" for i in range(20))

    result = driver.get_monitor_data(resourceId=ids, **WINDOW)

    assert result["vm-1"] == {"cpu_data": [[30, 1.25]], "memory_data": [[30, 1.25]], "disk_data": []}
    assert result["vm-0"] == {}
    assert [(c.args[1], len(c.args[2])) for c in driver.monitor_data.call_args_list] == [
        ("CPUUsage", 20),
        ("MemUsage", 20),
        ("CPUUsage", 0),
        ("MemUsage", 0),
    ]


def test_load_query_deduplicates_ids_and_returns_raw_values():
    driver = Qcloud.__new__(Qcloud)
    driver.monitor_data = Mock(return_value={"data": [{"Dimensions": [{"Value": "vm-1"}], "Values": [1.246]}]})
    ids = [f"vm-{i}" for i in range(10)] + ["vm-1"]

    result = driver.get_load_monitor_data(resourceId=ids, **WINDOW)

    assert result["data"]["vm-1"] == {"cpu_data": [1.246], "memory_data": [1.246], "load_data": [1.246]}
    assert [(c.args[1], len(c.args[2])) for c in driver.monitor_data.call_args_list] == [
        ("CPUUsage", 10),
        ("MemUsage", 10),
        ("Cpuloadavg5m", 10),
    ]


def test_weops_uses_shifted_time_and_metric_alias():
    driver = Qcloud.__new__(Qcloud)
    driver.monitor_data = Mock(return_value={"result": True, "data": []})
    context = {"resources": [{"bk_obj_id": "qcloud_cvm"}]}

    result = driver.get_weops_monitor_data(resourceId="vm-1", Metrics=["CpuUseRate"], context=context, **WINDOW)

    assert result == {"result": True, "data": {"vm-1": {}}}
    driver.monitor_data.assert_called_once_with(
        "QCE/CVM",
        "CPUUsage",
        [{"Dimensions": [{"Name": "InstanceId", "Value": "vm-1"}]}],
        period=300,
        start_time="2025-04-03T23:59:00+08:00",
        end_time="2025-04-04T00:09:00+08:00",
    )
