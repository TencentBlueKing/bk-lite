# -*- coding: UTF-8 -*-
"""腾讯云专线网关、负载均衡、对象存储的监控采集。"""
import datetime
import json

from common.cmp.driver import logger
from tencentcloud.clb.v20180317 import models as clb_models
from tencentcloud.monitor.v20180724 import models as monitor_models
from tencentcloud.monitor.v20180724 import monitor_client
from tencentcloud.vpc.v20170312 import models as vpc_models

EXTRA_MONITOR_OBJECTS = ("qcloud_dcg", "qcloud_clb", "qcloud_bucket")
COS_MONITOR_REGION = "ap-guangzhou"
MONITOR_BATCH_SIZE = 20
DCG_PAGE_SIZE = 20
CLB_PAGE_SIZE = 100
HEALTH_BATCH_SIZE = 30

DCG_METRICS = {
    "InBandwidth": "DcgInBandwidth",
    "OutBandwidth": "DcgOutBandwidth",
    "InPkg": "DcgInPkg",
    "OutPkg": "DcgOutPkg",
    "Rxbytes": "DcgRxbytes",
    "Txbytes": "DcgTxbytes",
}

CLB_INSTANCE_METRICS = {
    "ClientConnum": "ClbClientConnum",
    "ClientNewConn": "ClbClientNewConn",
    "ClientIntraffic": "ClbClientIntraffic",
    "ClientOuttraffic": "ClbClientOuttraffic",
    "ConNum": "ClbConNum",
    "NewConn": "ClbNewConn",
    "InTraffic": "ClbInTraffic",
    "OutTraffic": "ClbOutTraffic",
}

CLB_LISTENER_METRICS = {
    "ConNum": "ClbListenerConNum",
    "InTraffic": "ClbListenerInTraffic",
    "OutTraffic": "ClbListenerOutTraffic",
}

CLB_BACKEND_METRICS = {
    "ConNum": "ClbBackendConNum",
    "NewConn": "ClbBackendNewConn",
    "InTraffic": "ClbBackendInTraffic",
    "OutTraffic": "ClbBackendOutTraffic",
}

COS_STORAGE_METRICS = {
    "StdStorage": "CosStdStorage",
    "SiaStorage": "CosSiaStorage",
    "NelStorage": "CosNelStorage",
    "ArcStorage": "CosArcStorage",
    "DeepArcStorage": "CosDeepArcStorage",
    "MazStdStorage": "CosMazStdStorage",
    "MazIaStorage": "CosMazIaStorage",
    "MazArcStorage": "CosMazArcStorage",
    "ItFreqStorage": "CosItFreqStorage",
    "ItInfreqStorage": "CosItInfreqStorage",
    "ItArcStorage": "CosItArcStorage",
    "ItDeepArcStorage": "CosItDeepArcStorage",
    "MazItFreqStorage": "CosMazItFreqStorage",
    "MazItInfreqStorage": "CosMazItInfreqStorage",
}

COS_MULTIPART_METRICS = {
    "StdMultipartStorage": "CosStdMultipartStorage",
    "IaMultipartStorage": "CosIaMultipartStorage",
    "ArcMultipartStorage": "CosArcMultipartStorage",
    "DeepArcMultipartStorage": "CosDeepArcMultipartStorage",
    "MazStdMultipartStorage": "CosMazStdMultipartStorage",
    "MazIaMultipartStorage": "CosMazIaMultipartStorage",
    "MazArcMultipartStorage": "CosMazArcMultipartStorage",
    "ItFreqMultipartStorage": "CosItFreqMultipartStorage",
    "ItInfreqMultipartStorage": "CosItInfreqMultipartStorage",
    "ItArcMultipartStorage": "CosItArcMultipartStorage",
    "ItDeepArcMultipartStorage": "CosItDeepArcMultipartStorage",
    "MazItFreqMultipartStorage": "CosMazItFreqMultipartStorage",
    "MazItInfreqMultipartStorage": "CosMazItInfreqMultipartStorage",
}

