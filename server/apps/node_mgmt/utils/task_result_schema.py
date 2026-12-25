from __future__ import annotations

from apps.node_mgmt.constants.installer import InstallerConstants
from apps.node_mgmt.utils.installer_schema import normalize_failure, normalize_installer_action, normalize_overall_status

"""Shared normalization helpers for generic task result envelopes."""

# 完成事件只表示协议结束，不计入页面步骤。旧协议缺少的可选步骤仅在实际收到时计数。
EXPECTED_INSTALLER_STEPS = [step for step in InstallerConstants.LEGACY_INSTALLER_STEP_SEQUENCE if step != "install_complete"]
CURRENT_INSTALLER_STEPS = [step for step in InstallerConstants.INSTALLER_STEP_SEQUENCE if step != "install_complete"]
OPTIONAL_INSTALLER_STEPS = set(CURRENT_INSTALLER_STEPS) - set(EXPECTED_INSTALLER_STEPS)


def project_task_status_from_summary(summary):
    total = summary.get("total") or 0
    if total <= 0:
        return "waiting"
    waiting = summary.get("waiting") or 0
    running = summary.get("running") or 0
    if waiting == total:
        return "waiting"
    if waiting or running:
        return "running"
    return "finished"


def _extract_latest_failure_from_steps(steps, *, installer_only=False):
    if not isinstance(steps, list):
        return None
    for step in reversed(steps):
        details = step.get("details") if isinstance(step, dict) else None
        if not isinstance(details, dict) or (installer_only and details.get("installer_event") is not True):
            continue
        if details.get("failure"):
            return details["failure"]
    return None


def _extract_latest_installer_failure_from_steps(steps):
    """Prefer a terminal installer event over a later transport wrapper error."""
    return _extract_latest_failure_from_steps(steps, installer_only=True)


def _prefer_failure(current, candidate):
    if not isinstance(candidate, dict):
        return current
    if not isinstance(current, dict) or candidate.get("type") == "manual_recovery_required":
        return candidate
    if current.get("type") == "manual_recovery_required":
        return current
    return candidate


def _normalize_step_message(step_message):
    return step_message if isinstance(step_message, str) and step_message.strip() else "--"


def _is_installer_event_step(step):
    details = step.get("details") if isinstance(step, dict) else None
    return isinstance(details, dict) and details.get("installer_event") is True


def _canonical_installer_step(step):
    details = step.get("details") if isinstance(step.get("details"), dict) else {}
    tracked_action = step.get("action")
    if tracked_action in EXPECTED_INSTALLER_STEPS or tracked_action in OPTIONAL_INSTALLER_STEPS:
        return tracked_action
    return normalize_installer_action(details.get("raw_step") or tracked_action)


def _build_installer_summary(steps, overall_status=None):
    if not isinstance(steps, list):
        return None

    installer_steps = [step for step in steps if _is_installer_event_step(step)]
    if not installer_steps and not any(isinstance(step, dict) and step.get("action") in {"run", "connectivity_check"} for step in steps):
        return None

    # 字典保留首次出现的位置，同一动作重复上报时使用最新内容。
    latest = {}
    for step in installer_steps:
        action = _canonical_installer_step(step)
        latest[action] = {**step, "action": action}

    counted_steps = [action for action in CURRENT_INSTALLER_STEPS if action not in OPTIONAL_INSTALLER_STEPS or action in latest]
    display_steps = [step for action, step in latest.items() if action in CURRENT_INSTALLER_STEPS]
    completed_steps = [step["action"] for step in display_steps if step.get("status") == "success"]
    missing_steps = [action for action in counted_steps if action not in latest] if installer_steps else []
    duplicate_count = len(installer_steps) - len(latest)
    last_step = display_steps[-1] if display_steps else None
    connectivity_step = _latest_step_by_action(steps, "connectivity_check")
    connectivity_status = connectivity_step.get("status") if connectivity_step else None

    anomalies = []
    state = "installer_events_complete"
    if not installer_steps:
        state = "no_installer_events"
        if connectivity_status == "success":
            state = "installer_success_without_detail"
        elif connectivity_status in {"error", "timeout"}:
            state = "installer_no_report_connectivity_timeout"
        anomalies.append("no_installer_events")
    elif overall_status == "success" and missing_steps:
        state = "installer_success_with_incomplete_detail"
        anomalies.append("incomplete_installer_events")
    elif any(step.get("status") in {"error", "timeout"} for step in display_steps):
        state = "incomplete_installer_events"
        anomalies.append(state)
    elif missing_steps:
        state = "installer_events_in_progress"
    elif connectivity_status == "running":
        state = "installer_success_connectivity_pending"
        anomalies.append(state)
    elif connectivity_status in {"error", "timeout"}:
        state = "installer_success_connectivity_timeout"
        anomalies.append(state)
    elif overall_status == "success":
        state = "installer_success_connectivity_confirmed"

    if duplicate_count:
        anomalies.insert(0, "duplicated_events")

    return {
        "state": state,
        "expected_steps": counted_steps,
        "expected_count": len(counted_steps),
        "observed_count": len(installer_steps),
        "completed_steps": completed_steps,
        "completed_count": len(completed_steps),
        "missing_steps": missing_steps,
        "duplicate_count": duplicate_count,
        "last_step": last_step.get("action") if last_step else None,
        "last_status": last_step.get("status") if last_step else None,
        "anomalies": anomalies,
        "steps": display_steps,
    }


