import os
import secrets
import time
from typing import Any, Callable

from core.collection.application import get_collection_application
from core.collection.enums import WorkloadClass
from core.collection.monitor_detect import header_requests_collect_detect, resolve_collect_detect_timeout, run_inprocess_monitor_collect
from core.collection.request_builder import build_collection_request
from core.collection.request_identity import build_request_task_id_from_request
from core.logger import logger
from sanic import Blueprint, response
from sanic.exceptions import SanicException

monitor_router = Blueprint("monitor", url_prefix="/monitor")

_PROMETHEUS_CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
_MONITOR_AUTH_MODES = {"legacy", "enforce"}
_METRICS_TRANSPORT_NOT_READY = "metrics_transport_not_ready"
_METRICS_TRANSPORT_NOT_READY_REASON = "metrics-transport-not-ready"


class MonitorTransportNotReady(Exception):
    """指标传输未就绪。HTTP 层返回 503，而不是并发打满时的 429。"""

    reason = _METRICS_TRANSPORT_NOT_READY_REASON


def _bearer_token(request) -> str:
    authorization = str(request.headers.get("authorization") or "").strip()
    scheme, separator, token = authorization.partition(" ")
    if not separator or scheme.lower() != "bearer":
        return ""
    return token.strip()


def _configured_monitor_tokens() -> tuple[str, ...]:
    return tuple(
        token
        for token in (
            os.getenv("STARGAZER_MONITOR_AUTH_TOKEN", "").strip(),
            os.getenv("STARGAZER_MONITOR_AUTH_PREVIOUS_TOKEN", "").strip(),
        )
        if token
    )


async def authenticate_monitor_request(request):
    """为 monitor 蓝图提供可滚动、可回滚的 Bearer 认证边界。"""
    mode = os.getenv("STARGAZER_MONITOR_AUTH_MODE", "legacy").strip().lower()
    configured_tokens = _configured_monitor_tokens()
    provided_token = _bearer_token(request)
    token_matches = bool(provided_token) and any(secrets.compare_digest(provided_token, token) for token in configured_tokens)

    if mode == "legacy":
        auth_status = "valid" if token_matches else "invalid" if provided_token and configured_tokens else "missing"
        logger.warning(
            "event=monitor_auth_legacy_request auth_status=%s path=%s",
            auth_status,
            request.path,
        )
        return None

    if mode not in _MONITOR_AUTH_MODES or not configured_tokens:
        logger.error(
            "event=monitor_auth_misconfigured mode=%s token_configured=%s",
            mode,
            bool(configured_tokens),
        )
        return response.json(
            {"error": "monitor authentication unavailable"},
            status=503,
        )

    if not token_matches:
        logger.warning(
            "event=monitor_auth_rejected path=%s credential_present=%s",
            request.path,
            bool(provided_token),
        )
        return response.json(
            {"error": "unauthorized"},
            status=401,
            headers={"WWW-Authenticate": "Bearer"},
        )
    return None


@monitor_router.middleware("request")
async def _authenticate_monitor_blueprint_request(request):
    return await authenticate_monitor_request(request)


async def _submit_monitor_request(request, task_params: dict) -> dict:
    task_id = build_request_task_id_from_request(request)
    try:
        collection_request = build_collection_request(
            task_id=task_id,
            params=task_params,
            workload_class=WorkloadClass.MONITORING,
        )
    except ValueError as error:
        raise SanicException(str(error), status_code=400) from error
    submission = await get_collection_application().submit(collection_request)
    if submission.reason == _METRICS_TRANSPORT_NOT_READY:
        raise MonitorTransportNotReady()
    if submission.status.value == "busy":
        raise SanicException("collection-runtime-busy", status_code=429)
    return {
        "task_id": submission.task_id,
        "status": submission.status.value,
        "fence": submission.fence,
        "http_status": 200,
    }


def _prometheus_label_text(value: str) -> str:
    text = " ".join(str(value or "").split())
    text = text.replace("\\", "\\\\").replace('"', '\\"')
    return text or "collect-detect-failed"


async def _monitor_collect_detect_response(request, task_params: dict, monitor_type: str, error_labels: dict):
    """同步探测：成功返回真实指标，失败返回 Prometheus 错误正文。"""

    timeout_seconds = resolve_collect_detect_timeout(getattr(request, "headers", None), task_params)
    result = await run_inprocess_monitor_collect(task_params, timeout_seconds=timeout_seconds)
    if result.success:
        return response.raw(
            result.metrics,
            content_type=_PROMETHEUS_CONTENT_TYPE,
            status=200,
        )
    return _monitor_error_response(
        monitor_type,
        _prometheus_label_text(result.error),
        status=result.http_status,
        **error_labels,
    )


