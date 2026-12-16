from __future__ import annotations

import re
from typing import Any, cast

from django.utils import timezone

from apps.node_mgmt.constants.installer import InstallerConstants

"""Canonical write-path schema helpers for installer task results."""


def _aware_now_iso() -> str:
    return timezone.now().isoformat()


INSTALLER_ACTION_MESSAGES = {
    "bootstrap_running": "Start installation",
    "clock_check": "Check node and Server clocks",
    "download": "Download installer files",
    "stop_service": "Stop existing controller service",
    "write_config": "Write configuration",
    "install": "Install controller",
    "install_complete": "Finalize installation",
    "configure_runtime": "Configure runtime",
    "installer": "Run installer",
}


FAILURE_SUMMARY_MAP = {
    "object_missing": "Required installation package was not found in object storage",
    "bucket_missing": "Object storage bucket is missing or not initialized",
    "connection": "Failed to connect to the required service during installation",
    "certificate": "HTTPS certificate validation failed; the remote peer certificate is not trusted",
    "winrm_busy": "The target WinRM session is busy or stalled while receiving the remote command",
    "timeout": "The installation step timed out before completion",
    "auth": "Authentication failed while accessing the required resource",
    "permission": "Insufficient permissions blocked the installation step",
    "file_busy": "A running process is blocking the target file from being replaced",
    "disk": "The target host does not have enough disk space for installation",
    "package_invalid": "The downloaded package is invalid or corrupted",
    "arch_mismatch": "The package architecture does not match the target host",
    "manual_recovery_required": "The previous installation was preserved but requires manual recovery",
    "clock_skew": "The node and Server clocks differ beyond the allowed threshold",
    "unknown": "The installation step failed with an unexpected error",
}

FAILURE_CONTEXT_FIELDS = (
    "bucket",
    "file_key",
    "package_name",
    "cpu_architecture",
    "install_dir",
    "target_path",
    "exit_code",
    "node_time",
    "server_time",
    "clock_offset_seconds",
    "clock_skew_seconds",
    "max_clock_skew_seconds",
)

SENSITIVE_QUERY_VALUE_PATTERN = re.compile(r"(?i)([?&](?:token|access_token|password|secret)=)[^&\s\"'<>]+")


def _coerce_number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None

    try:
        number = float(value)
    except (TypeError, ValueError):
        return None

    if number != number:
        return None

    return number


def _coerce_non_negative_int(value: Any) -> int | None:
    number = _coerce_number(value)
    if number is None:
        return None
    return max(int(number), 0)


def _clean_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _redact_sensitive_text(value: Any) -> str | None:
    text = _clean_text(value)
    if not text:
        return None
    return SENSITIVE_QUERY_VALUE_PATTERN.sub(r"\1<redacted>", text)


def _extract_target_path(message: str | None) -> str | None:
    normalized_message = _clean_text(message)
    if not normalized_message:
        return None

    path_patterns = [
        r"open\s+(?P<path>/\S+):\s+text file busy",
        r"(?P<path>/\S+):\s+permission denied",
        r"(?P<path>/\S+):\s+no such file or directory",
    ]
    for pattern in path_patterns:
        match = re.search(pattern, normalized_message, flags=re.IGNORECASE)
        if match:
            return _clean_text(match.group("path"))
    return None


def _extract_failure_context(details: dict[str, Any] | None, message: str | None, error: str | None) -> dict[str, Any] | None:
    prepared_details = details if isinstance(details, dict) else {}
    context: dict[str, Any] = {}

    for field_name in FAILURE_CONTEXT_FIELDS:
        if field_name in prepared_details and prepared_details.get(field_name) not in (None, ""):
            context[field_name] = prepared_details.get(field_name)

    file_key = _clean_text(prepared_details.get("package_file_key"))
    if file_key and "file_key" not in context:
        context["file_key"] = file_key

    bucket = _clean_text(prepared_details.get("storage_bucket"))
    if bucket and "bucket" not in context:
        context["bucket"] = bucket

    package_name = _clean_text(prepared_details.get("file_name"))
    if package_name and "package_name" not in context:
        context["package_name"] = package_name

    target_path = _extract_target_path(message) or _extract_target_path(error)
    if target_path and "target_path" not in context:
        context["target_path"] = target_path

    return context or None