COS_OBJECT_METRICS = {
    "StdObjectNumber": "CosStdObjectNumber",
    "IaObjectNumber": "CosIaObjectNumber",
    "ArcObjectNumber": "CosArcObjectNumber",
}


def list_extra_monitor_resources(driver):
    return {
        "qcloud_dcg": _safe_list(lambda: list_direct_connect_gateways(driver), "qcloud_dcg"),
        "qcloud_clb": _safe_list(lambda: list_load_balancers_for_monitor(driver), "qcloud_clb"),
        "qcloud_bucket": _safe_list(lambda: list_buckets_for_monitor(driver), "qcloud_bucket"),
    }


def collect_extra_monitor_data(driver, bk_obj_id, kwargs):
    resources = _context_resources(kwargs, bk_obj_id)
    if bk_obj_id == "qcloud_dcg":
        return {"result": True, "data": collect_dcg_metrics(driver, resources, kwargs)}
    if bk_obj_id == "qcloud_clb":
        return {"result": True, "data": collect_clb_metrics(driver, resources, kwargs)}
    if bk_obj_id == "qcloud_bucket":
        return {"result": True, "data": collect_cos_metrics(driver, resources)}
    return {"result": False, "message": "不支持的监控对象"}


def list_direct_connect_gateways(driver):
    items = []
    offset = 0
    while True:
        req = vpc_models.DescribeDirectConnectGatewaysRequest()
        req.Offset = offset
        req.Limit = DCG_PAGE_SIZE
        resp = driver.vpc_client.DescribeDirectConnectGateways(req)
        page = list(resp.DirectConnectGatewaySet or [])
        for gateway in page:
            gateway_id = getattr(gateway, "DirectConnectGatewayId", "") or ""
            if not gateway_id:
                continue
            items.append(
                {
                    "resource_id": gateway_id,
                    "resource_name": getattr(gateway, "DirectConnectGatewayName", "") or gateway_id,
                }
            )
        total = getattr(resp, "TotalCount", None)
        offset += DCG_PAGE_SIZE
        if not page or (total is not None and offset >= total) or len(page) < DCG_PAGE_SIZE:
            break
    return items


def list_load_balancers_for_monitor(driver):
    items = []
    offset = 0
    while True:
        req = clb_models.DescribeLoadBalancersRequest()
        req.Offset = offset
        req.Limit = CLB_PAGE_SIZE
        resp = driver.clb_client.DescribeLoadBalancers(req)
        page = list(resp.LoadBalancerSet or [])
        for lb in page:
            lb_id = getattr(lb, "LoadBalancerId", "") or ""
            if not lb_id:
                continue
            vips = list(getattr(lb, "LoadBalancerVips", None) or [])
            vip = vips[0] if vips else (getattr(lb, "AddressIPv6", "") or "")
            items.append(
                {
                    "resource_id": lb_id,
                    "resource_name": getattr(lb, "LoadBalancerName", "") or lb_id,
                    "net_type": getattr(lb, "LoadBalancerType", "") or "",
                    "vip": vip,
                    "vpc_id": getattr(lb, "VpcId", "") or "",
                    "numerical_vpc_id": getattr(lb, "NumericalVpcId", None),
                }
            )
        total = getattr(resp, "TotalCount", None)
        offset += CLB_PAGE_SIZE
        if not page or (total is not None and offset >= total) or len(page) < CLB_PAGE_SIZE:
            break
    return items


def list_buckets_for_monitor(driver):
    resp = driver.cosS3_client.list_buckets() or {}
    buckets = ((resp.get("Buckets") or {}).get("Bucket")) or []
    items = []
    for bucket in buckets:
        name = bucket.get("Name") or ""
        if not name or bucket.get("Location") != driver.region_id:
            continue
        items.append({"resource_id": name, "resource_name": name, "region": bucket.get("Location")})
    return items