async def _submit_or_transport_error(request, task_params: dict, *, monitor_type: str, error_labels: dict):
    try:
        return await _submit_monitor_request(request, task_params), None
    except MonitorTransportNotReady:
        return None, _monitor_error_response(
            monitor_type,
            MonitorTransportNotReady.reason,
            status=503,
            **error_labels,
        )


def _mask_credential(secret_id: str) -> str:
    """对凭证 ID 做脱敏处理，仅保留前4位便于区分账号，不暴露完整凭证值。"""
    if not secret_id:
        return "***"
    return secret_id[:4] + "***" if len(secret_id) > 4 else "***"


def _prometheus_labels(**labels: Any) -> str:
    parts = []
    for key, value in labels.items():
        if value is None:
            continue
        parts.append(f'{key}="{value}"')
    return ",".join(parts)


def _monitor_error_response(
    monitor_type: str,
    error: str,
    status: int = 400,
    **extra_labels: Any,
):
    current_timestamp = int(time.time() * 1000)
    labels = _prometheus_labels(monitor_type=monitor_type, error=error, **extra_labels)
    error_lines = [
        "# HELP monitor_request_error Monitor request error",
        "# TYPE monitor_request_error gauge",
        f"monitor_request_error{{{labels}}} 1 {current_timestamp}",
    ]
    return response.raw(
        "\n".join(error_lines) + "\n",
        content_type=_PROMETHEUS_CONTENT_TYPE,
        status=status,
    )


def _monitor_accepted_response(
    monitor_type: str,
    task_info: dict,
    *,
    extra_headers: dict[str, str] | None = None,
    **extra_labels: Any,
):
    current_timestamp = int(time.time() * 1000)
    # 标签顺序需与历史响应一致：monitor_type → 业务标签 → task_id → status
    labels = _prometheus_labels(
        monitor_type=monitor_type,
        **extra_labels,
        task_id=task_info["task_id"],
        status=task_info["status"],
    )
    prometheus_lines = [
        "# HELP monitor_request_accepted Indicates that monitor request was accepted",
        "# TYPE monitor_request_accepted gauge",
        f"monitor_request_accepted{{{labels}}} 1 {current_timestamp}",
    ]
    headers = {
        "X-Task-ID": task_info["task_id"],
        "X-Task-Status": task_info["status"],
        "X-Fencing-Token": str(task_info["fence"]),
    }
    if extra_headers:
        headers.update(extra_headers)
    return response.raw(
        "\n".join(prometheus_lines) + "\n",
        content_type=_PROMETHEUS_CONTENT_TYPE,
        headers=headers,
        status=task_info["http_status"],
    )


def _header_timeout(request, default: int) -> int:
    """Parse scrape timeout from the Telegraf header; invalid/missing uses plugin default."""
    raw = request.headers.get("timeout")
    if raw is None or (isinstance(raw, str) and not str(raw).strip()):
        return default
    try:
        timeout = int(str(raw).strip())
    except (TypeError, ValueError):
        return default
    if timeout <= 0:
        return default
    return timeout


def _standard_tags(request, *, defaults: dict[str, str] | None = None) -> dict:
    defaults = defaults or {}
    return {
        "agent_id": request.headers.get("agent_id", defaults.get("agent_id", "")),
        "instance_id": request.headers.get("instance_id", defaults.get("instance_id")),
        "instance_type": request.headers.get("instance_type", defaults.get("instance_type")),
        "collect_type": request.headers.get("collect_type", defaults.get("collect_type")),
        "config_type": request.headers.get("config_type", defaults.get("config_type")),
    }


async def _run_monitor_handler(
    request,
    *,
    monitor_type: str,
    build_params: Callable[[Any], dict],
    accept_labels: Callable[[dict], dict],
    error_labels: Callable[[], dict] | None = None,
    extra_headers: dict[str, str] | None = None,
    log_name: str | None = None,
    request_log_level: str = "info",
):
    display = log_name or monitor_type
    request_log = logger.debug if request_log_level == "debug" else logger.info
    request_log("event=metrics_collection_request_received monitor_type=%s", display)
    try:
        task_params = build_params(request)
        labels = error_labels() if error_labels else {}
        if header_requests_collect_detect(request.headers):
            return await _monitor_collect_detect_response(request, task_params, monitor_type, labels)
        task_info, transport_error = await _submit_or_transport_error(
            request,
            task_params,
            monitor_type=monitor_type,
            error_labels=labels,
        )
        if transport_error is not None:
            return transport_error
        request_log("%s metrics run accepted: %s", display, task_info["task_id"])
        return _monitor_accepted_response(
            monitor_type,
            task_info,
            extra_headers=extra_headers,
            **accept_labels(task_params),
        )
    except SanicException:
        raise
    except Exception as error:
        logger.error("Error queuing %s metrics task: %s", display, error, exc_info=True)
        labels = error_labels() if error_labels else {}
        return _monitor_error_response(monitor_type, str(error), status=500, **labels)


