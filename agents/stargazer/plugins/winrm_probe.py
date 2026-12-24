"""WinRM 通用测试脚本。只证明通道和凭据，不执行用户采集脚本。"""

from __future__ import annotations

from core.collection.contracts import AccessProbeResult, AccessProbeStatus
from core.infra.ansible_rpc import ansible_adhoc


async def probe_winrm(params: dict) -> AccessProbeResult:
    host = params.get("host") or params.get("connect_ip") or ""
    node_id = str(params.get("node_id") or params.get("ansible_node_id") or "").strip()
    try:
        timeout = int(params.get("execute_timeout") or params.get("timeout") or 60)
    except (TypeError, ValueError):
        timeout = 60
    timeout = max(1, min(timeout, 600))
    result = await ansible_adhoc(
        ansible_node_id=node_id,
        host_credentials=[
            {
                "host": host,
                "user": params.get("username") or params.get("user") or "",
                "password": params.get("password") or "",
                "connection": "winrm",
                "port": int(params.get("port") or 5986),
                "winrm_scheme": params.get("winrm_scheme") or "https",
                "winrm_transport": params.get("winrm_transport") or "ntlm",
                "winrm_cert_validation": str(params.get("winrm_cert_validation") or "").lower() in {"1", "true", "yes"},
            }
        ],
        module="win_shell",
        module_args="Write-Output ok",
        execute_timeout=timeout,
    )
    if result.get("success"):
        return AccessProbeResult(status=AccessProbeStatus.READY)
    from tasks.collectors.host_collector import classify_ansible_failure, extract_ansible_failure_summary

    summary = extract_ansible_failure_summary(result, host)
    kind = classify_ansible_failure(summary)
    if kind == "authentication_failed":
        return AccessProbeResult(status=AccessProbeStatus.AUTH_FAILED, error_code="authentication_failed")
    if kind == "target_unreachable":
        return AccessProbeResult(status=AccessProbeStatus.TARGET_UNREACHABLE, error_code="target_unreachable")
    return AccessProbeResult(status=AccessProbeStatus.SERVICE_UNAVAILABLE, error_code="service_unavailable")