def _latest_step_by_action(steps, action):
    if not isinstance(steps, list):
        return None

    return next((step for step in reversed(steps) if isinstance(step, dict) and step.get("action") == action), None)


def _build_controller_install_display(
    steps,
    installer_summary,
    overall_status=None,
    connectivity_observed=False,
):
    if not isinstance(installer_summary, dict):
        return None

    credential_step = _latest_step_by_action(steps, "credential_check")
    command_step = _latest_step_by_action(steps, "run")
    summary_state = installer_summary.get("state")
    installer_steps_received = bool(installer_summary.get("observed_count"))

    def display(state, phase, severity):
        return {"state": state, "phase": phase, "severity": severity, "installer_steps_received": installer_steps_received}

    # 任务终态优先。缺少上报只影响诊断提示，不能让已成功的任务回到运行中。
    if overall_status == "success":
        if summary_state == "installer_success_without_detail":
            return display("success_without_detail", "node_connectivity", "success")
        if summary_state == "installer_success_with_incomplete_detail":
            return display("success_with_incomplete_detail", "node_connectivity", "success")
        return display("success", "node_connectivity", "success")

    if credential_step and credential_step.get("status") in {"error", "timeout"}:
        return display("credential_failed", "credential_validation", "error")
    if command_step and command_step.get("status") in {"error", "timeout"}:
        return display("command_failed", "command_dispatch", "error")
    if command_step and command_step.get("status") == "running" and not installer_steps_received:
        return display("command_running", "command_dispatch", "processing")

    if summary_state == "installer_success_without_detail":
        return display("success_without_detail", "node_connectivity", "success")
    if summary_state == "installer_no_report_connectivity_timeout":
        return display("installer_no_report", "installer_execution", "error")
    if summary_state == "no_installer_events":
        return display("installer_no_report", "installer_execution", "warning")
    if summary_state == "incomplete_installer_events":
        failed = any(isinstance(step, dict) and step.get("status") in {"error", "timeout"} for step in installer_summary.get("steps", []))
        if failed or overall_status in {"error", "timeout"}:
            return display("installer_failed", "installer_execution", "error")
        return display("installer_running", "installer_execution", "processing")
    if summary_state == "installer_events_in_progress":
        return display("installer_finalizing" if connectivity_observed else "installer_running", "installer_execution", "processing")
    if summary_state == "installer_success_connectivity_pending":
        return display("connectivity_waiting", "node_connectivity", "processing")
    if summary_state == "installer_success_connectivity_timeout":
        return display("connectivity_failed", "node_connectivity", "error")
    if summary_state == "installer_success_connectivity_confirmed":
        return display("success", "node_connectivity", "success")
    if overall_status in {"error", "timeout", "cancelled"}:
        return display("command_failed", "command_dispatch", "error")
    return display("installer_running" if installer_steps_received else "installer_waiting", "installer_execution", "processing")