def collect_dcg_metrics(driver, resources, kwargs):
    start_time, end_time = _monitor_window(kwargs)
    period = kwargs.get("Period", 300)
    ids = [item["resource_id"] for item in resources if item.get("resource_id")]
    data = {resource_id: {} for resource_id in ids}
    for metric_name, emit_name in DCG_METRICS.items():
        for batch in _chunks(ids, MONITOR_BATCH_SIZE):
            instances = [_instance([("directConnectGatewayId", resource_id)]) for resource_id in batch]
            points = _get_monitor_points(driver.monitor_client, "QCE/DCG", metric_name, instances, period, start_time, end_time)
            for point in points:
                resource_id = point["dimensions"].get("directConnectGatewayId")
                if resource_id in data and point["values"]:
                    data[resource_id][emit_name] = point["values"]
    return data


def collect_cos_metrics(driver, resources):
    start_time, end_time = _cos_window()
    period = 300
    ids = [item["resource_id"] for item in resources if item.get("resource_id")]
    data = {resource_id: {} for resource_id in ids}
    client = _cos_monitor_client(driver)
    metric_map = {}
    metric_map.update(COS_STORAGE_METRICS)
    metric_map.update(COS_MULTIPART_METRICS)
    metric_map.update(COS_OBJECT_METRICS)
    for metric_name, emit_name in metric_map.items():
        for batch in _chunks(ids, MONITOR_BATCH_SIZE):
            points = _query_cos_metric(client, metric_name, batch, period, start_time, end_time)
            for resource_id, values in points.items():
                if resource_id in data and values:
                    data[resource_id][emit_name] = values
    for resource_id, metrics in data.items():
        used = _sum_latest_storage(metrics)
        if used is not None:
            metrics["CosUsedStorage"] = used
    return data


def collect_clb_metrics(driver, resources, kwargs):
    start_time, end_time = _monitor_window(kwargs)
    period = kwargs.get("Period", 300)
    data = {item["resource_id"]: {} for item in resources if item.get("resource_id")}
    by_namespace = {}
    for item in resources:
        resource_id = item.get("resource_id")
        if not resource_id:
            continue
        namespace = _clb_namespace(item.get("net_type"))
        by_namespace.setdefault(namespace, []).append(item)

    listeners_by_lb = {}
    backends_by_lb = {}
    for namespace, items in by_namespace.items():
        _collect_clb_instance_metrics(driver, namespace, items, data, period, start_time, end_time)
        for item in items:
            lb_id = item["resource_id"]
            backends = _list_clb_backends(driver, lb_id)
            backends_by_lb[lb_id] = backends
            listeners_by_lb[lb_id] = _unique_listeners(backends)
        _collect_clb_listener_metrics(driver, namespace, items, listeners_by_lb, data, period, start_time, end_time)
        _collect_clb_backend_traffic(driver, namespace, items, backends_by_lb, data, period, start_time, end_time)

    _attach_clb_health_and_weight(driver, backends_by_lb, data)
    _attach_clb_backend_cvm_usage(driver, backends_by_lb, data, period, start_time, end_time)
    return data


def parse_bucket_appid(bucket_name):
    if not bucket_name or "-" not in bucket_name:
        return ""
    suffix = bucket_name.rsplit("-", 1)[-1]
    return suffix if suffix.isdigit() else ""


def flatten_clb_backends(listeners):
    backends = []
    for listener in listeners or []:
        protocol = str(getattr(listener, "Protocol", "") or "").lower()
        listener_port = getattr(listener, "Port", "")
        for target in list(getattr(listener, "Targets", None) or []):
            backends.append(_backend_record(target, protocol, listener_port, "", ""))
        for rule in list(getattr(listener, "Rules", None) or []):
            domain = getattr(rule, "Domain", "") or ""
            location_id = getattr(rule, "LocationId", "") or ""
            for target in list(getattr(rule, "Targets", None) or []):
                backends.append(_backend_record(target, protocol, listener_port, domain, location_id))
    return backends


def _backend_record(target, protocol, listener_port, domain, location_id):
    private_ips = list(getattr(target, "PrivateIpAddresses", None) or [])
    return {
        "protocol": protocol,
        "listener_port": str(listener_port),
        "lan_ip": private_ips[0] if private_ips else "",
        "backend_port": str(getattr(target, "Port", "") or ""),
        "domain": domain,
        "location_id": location_id,
        "instance_id": getattr(target, "InstanceId", "") or "",
        "target_type": str(getattr(target, "Type", "") or "").upper(),
        "weight": getattr(target, "Weight", None),
    }