@monitor_router.get("/vmware/metrics")
async def vmware_metrics(request):
    def build_params(req):
        minutes = req.args.get("minutes", 5)
        host = req.headers.get("host")
        logger.info("Request: Host=%s, Minutes=%s", host, minutes)
        return {
            "monitor_type": "vmware",
            "username": req.headers.get("username"),
            "password": req.headers.get("password"),
            "host": host,
            "minutes": int(minutes),
            "timeout": _header_timeout(req, 300),
            "tags": _standard_tags(req),
        }

    return await _run_monitor_handler(
        request,
        monitor_type="vmware",
        build_params=build_params,
        accept_labels=lambda params: {"host": params.get("host")},
        error_labels=lambda: {"host": request.headers.get("host")},
        log_name="VMware",
    )


@monitor_router.get("/qcloud/metrics")
async def qcloud_metrics(request):
    def build_params(req):
        minutes = req.args.get("minutes", 5)
        username = req.headers.get("username")
        # 未传 region 时保持历史默认 ap-guangzhou，避免旧配置行为突变。
        region = (req.headers.get("region") or "").strip() or "ap-guangzhou"
        logger.info("Request: Minutes=%s Region=%s", minutes, region)
        return {
            "monitor_type": "qcloud",
            "username": username,
            "password": req.headers.get("password"),
            "region": region,
            "minutes": int(minutes),
            "timeout": _header_timeout(req, 300),
            "tags": _standard_tags(req),
        }

    return await _run_monitor_handler(
        request,
        monitor_type="qcloud",
        build_params=build_params,
        accept_labels=lambda params: {"username": _mask_credential(params.get("username") or "")},
        error_labels=lambda: {"username": _mask_credential(request.headers.get("username") or "")},
        log_name="QCloud",
    )


@monitor_router.get("/oceanstor/metrics")
async def oceanstor_metrics(request):
    def build_params(req):
        # Prefer base_url (REST templates). Host-only templates overwrite HTTP
        # Host with the device address, so Host remains a valid fallback.
        base_url = (req.headers.get("base_url") or "").strip()
        device_host = (req.headers.get("device_host") or "").strip()
        http_host = (req.headers.get("host") or "").strip()
        host = base_url or device_host or http_host
        instance_id = req.headers.get("instance_id", "")
        logger.info("Request: Host=%s, instance_id=%s", host, instance_id)
        return {
            "monitor_type": "oceanstor",
            "username": req.headers.get("username"),
            "password": req.headers.get("password"),
            "host": host,
            "base_url": base_url or host,
            "preflight_kind": "https",
            "preflight_kind_explicit": True,
            "instance_id": instance_id,
            "tags": _standard_tags(
                req,
                defaults={
                    "instance_type": "storage",
                    "collect_type": "oceanstor",
                    "config_type": "oceanstor",
                },
            ),
        }

    return await _run_monitor_handler(
        request,
        monitor_type="oceanstor",
        build_params=build_params,
        accept_labels=lambda params: {"host": params.get("host")},
        error_labels=lambda: {"host": request.headers.get("base_url")},
        log_name="OceanStor",
    )