def _infer_failure_type(message: str | None, error: str | None, details: dict[str, Any] | None) -> str:
    prepared_details = details if isinstance(details, dict) else {}
    explicit_error_type = _clean_text(prepared_details.get("error_type"))
    normalized_text = " ".join(filter(None, [_clean_text(message), _clean_text(error), _clean_text(prepared_details.get("service_error"))]))
    normalized_text = normalized_text.lower()

    if explicit_error_type == "timeout" or prepared_details.get("timeout"):
        return "timeout"

    if "text file busy" in normalized_text:
        return "file_busy"
    if "object not found" in normalized_text or "get object failed" in normalized_text:
        return "object_missing"
    if "bucket" in normalized_text and "not found" in normalized_text:
        return "bucket_missing"
    if any(
        marker in normalized_text
        for marker in [
            "certificate_verify_failed",
            "certificate verify failed",
            "unable to get local issuer certificate",
            "sslcerverificationerror",
            "winrm https certificate validation failed",
            "does not trust the target",
            "server certificate validation",
            "hostname mismatch",
            "certificate has expired",
            "certificate signed by unknown authority",
            "x509: certificate",
        ]
    ):
        return "certificate"
    if any(
        marker in normalized_text
        for marker in [
            "winrm session is busy",
            "wsman fault 170",
            "wsmanfault_code': 170",
            "wsmanfault_code': '170'",
            "请求的资源在使用中",
            "winrm send_input failed",
        ]
    ):
        return "winrm_busy"
    if any(
        marker in normalized_text
        for marker in [
            "authentication failed",
            "unable to authenticate",
            "no supported methods remain",
            "authorization violation",
            "access denied",
            "invalid credentials",
            "permission violation",
        ]
    ):
        return "auth"
    if explicit_error_type == "connection" or any(
        marker in normalized_text
        for marker in [
            "connection refused",
            "connection reset",
            "no route to host",
            "network is unreachable",
            "ssh client",
            "unreachable!",
            "unreachable over winrm",
            "winrm connection",
            "establish winrm connection",
        ]
    ):
        return "connection"
    if any(marker in normalized_text for marker in ["permission denied", "operation not permitted", "read-only file system"]):
        return "permission"
    if any(marker in normalized_text for marker in ["no space left on device", "disk quota exceeded", "not enough space"]):
        return "disk"
    if any(
        marker in normalized_text
        for marker in [
            "exec format error",
            "does not match expected architecture",
            "architecture mismatch",
            "wrong architecture",
        ]
    ):
        return "arch_mismatch"
    if any(
        marker in normalized_text
        for marker in [
            "unexpected eof",
            "not in gzip format",
            "invalid tar",
            "archive/tar",
            "checksum mismatch",
            "corrupt",
        ]
    ):
        return "package_invalid"

    return (
        explicit_error_type
        if explicit_error_type in {"connection", "certificate", "winrm_busy", "timeout", "manual_recovery_required", "clock_skew"}
        else "unknown"
    )


def _has_failure_signal(message: str | None, error: str | None, details: dict[str, Any] | None) -> bool:
    prepared_details = details if isinstance(details, dict) else {}
    if _clean_text(error):
        return True
    if _clean_text(prepared_details.get("error")) or _clean_text(prepared_details.get("service_error")):
        return True
    if _clean_text(prepared_details.get("error_message")) or _clean_text(prepared_details.get("error_type")):
        return True
    if prepared_details.get("timeout") or prepared_details.get("exit_code") not in (None, "", 0, "0"):
        return True

    normalized_text = " ".join(
        filter(
            None,
            [
                _clean_text(message),
                _clean_text(prepared_details.get("message")),
            ],
        )
    ).lower()
    if not normalized_text:
        return False

    return any(
        marker in normalized_text
        for marker in [
            "fail",
            "error",
            "timeout",
            "timed out",
            "unable",
            "denied",
            "refused",
            "unreachable",
            "not found",
            "no route",
            "no space",
            "text file busy",
            "corrupt",
            "invalid",
            "mismatch",
        ]
    )


