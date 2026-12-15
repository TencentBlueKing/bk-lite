"""OceanBase OCP v2 mock。联调用，覆盖压缩后的官方推荐集。"""

from __future__ import annotations

import argparse
import base64
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from common.monitor_plugins.oceanbase.dimensions import PRIORITY_METRICS

DEFAULT_USERNAME = "admin"
DEFAULT_PASSWORD = "Admin@ocp"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 18080

CLUSTER = {
    "id": 1,
    "name": "ob-cluster-1",
    "obClusterId": 1001,
    "obVersion": "4.2.1",
    "status": "RUNNING",
    "serverCount": 2,
    "tenantCount": 2,
    "tenants": [
        {"id": 1, "name": "sys"},
        {"id": 1001, "name": "biz"},
    ],
}

# Full compressed allowlist plus one extra OCP key the collector must drop.
CATALOG = {dimension: sorted(keys) for dimension, keys in PRIORITY_METRICS.items()}
CATALOG["OCP"] = sorted(set(CATALOG["OCP"]) | {"ocp_disk_percent"})

VALUES = {key: 1.0 for keys in PRIORITY_METRICS.values() for key in keys}
VALUES.update(
    {
        "sql_all_count": 128.5,
        "tps": 42.0,
        "cpu_percent": 37.5,
        "memory_percent": 61.2,
        "sql_all_rt": 850.0,
        "ob_tenant_cpu_percent": 22.0,
        "ob_memory_percent": 45.0,
        "ob_tenant_disk_used_percentage": 33.0,
        "ob_tenant_log_disk_used_percentage": 18.0,
        "memstore_percent": 41.0,
        "host_disk_used_percent": 48.0,
        "active_session": 6.0,
        "all_session": 19.0,
        "client_connection_used_percent": 4.0,
        "server_connection_used_percent": 7.0,
        "obproxy_process_cpu_percent": 8.0,
        "observer_process_cpu_percent": 11.0,
        "ocp_jvm_heap_memory_used_percent": 55.0,
        "ocp_disk_percent": 12.0,
        "ntp_offset_milliseconds": 2.5,
        "io_util": 21.0,
        "io_qusize": 3.0,
        "ob_cpu_assigned_percentage": 72.0,
        "ob_memory_assigned_percentage": 68.0,
        "tablet_count": 240.0,
        "primary_leaders_cnt": 12.0,
        "request_total": 96.0,
        "request_cost": 410.0,
        "transaction_total": 31.0,
        "error_response": 0.0,
        "current_session_client": 14.0,
        "standby_tenant_delay_seconds": 12.0,
        "standby_tenant_restore_status_code": 0.0,
    }
)

# Excel-recommended types that the HKAA zip actually saw as events.
# Targets match series_for() identities so collector fan-out is testable.
ACTIVE_ALARMS = (
    {
        "alarmType": "ob_cluster_exists_inactive_server",
        "alarmTarget": {"scope": "Cluster", "includeTargets": [{"cluster": {"name": "ob-cluster-1"}}]},
        "labels": {"ob_cluster_name": "ob-cluster-1"},
    },
    {
        "alarmType": "ob_server_cannot_connect_arbitration",
        "alarmTarget": {"scope": "Cluster", "includeTargets": [{"cluster": {"name": "ob-cluster-1"}}]},
        "labels": {"ob_cluster_name": "ob-cluster-1"},
    },
    {
        "alarmType": "ob_tenant_log_stream_degraded",
        "alarmTarget": {
            "scope": "Tenant",
            "includeTargets": [{"cluster": {"name": "ob-cluster-1"}, "tenants": [{"name": "biz"}]}],
        },
        "labels": {"ob_cluster_name": "ob-cluster-1", "tenant_name": "biz"},
    },
    {
        "alarmType": "ob_tenant_log_stream_replica_absent",
        "alarmTarget": {
            "scope": "Tenant",
            "includeTargets": [{"cluster": {"name": "ob-cluster-1"}, "tenants": [{"name": "biz"}]}],
        },
        "labels": {"ob_cluster_name": "ob-cluster-1", "tenant_name": "biz"},
    },
    {
        "alarmType": "ob_host_invalid_disk_exists",
        "alarmTarget": {"scope": "Host", "includeTargets": [{"hosts": [{"hostIp": "10.0.0.11"}]}]},
        "labels": {"svr_ip": "10.0.0.11", "ob_cluster_name": "ob-cluster-1"},
    },
    {
        "alarmType": "obproxy_cannot_connected",
        "alarmTarget": {"scope": "Host", "includeTargets": [{"hosts": [{"hostIp": "10.0.0.12"}]}]},
        "labels": {"obproxy_cluster": "obproxy-1", "svr_ip": "10.0.0.12"},
    },
    {
        "alarmType": "inc_backup_delay",
        "alarmTarget": {"scope": "Backup", "includeTargets": [{}]},
        "labels": {
            "ob_cluster_name": "ob-cluster-1",
            "ob_cluster": "ob-cluster-1",
            "tenant_name": "biz",
            "ob_tenant": "biz",
            "alarm_scope": "Backup",
        },
        "targetLabels": {"tenant_name": "biz", "ob_cluster": "ob-cluster-1"},
    },
)


def _now_seconds() -> int:
    return int(time.time())


def _ocp_ok(data: Any) -> dict:
    return {"successful": True, "status": 200, "data": data, "duration": 1, "traceId": "mock"}


