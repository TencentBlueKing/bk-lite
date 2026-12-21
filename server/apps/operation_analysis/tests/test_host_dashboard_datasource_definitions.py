import json
from pathlib import Path

SOURCE_API = Path(__file__).parents[1] / "support-files" / "source_api.json"


def _sources_by_api():
    return {item["rest_api"]: item for item in json.loads(SOURCE_API.read_text(encoding="utf-8"))}


def test_host_instance_list_is_option_only_source():
    source = _sources_by_api()["monitor/get_host_instance_list"]
    assert source["chart_type"] == []
    assert source["params"] == []
    assert {field["key"] for field in source["field_schema"]} == {"instance_id", "display_name"}


def test_host_metric_range_binds_instance_ids_and_metric_switch():
    source = _sources_by_api()["monitor/get_host_metric_range"]
    assert source["chart_type"] == ["line", "bar"]
    instance_ids = next(item for item in source["params"] if item["name"] == "instance_ids")
    assert instance_ids["type"] == "string"
    assert instance_ids["filterType"] == "filter"
    metric = next(item for item in source["params"] if item["name"] == "metric_type")
    assert metric["inputConfig"]["componentSwitch"] is True
    assert {item["value"] for item in metric["inputConfig"]["optionsSource"]["staticItems"]} == {
        "cpu",
        "iowait",
        "memory",
        "disk",
        "disk_used",
        "load5",
        "load1",
        "load15",
        "net_in",
        "net_out",
        "disk_io",
        "disk_write_latency",
        "disk_read_latency",
        "disk_read_rate",
        "disk_write_rate",
        "disk_read_iops",
        "disk_write_iops",
        "processes_blocked",
        "processes_zombies",
        "processes_total",
        "processes_running",
        "processes_sleeping",
        "cpu_user",
        "cpu_system",
        "cpu_irq",
        "cpu_steal",
        "mem_total",
        "mem_available",
        "mem_buffered",
        "mem_cached",
        "mem_shared",
        "mem_used",
        "swap_total",
        "swap_free",
        "swap_used_percent",
        "uptime",
        "net_packets_in",
        "net_packets_out",
        "net_err_in",
        "net_err_out",
        "net_drop_in",
        "net_drop_out",
    }
    time_param = next(item for item in source["params"] if item["name"] == "time")
    assert time_param["type"] == "timeRange"
    assert time_param["filterType"] == "filter"


def test_host_resource_snapshot_has_no_health_fields():
    source = _sources_by_api()["monitor/get_host_resource_snapshot"]
    field_keys = {field["key"] for field in source["field_schema"]}
    assert field_keys == {
        "host_count",
        "avg_cpu",
        "avg_memory",
        "avg_disk",
        "max_cpu",
        "max_cpu_host",
        "max_memory",
        "max_memory_host",
    }
    assert "healthy" not in field_keys
    assert "unhealthy" not in field_keys
    instance_ids = next(item for item in source["params"] if item["name"] == "instance_ids")
    assert instance_ids["type"] == "string"
    assert instance_ids["filterType"] == "filter"
    scope = next(item for item in source["params"] if item["name"] == "scope")
    assert scope["alias_name"] == "主机范围"
    assert scope["filterType"] == "params"
    assert scope["value"] == ""
    assert scope["inputConfig"]["control"] == "select"
    assert scope["inputConfig"]["optionsSource"]["staticItems"] == [
        {"label": "所选主机", "value": "selected"},
        {"label": "全部授权主机", "value": "all_authorized"},
    ]
    time_param = next(item for item in source["params"] if item["name"] == "time")
    assert time_param["type"] == "timeRange"
    assert time_param["filterType"] == "filter"
    assert time_param["value"] == ""
    assert "可选" in time_param["desc"]
    assert "近实时" in source["desc"]
    assert "窗口均值" in source["desc"]
    assert "不退化为全量" in source["desc"]
    assert "topN" in source["chart_type"]


def test_host_health_snapshot_is_separate_source():
    source = _sources_by_api()["monitor/get_host_health_snapshot"]
    assert source["chart_type"] == ["single"]
    assert {field["key"] for field in source["field_schema"]} == {
        "host_count",
        "healthy_count",
        "unhealthy_count",
        "no_data_count",
        "healthy_percent",
    }
    instance_ids = next(item for item in source["params"] if item["name"] == "instance_ids")
    assert instance_ids["inputConfig"]["multiple"] is True
    assert "不退化为全量" in source["desc"]


def test_process_health_snapshot_is_table_source():
    source = _sources_by_api()["monitor/get_process_health_snapshot"]
    assert source["chart_type"] == ["table"]
    assert {field["key"] for field in source["field_schema"]} == {
        "app_name",
        "process_name",
        "host_name",
        "status",
    }
    instance_ids = next(item for item in source["params"] if item["name"] == "instance_ids")
    assert instance_ids["inputConfig"]["multiple"] is True
    assert "不退化为全量" in source["desc"]
