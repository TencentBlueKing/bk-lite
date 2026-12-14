from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

STARGAZER_ROOT = Path(__file__).resolve().parents[1]
if str(STARGAZER_ROOT) not in sys.path:
    sys.path.insert(0, str(STARGAZER_ROOT))

from common.monitor_plugins.oceanbase.api import OcpAuthError, OcpMonitorClient, alarm_resource, collect_ocp_metrics, gauge_name  # noqa: E402
from common.monitor_plugins.oceanbase.dimensions import (  # noqa: E402
    OBJECT_RESOURCE_TYPE,
    RECOMMENDED_ALARM_OBJECT,
    RECOMMENDED_ALARM_TYPES,
    RELAY_ALARM_TYPES,
    alarm_metric_key,
    filter_priority_catalog,
)
from devtools.oceanbase_ocp_mock.server import DEFAULT_PASSWORD, DEFAULT_USERNAME, VALUES, OceanBaseOcpMockServer  # noqa: E402
from tasks.collectors.oceanbase_collector import OceanBaseCollector  # noqa: E402
from utils.convert import convert_to_prometheus  # noqa: E402


def test_alarm_resource_uses_excel_scope_identity():
    host_alarm = {
        "alarmType": "obagent_dead",
        "alarmTarget": {"includeTargets": [{"hosts": [{"hostIp": "10.0.0.11"}]}]},
        "labels": {},
    }
    assert alarm_resource(host_alarm, "OceanBase Host", "ocp-1") == ("10.0.0.11", "oceanbase_host")
    tenant_alarm = {
        "alarmType": "ob_tenant_log_stream_degraded",
        "labels": {"ob_cluster_name": "c1", "tenant_name": "biz"},
    }
    assert alarm_resource(tenant_alarm, "OceanBase Tenant", "ocp-1") == ("c1:biz", "oceanbase_tenant")
    ssl_alarm = {"alarmType": "ssl_certificate_is_expired", "labels": {}}
    assert alarm_resource(ssl_alarm, "OceanBase OCP", "ocp-1") == ("ocp-1", "oceanbase_ocp")
    backup_alarm = {
        "alarmType": "inc_backup_delay",
        "alarmTarget": {"scope": "Backup", "includeTargets": [{}]},
        "labels": {"ob_cluster_name": "cr200_db", "tenant_name": "dcms", "ob_tenant": "dcms"},
        "targetLabels": {"tenant_name": "dcms", "ob_cluster": "cr200_db"},
    }
    assert alarm_resource(backup_alarm, "OceanBase Tenant", "ocp-1") == ("cr200_db:dcms", "oceanbase_tenant")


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
    assert ocp["oceanbase_active_alarm_count"] == [(None, 7.0)]
    assert alarm_metric_key("ob_cluster_exists_inactive_server") not in ocp
    assert alarm_metric_key("os_kernel_ntp_delay") not in ocp
    cluster = metrics[("ob-cluster-1", "oceanbase_cluster")]
    assert cluster[alarm_metric_key("ob_cluster_exists_inactive_server")] == [(None, 1.0)]
    assert cluster[alarm_metric_key("ob_cluster_merge_error")] == [(None, 0.0)]
    host = metrics[("10.0.0.11", "oceanbase_host")]
    assert host[alarm_metric_key("ob_host_invalid_disk_exists")] == [(None, 1.0)]
    assert host[alarm_metric_key("obagent_dead")] == [(None, 0.0)]
    tenant = metrics[("ob-cluster-1:biz", "oceanbase_tenant")]
    assert tenant[alarm_metric_key("ob_tenant_log_stream_degraded")] == [(None, 1.0)]
    assert tenant[alarm_metric_key("inc_backup_delay")] == [(None, 1.0)]
    assert tenant[alarm_metric_key("base_backup_fail")] == [(None, 0.0)]
    assert tenant[alarm_metric_key("standby_tenant_sync_delay_too_long")] == [(None, 0.0)]
    sys_tenant = metrics[("ob-cluster-1:sys", "oceanbase_tenant")]
    assert sys_tenant[alarm_metric_key("inc_backup_delay")] == [(None, 0.0)]
    delay = tenant["standby_tenant_delay_seconds"]
    assert isinstance(delay, dict)
    assert next(iter(delay.values()))[0][1] == VALUES["standby_tenant_delay_seconds"]
    assert next(iter(tenant["standby_tenant_restore_status_code"].values()))[0][1] == 0.0
    proxy = metrics[("obproxy-1:10.0.0.12", "oceanbase_proxy")]
    assert proxy[alarm_metric_key("obproxy_cannot_connected")] == [(None, 1.0)]
    assert "ocp_disk_percent" not in ocp
    assert "sql_all_count" in cluster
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
    assert "oceanbase_alarm_inc_backup_delay{" in text
    assert "standby_tenant_delay_seconds{" in text
    assert "standby_tenant_restore_status_code{" in text
    assert 'oceanbase_alarm_ob_host_invalid_disk_exists{resource_id="10.0.0.11", resource_type="oceanbase_host"}' in text
    assert 'oceanbase_alarm_ob_cluster_exists_inactive_server{resource_id="ob-cluster-1", resource_type="oceanbase_cluster"}' in text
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
    assert len(RECOMMENDED_ALARM_TYPES) == 38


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
    relay_gauges = {f"{alarm_metric_key(alarm_type)}_gauge" for alarm_type in RELAY_ALARM_TYPES}
    ntp_gauge = f"{alarm_metric_key('os_kernel_ntp_delay')}_gauge"
    assert ntp_gauge not in set().union(*declared.values())
    for alarm_type in RELAY_ALARM_TYPES:
        object_name = RECOMMENDED_ALARM_OBJECT[alarm_type]
        gauge = f"{alarm_metric_key(alarm_type)}_gauge"
        assert gauge in declared[object_name]
        query = next(item["query"] for obj in metrics["objects"] if obj["name"] == object_name for item in obj["metrics"] if item["name"] == gauge)
        resource = OBJECT_RESOURCE_TYPE[object_name]
        assert f'resource_type="{resource}"' in query
    policy_by_name = {item["name"]: item for item in policy["templates"]}
    for item in policy["templates"]:
        if item["metric_name"].startswith("oceanbase_alarm_"):
            assert item["object"] != "OceanBase OCP" or item["metric_name"] == "oceanbase_alarm_ssl_certificate_is_expired_gauge"
    policy_metrics = {item["metric_name"] for item in policy["templates"]}
    all_declared = set().union(*declared.values())
    assert policy_metrics <= all_declared
    assert relay_gauges <= all_declared
    assert sum(len(names) for names in declared.values()) == 105
    ntp = policy_by_name["服务器NTP不同步"]
    assert ntp["object"] == "OceanBase Host"
    assert ntp["metric_name"] == "ntp_offset_milliseconds_gauge"
    assert ntp["threshold"] == [{"level": "critical", "value": 50, "method": ">="}]
    dead = policy_by_name["agent服务不可用"]
    assert dead["object"] == "OceanBase Host"
    assert dead["metric_name"] == "oceanbase_alarm_obagent_dead_gauge"
    tenant_ls = policy_by_name["租户日志流已降级"]
    assert tenant_ls["object"] == "OceanBase Tenant"
    assert tenant_ls["group_by"] == ["instance_id", "resource_id"]
    assert tenant_ls["alert_name"] == "OceanBase 租户 ${resource_name} 租户日志流已降级"
    tenant_replica = policy_by_name["租户日志流缺副本"]
    assert tenant_replica["group_by"] == ["instance_id", "resource_id"]
    backup_delay = policy_by_name["日志备份延迟"]
    assert backup_delay["object"] == "OceanBase Tenant"
    assert backup_delay["metric_name"] == "oceanbase_alarm_inc_backup_delay_gauge"
    assert backup_delay["group_by"] == ["instance_id", "resource_id"]
    assert backup_delay["alert_name"] == "OceanBase 租户 ${resource_name} 日志备份延迟"
    standby_delay = policy_by_name["备租户同步延迟超出配置"]
    assert standby_delay["object"] == "OceanBase Tenant"
    assert standby_delay["metric_name"] == "oceanbase_alarm_standby_tenant_sync_delay_too_long_gauge"
    for item in policy["templates"]:
        if item["object"] == "OceanBase OCP":
            assert item.get("group_by") in (None, ["instance_id"])
            assert "${instance_id}" in item["alert_name"]
            assert "${resource_name}" not in item["alert_name"]
        else:
            assert item.get("group_by") == ["instance_id", "resource_id"], item["name"]
            assert "${resource_name}" in item["alert_name"], item["name"]
            assert "${instance_id}" not in item["alert_name"], item["name"]
    proxy_down = policy_by_name["OBProxy无法连接"]
    assert proxy_down["object"] == "OceanBase Proxy"
    host_ntp = next(
        item
        for obj in metrics["objects"]
        if obj["name"] == "OceanBase Host"
        for item in obj["metrics"]
        if item["name"] == "ntp_offset_milliseconds_gauge"
    )
    assert host_ntp["unit"] == "ms"