def _page(items: list, page: int, size: int) -> dict:
    total = len(items)
    start = (page - 1) * size
    chunk = items[start : start + size]
    total_pages = max(1, (total + size - 1) // size)
    return {
        "contents": chunk,
        "page": {
            "number": page,
            "size": size,
            "totalElements": total,
            "totalPages": total_pages,
        },
    }


def metric_groups(scope: str) -> list[dict]:
    dimension = "ODP" if scope == "OBPROXY" else scope
    extra = ("OBSERVER", "UNIT", "OCP") if dimension == "CLUSTER" else ()
    dims = (dimension, *extra)
    return [
        {
            "class": "mock",
            "defaultDimension": dimension,
            "metricGroups": [
                {
                    "dimension": dim,
                    "metrics": [{"key": key, "name": key} for key in (CATALOG.get(dim) or [])],
                }
                for dim in dims
            ],
        }
    ]


def series_for(dimension: str, metrics: list[str]) -> list[dict]:
    point = {"timestamp": _now_seconds()}
    for key in metrics:
        if key in VALUES:
            point[key] = VALUES[key]
    if dimension == "CLUSTER":
        labels = {"app": "OB", "ob_cluster_name": "ob-cluster-1", "ob_cluster_id": "1001"}
    elif dimension == "TENANT":
        return [
            {
                "app": "OB",
                "ob_cluster_name": "ob-cluster-1",
                "ob_cluster_id": "1001",
                "tenant_name": tenant,
                "data": [point],
            }
            for tenant in ("sys", "biz")
        ]
    elif dimension == "HOST":
        labels = {"app": "HOST", "svr_ip": "10.0.0.11"}
    elif dimension == "OBSERVER":
        labels = {
            "app": "OB",
            "ob_cluster_name": "ob-cluster-1",
            "ob_cluster_id": "1001",
            "svr_ip": "10.0.0.11",
            "svr_port": "2882",
        }
    elif dimension == "UNIT":
        labels = {
            "app": "OB",
            "ob_cluster_name": "ob-cluster-1",
            "ob_cluster_id": "1001",
            "tenant_name": "biz",
            "svr_ip": "10.0.0.11",
        }
    elif dimension == "ODP":
        labels = {"app": "ODP", "obproxy_cluster": "obproxy-1", "svr_ip": "10.0.0.12"}
    elif dimension == "OCP":
        labels = {"app": "OCP", "svr_ip": "10.0.0.10"}
    else:
        labels = {"app": dimension}
    return [{**labels, "data": [point]}]


class OceanBaseOcpMockServer:
    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        username: str = DEFAULT_USERNAME,
        password: str = DEFAULT_PASSWORD,
    ):
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        handler = self._handler()
        self._httpd = ThreadingHTTPServer((host, port), handler)
        self.port = self._httpd.server_address[1]
        self._thread: threading.Thread | None = None

    def _handler(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def _unauthorized(self):
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="ocp"')
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"successful":false,"status":401}')

            def _json(self, payload: dict, status: int = 200):
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                parsed = urlparse(self.path)
                auth = self.headers.get("Authorization") or ""
                expected = "Basic " + base64.b64encode(f"{server.username}:{server.password}".encode()).decode()
                if auth != expected:
                    self._unauthorized()
                    return
                query = {key: values[0] if values else "" for key, values in parse_qs(parsed.query).items()}
                page = int(query.get("page") or 1)
                size = int(query.get("size") or 100)
                path = parsed.path.rstrip("/") or "/"

                if path == "/api/v2/ob/clusters":
                    self._json(_ocp_ok(_page([CLUSTER], page, size)))
                    return
                if path == "/api/v2/alarm/alarms/actived":
                    alarms = [{"id": index, "status": "ACTIVE", "level": 2, **payload} for index, payload in enumerate(ACTIVE_ALARMS, start=1)]
                    self._json(_ocp_ok(_page(alarms, page, size)))
                    return
                if path == "/api/v2/monitor/metricGroups":
                    scope = (query.get("scope") or "CLUSTER").upper()
                    self._json(_ocp_ok(_page(metric_groups(scope), page, size)))
                    return
                if path == "/api/v2/monitor/metricsWithLabel":
                    metrics = [item for item in (query.get("metrics") or "").split(",") if item]
                    labels = query.get("labels") or ""
                    dimension = "CLUSTER"
                    if "app:host" in labels.lower():
                        dimension = "HOST"
                    elif "app:obproxy" in labels.lower():
                        dimension = "ODP"
                    elif "app:ocp" in labels.lower():
                        dimension = "OCP"
                    elif "tenant_name" in (query.get("groupBy") or ""):
                        if "svr_ip" in (query.get("groupBy") or ""):
                            dimension = "UNIT"
                        else:
                            dimension = "TENANT"
                    elif "svr_ip" in (query.get("groupBy") or "") and "app:ob" in labels.lower():
                        dimension = "OBSERVER"
                    self._json(_ocp_ok({"contents": series_for(dimension, metrics)}))
                    return
                self._json({"successful": False, "status": 404, "message": path}, status=404)

        return Handler

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def start(self) -> None:
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        deadline = time.time() + 2
        while time.time() < deadline:
            try:
                with __import__("socket").create_connection((self.host, self.port), timeout=0.1):
                    return
            except OSError:
                time.sleep(0.02)

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        if self._thread:
            self._thread.join(timeout=2)

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OceanBase OCP mock")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--username", default=DEFAULT_USERNAME)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    args = parser.parse_args(argv)
    server = OceanBaseOcpMockServer(args.host, args.port, args.username, args.password)
    print(f"oceanbase ocp mock listening on {server.base_url}", flush=True)
    try:
        server.start()
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return 0