def normalize_installer_action(raw_step: Any) -> str:
    """Map raw installer step names to canonical action names."""
    normalized_step = _clean_text(raw_step)
    if not normalized_step:
        return "installer"
    return InstallerConstants.INSTALLER_EVENT_STEP_MAP.get(normalized_step, normalized_step)


def default_installer_message(action: str) -> str:
    if action in INSTALLER_ACTION_MESSAGES:
        return INSTALLER_ACTION_MESSAGES[action]
    return (action or "installer").replace("_", " ").title()


def normalize_installer_status(raw_status: Any) -> str:
    """Normalize installer step status into the canonical task-step set."""
    normalized_status = (_clean_text(raw_status) or InstallerConstants.STEP_STATUS_RUNNING).lower()
    return InstallerConstants.INSTALLER_EVENT_STATUS_MAP.get(normalized_status, InstallerConstants.STEP_STATUS_RUNNING)


def normalize_overall_status(raw_status: Any) -> str:
    """Normalize task overall status while keeping existing enum semantics."""
    normalized_status = (_clean_text(raw_status) or InstallerConstants.OVERALL_STATUS_ERROR).lower()
    allowed_statuses = {
        InstallerConstants.OVERALL_STATUS_WAITING,
        InstallerConstants.OVERALL_STATUS_RUNNING,
        InstallerConstants.OVERALL_STATUS_SUCCESS,
        InstallerConstants.OVERALL_STATUS_ERROR,
        InstallerConstants.OVERALL_STATUS_TIMEOUT,
        InstallerConstants.OVERALL_STATUS_CANCELLED,
    }
    if normalized_status in allowed_statuses:
        return normalized_status
    return InstallerConstants.OVERALL_STATUS_ERROR


def normalize_progress(percent=None, current=None, total=None, unit="bytes") -> dict:
    """Normalize progress values stored in task result details."""
    normalized_current = _coerce_non_negative_int(current)
    normalized_total = _coerce_non_negative_int(total)
    normalized_percent = _coerce_number(percent)

    if normalized_percent is None and normalized_current is not None and normalized_total:
        normalized_percent = (normalized_current / normalized_total) * 100

    if normalized_percent is not None:
        normalized_percent = max(0, min(int(round(normalized_percent)), 100))

    normalized_unit = unit if normalized_current is not None or normalized_total is not None else None

    return {
        "percent": normalized_percent,
        "current": normalized_current,
        "total": normalized_total,
        "unit": normalized_unit,
    }


def normalize_failure(message=None, error=None, details=None) -> dict | None:
    """Build the shared failure envelope used by task results and step details."""
    prepared_details = details if isinstance(details, dict) else {}
    failure_message = (
        _clean_text(message)
        or _clean_text(prepared_details.get("service_error"))
        or _clean_text(prepared_details.get("error_message"))
        or _clean_text(error)
    )
    if not failure_message:
        return None
    if not _has_failure_signal(message, error, prepared_details):
        return None

    failure_type = _infer_failure_type(message, error, prepared_details)
    failure_code = prepared_details.get("exit_code")
    failure_context = _extract_failure_context(prepared_details, message, error)
    return {
        "message": failure_message,
        "type": failure_type,
        "code": failure_code,
        "summary": FAILURE_SUMMARY_MAP.get(failure_type, FAILURE_SUMMARY_MAP["unknown"]),
        "context": failure_context,
        "retriable": failure_type in {"timeout", "connection", "winrm_busy"},
        "raw_error": _clean_text(error),
    }


def installer_step_index(action: str, sequence: list[str] | None = None) -> int | None:
    selected_sequence = sequence or InstallerConstants.LEGACY_INSTALLER_STEP_SEQUENCE
    if action not in selected_sequence:
        return None
    return selected_sequence.index(action) + 1