@monitor_router.get("/oceanbase/metrics")
async def oceanbase_metrics(request):
    def build_params(req):
        from urllib.parse import urlparse

        base_url = (req.headers.get("base_url") or "").strip()
        device_host = (req.headers.get("device_host") or "").strip()
        http_host = (req.headers.get("host") or "").strip()
        host = base_url or device_host or http_host
        instance_id = req.headers.get("instance_id", "")
        parsed = urlparse(host if "://" in host else f"https://{host}")
        if parsed.scheme == "http":
            preflight_kind = "tcp"
            preflight_port = parsed.port or 80
        else:
            preflight_kind = "https"
            preflight_port = parsed.port or 443
        logger.info("Request: Host=%s, instance_id=%s", host, instance_id)
        minutes = req.args.get("minutes", 5)
        return {
            "monitor_type": "oceanbase",
            "username": req.headers.get("username"),
            "password": req.headers.get("password"),
            "host": host,
            "base_url": base_url or host,
            "preflight_kind": preflight_kind,
            "preflight_kind_explicit": True,
            "port": preflight_port,
            "instance_id": instance_id,
            "minutes": int(minutes),
            "timeout": _header_timeout(req, 300),
            "verify_tls": _parse_verify_tls(req.headers.get("verify_tls")),
            "tags": _standard_tags(
                req,
                defaults={
                    "instance_type": "oceanbase_ocp",
                    "collect_type": "http",
                    "config_type": "oceanbase",
                },
            ),
        }

    return await _run_monitor_handler(
        request,
        monitor_type="oceanbase",
        build_params=build_params,
        accept_labels=lambda params: {"host": params.get("host")},
        error_labels=lambda: {"host": request.headers.get("base_url") or request.headers.get("host")},
        log_name="OceanBase",
    )


@monitor_router.get("/windows/wmi/metrics")
async def windows_wmi_metrics(request):
    logger.info("event=wmi_request_received monitor_type=windows_wmi")

    host = request.headers.get("host")
    username = request.headers.get("username")
    password = request.headers.get("password")
    if not host or not username or not password:
        return _monitor_error_response(
            "windows_wmi",
            "missing required headers: host, username, password",
            status=400,
        )

    namespace = request.headers.get("namespace", "root\\cimv2")
    metrics_modules = request.headers.get("metrics_modules", "cpu,mem,disk,diskio,net,processes,system")
    disk_include_fstypes = request.headers.get("disk_include_fstypes", "")
    disk_exclude_fstypes = request.headers.get(
        "disk_exclude_fstypes",
        "tmpfs,devtmpfs,devfs,iso9660,overlay,aufs,squashfs,vfat,exfat,fat,fat32,cdfs",
    )
    service_scope = request.headers.get("service_scope", "none")
    service_names = request.headers.get("service_names", "")
    timeout = _header_timeout(request, 60)

    task_params = {
        "monitor_type": "windows_wmi",
        "host": host,
        "username": username,
        "password": password,
        "namespace": namespace,
        "metrics_modules": metrics_modules,
        "disk_include_fstypes": disk_include_fstypes,
        "disk_exclude_fstypes": disk_exclude_fstypes,
        "service_scope": service_scope,
        "service_names": service_names,
        "timeout": timeout,
        "tags": _standard_tags(
            request,
            defaults={
                "instance_type": "os",
                "collect_type": "http",
                "config_type": "windows_wmi",
            },
        ),
    }

    if header_requests_collect_detect(request.headers):
        return await _monitor_collect_detect_response(request, task_params, "windows_wmi", {"host": host})
    task_info, transport_error = await _submit_or_transport_error(
        request,
        task_params,
        monitor_type="windows_wmi",
        error_labels={"host": host},
    )
    if transport_error is not None:
        return transport_error
    logger.info(
        "event=wmi_run_accepted monitor_type=windows_wmi host=%s task_id=%s",
        host,
        task_info["task_id"],
    )
    return _monitor_accepted_response(
        "windows_wmi",
        task_info,
        host=host,
        extra_headers={"X-Monitor-Type": "windows_wmi"},
    )