def _backend_dims(backend):
    return (
        ("listener_port", backend["listener_port"]),
        ("protocol", backend["protocol"]),
        ("lan_ip", backend["lan_ip"]),
        ("backend_port", backend["backend_port"]),
        ("domain", backend["domain"]),
        ("location_id", backend["location_id"]),
    )


def _collect_clb_instance_metrics(driver, namespace, items, data, period, start_time, end_time):
    ids = [item["resource_id"] for item in items]
    metric_map = dict(CLB_INSTANCE_METRICS)
    metric_map["UnhealthRsCount" if namespace == "QCE/LB_PUBLIC" else "UnhealthyRsCount"] = "ClbUnhealthRsCount"
    for metric_name, emit_name in metric_map.items():
        for batch in _chunks(ids, MONITOR_BATCH_SIZE):
            instances = [_instance([("loadBalancerId", resource_id)]) for resource_id in batch]
            points = _get_monitor_points(driver.monitor_client, namespace, metric_name, instances, period, start_time, end_time)
            for point in points:
                resource_id = point["dimensions"].get("loadBalancerId")
                if resource_id in data and point["values"]:
                    data[resource_id][emit_name] = point["values"]


def _collect_clb_listener_metrics(driver, namespace, items, listeners_by_lb, data, period, start_time, end_time):
    queries = []
    for item in items:
        lb_id = item["resource_id"]
        for listener in listeners_by_lb.get(lb_id) or []:
            queries.append((lb_id, listener))
    for metric_name, emit_name in CLB_LISTENER_METRICS.items():
        for batch in _chunks(queries, MONITOR_BATCH_SIZE):
            instances = [
                _instance(
                    [
                        ("loadBalancerId", lb_id),
                        ("loadBalancerPort", listener["listener_port"]),
                        ("protocol", listener["protocol"]),
                    ]
                )
                for lb_id, listener in batch
            ]
            points = _get_monitor_points(driver.monitor_client, namespace, metric_name, instances, period, start_time, end_time)
            for point in points:
                lb_id = point["dimensions"].get("loadBalancerId")
                if lb_id not in data or not point["values"]:
                    continue
                dims = (
                    ("listener_port", str(point["dimensions"].get("loadBalancerPort", ""))),
                    ("protocol", str(point["dimensions"].get("protocol", "")).lower()),
                )
                data[lb_id].setdefault(emit_name, {})[dims] = point["values"]


def _collect_clb_backend_traffic(driver, namespace, items, backends_by_lb, data, period, start_time, end_time):
    queries = []
    item_by_id = {item["resource_id"]: item for item in items}
    for item in items:
        lb_id = item["resource_id"]
        for backend in backends_by_lb.get(lb_id) or []:
            if backend.get("lan_ip"):
                queries.append((lb_id, backend))
    if not queries:
        return
    dimension_mode = None
    saw_backend_points = False
    for metric_name, emit_name in CLB_BACKEND_METRICS.items():
        for batch in _chunks(queries, MONITOR_BATCH_SIZE):
            modes = [dimension_mode] if dimension_mode else ["current", "legacy"]
            points = []
            for mode in modes:
                instances = []
                for lb_id, backend in batch:
                    instance = _backend_instance(item_by_id[lb_id], backend, mode)
                    if instance:
                        instances.append(instance)
                if not instances:
                    continue
                queried = _get_monitor_points(
                    driver.monitor_client,
                    namespace,
                    metric_name,
                    instances,
                    period,
                    start_time,
                    end_time,
                    allow_error=True,
                )
                if queried is None:
                    continue
                backend_points = [point for point in queried if point["values"] and point["dimensions"].get("lanIp")]
                if backend_points:
                    points = backend_points
                    dimension_mode = mode
                    break
            for point in points or []:
                lb_id = point["dimensions"].get("loadBalancerId") or _lb_id_by_vip(item_by_id, point["dimensions"].get("vip"))
                lan_ip = point["dimensions"].get("lanIp")
                if lb_id not in data or not lan_ip or not point["values"]:
                    continue
                backend = _match_backend(backends_by_lb.get(lb_id) or [], point["dimensions"])
                if not backend:
                    continue
                data[lb_id].setdefault(emit_name, {})[_backend_dims(backend)] = point["values"]
                saw_backend_points = True
    if not saw_backend_points:
        logger.warning("event=qcloud_clb_backend_dimension_unavailable namespace=%s", namespace)


