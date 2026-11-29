from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

STARGAZER_ROOT = Path(__file__).resolve().parents[1]
if str(STARGAZER_ROOT) not in sys.path:
    sys.path.insert(0, str(STARGAZER_ROOT))

from common.monitor_plugins.oceanbase.api import OcpAuthError, OcpMonitorClient, collect_ocp_metrics, gauge_name  # noqa: E402
from common.monitor_plugins.oceanbase.dimensions import RECOMMENDED_ALARM_TYPES, alarm_metric_key, filter_priority_catalog  # noqa: E402
from devtools.oceanbase_ocp_mock.server import DEFAULT_PASSWORD, DEFAULT_USERNAME, VALUES, OceanBaseOcpMockServer  # noqa: E402
from tasks.collectors.oceanbase_collector import OceanBaseCollector  # noqa: E402
from utils.convert import convert_to_prometheus  # noqa: E402


def test_gauge_name_strips_ingest_suffix():
    assert gauge_name("sql_all_count") == "sql_all_count"
    assert gauge_name("sql_all_count_gauge") == "sql_all_count"


def test_ocp_mock_rejects_bad_password():
    with OceanBaseOcpMockServer(port=0) as server:
        client = OcpMonitorClient(server.base_url, DEFAULT_USERNAME, "wrong-password")
        with pytest.raises(OcpAuthError):
            client.probe()
        client.close()


def test_ocp_client_collects_official_keys_from_mock():
    with OceanBaseOcpMockServer(port=0) as server:
        with OcpMonitorClient(server.base_url, DEFAULT_USERNAME, DEFAULT_PASSWORD) as client:
            clusters = client.list_clusters()
            catalog = client.catalog()
            metrics = client.collect_metric_dict(instance_id="ocp-mock-1", catalog=catalog)

    assert clusters[0]["name"] == "ob-cluster-1"
    assert "sql_all_count" in catalog["CLUSTER"]
    ocp = metrics[("ocp-mock-1", "oceanbase_ocp")]
    assert ocp["oceanbase_cluster_count"] == [(None, 1.0)]
    assert ocp["oceanbase_active_alarm_count"] == [(None, 6.0)]
    assert ocp[alarm_metric_key("ob_cluster_exists_inactive_server")] == [(None, 1.0)]
    assert ocp[alarm_metric_key("ob_host_invalid_disk_exists")] == [(None, 1.0)]
    assert ocp[alarm_metric_key("os_kernel_ntp_delay")] == [(None, 0.0)]
    assert "ocp_disk_percent" not in ocp
    cluster = metrics[("ob-cluster-1", "oceanbase_cluster")]
    assert "sql_all_count" in cluster
    tenant = metrics[("ob-cluster-1:biz", "oceanbase_tenant")]
    sample = tenant["sql_all_count"]
    assert isinstance(sample, dict)
    values = next(iter(sample.values()))
    assert values[0][1] == VALUES["sql_all_count"]


@pytest.mark.asyncio
async def test_oceanbase_collector_emits_prometheus_from_mock():
    with OceanBaseOcpMockServer(port=0) as server:
        collector = OceanBaseCollector(
            {
                "base_url": server.base_url,
                "username": DEFAULT_USERNAME,
                "password": DEFAULT_PASSWORD,
                "instance_id": "ocp-mock-1",
                "timeout": 10,
                "minutes": 5,
            }
        )
        text = await collector.collect()
    assert "sql_all_count{" in text
    assert 'resource_type="oceanbase_cluster"' in text
    assert 'resource_type="oceanbase_tenant"' in text
    assert 'resource_type="oceanbase_observer"' in text
    assert 'resource_type="oceanbase_ocp"' in text
    assert "ocp_jvm_heap_memory_used_percent{" in text
    assert "oceanbase_cluster_count{" in text
    assert "oceanbase_alarm_ob_cluster_exists_inactive_server{" in text
    assert "ocp_disk_percent{" not in text
    assert "sql_all_count_gauge" not in text
    assert DEFAULT_PASSWORD not in text


def test_priority_catalog_drops_low_value_and_keeps_recommended_keys():
    catalog = {
        "CLUSTER": {"sql_all_count", "sql_commit_count"},
        "BINLOG": {"binlog_conversion_delay"},
        "OCP": {"ocp_jvm_heap_memory_used_percent", "ocp_disk_percent"},
    }
    filtered = filter_priority_catalog(catalog)
    assert filtered["CLUSTER"] == {"sql_all_count"}
    assert "BINLOG" not in filtered
    assert filtered["OCP"] == {"ocp_jvm_heap_memory_used_percent"}
    assert len(RECOMMENDED_ALARM_TYPES) == 33


def test_collect_ocp_metrics_helper_matches_convert_shape():
    with OceanBaseOcpMockServer(port=0) as server:
        metric_dict = collect_ocp_metrics(
            base_url=server.base_url,
            username=DEFAULT_USERNAME,
            password=DEFAULT_PASSWORD,
            instance_id="ocp-mock-1",
        )
    lines = convert_to_prometheus(metric_dict)
    assert any(line.startswith("cpu_percent{") for line in lines)
    assert any('resource_type="oceanbase_host"' in line for line in lines)


PLUGIN_DIR = Path(__file__).resolve().parents[3] / "server/apps/monitor/support-files/plugins/Telegraf/http/oceanbase"


def test_plugin_pack_matches_recommended_and_priority_set():
    metrics = json.loads((PLUGIN_DIR / "metrics.json").read_text(encoding="utf-8"))
    policy = json.loads((PLUGIN_DIR / "policy.json").read_text(encoding="utf-8"))
    declared = {obj["name"]: {item["name"] for item in obj["metrics"]} for obj in metrics["objects"]}
    alarm_gauges = {f"{alarm_metric_key(alarm_type)}_gauge" for alarm_type in RECOMMENDED_ALARM_TYPES}
    assert alarm_gauges <= declared["OceanBase OCP"]
    assert len(declared["OceanBase OCP"] & alarm_gauges) == 33
    policy_metrics = {item["metric_name"] for item in policy["templates"]}
    all_declared = set().union(*declared.values())
    assert policy_metrics <= all_declared
    assert sum(len(names) for names in declared.values()) == 99
