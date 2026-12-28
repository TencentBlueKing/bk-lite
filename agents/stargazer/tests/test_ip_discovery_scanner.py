# -- coding: utf-8 --
"""IP 发现 collector：TCP 判活、ICMP 判活、并发聚合、best-effort MAC。规格 §13.2/§13.3。"""

import asyncio
import importlib
from unittest.mock import patch

import pytest
from plugins.inputs.ip.ip_discovery_scanner import IPDiscoveryScanner

pytestmark = pytest.mark.unit
SUBNET_UUID = "63e4a531-b6bb-43cc-9eae-8eb8a09f795e"


def _run(coro):
    return asyncio.run(coro)


async def _make_true():
    return True


class TestScanner:
    def test_单次探测超时不读取表单总预算(self):
        scanner = IPDiscoveryScanner(
            {
                "model_id": "ip",
                "scan_method": "icmp",
                "targets": ["10.0.1.10"],
                "timeout": 999,
            }
        )

        assert scanner.timeout == 5

    @pytest.mark.parametrize("port", [-1, 0, 65536, 22.5, True, "not-a-port"])
    def test_拒绝超出tcp端口值域的端口(self, port):
        with pytest.raises(ValueError, match="port must be between 1 and 65535"):
            IPDiscoveryScanner(
                {
                    "model_id": "ip",
                    "scan_method": "tcp",
                    "ports": [port],
                    "targets": ["10.0.1.10"],
                }
            )

    def test_tcp端口值域边界和数字字符串保持兼容(self):
        scanner = IPDiscoveryScanner(
            {
                "model_id": "ip",
                "scan_method": "tcp",
                "ports": [1, " 22 ", "+443", 65535],
                "targets": ["10.0.1.10"],
            }
        )

        assert scanner.ports == [1, 22, 443, 65535]

    def test_拒绝超过运行目标上限的子网(self, monkeypatch):
        monkeypatch.setenv("MAX_TARGETS_PER_RUN", "2")

        with pytest.raises(ValueError, match="MAX_TARGETS_PER_RUN"):
            IPDiscoveryScanner(
                {
                    "model_id": "ip",
                    "scan_method": "icmp",
                    "subnets": [{"subnet_uuid": SUBNET_UUID, "cidr": "10.0.1.0/29"}],
                }
            )

    def test_默认上限覆盖十六位子网且不截断(self, monkeypatch):
        monkeypatch.delenv("MAX_TARGETS_PER_RUN", raising=False)

        scanner = IPDiscoveryScanner(
            {
                "model_id": "ip",
                "scan_method": "icmp",
                "subnets": [{"subnet_uuid": SUBNET_UUID, "cidr": "10.0.0.0/16"}],
            }
        )

        assert scanner.max_targets == 100_000
        assert len(scanner.targets) == 65534
        assert scanner.targets[0]["ip"] == "10.0.0.1"
        assert scanner.targets[-1]["ip"] == "10.0.255.254"

    def test_tcp_任一端口通即判活(self):
        scanner = IPDiscoveryScanner(
            {
                "model_id": "ip",
                "scan_method": "tcp",
                "ports": [22, 80],
                "targets": ["10.0.1.10", "10.0.1.11"],
            }
        )

        async def fake_tcp(ip, port, timeout):
            return ip == "10.0.1.10" and port == 22

        with patch.object(scanner, "_tcp_probe", side_effect=fake_tcp):
            out = _run(scanner.list_all_resources())
        alive = {r["ip"] for r in out["result"]["ip"]}
        assert alive == {"10.0.1.10"}
        assert out["success"] is True

    def test_icmp_判活(self):
        scanner = IPDiscoveryScanner(
            {
                "model_id": "ip",
                "scan_method": "icmp",
                "targets": ["10.0.1.10", "10.0.1.99"],
            }
        )

        async def fake_icmp(ip, timeout):
            return ip == "10.0.1.10"

        with patch.object(scanner, "_icmp_probe", side_effect=fake_icmp):
            out = _run(scanner.list_all_resources())
        assert {r["ip"] for r in out["result"]["ip"]} == {"10.0.1.10"}

    def test_结果带mac字段(self):
        scanner = IPDiscoveryScanner({"model_id": "ip", "scan_method": "icmp", "targets": ["10.0.1.10"]})

        async def fake_icmp(ip, timeout):
            return True

        async def fake_read_mac(_ip):
            return "00:0C:29:3A:7B:88"

        with patch.object(scanner, "_icmp_probe", side_effect=fake_icmp), patch.object(scanner, "_read_mac", side_effect=fake_read_mac):
            out = _run(scanner.list_all_resources())
        assert out["result"]["ip"][0]["mac"] == "00:0C:29:3A:7B:88"

    def test_从子网推导目标并输出ipam字段(self):
        scanner = IPDiscoveryScanner(
            {
                "model_id": "ip",
                "scan_method": "icmp",
                "subnets": [
                    {
                        "subnet_uuid": SUBNET_UUID,
                        "cidr": "10.0.1.0/30",
                        "gateway": "10.0.1.1",
                        "reserved_addresses": [],
                    }
                ],
            }
        )

        async def fake_icmp(ip, timeout):
            return ip == "10.0.1.2"

        async def fake_read_mac(_ip):
            return "00:0C:29:3A:7B:88"

        with patch.object(scanner, "_icmp_probe", side_effect=fake_icmp), patch.object(scanner, "_read_mac", side_effect=fake_read_mac):
            out = _run(scanner.list_all_resources())

        assert out["success"] is True
        assert out["result"]["ip"] == [
            {
                "ip_addr": "10.0.1.2",
                "ip_status": "online",
                "subnet_uuid": SUBNET_UUID,
                "subnet_cidr": "10.0.1.0/30",
                "scan_method": "icmp",
                "auto_collect": "true",
                "mac": "00:0C:29:3A:7B:88",
            }
        ]

    @pytest.mark.asyncio
    async def test_mac查询不阻塞事件循环(self):
        scanner = IPDiscoveryScanner(
            {
                "model_id": "ip",
                "scan_method": "icmp",
                "targets": ["10.0.1.10", "10.0.1.11"],
            }
        )
        ticks = 0

        async def fake_icmp(_ip, _timeout):
            return True

        async def slow_read_mac(_ip):
            await asyncio.sleep(0.05)
            return "00:0C:29:3A:7B:88"

        async def heartbeat():
            nonlocal ticks
            while True:
                ticks += 1
                await asyncio.sleep(0.005)

        heartbeat_task = asyncio.create_task(heartbeat())
        try:
            with patch.object(scanner, "_icmp_probe", side_effect=fake_icmp), patch.object(scanner, "_read_mac", side_effect=slow_read_mac):
                result = await scanner.list_all_resources()
        finally:
            heartbeat_task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await heartbeat_task

        assert len(result["result"]["ip"]) == 2
        assert ticks >= 5

    @pytest.mark.asyncio
    async def test_mac查询使用异步子进程(self, monkeypatch):
        scanner = IPDiscoveryScanner({"model_id": "ip", "targets": ["10.0.1.10"]})
        calls = []

        class Process:
            returncode = 0

            async def communicate(self):
                return b"10.0.1.10 ether 00:0C:29:3A:7B:88 C eth0\n", b""

        async def create_subprocess(*args, **kwargs):
            calls.append((args, kwargs))
            return Process()

        monkeypatch.setattr(asyncio, "create_subprocess_exec", create_subprocess)
        monkeypatch.setattr(scanner, "_icmp_probe", lambda *_args: _make_true())

        result = await scanner.list_all_resources()

        assert result["result"]["ip"][0]["mac"] == "00:0C:29:3A:7B:88"
        assert calls[0][0] == ("arp", "-n", "10.0.1.10")

    @pytest.mark.asyncio
    async def test_mac查询和探测共享同一并发边界(self, monkeypatch):
        scanner = IPDiscoveryScanner({"model_id": "ip", "targets": [f"10.0.1.{index}" for index in range(1, 8)]})
        scanner.concurrency = 2
        active = 0
        peak = 0

        async def fake_icmp(_ip, _timeout):
            return True

        async def fake_read_mac(_ip):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.01)
            active -= 1
            return ""

        monkeypatch.setattr(scanner, "_icmp_probe", fake_icmp)
        monkeypatch.setattr(scanner, "_read_mac", fake_read_mac)

        result = await scanner.list_all_resources()

        assert len(result["result"]["ip"]) == 7
        assert peak <= 2

    def test_没有目标时不探活并记录未执行(self):
        scanner = IPDiscoveryScanner({"model_id": "ip", "scan_method": "icmp"})

        async def fail_if_called(*_args):
            raise AssertionError("empty targets must not probe")

        with patch.object(scanner, "_icmp_probe", side_effect=fail_if_called):
            out = _run(scanner.list_all_resources())

        assert out["result"]["ip"] == []
        assert out["result"]["ip_scan"] == [
            {
                "scan_method": "icmp",
                "scan_outcome": "no_targets",
                "target_count": 0,
                "alive_count": 0,
                "probe_error_count": 0,
            }
        ]

    def test_tcp无应答不同于探活异常(self):
        scanner = IPDiscoveryScanner({"model_id": "ip", "scan_method": "tcp", "ports": [22], "targets": ["10.0.1.10"]})

        async def closed(*_args):
            return False

        with patch.object(scanner, "_tcp_probe", side_effect=closed):
            out = _run(scanner.list_all_resources())

        assert out["result"]["ip"] == []
        assert out["result"]["ip_scan"][0]["scan_outcome"] == "no_reply"
        assert out["result"]["ip_scan"][0]["scan_method"] == "tcp"
        assert out["result"]["ip_scan"][0]["probe_error_count"] == 0

    def test_icmp调用异常单独记为探活失败且不记录异常正文(self, caplog):
        import logging

        scanner = IPDiscoveryScanner({"model_id": "ip", "scan_method": "icmp", "targets": ["10.0.1.10"]})

        async def explode(*_args):
            raise PermissionError("sentinel-raw-socket-secret")

        with caplog.at_level(logging.WARNING), patch.object(scanner, "_icmp_probe", side_effect=explode):
            out = _run(scanner.list_all_resources())

        summary = out["result"]["ip_scan"][0]
        assert out["result"]["ip"] == []
        assert summary["scan_outcome"] == "probe_error"
        assert summary["scan_method"] == "icmp"
        assert summary["probe_error_count"] == 1
        assert summary["error_type"] == "PermissionError"
        assert "sentinel-raw-socket-secret" not in caplog.text
        records = [
            record
            for record in caplog.records
            if record.msg == ("event=ip_scan_finished scan_method=%s outcome=%s target_count=%s alive_count=%s probe_error_count=%s error_type=%s")
        ]
        assert len(records) == 1
        assert records[0].levelno == logging.WARNING
        assert records[0].args == ("icmp", "probe_error", 1, 0, 1, "PermissionError")
        rendered = records[0].getMessage()
        assert "scan_method=icmp" in rendered
        assert "outcome=probe_error" in rendered
        assert "error_type=PermissionError" in rendered
        assert "sentinel-raw-socket-secret" not in rendered

    def test_icmp特权套接字无权限但非特权可通时扫描成功(self):
        from icmplib.exceptions import SocketPermissionError

        scanner = IPDiscoveryScanner({"model_id": "ip", "scan_method": "icmp", "targets": ["127.0.0.1"]})

        class Host:
            is_alive = True

        async def fake_ping(address, count=4, interval=1, timeout=2, id=None, source=None, family=None, privileged=True, **kwargs):
            if privileged:
                raise SocketPermissionError(True)
            return Host()

        async def fake_mac(_ip):
            return ""

        with patch("icmplib.async_ping", side_effect=fake_ping), patch.object(scanner, "_read_mac", side_effect=fake_mac):
            out = _run(scanner.list_all_resources())

        assert out["result"]["ip_scan"][0]["scan_outcome"] == "ok"
        assert out["result"]["ip_scan"][0]["alive_count"] == 1
        assert out["result"]["ip"][0]["ip"] == "127.0.0.1"

    def test_icmp非特权无权限但特权可通时扫描成功(self):
        from icmplib.exceptions import SocketPermissionError

        scanner = IPDiscoveryScanner({"model_id": "ip", "scan_method": "icmp", "targets": ["127.0.0.1"]})

        class Host:
            is_alive = True

        async def fake_ping(address, count=4, interval=1, timeout=2, id=None, source=None, family=None, privileged=True, **kwargs):
            if not privileged:
                raise SocketPermissionError(False)
            return Host()

        async def fake_mac(_ip):
            return ""

        with patch("icmplib.async_ping", side_effect=fake_ping), patch.object(scanner, "_read_mac", side_effect=fake_mac):
            out = _run(scanner.list_all_resources())

        assert out["result"]["ip_scan"][0]["scan_outcome"] == "ok"
        assert out["result"]["ip"][0]["ip"] == "127.0.0.1"

    def test_icmp非特权无应答时不改判为存活(self):
        scanner = IPDiscoveryScanner({"model_id": "ip", "scan_method": "icmp", "targets": ["127.0.0.1"]})

        class DeadHost:
            is_alive = False

        class LiveHost:
            is_alive = True

        async def fake_ping(address, count=4, interval=1, timeout=2, id=None, source=None, family=None, privileged=True, **kwargs):
            if privileged:
                return LiveHost()
            return DeadHost()

        with patch("icmplib.async_ping", side_effect=fake_ping):
            out = _run(scanner.list_all_resources())

        summary = out["result"]["ip_scan"][0]
        assert out["result"]["ip"] == []
        assert summary["scan_outcome"] == "no_reply"
        assert summary["alive_count"] == 0
        assert summary["probe_error_count"] == 0

    def test_icmp两种套接字都无权限时记为探活失败(self):
        from icmplib.exceptions import SocketPermissionError

        scanner = IPDiscoveryScanner({"model_id": "ip", "scan_method": "icmp", "targets": ["127.0.0.1"]})

        async def fake_ping(address, count=4, interval=1, timeout=2, id=None, source=None, family=None, privileged=True, **kwargs):
            raise SocketPermissionError(privileged)

        with patch("icmplib.async_ping", side_effect=fake_ping):
            out = _run(scanner.list_all_resources())

        summary = out["result"]["ip_scan"][0]
        assert out["result"]["ip"] == []
        assert summary["scan_outcome"] == "probe_error"
        assert summary["error_type"] == "SocketPermissionError"
        assert summary["probe_error_count"] == 1


def test_plugin_yml_loads_and_points_to_scanner():
    import os

    import yaml

    path = os.path.join(os.path.dirname(__file__), "..", "plugins", "inputs", "ip", "plugin.yml")
    cfg = yaml.safe_load(open(os.path.abspath(path), encoding="utf-8"))
    assert cfg["metadata"]["model_id"] == "ip"
    proto = cfg["executors"]["protocol"]
    assert proto["collector"]["class"] == "IPDiscoveryScanner"
    assert proto["collector"]["module"] == "plugins.inputs.ip.ip_discovery_scanner"
    collector_module = importlib.import_module(proto["collector"]["module"])
    assert getattr(collector_module, proto["collector"]["class"]) is IPDiscoveryScanner
