# -*- coding: utf-8 -*-
import time
import types

from apps.cmdb.constants.constants import CollectPluginTypes


def test_ip_discovery_plugin_registered():
    from apps.cmdb.collection.plugins import get_collection_plugin

    plugin_cls = get_collection_plugin(CollectPluginTypes.IP, "ip")
    assert plugin_cls.supported_model_id == "ip"
    assert plugin_cls.supported_task_type == CollectPluginTypes.IP
    assert tuple(plugin_cls.metric_names) == ("ip_info_gauge", "ip_info", "ip_scan_info_gauge", "ip_scan_info")


def test_ip_discovery_plugin_prom_sql_uses_metric_union():
    from apps.cmdb.collection.plugins.community.ipam.ip import IPAMDiscoveryCollectionPlugin

    task = types.SimpleNamespace(id=38, model_id="ip", instances={"subnet_uuids": ["subnet-1"]}, params={})
    runner = IPAMDiscoveryCollectionPlugin(inst_name="", inst_id=None, task_id=38, collect_inst=task)
    sql = runner.prom_sql()
    assert sql == "{__name__=~\"^(ip_info_gauge|ip_info|ip_scan_info_gauge|ip_scan_info)$\",instance_id='cmdb_38'}"
    assert " or " not in sql


def test_ip_discovery_plugin_applies_vm_rows(monkeypatch):
    from apps.cmdb.collection.plugins.community.ipam.ip import IPAMDiscoveryCollectionPlugin

    task = types.SimpleNamespace(
        id=7001,
        model_id="ip",
        instances={},
        params={"subnet_ids": [101]},
    )
    applied = {}

    monkeypatch.setattr(IPAMDiscoveryCollectionPlugin, "get_collect_inst", lambda self: task)
    monkeypatch.setattr(
        "apps.cmdb.services.ipam_discovery.apply_ip_discovery_vm_rows",
        lambda collect_task, rows, snapshot_complete=None, scan_summary=None: applied.update(
            {"task": collect_task, "rows": rows, "snapshot_complete": snapshot_complete, "scan_summary": scan_summary}
        )
        or {
            "created": 1,
            "updated": 0,
            "offline": 0,
            "format_data": {"add": [{"_status": "success", "ip_addr": "10.0.1.2"}], "update": [], "delete": [], "association": [], "all": 1},
        },
    )

    runner = IPAMDiscoveryCollectionPlugin(inst_name="", inst_id=None, task_id=7001)
    runner.format_data(
        {
            "result": [
                {
                    "metric": {
                        "__name__": "ip_info_gauge",
                        "collect_status": "success",
                        "ip_addr": "10.0.1.2",
                        "ip_status": "online",
                        "subnet_id": "101",
                        "subnet_cidr": "10.0.1.0/24",
                        "mac": "00:0C:29:3A:7B:88",
                        "auto_collect": "true",
                    },
                    "value": [int(time.time()) - 60, "1"],
                }
            ]
        }
    )
    runner.format_metrics()

    assert applied["task"] is task
    assert applied["snapshot_complete"] is None
    assert applied["rows"] == [
        {
            "__name__": "ip_info_gauge",
            "collect_status": "success",
            "ip_addr": "10.0.1.2",
            "ip_status": "online",
            "subnet_id": "101",
            "subnet_cidr": "10.0.1.0/24",
            "mac": "00:0C:29:3A:7B:88",
            "auto_collect": "true",
        }
    ]
    assert runner.result["ip"] == []
    assert runner.result["__task_format_data__"]["all"] == 1


def test_ip_discovery_plugin_keeps_scan_summary_out_of_ip_rows(monkeypatch):
    from apps.cmdb.collection.plugins.community.ipam.ip import IPAMDiscoveryCollectionPlugin

    task = types.SimpleNamespace(id=7002, model_id="ip", instances={}, params={"subnet_uuids": ["subnet-1"]})
    applied = {}

    monkeypatch.setattr(IPAMDiscoveryCollectionPlugin, "get_collect_inst", lambda self: task)
    monkeypatch.setattr(
        "apps.cmdb.services.ipam_discovery.apply_ip_discovery_vm_rows",
        lambda collect_task, rows, snapshot_complete=None, scan_summary=None: applied.update(
            {
                "rows": rows,
                "snapshot_complete": snapshot_complete,
                "scan_summary": scan_summary,
            }
        )
        or {"format_data": {"add": [], "update": [], "delete": [], "association": [], "all": 0}},
    )

    runner = IPAMDiscoveryCollectionPlugin(inst_name="", inst_id=None, task_id=7002, snapshot_complete=True)
    now = int(time.time())
    runner.format_data(
        {
            "result": [
                {
                    "metric": {
                        "__name__": "ip_scan_info",
                        "collect_status": "success",
                        "scan_method": "icmp",
                        "scan_outcome": "probe_error",
                        "target_count": "4",
                        "alive_count": "0",
                        "probe_error_count": "4",
                        "error_type": "PermissionError",
                    },
                    "value": [now - 10, "1"],
                },
                {
                    "metric": {
                        "__name__": "ip_info_gauge",
                        "collect_status": "success",
                        "ip_addr": "10.0.1.2",
                        "subnet_uuid": "subnet-1",
                    },
                    "value": [now - 30, "1"],
                },
                {
                    "metric": {
                        "__name__": "ip_scan_info_gauge",
                        "collect_status": "success",
                        "scan_method": "tcp",
                        "scan_outcome": "no_reply",
                        "target_count": "1",
                        "alive_count": "0",
                        "probe_error_count": "0",
                        "error_type": "not an identifier",
                    },
                    "value": [now - 5, "1"],
                },
            ]
        }
    )
    runner.format_metrics()

    assert applied["snapshot_complete"] is True
    assert applied["rows"] == [
        {
            "__name__": "ip_info_gauge",
            "collect_status": "success",
            "ip_addr": "10.0.1.2",
            "subnet_uuid": "subnet-1",
        }
    ]
    assert applied["scan_summary"] == {
        "outcome": "no_reply",
        "scan_method": "tcp",
        "target_count": 1,
        "alive_count": 0,
        "probe_error_count": 0,
    }
    assert runner.result["__task_format_data__"]["ip_scan_summary"] == applied["scan_summary"]
