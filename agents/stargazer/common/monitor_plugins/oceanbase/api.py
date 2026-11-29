"""OceanBase Cloud Platform (OCP) v2 monitor client.

Collects the official metric list via /api/v2/monitor/metricsWithLabel
and inventory via /api/v2/ob/clusters. Basic Auth, same contract as the
handoff sampler.
"""

from __future__ import annotations

import base64
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

import httpx

from .dimensions import (
    CATALOG_SCOPES,
    DIMENSIONS,
    METRIC_BATCH,
    OBJECT_RESOURCE_TYPE,
    RECOMMENDED_ALARM_OBJECT,
    RELAY_ALARM_TYPES,
    RESOURCE_TYPE,
    alarm_metric_key,
    filter_priority_catalog,
)

METRIC_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_:]*\Z")
DEFAULT_TIMEOUT = 60
DEFAULT_WINDOW_MINUTES = 5
MAX_WORKERS = 4


class OcpAuthError(Exception):
    """OCP rejected Basic Auth."""


class OcpRequestError(Exception):
    """OCP request failed after retries."""


def _normalize_base_url(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        return ""
    if "://" not in text:
        text = f"https://{text}"
    parsed = urlparse(text)
    if not parsed.hostname:
        return text.rstrip("/")
    netloc = parsed.netloc
    return f"{parsed.scheme}://{netloc}"


def _ocp_timestamp(value: datetime) -> str:
    return value.isoformat(timespec="milliseconds")


def _ms(timestamp: Any) -> int | None:
    try:
        value = int(timestamp)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    if value < 10**12:
        return value * 1000
    return value


def _rows(document: dict) -> Any:
    data = document.get("data")
    if isinstance(data, dict):
        return data.get("contents")
    return data


def _objects(values: Any):
    if isinstance(values, list):
        for item in values:
            if isinstance(item, dict):
                yield item
    elif isinstance(values, dict):
        yield values


def resource_id_for(dimension: str, series: dict) -> str:
    cluster = str(series.get("ob_cluster_name") or series.get("ob_cluster_id") or "").strip()
    tenant = str(series.get("tenant_name") or series.get("tenant_id") or "").strip()
    svr_ip = str(series.get("svr_ip") or "").strip()
    svr_port = str(series.get("svr_port") or "").strip()
    proxy = str(series.get("obproxy_cluster") or "").strip()
    if dimension in {"HOST", "AGENT"}:
        return svr_ip or "unknown-host"
    if dimension == "OCP":
        return svr_ip or "ocp"
    if dimension in {"CLUSTER", "BINLOG"}:
        return cluster or "unknown-cluster"
    if dimension in {"TENANT", "LOG_SERVICE"}:
        return ":".join(part for part in (cluster, tenant) if part) or "unknown-tenant"
    if dimension == "OBSERVER":
        host = ":".join(part for part in (svr_ip, svr_port) if part)
        return ":".join(part for part in (cluster, host) if part) or "unknown-observer"
    if dimension == "UNIT":
        host = ":".join(part for part in (svr_ip, svr_port) if part)
        return ":".join(part for part in (cluster, tenant, host) if part) or "unknown-unit"
    if dimension == "ODP":
        return ":".join(part for part in (proxy, svr_ip) if part) or "unknown-proxy"
    return cluster or svr_ip or "unknown"


def extra_dims(series: dict) -> tuple[tuple[str, str], ...]:
    dims = []
    for key in (
        "ob_cluster_name",
        "ob_cluster_id",
        "tenant_name",
        "tenant_id",
        "svr_ip",
        "svr_port",
        "obproxy_cluster",
    ):
        value = series.get(key)
        if value not in (None, ""):
            dims.append((key, str(value)))
    return tuple(dims)


def gauge_name(metric_key: str) -> str:
    # Prometheus names must not already end with _gauge: NATS ingest stores TYPE as
    # the field name, so `sql_all_count` + gauge becomes `sql_all_count_gauge` in VM.
    if metric_key.endswith("_gauge"):
        return metric_key[: -len("_gauge")]
    return metric_key


def _alarm_labels(alarm: dict) -> dict[str, Any]:
    labels = alarm.get("labels") if isinstance(alarm.get("labels"), dict) else {}
    target_labels = alarm.get("targetLabels") if isinstance(alarm.get("targetLabels"), dict) else {}
    merged = dict(target_labels)
    merged.update(labels)
    return merged


def _alarm_field(alarm: dict, *keys: str) -> str:
    labels = _alarm_labels(alarm)
    for key in keys:
        value = labels.get(key)
        if value not in (None, ""):
            return str(value).strip()
    return ""


def _include_targets(alarm: dict) -> list[dict]:
    target = alarm.get("alarmTarget") if isinstance(alarm.get("alarmTarget"), dict) else {}
    blocks = target.get("includeTargets") or []
    return [block for block in blocks if isinstance(block, dict)]


def _alarm_host_ip(alarm: dict) -> str:
    ip = _alarm_field(alarm, "svr_ip", "host")
    if ip:
        return ip
    for block in _include_targets(alarm):
        for host in block.get("hosts") or []:
            if not isinstance(host, dict):
                continue
            value = host.get("hostIp") or host.get("ip")
            if value not in (None, ""):
                return str(value).strip()
    return ""


def _alarm_cluster_name(alarm: dict) -> str:
    name = _alarm_field(alarm, "ob_cluster_name", "obregion", "ob_cluster")
    if name:
        return name
    for block in _include_targets(alarm):
        cluster = block.get("cluster") if isinstance(block.get("cluster"), dict) else {}
        value = cluster.get("name")
        if value not in (None, ""):
            return str(value).strip()
    return ""


def _alarm_tenant_name(alarm: dict) -> str:
    name = _alarm_field(alarm, "tenant_name", "ob_tenant")
    if name:
        return name
    for block in _include_targets(alarm):
        for tenant in block.get("tenants") or []:
            if not isinstance(tenant, dict):
                continue
            value = tenant.get("name")
            if value not in (None, ""):
                return str(value).strip()
    return ""


def _alarm_proxy_cluster(alarm: dict) -> str:
    name = _alarm_field(alarm, "obproxy_cluster")
    if name:
        return name
    for block in _include_targets(alarm):
        cluster = block.get("obproxyCluster") if isinstance(block.get("obproxyCluster"), dict) else {}
        value = cluster.get("name")
        if value not in (None, ""):
            return str(value).strip()
    return ""


def alarm_resource(alarm: dict, object_name: str, ocp_instance_id: str) -> tuple[str, str]:
    resource_type = OBJECT_RESOURCE_TYPE[object_name]
    if object_name == "OceanBase Host":
        return _alarm_host_ip(alarm) or "unknown-host", resource_type
    if object_name == "OceanBase Cluster":
        return _alarm_cluster_name(alarm) or "unknown-cluster", resource_type
    if object_name == "OceanBase Tenant":
        rid = ":".join(part for part in (_alarm_cluster_name(alarm), _alarm_tenant_name(alarm)) if part)
        return rid or "unknown-tenant", resource_type
    if object_name == "OceanBase Proxy":
        rid = ":".join(part for part in (_alarm_proxy_cluster(alarm), _alarm_host_ip(alarm)) if part)
        return rid or "unknown-proxy", resource_type
    return ocp_instance_id, resource_type


def apply_recommended_alarms(
    metric_dict: dict[tuple[str, str], dict[str, Any]],
    alarms: list[dict],
    *,
    instance_id: str,
) -> None:
    counts: dict[tuple[str, str, str], float] = defaultdict(float)
    for alarm in alarms:
        labels = _alarm_labels(alarm)
        alarm_type = alarm.get("alarmType") or labels.get("alarm_type")
        if alarm_type not in RELAY_ALARM_TYPES:
            continue
        object_name = RECOMMENDED_ALARM_OBJECT[alarm_type]
        rid, resource_type = alarm_resource(alarm, object_name, instance_id)
        counts[(rid, resource_type, alarm_metric_key(alarm_type))] += 1.0

    for (rid, resource_type, key), count in counts.items():
        metric_dict.setdefault((rid, resource_type), {})[key] = [(None, count)]

    types_by_object: dict[str, list[str]] = defaultdict(list)
    for alarm_type in RELAY_ALARM_TYPES:
        types_by_object[RECOMMENDED_ALARM_OBJECT[alarm_type]].append(alarm_type)

    for object_name, alarm_types in types_by_object.items():
        resource_type = OBJECT_RESOURCE_TYPE[object_name]
        rids = {rid for (rid, rtype) in metric_dict if rtype == resource_type}
        if object_name == "OceanBase OCP":
            rids.add(instance_id)
        for rid in rids:
            bucket = metric_dict.setdefault((rid, resource_type), {})
            for alarm_type in alarm_types:
                bucket.setdefault(alarm_metric_key(alarm_type), [(None, 0.0)])


class OcpMonitorClient:
    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        *,
        timeout: int = DEFAULT_TIMEOUT,
        verify_tls: bool = False,
        window_minutes: int = DEFAULT_WINDOW_MINUTES,
    ):
        self.base_url = _normalize_base_url(base_url)
        self.username = username or ""
        self.password = password or ""
        self.timeout = timeout
        self.verify_tls = verify_tls
        self.window_minutes = window_minutes
        token = base64.b64encode(f"{self.username}:{self.password}".encode()).decode()
        self._headers = {
            "Authorization": f"Basic {token}",
            "Accept": "application/json",
        }
        self._client = httpx.Client(
            base_url=self.base_url,
            headers=self._headers,
            timeout=timeout,
            verify=verify_tls,
            follow_redirects=False,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def request(self, path: str, params: dict | None = None) -> dict:
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                response = self._client.get(path, params=params or {})
            except httpx.HTTPError as error:
                last_error = error
                continue
            if response.status_code == 401:
                raise OcpAuthError("OCP rejected Basic Auth")
            if response.status_code in (429, 502, 503, 504) and attempt == 0:
                continue
            if response.status_code >= 400:
                raise OcpRequestError(f"HTTP {response.status_code} {path}")
            try:
                document = response.json()
            except ValueError as error:
                raise OcpRequestError(f"invalid JSON {path}") from error
            if not isinstance(document, dict):
                raise OcpRequestError(f"OCP response is not an object {path}")
            if document.get("successful") is False:
                raise OcpRequestError(f"OCP request failed {path}")
            return document
        raise OcpRequestError(f"transport failed {path}: {type(last_error).__name__ if last_error else 'unknown'}")

    def paged(self, path: str, params: dict | None = None, *, allow_object: bool = False) -> list:
        collected: list = []
        for page in range(1, 51):
            query = {**(params or {}), "page": page, "size": 100}
            document = self.request(path, query)
            data = document.get("data")
            items = _rows(document)
            pagination = data.get("page") if isinstance(data, dict) else None
            if not isinstance(items, list):
                if allow_object and page == 1 and isinstance(data, dict):
                    return [data]
                break
            collected.extend(items)
            if not isinstance(pagination, dict):
                break
            total_pages = pagination.get("totalPages", pagination.get("totalPage"))
            if not isinstance(total_pages, int) or page >= total_pages:
                break
            if not items:
                break
        return collected

    def probe(self) -> dict:
        document = self.request("/api/v2/ob/clusters", {"page": 1, "size": 1})
        if document.get("successful") is not True:
            raise OcpRequestError("OCP probe did not return successful=true")
        return document

    def list_clusters(self) -> list[dict]:
        return [item for item in self.paged("/api/v2/ob/clusters") if isinstance(item, dict)]

    def list_active_alarms(self) -> list[dict]:
        return [item for item in self.paged("/api/v2/alarm/alarms/actived") if isinstance(item, dict)]

    def catalog(self) -> dict[str, set[str]]:
        groups: dict[str, set[str]] = defaultdict(set)
        for scope in CATALOG_SCOPES:
            params = {"scope": scope, "type": "NORMAL"}
            if scope == "OBPROXY":
                params["target"] = "OBPROXY"
            classes = self.paged("/api/v2/monitor/metricGroups", params)
            for metric_class in _objects(classes):
                for group in _objects(metric_class.get("metricGroups") or []):
                    dimension = str(group.get("dimension") or metric_class.get("defaultDimension") or scope).upper()
                    for metric in _objects(group.get("metrics") or []):
                        key = metric.get("key")
                        if isinstance(key, str) and METRIC_KEY.fullmatch(key):
                            groups[dimension].add(key)
        return groups

    def timeseries(self, dimension: str, metrics: list[str], *, now: datetime | None = None) -> list[dict]:
        if not metrics or dimension not in DIMENSIONS:
            return []
        app, labels = DIMENSIONS[dimension]
        end = now or datetime.now(timezone.utc)
        start = end - timedelta(minutes=self.window_minutes)
        params = {
            "startTime": _ocp_timestamp(start),
            "endTime": _ocp_timestamp(end),
            "interval": 60,
            "metrics": ",".join(metrics),
            "labels": f"app:{app}",
            "groupBy": ",".join(("app", *labels)),
        }
        try:
            document = self.request("/api/v2/monitor/metricsWithLabel", params)
        except OcpRequestError:
            if len(metrics) <= 1:
                return []
            middle = len(metrics) // 2
            return self.timeseries(dimension, metrics[:middle], now=end) + self.timeseries(dimension, metrics[middle:], now=end)
        return [item for item in _objects(_rows(document) or [])]

    def collect_metric_dict(
        self,
        *,
        instance_id: str,
        catalog: dict[str, set[str]] | None = None,
    ) -> dict[tuple[str, str], dict[str, Any]]:
        metric_dict: dict[tuple[str, str], dict[str, Any]] = {}
        clusters = self.list_clusters()
        alarms = self.list_active_alarms()
        keys_by_dimension = filter_priority_catalog(catalog if catalog is not None else self.catalog())

        ocp_key = (instance_id, "oceanbase_ocp")
        metric_dict[ocp_key] = {
            "oceanbase_cluster_count": [(None, float(len(clusters)))],
            "oceanbase_tenant_count": [(None, float(sum(len(cluster.get("tenants") or []) for cluster in clusters)))],
            "oceanbase_observer_count": [(None, float(sum(int(cluster.get("serverCount") or 0) for cluster in clusters)))],
            "oceanbase_active_alarm_count": [(None, float(len(alarms)))],
        }
        for cluster in clusters:
            cluster_name = str(cluster.get("name") or "").strip()
            if not cluster_name:
                continue
            metric_dict.setdefault((cluster_name, "oceanbase_cluster"), {})
            for tenant in cluster.get("tenants") or []:
                if not isinstance(tenant, dict):
                    continue
                tenant_name = str(tenant.get("name") or "").strip()
                if tenant_name:
                    metric_dict.setdefault((f"{cluster_name}:{tenant_name}", "oceanbase_tenant"), {})

        jobs: list[tuple[str, list[str]]] = []
        for dimension, keys in sorted(keys_by_dimension.items()):
            if dimension not in DIMENSIONS:
                continue
            ordered = sorted(key for key in keys if METRIC_KEY.fullmatch(key))
            for offset in range(0, len(ordered), METRIC_BATCH):
                jobs.append((dimension, ordered[offset : offset + METRIC_BATCH]))

        def _run(job: tuple[str, list[str]]) -> tuple[str, list[str], list[dict]]:
            dimension, batch = job
            return dimension, batch, self.timeseries(dimension, batch)

        results: list[tuple[str, list[str], list[dict]]] = []
        if jobs:
            workers = min(MAX_WORKERS, len(jobs))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(_run, job) for job in jobs]
                for future in as_completed(futures):
                    results.append(future.result())

        for dimension, batch, series_list in results:
            resource_type = RESOURCE_TYPE[dimension]
            for series in series_list:
                points = [item for item in _objects(series.get("data") or [])]
                if not points:
                    continue
                latest = points[-1]
                timestamp = _ms(latest.get("timestamp"))
                rid = resource_id_for(dimension, series)
                bucket = metric_dict.setdefault((rid, resource_type), {})
                dims = extra_dims(series)
                for key in batch:
                    value = latest.get(key)
                    if isinstance(value, bool) or not isinstance(value, (int, float)):
                        continue
                    name = gauge_name(key)
                    sample = [(timestamp, float(value))]
                    if dims:
                        current = bucket.get(name)
                        if not isinstance(current, dict):
                            current = {}
                            bucket[name] = current
                        current[dims] = sample
                    else:
                        bucket[name] = sample
        apply_recommended_alarms(metric_dict, alarms, instance_id=instance_id)
        return metric_dict


def collect_ocp_metrics(
    *,
    base_url: str,
    username: str,
    password: str,
    instance_id: str,
    timeout: int = DEFAULT_TIMEOUT,
    verify_tls: bool = False,
    window_minutes: int = DEFAULT_WINDOW_MINUTES,
    catalog: dict[str, set[str]] | None = None,
) -> dict[tuple[str, str], dict[str, Any]]:
    with OcpMonitorClient(
        base_url,
        username,
        password,
        timeout=timeout,
        verify_tls=verify_tls,
        window_minutes=window_minutes,
    ) as client:
        return client.collect_metric_dict(instance_id=instance_id, catalog=catalog)