@monitor_router.get("/host/metrics")
async def host_metrics(request):
    host = request.headers.get("host")
    os_type = request.headers.get("os_type", "linux")
    username = request.headers.get("username")
    password = request.headers.get("password")
    auth_type = request.headers.get("auth_type", "password")
    private_key_content = request.headers.get("private_key_content", "")
    private_key_passphrase = request.headers.get("private_key_passphrase", "")
    credential_encoding = request.headers.get("credential_encoding", "url")
    port = request.headers.get("port", "5986" if str(os_type or "").strip().lower() == "windows" else "22")
    metrics_modules = request.headers.get("metrics_modules", "cpu,mem,disk,diskio,net,processes,system")
    disk_include_fstypes = request.headers.get("disk_include_fstypes", "")
    disk_exclude_fstypes = request.headers.get(
        "disk_exclude_fstypes",
        "tmpfs,devtmpfs,devfs,iso9660,overlay,aufs,squashfs,vfat,exfat,fat,fat32,cdfs",
    )
    service_scope = request.headers.get("service_scope", "none")
    service_names = request.headers.get("service_names", "")
    ansible_node_id = request.headers.get("ansible_node_id", "")
    winrm_scheme = request.headers.get("winrm_scheme", "https")
    winrm_transport = request.headers.get("winrm_transport", "ntlm")
    winrm_cert_validation = request.headers.get("winrm_cert_validation", "false")

    if not host or not username:
        return _monitor_error_response(
            "host",
            "missing required headers: host, username",
            status=400,
        )
    if auth_type == "private_key":
        if not private_key_content:
            return _monitor_error_response(
                "host",
                "missing required headers: private_key_content",
                status=400,
            )
    elif not password:
        return _monitor_error_response(
            "host",
            "missing required headers: host, username, password",
            status=400,
        )
    if not ansible_node_id:
        return _monitor_error_response(
            "host",
            "missing ansible_node_id header",
            status=400,
        )

    logger.info(
        "Host metrics: host=%s, os=%s, modules=%s",
        host,
        os_type,
        metrics_modules,
    )

    def build_params(req):
        return {
            "monitor_type": "host",
            "host": host,
            "os_type": os_type,
            "username": username,
            "password": password,
            "port": port,
            "metrics_modules": metrics_modules,
            "disk_include_fstypes": disk_include_fstypes,
            "disk_exclude_fstypes": disk_exclude_fstypes,
            "service_scope": service_scope,
            "service_names": service_names,
            "ansible_node_id": ansible_node_id,
            "auth_type": auth_type,
            "private_key_content": private_key_content,
            "private_key_passphrase": private_key_passphrase,
            "credential_encoding": credential_encoding,
            "winrm_scheme": winrm_scheme,
            "winrm_transport": winrm_transport,
            "winrm_cert_validation": winrm_cert_validation,
            "tags": _standard_tags(
                req,
                defaults={
                    "instance_type": "os",
                    "collect_type": "http",
                    "config_type": "host",
                },
            ),
        }

    return await _run_monitor_handler(
        request,
        monitor_type="host",
        build_params=build_params,
        accept_labels=lambda params: {"host": params.get("host")},
        error_labels=lambda: {"host": host},
        log_name="Host",
    )


def _process_collect_headers(request, *, require_ansible_node: bool) -> dict:
    host = request.headers.get("host")
    username = request.headers.get("username")
    password = request.headers.get("password")
    process_name = request.headers.get("process_name")
    pattern = request.headers.get("pattern")
    if not host or not username:
        raise ValueError("missing required headers: host, username")
    if not process_name or not pattern:
        raise ValueError("missing required headers: process_name, pattern")
    ansible_node_id = request.headers.get("ansible_node_id", "")
    if require_ansible_node and not ansible_node_id:
        raise ValueError("missing ansible_node_id header")
    os_type = request.headers.get("os_type", "linux")
    auth_type = request.headers.get("auth_type", "password")
    private_key_content = request.headers.get("private_key_content", "")
    # 与 /host/metrics 一致：SSH 密钥认证不强制 password，密码认证仍要求 password。
    if require_ansible_node and auth_type == "private_key":
        if not private_key_content:
            raise ValueError("missing required headers: private_key_content")
    elif not password:
        raise ValueError("missing required headers: host, username, password")
    return {
        "host": host,
        "os_type": os_type,
        "username": username,
        "password": password,
        "process_name": process_name,
        "pattern": pattern,
        "ports": request.headers.get("ports", ""),
        "probe_address": request.headers.get("probe_address", "127.0.0.1"),
        "auth_type": auth_type,
        "private_key_content": private_key_content,
        "private_key_passphrase": request.headers.get("private_key_passphrase", ""),
        "credential_encoding": request.headers.get("credential_encoding", "url"),
        "port": request.headers.get("port", "5986" if str(os_type or "").strip().lower() == "windows" else "22"),
        "ansible_node_id": ansible_node_id,
        "winrm_scheme": request.headers.get("winrm_scheme", "https"),
        "winrm_transport": request.headers.get("winrm_transport", "ntlm"),
        "winrm_cert_validation": request.headers.get("winrm_cert_validation", "false"),
        "namespace": request.headers.get("namespace", "root\\cimv2"),
        "timeout": _header_timeout(request, 60),
    }


@monitor_router.get("/process/metrics")
async def process_metrics(request):
    try:
        headers = _process_collect_headers(request, require_ansible_node=True)
    except ValueError as error:
        return _monitor_error_response("process", str(error), status=400, host=request.headers.get("host"))

    def build_params(req):
        return {
            "monitor_type": "process",
            **headers,
            "tags": _standard_tags(
                req,
                defaults={
                    "instance_type": "process",
                    "collect_type": "http",
                    "config_type": "process",
                },
            ),
        }

    return await _run_monitor_handler(
        request,
        monitor_type="process",
        build_params=build_params,
        accept_labels=lambda params: {"host": params.get("host")},
        error_labels=lambda: {"host": request.headers.get("host")},
        log_name="Process",
    )


