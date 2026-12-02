"""IP 扫描结论必须随指标上报，服务端才能按 instance_id 读回。"""

import asyncio
from unittest.mock import patch

from core.collection.influx_line import parse_influx_line
from plugins.base_utils import convert_to_prometheus_format
from plugins.inputs.ip.ip_discovery_scanner import IPDiscoveryScanner
from service.collection_service import CollectionService
from tasks.utils.nats_helper import convert_prometheus_to_influx


def _publish(result):
    service = CollectionService(
        {
            "model_id": "ip",
            "plugin_name": "ip_discovery",
            "tags": {
                "instance_id": "cmdb_42",
                "collect_type": "cmdb",
                "instance_type": "ip",
                "config_type": "ip",
            },
        }
    )
    prometheus = convert_to_prometheus_format(service._process_result(result))
    lines = convert_prometheus_to_influx(prometheus, service.params)
    parsed = [parse_influx_line(line) for line in lines]
    assert all(item is not None for item in parsed)
    return prometheus, parsed


def _rows(parsed, measurement):
    return [tags for name, tags, _fields, _timestamp in parsed if name == measurement]


def test_没有应答的icmp结论进入可查询指标且不含异常正文():
    scanner = IPDiscoveryScanner(
        {
            "model_id": "ip",
            "scan_method": "icmp",
            "targets": ["10.0.1.10"],
        }
    )

    async def unanswered(_ip, _timeout):
        return False

    with patch.object(scanner, "_icmp_probe", side_effect=unanswered):
        result = asyncio.run(scanner.list_all_resources())

    prometheus, parsed = _publish(result)
    scans = _rows(parsed, "ip_scan_info")
    ips = _rows(parsed, "ip_info")

    assert result["result"]["ip"] == []
    assert len(scans) == 1
    assert scans[0]["instance_id"] == "cmdb_42"
    assert scans[0]["scan_method"] == "icmp"
    assert scans[0]["scan_outcome"] == "no_reply"
    assert scans[0]["target_count"] == "1"
    assert scans[0]["alive_count"] == "0"
    assert scans[0]["probe_error_count"] == "0"
    assert "error_type" not in scans[0]
    assert ips == [] or all("ip_addr" not in row for row in ips)
    assert "sentinel-raw-socket-secret" not in prometheus


def test_icmp异常和存活地址同时存在时结论仍是成功():
    scanner = IPDiscoveryScanner(
        {
            "model_id": "ip",
            "scan_method": "icmp",
            "targets": ["10.0.1.10", "10.0.1.11"],
        }
    )

    async def mixed(ip, _timeout):
        if ip == "10.0.1.11":
            raise PermissionError("sentinel-raw-socket-secret")
        return True

    async def mac(_ip):
        return "00:0C:29:3A:7B:88"

    with patch.object(scanner, "_icmp_probe", side_effect=mixed), patch.object(scanner, "_read_mac", side_effect=mac):
        result = asyncio.run(scanner.list_all_resources())

    prometheus, parsed = _publish(result)
    scans = _rows(parsed, "ip_scan_info")
    ips = _rows(parsed, "ip_info")

    assert [row["ip"] for row in result["result"]["ip"]] == ["10.0.1.10"]
    assert scans[0]["scan_outcome"] == "ok"
    assert scans[0]["scan_method"] == "icmp"
    assert scans[0]["target_count"] == "2"
    assert scans[0]["alive_count"] == "1"
    assert scans[0]["probe_error_count"] == "1"
    assert scans[0]["instance_id"] == "cmdb_42"
    assert "error_type" not in scans[0]
    assert ips[0]["ip"] == "10.0.1.10"
    assert ips[0]["instance_id"] == "cmdb_42"
    assert "sentinel-raw-socket-secret" not in prometheus
    assert all("sentinel-raw-socket-secret" not in line for line in (str(parsed)))


def test_tcp未执行和探活失败使用各自的结论():
    empty = IPDiscoveryScanner({"model_id": "ip", "scan_method": "tcp"})
    failed = IPDiscoveryScanner({"model_id": "ip", "scan_method": "icmp", "targets": ["10.0.1.10"]})

    async def explode(_ip, _timeout):
        raise TimeoutError("sentinel-raw-socket-secret")

    empty_result = asyncio.run(empty.list_all_resources())
    with patch.object(failed, "_icmp_probe", side_effect=explode):
        failed_result = asyncio.run(failed.list_all_resources())

    _, empty_parsed = _publish(empty_result)
    failed_text, failed_parsed = _publish(failed_result)
    empty_scan = _rows(empty_parsed, "ip_scan_info")[0]
    failed_scan = _rows(failed_parsed, "ip_scan_info")[0]

    assert empty_scan["scan_method"] == "tcp"
    assert empty_scan["scan_outcome"] == "no_targets"
    assert empty_scan["target_count"] == "0"
    assert failed_scan["scan_method"] == "icmp"
    assert failed_scan["scan_outcome"] == "probe_error"
    assert failed_scan["error_type"] == "TimeoutError"
    assert failed_scan["probe_error_count"] == "1"
    assert "sentinel-raw-socket-secret" not in failed_text
