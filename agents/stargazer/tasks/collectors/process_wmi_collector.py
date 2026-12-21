"""通过现有 Windows WMI 远程链路采集目标机进程指标。"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from .base_collector import BaseCollector
from .host_wmi.client import WmiClient
from .host_wmi.errors import classify_wmi_error
from .process_metrics import (
    aggregate_matched_processes,
    build_process_payload,
    compile_process_pattern,
    process_matches,
    process_result_to_prometheus,
)

logger = logging.getLogger("stargazer.process_wmi")

_LISTEN_STATE = 2
_LOOPBACK_ADDRESSES = {"127.0.0.1", "0.0.0.0", "::", "::1", "[::]", "[::1]"}


def _to_int(value: Any, default: int = 0) -> int:
    try:
        return int(value or default)
    except (TypeError, ValueError):
        return default


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class ProcessWmiCollector(BaseCollector):
    def _client(self, namespace: str | None = None) -> WmiClient:
        return WmiClient(
            host=self.params["host"],
            username=self.params["username"],
            password=self.params["password"],
            namespace=namespace or self.params.get("namespace") or "root\\cimv2",
            timeout=int(self.params.get("timeout") or 60),
        )

    async def collect(self) -> str:
        return await asyncio.to_thread(self._collect_sync)

    def _collect_sync(self) -> str:
        payload = build_process_payload(
            pattern=self.params.get("pattern"),
            process_name=self.params.get("process_name"),
            ports=self.params.get("ports"),
            probe_address=self.params.get("probe_address"),
        )
        host = self.params.get("host")
        logger.info("event=process_wmi_collect_start host=%s", host)
        client = self._client()
        try:
            client.connect()
        except Exception as error:
            error_type = classify_wmi_error(error)
            logger.error(
                "event=process_wmi_connect_failed host=%s failed_stage=connect error_type=%s",
                host,
                error_type,
                exc_info=True,
            )
            raise

        try:
            result = self._collect_processes(client, payload)
            result["ports"] = self._probe_ports(payload)
        finally:
            client.close()

        tags = dict(self.params.get("tags") or {})
        tags.setdefault("config_type", "windows_wmi")
        return process_result_to_prometheus(
            result,
            tags=tags,
            process_name=payload["process_name"],
            pattern=payload["pattern"],
            timestamp_ms=int(time.time() * 1000),
        )

    def _collect_processes(self, client: WmiClient, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            compiled = compile_process_pattern(payload["pattern"])
        except ValueError:
            return {"lookup_ok": False, "matched_count": 0, "ports": []}

        processes = client.query("SELECT ProcessId, Name, CommandLine, WorkingSetSize, ThreadCount, HandleCount FROM Win32_Process")
        perf_rows = client.query(
            "SELECT IDProcess, PercentProcessorTime, WorkingSet, ThreadCount, HandleCount FROM Win32_PerfFormattedData_PerfProc_Process"
        )
        os_rows = client.query("SELECT TotalVisibleMemorySize FROM Win32_OperatingSystem")
        total_mem = _to_int((os_rows[0] if os_rows else {}).get("TotalVisibleMemorySize")) * 1024
        perf_by_pid = {_to_int(row.get("IDProcess")): row for row in perf_rows}

        matched_rows = []
        for proc in processes:
            if not process_matches(compiled, proc.get("Name"), proc.get("CommandLine")):
                continue
            pid = _to_int(proc.get("ProcessId"))
            perf = perf_by_pid.get(pid) or {}
            rss = _to_int(perf.get("WorkingSet"), _to_int(proc.get("WorkingSetSize")))
            memory_usage = (rss / total_mem * 100) if total_mem else 0.0
            matched_rows.append(
                {
                    "cpu_usage": _to_float(perf.get("PercentProcessorTime")),
                    "memory_usage": memory_usage,
                    "memory_rss": rss,
                    "num_threads": _to_int(perf.get("ThreadCount"), _to_int(proc.get("ThreadCount"))),
                    "num_fds": _to_int(perf.get("HandleCount"), _to_int(proc.get("HandleCount"))),
                }
            )
        return aggregate_matched_processes(matched_rows)

    def _probe_ports(self, payload: dict[str, Any]) -> list[dict[str, Any]]:
        ports = payload.get("ports") or []
        if not ports:
            return []
        probe_address = payload["probe_address"]
        client = self._client("root\\StandardCimv2")
        results = []
        try:
            client.connect()
            rows = client.query("SELECT LocalAddress, LocalPort, State FROM MSFT_NetTCPConnection")
        except Exception:
            logger.warning(
                "event=process_wmi_port_probe_failed host=%s failed_stage=port_probe error_type=wmi_query_failed",
                self.params.get("host"),
            )
            return [{"port": port, "result_code": 2} for port in ports]
        finally:
            client.close()

        listening = []
        for row in rows:
            if _to_int(row.get("State")) != _LISTEN_STATE:
                continue
            listening.append((str(row.get("LocalAddress") or "").strip(), str(row.get("LocalPort") or "").strip()))

        for port in ports:
            alive = False
            for address, local_port in listening:
                if local_port != str(port):
                    continue
                if address == probe_address or address in {"0.0.0.0", "::"}:
                    alive = True
                    break
                if probe_address in _LOOPBACK_ADDRESSES and address in _LOOPBACK_ADDRESSES:
                    alive = True
                    break
            results.append({"port": port, "result_code": 0 if alive else 2})
        return results