def _attach_clb_health_and_weight(driver, backends_by_lb, data):
    now = int(datetime.datetime.now().timestamp())
    for lb_id, backends in backends_by_lb.items():
        for backend in backends:
            if backend.get("weight") is None:
                continue
            data[lb_id].setdefault("ClbBackendWeight", {})[_backend_dims(backend)] = [[now, float(backend["weight"])]]

    lb_ids = [lb_id for lb_id, backends in backends_by_lb.items() if backends]
    health_map = {}
    health_map_loose = {}
    for batch in _chunks(lb_ids, HEALTH_BATCH_SIZE):
        try:
            req = clb_models.DescribeTargetHealthRequest()
            req.LoadBalancerIds = batch
            resp = driver.clb_client.DescribeTargetHealth(req)
        except Exception as exc:
            logger.exception(
                "event=qcloud_clb_health_failed failed_stage=%s error_type=%s",
                "describe_target_health",
                type(exc).__name__,
            )
            continue
        for lb_health in list(getattr(resp, "LoadBalancers", None) or []):
            lb_id = getattr(lb_health, "LoadBalancerId", "")
            for listener in list(getattr(lb_health, "Listeners", None) or []):
                protocol = str(getattr(listener, "Protocol", "") or "").lower()
                listener_port = str(getattr(listener, "Port", "") or "")
                targets = list(getattr(listener, "Rules", None) or [])
                health_targets = []
                if getattr(listener, "Targets", None):
                    health_targets.extend([(target, "", "") for target in listener.Targets])
                for rule in targets:
                    domain = getattr(rule, "Domain", "") or ""
                    location_id = getattr(rule, "LocationId", "") or ""
                    for target in list(getattr(rule, "Targets", None) or []):
                        health_targets.append((target, domain, location_id))
                for target, domain, location_id in health_targets:
                    key = (
                        lb_id,
                        listener_port,
                        protocol,
                        getattr(target, "IP", "") or "",
                        str(getattr(target, "Port", "") or ""),
                        domain,
                        location_id,
                    )
                    health_value = 1.0 if getattr(target, "HealthStatus", False) else 0.0
                    health_map[key] = health_value
                    health_map_loose[key[:5]] = health_value

    for lb_id, backends in backends_by_lb.items():
        for backend in backends:
            key = (
                lb_id,
                backend["listener_port"],
                backend["protocol"],
                backend["lan_ip"],
                backend["backend_port"],
                backend["domain"],
                backend["location_id"],
            )
            health_value = health_map.get(key, health_map_loose.get(key[:5]))
            if health_value is None:
                continue
            data[lb_id].setdefault("ClbBackendHealth", {})[_backend_dims(backend)] = [[now, health_value]]


def _attach_clb_backend_cvm_usage(driver, backends_by_lb, data, period, start_time, end_time):
    instance_ids = []
    seen = set()
    for backends in backends_by_lb.values():
        for backend in backends:
            instance_id = backend.get("instance_id") or ""
            if backend.get("target_type") == "CVM" and instance_id and instance_id not in seen:
                seen.add(instance_id)
                instance_ids.append(instance_id)
    usage = {}
    for metric_name, emit_name in (("CPUUsage", "ClbBackendCpuUsage"), ("MemUsage", "ClbBackendMemUsage")):
        for batch in _chunks(instance_ids, MONITOR_BATCH_SIZE):
            instances = [_instance([("InstanceId", instance_id)]) for instance_id in batch]
            points = _get_monitor_points(driver.monitor_client, "QCE/CVM", metric_name, instances, period, start_time, end_time)
            for point in points:
                instance_id = point["dimensions"].get("InstanceId")
                if instance_id and point["values"]:
                    usage.setdefault(instance_id, {})[emit_name] = point["values"]
    for lb_id, backends in backends_by_lb.items():
        for backend in backends:
            series = usage.get(backend.get("instance_id") or "")
            if not series:
                continue
            dims = _backend_dims(backend)
            for emit_name, values in series.items():
                data[lb_id].setdefault(emit_name, {})[dims] = values


