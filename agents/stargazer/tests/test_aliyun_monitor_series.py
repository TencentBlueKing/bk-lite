import json
from unittest.mock import Mock

import pytest

# isort: off
from plugins.inputs.aliyun import sdk_compat as _sdk_compat  # noqa: F401
from common.cmp.cloud_apis.resource_apis.cw_aliyun import Aliyun
# isort: on


@pytest.fixture
def cloud():
    return Aliyun.__new__(Aliyun)


@pytest.mark.parametrize("load", [False, True])
def test_ecs_batch_boundary_and_series(cloud, load):
    ids = [str(i) for i in range(40)]
    cloud._get_vm_list = Mock(return_value=ids)
    cloud.monitor_data = Mock(
        side_effect=lambda **params: {
            "data": [
                {**dim, "timestamp": 1234, "Average": 3.14596}
                for dim in json.loads(params["Dimensions"])
            ]
        }
    )
    if load:
        result = cloud.get_load_monitor_data(resourceId=ids)
        assert result["data"]["0"]["load_data"] == [3.146]
        last = "load_5m"
    else:
        result = cloud.get_monitor_data(resourceId=",".join(ids))
        assert result["0"]["disk_data"] == [[1.234, 3.15]]
        last = "diskusage_utilization"
    calls = cloud.monitor_data.call_args_list
    assert [c.kwargs["MetricName"] for c in calls] == [
        "cpu_user",
        "memory_usedutilization",
        last,
    ] * 2
    assert calls[-1].kwargs["Dimensions"] == "[]"


@pytest.mark.parametrize("kind", ["mysql", "pgsql", "redis", "mongodb"])
def test_database_metric_groups_and_duplicate_samples(cloud, kind):
    key = "aliyun_" + kind
    groups = {"group": {"raw": "metric"}}
    cloud.obj_map = {key: {"metrics": ["metric"], "metric_groups": groups}}
    sample = {"key": "group", "metric": "raw", "timestamp": 1, "value": 0}
    lookup = Mock(
        return_value=[sample, sample, {"key": "unknown", "metric": "ignored"}]
    )
    if kind == "redis":
        cloud.get_redis_monitor_data = lookup
    elif kind == "mongodb":
        cloud.get_mongodb_metric_data = lookup
    else:
        cloud.get_mysql_metric_data = lookup
    result = cloud.get_weops_monitor_data(
        StartTime="2026-01-01 01:00:00",
        EndTime="2026-01-01 01:10:00",
        resourceId="vm",
        context={"resources": [{"bk_obj_id": key}]},
    )
    assert result["data"]["vm"]["metric"] == [[1, 0], [1, 0]]
    expected = groups if kind == "redis" else groups.keys()
    lookup.assert_called_once_with(
        "vm", expected, "2026-01-01 00:59:00", "2026-01-01 01:09:00", "300"
    )


@pytest.mark.parametrize(
    ("method", "client_name", "field"),
    [("get_mysql_metric_data", "rds_client", "Values"), ("get_mongodb_metric_data", "dds_client", "PerformanceValues")],
)
def test_database_metrics_keep_parsed_points_on_invalid_later_value(cloud, monkeypatch, method, client_name, field):
    from common.cmp.cloud_apis.resource_apis import cw_aliyun

    client = Mock()
    setattr(cloud, client_name, client)
    group = {
        "Key": "io",
        "ValueFormat": "read&write",
        field: {
            "PerformanceValue": [
                {"Date": "2026-03-04T01:19:10Z", "Value": "1&2"},
                {"Date": "2026-03-04T01:20:10Z", "Value": "3.1236&invalid"},
            ]
        },
    }
    monkeypatch.setattr(cw_aliyun.TeaCore, "to_map", lambda body: {"PerformanceKeys": {"PerformanceKey": [group]}})
    monkeypatch.setattr(cw_aliyun, "logger", Mock())
    result = getattr(cloud, method)("db", ["io"], "2026-03-04 09:19:10", "2026-03-04 09:21:40", 300)
    request = client.describe_dbinstance_performance_with_options.call_args.args[0]
    assert (request.dbinstance_id, request.key) == ("db", "io")
    assert (request.start_time, request.end_time) == ("2026-03-04T01:19Z", "2026-03-04T01:21Z")
    assert result == [{"key": "io", "metric": "read", "value": 3.124, "timestamp": 1772587210000}]


@pytest.mark.parametrize(
    "kind,count,first,last",
    [
        ("mysql", 53, "mysql.mem_usage", "mysql.slave_lag"),
        ("pgsql", 18, "cpu_usage", "xact_commit"),
        ("redis", 17, "CpuUsage", "Hit_miss"),
        ("mongodb", 13, "cpu_usage", "current_conn"),
    ],
)
def test_database_metric_selection_is_ordered_and_unique(kind, count, first, last):
    metrics = Aliyun.obj_map[f"aliyun_{kind}"]["metrics"]
    assert len(metrics) == len(set(metrics)) == count
    assert (metrics[0], metrics[-1]) == (first, last)
    if kind == "pgsql":
        assert metrics[4:7] == ["iops", "r_s", "w_s"]