@monitor_router.get("/windows/wmi/process/metrics")
async def process_wmi_metrics(request):
    try:
        headers = _process_collect_headers(request, require_ansible_node=False)
    except ValueError as error:
        return _monitor_error_response("process_wmi", str(error), status=400, host=request.headers.get("host"))

    def build_params(req):
        return {
            "monitor_type": "process_wmi",
            **headers,
            "tags": _standard_tags(
                req,
                defaults={
                    "instance_type": "process",
                    "collect_type": "http",
                    "config_type": "windows_wmi",
                },
            ),
        }

    return await _run_monitor_handler(
        request,
        monitor_type="process_wmi",
        build_params=build_params,
        accept_labels=lambda params: {"host": params.get("host")},
        error_labels=lambda: {"host": request.headers.get("host")},
        log_name="Process WMI",
    )


@monitor_router.get("/hyperv/metrics")
async def hyperv_metrics(request):
    host = request.headers.get("host")
    username = request.headers.get("username")
    password = request.headers.get("password")
    ansible_node_id = request.headers.get("ansible_node_id", "")
    if not host or not username or not password:
        return _monitor_error_response(
            "hyperv",
            "missing required headers: host, username, password",
            status=400,
        )
    if not ansible_node_id:
        return _monitor_error_response("hyperv", "missing ansible_node_id header", status=400)

    def build_params(req):
        return {
            "monitor_type": "hyperv",
            "host": host,
            "username": username,
            "password": password,
            "port": req.headers.get("port", "5985"),
            "ansible_node_id": ansible_node_id,
            "credential_encoding": req.headers.get("credential_encoding", "url"),
            "winrm_scheme": req.headers.get("winrm_scheme", "http"),
            "winrm_transport": req.headers.get("winrm_transport", "ntlm"),
            "winrm_cert_validation": req.headers.get("winrm_cert_validation", "false"),
            "timeout": _header_timeout(req, 60),
            "tags": _standard_tags(
                req,
                defaults={
                    "instance_type": "hyperv",
                    "collect_type": "http",
                    "config_type": "hyperv",
                },
            ),
        }

    return await _run_monitor_handler(
        request,
        monitor_type="hyperv",
        build_params=build_params,
        accept_labels=lambda params: {"host": params.get("host")},
        error_labels=lambda: {"host": host},
        log_name="Hyper-V",
    )


def _aix_os_monitor_params(request, *, config_type: str) -> dict:
    host = request.headers.get("host")
    username = request.headers.get("username")
    password = request.headers.get("password")
    auth_type = request.headers.get("auth_type", "password")
    private_key_content = request.headers.get("private_key_content", "")
    private_key_passphrase = request.headers.get("private_key_passphrase", "")
    credential_encoding = request.headers.get("credential_encoding", "url")
    port = request.headers.get("port", "22")
    ansible_node_id = request.headers.get("ansible_node_id", "")
    if not host or not username:
        raise ValueError("missing required headers: host, username")
    if auth_type == "private_key":
        if not private_key_content:
            raise ValueError("missing required headers: private_key_content")
    elif not password:
        raise ValueError("missing required headers: host, username, password")
    if not ansible_node_id:
        raise ValueError("missing ansible_node_id header")
    logger.info("event=aix_os_monitor_request host=%s config_type=%s monitor_type=host", host, config_type)
    return {
        "monitor_type": "host",
        "host": host,
        "os_type": "aix",
        "username": username,
        "password": password,
        "port": port,
        "ansible_node_id": ansible_node_id,
        "auth_type": auth_type,
        "private_key_content": private_key_content,
        "private_key_passphrase": private_key_passphrase,
        "credential_encoding": credential_encoding,
        "tags": _standard_tags(
            request,
            defaults={
                "instance_type": "os",
                "collect_type": "http",
                "config_type": config_type,
            },
        ),
    }


@monitor_router.get("/host_aix_remote/metrics")
async def host_aix_remote_metrics(request):
    try:
        params = _aix_os_monitor_params(request, config_type="host_aix_remote")
    except ValueError as error:
        return _monitor_error_response("host", str(error), status=400, host=request.headers.get("host"))
    return await _run_monitor_handler(
        request,
        monitor_type="host",
        build_params=lambda _req: params,
        accept_labels=lambda task_params: {"host": task_params.get("host")},
        error_labels=lambda: {"host": request.headers.get("host")},
        log_name="HostAIXRemote",
    )