def _list_clb_backends(driver, lb_id):
    try:
        req = clb_models.DescribeTargetsRequest()
        req.LoadBalancerId = lb_id
        resp = driver.clb_client.DescribeTargets(req)
        return flatten_clb_backends(getattr(resp, "Listeners", None) or [])
    except Exception as exc:
        logger.exception(
            "event=qcloud_clb_targets_failed lb=%s failed_stage=%s error_type=%s",
            lb_id,
            "describe_targets",
            type(exc).__name__,
        )
        return []


def _unique_listeners(backends):
    listeners = []
    seen = set()
    for backend in backends:
        key = (backend["listener_port"], backend["protocol"])
        if key in seen:
            continue
        seen.add(key)
        listeners.append({"listener_port": backend["listener_port"], "protocol": backend["protocol"]})
    return listeners


def _backend_instance(lb, backend, mode):
    protocol = backend["protocol"]
    if mode == "current":
        dims = [
            ("loadBalancerId", lb["resource_id"]),
            ("loadBalancerPort", backend["listener_port"]),
            ("protocol", protocol),
            ("lanIp", backend["lan_ip"]),
            ("port", backend["backend_port"]),
        ]
        return _instance(dims)
    vip = lb.get("vip") or ""
    vpc_id = lb.get("numerical_vpc_id")
    if not vip or vpc_id in (None, ""):
        return None
    return _instance(
        [
            ("vip", vip),
            ("loadBalancerPort", backend["listener_port"]),
            ("protocol", protocol),
            ("vpcId", str(vpc_id)),
            ("lanIp", backend["lan_ip"]),
            ("port", backend["backend_port"]),
        ]
    )


def _match_backend(backends, dimensions):
    lan_ip = dimensions.get("lanIp")
    backend_port = str(dimensions.get("port", "") or "")
    listener_port = str(dimensions.get("loadBalancerPort", "") or "")
    protocol = str(dimensions.get("protocol", "") or "").lower()
    domain = str(dimensions.get("domain", "") or "")
    location_id = str(dimensions.get("locationId", "") or dimensions.get("location_id", "") or "")
    matches = []
    for backend in backends:
        if (
            backend["lan_ip"] == lan_ip
            and backend["backend_port"] == backend_port
            and backend["listener_port"] == listener_port
            and backend["protocol"] == protocol
        ):
            matches.append(backend)
    if not matches:
        return None
    if domain or location_id:
        for backend in matches:
            if domain and backend["domain"] != domain:
                continue
            if location_id and backend["location_id"] != location_id:
                continue
            return backend
        return None
    return matches[0]


def _lb_id_by_vip(item_by_id, vip):
    if not vip:
        return ""
    for lb_id, item in item_by_id.items():
        if item.get("vip") == vip:
            return lb_id
    return ""


def _query_cos_metric(client, metric_name, bucket_names, period, start_time, end_time):
    bucket_only = [_instance([("bucket", name)]) for name in bucket_names]
    points = _points_by_bucket(_get_monitor_points(client, "QCE/COS", metric_name, bucket_only, period, start_time, end_time))
    missing = [name for name in bucket_names if name not in points]
    if not missing:
        return points
    with_appid = []
    for name in missing:
        appid = parse_bucket_appid(name)
        if appid:
            with_appid.append(_instance([("appid", appid), ("bucket", name)]))
    if not with_appid:
        return points
    extra = _points_by_bucket(_get_monitor_points(client, "QCE/COS", metric_name, with_appid, period, start_time, end_time))
    points.update(extra)
    return points