def normalize_task_details(details=None, *, message=None, error=None):
    """Preserve legacy detail keys while attaching normalized failure data."""
    prepared_details = details.copy() if isinstance(details, dict) else {}
    failure = normalize_failure(message=message, error=error, details=prepared_details)
    if failure:
        prepared_details["failure"] = failure
        if failure.get("type") == "timeout":
            prepared_details["timeout"] = True
    return prepared_details or None


def apply_result_envelope(result=None, *, overall_status=None, final_message=None, failure=None):
    """Guarantee top-level task result fields and normalized terminal failure."""
    prepared_result = result.copy() if isinstance(result, dict) else {}
    steps = prepared_result.get("steps")
    prepared_result["steps"] = steps if isinstance(steps, list) else []

    if overall_status is not None:
        prepared_result["overall_status"] = normalize_overall_status(overall_status)

    if final_message is not None:
        prepared_result["final_message"] = final_message

    normalized_failure = normalize_failure(
        message=(failure or {}).get("message") if isinstance(failure, dict) else None,
        error=(failure or {}).get("raw_error") if isinstance(failure, dict) else None,
        details=failure,
    )

    current_status = prepared_result.get("overall_status")
    if current_status in {"error", "timeout", "cancelled"} and normalized_failure:
        prepared_result["failure"] = normalized_failure
    elif current_status == "success":
        prepared_result.pop("failure", None)

    return prepared_result


def normalize_task_result_for_read(result=None):
    """Normalize historical task result payloads before returning them to readers."""
    prepared_result = apply_result_envelope(
        result,
        overall_status=(result or {}).get("overall_status") if isinstance(result, dict) else None,
        final_message=(result or {}).get("final_message") if isinstance(result, dict) else None,
        failure=(result or {}).get("failure") if isinstance(result, dict) else None,
    )

    steps = prepared_result.get("steps", [])
    normalized_steps = []
    latest_failure = None
    latest_installer_failure = None

    for step in steps:
        if not isinstance(step, dict):
            continue

        step_details_raw = step.get("details") if isinstance(step.get("details"), dict) else None
        step_status = step.get("status") or "waiting"
        step_message = _normalize_step_message(step.get("message"))
        should_attach_failure = step_status in {"error", "timeout"} or (step_details_raw or {}).get("error_type") == "timeout"
        step_details = normalize_task_details(
            step_details_raw,
            message=step_message if should_attach_failure else None,
            error=step_details_raw.get("error") if step_details_raw else None,
        )

        normalized_step = {
            "action": step.get("action") or "unknown",
            "status": step_status,
            "message": step_message,
            "timestamp": step.get("timestamp") or "",
        }
        if step_details:
            normalized_step["details"] = step_details
            latest_failure = _prefer_failure(latest_failure, step_details.get("failure"))
            if step_details.get("installer_event") is True:
                latest_installer_failure = _prefer_failure(
                    latest_installer_failure,
                    step_details.get("failure"),
                )

        normalized_steps.append(normalized_step)

    prepared_result["steps"] = normalized_steps

    installer_progress = prepared_result.get("installer_progress")
    if not isinstance(installer_progress, dict):
        prepared_result["installer_progress"] = None

    latest_failure = _prefer_failure(latest_failure, prepared_result.get("failure"))
    latest_failure = latest_failure or _extract_latest_failure_from_steps(prepared_result.get("steps"))
    latest_failure = _prefer_failure(latest_failure, latest_installer_failure)

    if latest_failure and prepared_result.get("overall_status") in {"error", "timeout", "cancelled"}:
        prepared_result["failure"] = latest_failure

    installer_summary = _build_installer_summary(
        normalized_steps,
        overall_status=prepared_result.get("overall_status"),
    )
    if installer_summary:
        prepared_result["installer_summary"] = installer_summary
        prepared_result["controller_install_display"] = _build_controller_install_display(
            normalized_steps,
            installer_summary,
            overall_status=prepared_result.get("overall_status"),
            connectivity_observed=prepared_result.get("connectivity_observed") is True,
        )
    else:
        prepared_result.pop("installer_summary", None)
        prepared_result.pop("controller_install_display", None)

    return prepared_result