def _freebsd_os_monitor_params(request, *, config_type: str) -> dict:
    host = request.headers.get("host")
    username = request.headers.get("username")
    password = request.headers.get("password")
    auth_type = request.headers.get("auth_type", "password")
    private_key_content = request.headers.get("private_key_content", "")
    private_key_passphrase = request.headers.get("private_key_passphrase", "")
    credential_encoding = request.headers.get("credential_encoding", "url")
    port = request.headers.get("port", "22")
    ansible_node_id = request.headers.get("ansible_node_id", "")
    if not host or not username:
        raise ValueError("missing required headers: host, username")
    if auth_type == "private_key":
        if not private_key_content:
            raise ValueError("missing required headers: private_key_content")
    elif not password:
        raise ValueError("missing required headers: host, username, password")
    if not ansible_node_id:
        raise ValueError("missing ansible_node_id header")
    logger.debug("event=freebsd_os_monitor_request host=%s config_type=%s monitor_type=host", host, config_type)
    return {
        "monitor_type": "host",
        "host": host,
        "os_type": "freebsd",
        "username": username,
        "password": password,
        "port": port,
        "ansible_node_id": ansible_node_id,
        "auth_type": auth_type,
        "private_key_content": private_key_content,
        "private_key_passphrase": private_key_passphrase,
        "credential_encoding": credential_encoding,
        "tags": _standard_tags(
            request,
            defaults={
                "instance_type": "os",
                "collect_type": "http",
                "config_type": config_type,
            },
        ),
    }


@monitor_router.get("/host_freebsd_remote/metrics")
async def host_freebsd_remote_metrics(request):
    try:
        params = _freebsd_os_monitor_params(request, config_type="host_freebsd_remote")
    except ValueError as error:
        return _monitor_error_response("host", str(error), status=400, host=request.headers.get("host"))
    return await _run_monitor_handler(
        request,
        monitor_type="host",
        build_params=lambda _req: params,
        accept_labels=lambda task_params: {"host": task_params.get("host")},
        error_labels=lambda: {"host": request.headers.get("host")},
        log_name="HostFreeBSDRemote",
        request_log_level="debug",
    )


def _solaris_os_monitor_params(request, *, config_type: str) -> dict:
    host = request.headers.get("host")
    username = request.headers.get("username")
    password = request.headers.get("password")
    auth_type = request.headers.get("auth_type", "password")
    private_key_content = request.headers.get("private_key_content", "")
    private_key_passphrase = request.headers.get("private_key_passphrase", "")
    credential_encoding = request.headers.get("credential_encoding", "url")
    port = request.headers.get("port", "22")
    ansible_node_id = request.headers.get("ansible_node_id", "")
    if not host or not username:
        raise ValueError("missing required headers: host, username")
    if auth_type == "private_key":
        if not private_key_content:
            raise ValueError("missing required headers: private_key_content")
    elif not password:
        raise ValueError("missing required headers: host, username, password")
    if not ansible_node_id:
        raise ValueError("missing ansible_node_id header")
    logger.debug("event=solaris_os_monitor_request host=%s config_type=%s monitor_type=host", host, config_type)
    return {
        "monitor_type": "host",
        "host": host,
        "os_type": "solaris",
        "username": username,
        "password": password,
        "port": port,
        "ansible_node_id": ansible_node_id,
        "auth_type": auth_type,
        "private_key_content": private_key_content,
        "private_key_passphrase": private_key_passphrase,
        "credential_encoding": credential_encoding,
        "tags": _standard_tags(
            request,
            defaults={
                "instance_type": "os",
                "collect_type": "http",
                "config_type": config_type,
            },
        ),
    }


@monitor_router.get("/host_solaris_remote/metrics")
async def host_solaris_remote_metrics(request):
    try:
        params = _solaris_os_monitor_params(request, config_type="host_solaris_remote")
    except ValueError as error:
        return _monitor_error_response("host", str(error), status=400, host=request.headers.get("host"))
    return await _run_monitor_handler(
        request,
        monitor_type="host",
        build_params=lambda _req: params,
        accept_labels=lambda task_params: {"host": task_params.get("host")},
        error_labels=lambda: {"host": request.headers.get("host")},
        log_name="HostSolarisRemote",
        request_log_level="debug",
    )


