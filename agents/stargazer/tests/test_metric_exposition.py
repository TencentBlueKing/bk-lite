import pytest

from tasks.collectors.host_collector import (
    _load_remote_os_monitor,
    parse_metrics_to_prometheus,
)
from tasks.collectors.hyperv_metrics import parse_hyperv_metrics_to_prometheus
from tasks.collectors.metric_exposition import group_metric_exposition


def test_grouping_preserves_sample_order_duplicate_labels_and_first_headers():
    sample = 'cpu{core="1",core="2"} 2'
    lines = ["# TYPE mem counter", sample, "", "# HELP cpu first", "mem 1", "# TYPE mem gauge", "# HELP cpu ignored", sample, "cpu 3"]
    assert group_metric_exposition(lines) == [
        "# HELP mem mem",
        "# TYPE mem counter",
        "mem 1",
        "# HELP cpu first",
        "# TYPE cpu gauge",
        sample,
        sample,
        "cpu 3",
    ]


def test_grouping_keeps_header_only_metrics_and_comment_lines():
    assert group_metric_exposition(["# HELP x text", "# note", ""]) == [
        "# HELP x text",
        "# TYPE x gauge",
        "# HELP # #",
        "# TYPE # gauge",
        "# note",
    ]


def test_empty_payload_terminators():
    assert group_metric_exposition([""]) == []
    assert parse_metrics_to_prometheus({}, "host", "linux", 1) == "\n"
    assert parse_hyperv_metrics_to_prometheus({}, {}) == ""


@pytest.mark.parametrize("os_type", ["aix", "freebsd", "hpux", "solaris"])
def test_remote_os_metrics_keep_native_fields_and_counter_formats(os_type):
    module = _load_remote_os_monitor(os_type)
    parse = getattr(module, f"parse_{os_type}_metrics_to_prometheus")
    assert parse({}, "host", os_type, 10) == ""
    data = {
        "os": {"release": "1.2"},
        "cpu": {"usage_user_percent": 90, "usage_system_percent": 20},
        "mem": {"total_bytes": 3, "used_bytes": 1, "free_bytes": 2, "swap_total_bytes": 10, "swap_used_bytes": 3},
        "svmon": {"work": 2},
        "lpar": {"virtual_cpus": 4},
        "processes": {"states": {" r ": 2, "skip": 1}},
        "disk": [{"mount": "/data", "fstype": "ufs"}],
        "diskio": [None, {"device": "d", "read_bytes_interval": 4, "read_bytes": 17, "write_bytes": 5, "write_bytes_total": 20}],
    }
    result = parse(data, "host", os_type, 10, extra_labels={"zone": 'a"b', "empty": None})
    labels = f'instance_id="host",os_type="{os_type}",zone="a\\"b"'
    assert f"cpu_usage_total{{{labels}}} 100.0 10\n" in result
    assert f"mem_used_percent{{{labels}}} 33.33 10\n" in result
    assert f"mem_swap_free{{{labels}}} 7.0 10\n" in result
    assert ("mem_available{" in result) == (os_type != "hpux")
    assert ('fstype="ufs"' in result) == (os_type != "aix")
    for field in ("os_info", "host_cpu_usage_percent", "mem_swap_total"):
        assert (field + "{" in result) == (os_type != "aix")
    for field in ("svmon_work", "lpar_virtual_cpus", "processes_state"):
        assert (field + "{" in result) == (os_type == "aix")
    if os_type == "aix":
        assert f'processes_state{{{labels},state="R"}} 2 10\n' in result
        assert "skip" not in result
    for metric, value in (("read_bytes", 4), ("write_bytes", 5), ("read_bytes_total", 17), ("write_bytes_total", 20)):
        assert f'diskio_{metric}{{{labels},device="d"}} {value} 10\n' in result