def _points_by_bucket(points):
    result = {}
    for point in points or []:
        bucket = point["dimensions"].get("bucket")
        if bucket and point["values"]:
            result[bucket] = point["values"]
    return result


def _sum_latest_storage(metrics):
    total = 0.0
    found = False
    latest_ts = None
    for emit_name in list(COS_STORAGE_METRICS.values()) + list(COS_MULTIPART_METRICS.values()):
        values = metrics.get(emit_name) or []
        if not values:
            continue
        timestamp, value = values[-1]
        total += float(value)
        found = True
        latest_ts = timestamp if latest_ts is None else max(latest_ts, timestamp)
    if not found:
        return None
    return [[latest_ts, round(total, 2)]]


def _get_monitor_points(client, namespace, metric_name, instances, period, start_time, end_time, allow_error=False):
    if not instances:
        return []
    try:
        req = monitor_models.GetMonitorDataRequest()
        req.Namespace = namespace
        req.MetricName = metric_name
        req.Instances = instances
        req.Period = period
        req.StartTime = start_time
        req.EndTime = end_time
        resp = client.GetMonitorData(req)
        payload = json.loads(resp.to_json_string())
    except Exception as exc:
        logger.exception(
            "event=qcloud_monitor_query_failed namespace=%s metric=%s failed_stage=%s error_type=%s",
            namespace,
            metric_name,
            "get_monitor_data",
            type(exc).__name__,
        )
        return None if allow_error else []
    error = payload.get("Error") or {}
    if error:
        logger.warning(
            "event=qcloud_monitor_query_error namespace=%s metric=%s failed_stage=%s error_type=%s",
            namespace,
            metric_name,
            "get_monitor_data",
            (error.get("Code") if isinstance(error, dict) else None) or "unknown",
        )
        return None if allow_error else []
    points = []
    for item in payload.get("DataPoints") or []:
        dimensions = {dim.get("Name"): dim.get("Value") for dim in item.get("Dimensions") or []}
        values = []
        for timestamp, value in zip(item.get("Timestamps") or [], item.get("Values") or []):
            if value is None:
                continue
            values.append([timestamp, float(value)])
        points.append({"dimensions": dimensions, "values": values})
    return points


def _cos_monitor_client(driver):
    if getattr(driver, "region_id", "") == COS_MONITOR_REGION:
        return driver.monitor_client
    return monitor_client.MonitorClient(driver.cred, COS_MONITOR_REGION)


def _cos_window():
    timestamp_format = "%Y-%m-%dT%H:%M:%S+08:00"
    end = datetime.datetime.now()
    start = end - datetime.timedelta(hours=6)
    return start.strftime(timestamp_format), end.strftime(timestamp_format)


def _monitor_window(kwargs):
    from common.cmp.cloud_apis.resource_apis.cw_qcloud import _monitor_window as cloud_monitor_window

    return cloud_monitor_window(kwargs, offset_minutes=-1)


def _context_resources(kwargs, bk_obj_id):
    resources = list((kwargs.get("context") or {}).get("resources") or [])
    detailed = [item for item in resources if item.get("resource_id")]
    if detailed:
        return detailed
    resource_ids = [item for item in str(kwargs.get("resourceId") or "").split(",") if item]
    return [{"resource_id": resource_id, "bk_obj_id": bk_obj_id} for resource_id in resource_ids]


def _clb_namespace(net_type):
    return "QCE/LB_PRIVATE" if str(net_type).upper() == "INTERNAL" else "QCE/LB_PUBLIC"


def _instance(dimensions):
    return {"Dimensions": [{"Name": name, "Value": str(value)} for name, value in dimensions]}


def _chunks(items, size):
    for index in range(0, len(items), size):
        yield items[index : index + size]


def _safe_list(fn, object_id):
    try:
        return fn()
    except Exception as exc:
        logger.exception(
            "event=qcloud_extra_list_failed object_type=%s failed_stage=%s error_type=%s",
            object_id,
            "list_resources",
            type(exc).__name__,
        )
        return []