def _hpux_os_monitor_params(request, *, config_type: str) -> dict:
    host = request.headers.get("host")
    username = request.headers.get("username")
    password = request.headers.get("password")
    auth_type = request.headers.get("auth_type", "password")
    private_key_content = request.headers.get("private_key_content", "")
    private_key_passphrase = request.headers.get("private_key_passphrase", "")
    credential_encoding = request.headers.get("credential_encoding", "url")
    port = request.headers.get("port", "22")
    ansible_node_id = request.headers.get("ansible_node_id", "")
    if not host or not username:
        raise ValueError("missing required headers: host, username")
    if auth_type == "private_key":
        if not private_key_content:
            raise ValueError("missing required headers: private_key_content")
    elif not password:
        raise ValueError("missing required headers: host, username, password")
    if not ansible_node_id:
        raise ValueError("missing ansible_node_id header")
    logger.debug("event=hpux_os_monitor_request host=%s config_type=%s monitor_type=host", host, config_type)
    return {
        "monitor_type": "host",
        "host": host,
        "os_type": "hpux",
        "username": username,
        "password": password,
        "port": port,
        "ansible_node_id": ansible_node_id,
        "auth_type": auth_type,
        "private_key_content": private_key_content,
        "private_key_passphrase": private_key_passphrase,
        "credential_encoding": credential_encoding,
        "tags": _standard_tags(
            request,
            defaults={
                "instance_type": "os",
                "collect_type": "http",
                "config_type": config_type,
            },
        ),
    }


@monitor_router.get("/host_hpux_remote/metrics")
async def host_hpux_remote_metrics(request):
    try:
        params = _hpux_os_monitor_params(request, config_type="host_hpux_remote")
    except ValueError as error:
        return _monitor_error_response("host", str(error), status=400, host=request.headers.get("host"))
    return await _run_monitor_handler(
        request,
        monitor_type="host",
        build_params=lambda _req: params,
        accept_labels=lambda task_params: {"host": task_params.get("host")},
        error_labels=lambda: {"host": request.headers.get("host")},
        log_name="HostHPUXRemote",
        request_log_level="debug",
    )


@monitor_router.get("/cisco_meraki/metrics")
async def cisco_meraki_metrics(request):
    def build_params(req):
        base_url = (req.headers.get("base_url") or req.headers.get("host") or "https://api.meraki.com").strip()
        organization_id = (req.headers.get("organization_id") or "").strip()
        return {
            "monitor_type": "cisco_meraki",
            "password": req.headers.get("password"),
            "base_url": base_url,
            "organization_id": organization_id,
            "timespan": req.args.get("timespan", 86400),
            "uplink_timespan": req.headers.get("uplink_timespan"),
            "preflight_kind": "https",
            "preflight_kind_explicit": True,
            "host": base_url,
            "timeout": _header_timeout(req, 180),
            "tags": _standard_tags(
                req,
                defaults={
                    "instance_type": "cisco_meraki",
                    "collect_type": "http",
                    "config_type": "cisco_meraki",
                },
            ),
        }

    return await _run_monitor_handler(
        request,
        monitor_type="cisco_meraki",
        build_params=build_params,
        accept_labels=lambda params: {"organization_id": params.get("organization_id")},
        error_labels=lambda: {"organization_id": request.headers.get("organization_id")},
        log_name="Meraki",
    )


def _parse_verify_tls(raw: Any, default: bool = True) -> bool:
    if raw in (None, ""):
        return default
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() not in {"0", "false", "no", "off"}


@monitor_router.get("/redfish/metrics")
async def redfish_metrics(request):
    def build_params(req):
        raw_port = req.headers.get("port") or 443
        try:
            port = int(raw_port)
        except (TypeError, ValueError):
            port = 443
        return {
            "monitor_type": "redfish",
            "username": req.headers.get("username"),
            "password": req.headers.get("password"),
            "host": (req.headers.get("host") or "").strip(),
            "port": port,
            "verify_tls": _parse_verify_tls(req.headers.get("verify_tls")),
            "preflight_kind": "https",
            "preflight_kind_explicit": True,
            "instance_id": req.headers.get("instance_id", ""),
            "tags": _standard_tags(
                req,
                defaults={
                    "instance_type": "hardware_server",
                    "collect_type": "redfish",
                    "config_type": "hardware_server",
                },
            ),
        }

    return await _run_monitor_handler(
        request,
        monitor_type="redfish",
        build_params=build_params,
        accept_labels=lambda params: {"host": params.get("host")},
        error_labels=lambda: {"host": request.headers.get("host")},
        log_name="Redfish",
    )