def _installer_event_position(event: dict[str, Any], action: str) -> tuple[int | None, int]:
    step_index = event.get("step_index")
    step_total = event.get("step_total")
    if type(step_index) is int and type(step_total) is int and 0 < step_index <= step_total:
        return step_index, step_total

    sequence = (
        InstallerConstants.INSTALLER_STEP_SEQUENCE if action in {"clock_check", "stop_service"} else InstallerConstants.LEGACY_INSTALLER_STEP_SEQUENCE
    )
    return installer_step_index(action, sequence), len(sequence)


def build_installer_event_details(event: dict[str, Any]) -> dict:
    """Build canonical details payload for one installer event line."""
    safe_event = {key: _redact_sensitive_text(value) if isinstance(value, str) else value for key, value in event.items()}
    action = normalize_installer_action(safe_event.get("step"))
    progress = normalize_progress(
        percent=safe_event.get("progress"),
        current=safe_event.get("downloaded_bytes"),
        total=safe_event.get("total_bytes"),
    )
    failure = normalize_failure(
        message=safe_event.get("message"),
        error=safe_event.get("error"),
        details=safe_event,
    )
    step_index, step_total = _installer_event_position(safe_event, action)
    details = {
        "installer_event": True,
        "raw_step": _clean_text(safe_event.get("step")),
        "raw_status": _clean_text(safe_event.get("status")),
        "step_index": step_index,
        "step_total": step_total,
        "progress": progress,
        "timestamp": _clean_text(safe_event.get("timestamp")) or _aware_now_iso(),
        "error": _clean_text(safe_event.get("error")),
        "installer_message": _clean_text(safe_event.get("message")),
        "failure": failure,
    }
    for field_name in (
        "error_type",
        "bucket",
        "file_key",
        "file_name",
        "package_name",
        "cpu_architecture",
        "install_dir",
        "target_path",
        "exit_code",
        "node_time",
        "server_time",
        "clock_offset_seconds",
        "clock_skew_seconds",
        "max_clock_skew_seconds",
    ):
        normalized_value = safe_event.get(field_name)
        if normalized_value not in (None, ""):
            details[field_name] = normalized_value
    return details


def build_installer_event_record(event: dict[str, Any]) -> dict:
    """Build canonical step payload for one installer event line."""
    action = normalize_installer_action(event.get("step"))
    status = normalize_installer_status(event.get("status"))
    details = build_installer_event_details(event)
    message = details.get("installer_message") or default_installer_message(action)
    return {
        "action": action,
        "status": status,
        "message": message,
        "timestamp": details.get("timestamp") or _aware_now_iso(),
        "details": details,
    }


def summarize_installer_progress(result: dict | None) -> dict | None:
    """Summarize the latest installer-event step for frontend progress UI."""
    if not isinstance(result, dict):
        return None

    steps = result.get("steps", [])
    if not isinstance(steps, list):
        return None

    installer_steps = []
    for step in steps:
        if not isinstance(step, dict):
            continue
        details = step.get("details")
        if not isinstance(details, dict) or not details.get("installer_event"):
            continue
        installer_steps.append(step)

    if not installer_steps:
        return None

    latest = installer_steps[-1]
    details = latest.get("details")
    if not isinstance(details, dict):
        details = {}

    progress = details.get("progress")
    if not isinstance(progress, dict):
        progress = {}

    details = cast(dict[str, Any], details)
    progress = cast(dict[str, Any], progress)

    action = latest.get("action") or normalize_installer_action(details.get("raw_step"))
    sequence = (
        InstallerConstants.INSTALLER_STEP_SEQUENCE
        if any(step.get("action") == "clock_check" for step in installer_steps)
        else InstallerConstants.LEGACY_INSTALLER_STEP_SEQUENCE
    )

    return {
        "current_step": action,
        "current_status": normalize_installer_status(latest.get("status")),
        "current_message": latest.get("message") or details.get("installer_message") or default_installer_message(action),
        "progress": normalize_progress(
            percent=progress.get("percent"),
            current=progress.get("current"),
            total=progress.get("total"),
            unit=progress.get("unit") or "bytes",
        ),
        "step_index": details.get("step_index") or installer_step_index(action, sequence),
        "step_total": details.get("step_total") or len(sequence),
    }
