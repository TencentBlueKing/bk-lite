import hashlib
import json
import queue
import threading
import time
import uuid

from celery import shared_task
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.exceptions.base_app_exception import BaseAppException
from apps.core.logger import node_logger as logger
from apps.core.utils.crypto.aes_crypto import AESCryptor
from apps.node_mgmt.constants.collector import CollectorConstants
from apps.node_mgmt.constants.controller import ControllerConstants
from apps.node_mgmt.constants.installer import InstallerConstants
from apps.node_mgmt.constants.node import NodeConstants
from apps.node_mgmt.models import Collector, CollectorTask, ControllerTask, ControllerTaskNode, Node, NodeCollectorInstallStatus, PackageVersion
from apps.node_mgmt.services.converge_slot import install_slot_key, release_converge_slot
from apps.node_mgmt.services.installer import InstallerService
from apps.node_mgmt.services.package import PackageService
from apps.node_mgmt.services.windows_remote_bootstrap import WindowsBootstrapTarget, WindowsRemoteBootstrapService
from apps.node_mgmt.tasks.version_discovery import discover_node_versions
from apps.node_mgmt.utils.architecture import normalize_cpu_architecture
from apps.node_mgmt.utils.installer import (
    download_to_local,
    exec_command_to_local,
    exec_command_to_remote,
    exec_command_to_remote_stream,
    get_uninstall_command,
    unzip_file,
)
from apps.node_mgmt.utils.installer_schema import (
    build_installer_event_record,
    normalize_failure,
    normalize_overall_status,
    summarize_installer_progress,
)
from apps.node_mgmt.utils.step_tracker import (
    advance_step,
    append_step,
    append_steps,
    build_step,
    clone_steps,
    update_last_running_step,
    update_latest_step_by_action,
)
from apps.node_mgmt.utils.task_result_schema import (
    _extract_latest_failure_from_steps,
    _extract_latest_installer_failure_from_steps,
    apply_result_envelope,
)
from apps.node_mgmt.utils.winrm import default_winrm_port, winrm_profile_error
from config.components.nats import NATS_NAMESPACE
from nats_client.clients import subscribe_lines_sync

CONTROLLER_INSTALL_TASK_TIMEOUT_SECONDS = InstallerConstants.CONTROLLER_INSTALL_TASK_TIMEOUT_SECONDS

INSTALLER_EVENT_PREFIX = "BKINSTALL_EVENT "


def _aware_now_iso() -> str:
    return timezone.now().isoformat()


def _parse_installer_events(output_text: str):
    events = []
    if not output_text:
        return events

    for line in output_text.splitlines():
        if not line.startswith(INSTALLER_EVENT_PREFIX):
            continue
        payload = line[len(INSTALLER_EVENT_PREFIX) :].strip()
        if not payload:
            continue
        try:
            data = json.loads(payload)
        except json.JSONDecodeError:
            continue
        events.append(data)
    return events


def _apply_installer_events_to_node(node_obj, output_text: str):
    events = _parse_installer_events(output_text)
    if not events:
        return False

    steps = (node_obj.result or {}).get("steps", [])
    command_step = next(
        (step for step in reversed(steps) if isinstance(step, dict) and step.get("action") == "run"),
        None,
    )
    if command_step and command_step.get("status") == InstallerConstants.STEP_STATUS_RUNNING:
        _update_step_status_by_action(
            node_obj,
            "run",
            InstallerConstants.STEP_STATUS_SUCCESS,
            "Installer command accepted",
        )

    result = node_obj.result or {}
    fingerprints = list(result.get("_installer_event_fingerprints") or [])
    seen_fingerprints = set(fingerprints)
    applied = False
    for event in events:
        canonical_event = json.dumps(event, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        fingerprint = hashlib.sha256(canonical_event.encode("utf-8")).hexdigest()
        if fingerprint in seen_fingerprints:
            continue
        seen_fingerprints.add(fingerprint)
        fingerprints.append(fingerprint)
        result["_installer_event_fingerprints"] = fingerprints[-256:]
        node_obj.result = result
        applied = True

        event_record = build_installer_event_record(event)
        action = event_record["action"]
        status = event_record["status"]
        message = event_record["message"]
        details = event_record["details"]

        if status == "running":
            steps = (node_obj.result or {}).get("steps", [])
            existing_running = any(
                step.get("action") == action and step.get("status") == InstallerConstants.STEP_STATUS_RUNNING
                for step in reversed(steps)
                if isinstance(step, dict)
            )
            if existing_running:
                _update_step_status_by_action(node_obj, action, InstallerConstants.STEP_STATUS_RUNNING, message, details=details)
            else:
                _add_step(node_obj, action, status, message, details=details)
        else:
            if not _update_step_status_by_action(node_obj, action, status, message, details=details):
                _add_step(node_obj, action, status, message, details=details)

    if applied:
        _refresh_installer_progress(node_obj)
    return applied


def _apply_installer_events_for_execution(node_id: int, output_text: str, execution_id: str, attempt: int):
    with transaction.atomic():
        locked_node = ControllerTaskNode.objects.select_for_update().get(id=node_id)
        result = locked_node.result or {}
        if result.get(InstallerConstants.INSTALLER_EXECUTION_ID_KEY) != execution_id or _get_execution_attempt(locked_node) != attempt:
            return False
        return _apply_installer_events_to_node(locked_node, output_text)


def _claim_installer_execution(node_id: int, execution_id: str, attempt: int) -> dict | None:
    """Claim one Windows bootstrap delivery and reject concurrent redeliveries."""
    with transaction.atomic():
        locked_node = ControllerTaskNode.objects.select_for_update().get(id=node_id)
        result = locked_node.result or {}
        if _get_execution_attempt(locked_node) != attempt or result.get(InstallerConstants.INSTALLER_EXECUTION_ID_KEY):
            return None
        result[InstallerConstants.INSTALLER_EXECUTION_ID_KEY] = execution_id
        locked_node.result = result
        locked_node.save(update_fields=["result"])
        return locked_node.result or {}


def _refresh_installer_execution(node_id: int, execution_id: str, attempt: int) -> dict | None:
    """Revalidate the claim immediately before starting work on the target host."""
    with transaction.atomic():
        locked_node = ControllerTaskNode.objects.select_for_update().get(id=node_id)
        result = locked_node.result or {}
        if (
            locked_node.status != InstallerConstants.STEP_STATUS_RUNNING
            or result.get(InstallerConstants.INSTALLER_EXECUTION_ID_KEY) != execution_id
            or _get_execution_attempt(locked_node) != attempt
        ):
            return None
        return result


def _finish_installer_execution(node_id: int, output_text: str, execution_id: str, attempt: int) -> dict | None:
    """Persist terminal events and release the claim without a fencing gap."""
    with transaction.atomic():
        locked_node = ControllerTaskNode.objects.select_for_update().get(id=node_id)
        result = locked_node.result or {}
        if result.get(InstallerConstants.INSTALLER_EXECUTION_ID_KEY) != execution_id or _get_execution_attempt(locked_node) != attempt:
            return None
        _apply_installer_events_to_node(locked_node, output_text)
        result = locked_node.result or {}
        result.pop(InstallerConstants.INSTALLER_EXECUTION_ID_KEY, None)
        locked_node.result = result
        locked_node.save(update_fields=["result"])
        return locked_node.result or {}


def _fail_installer_execution(
    node_id: int,
    execution_id: str,
    attempt: int,
    error_message: str,
    exception_obj: Exception,
) -> dict | None:
    """Persist a Windows bootstrap failure only while this execution owns the claim."""
    with transaction.atomic():
        locked_node = ControllerTaskNode.objects.select_for_update().get(id=node_id)
        result = locked_node.result or {}
        if result.get(InstallerConstants.INSTALLER_EXECUTION_ID_KEY) != execution_id or _get_execution_attempt(locked_node) != attempt:
            return None
        _handle_step_exception(locked_node, error_message, exception_obj)
        result = locked_node.result or {}
        result.pop(InstallerConstants.INSTALLER_EXECUTION_ID_KEY, None)
        locked_node.result = result
        locked_node.save(update_fields=["result"])
        _save_node_result(locked_node, "error", "Installation failed")
        return locked_node.result or {}


def _close_installer_execution(node_id: int, execution_id: str, attempt: int) -> dict:
    with transaction.atomic():
        locked_node = ControllerTaskNode.objects.select_for_update().get(id=node_id)
        result = locked_node.result or {}
        if result.get(InstallerConstants.INSTALLER_EXECUTION_ID_KEY) == execution_id and _get_execution_attempt(locked_node) == attempt:
            result.pop(InstallerConstants.INSTALLER_EXECUTION_ID_KEY, None)
            locked_node.result = result
            locked_node.save(update_fields=["result"])
        return locked_node.result or {}


def _consume_installer_stream(node_obj, result_queue, stop_event, event_handler=None):
    while not stop_event.is_set() or not result_queue.empty():
        try:
            payload = result_queue.get(timeout=0.2)
        except queue.Empty:
            continue
        line = payload.get("line", "")
        if event_handler is None:
            _apply_installer_events_to_node(node_obj, line)
        else:
            event_handler(line)


def _preserve_module_push_fields(node_obj, result):
    """Keep unconsumed module-push intent when an installer write uses a stale result snapshot."""
    if not isinstance(result, dict):
        result = {}
    node_id = getattr(node_obj, "id", None)
    if not node_id:
        return result
    latest = ControllerTaskNode.objects.filter(id=node_id).values_list("result", flat=True).first() or {}
    if not isinstance(latest, dict):
        return result
    if latest.get(InstallerConstants.MODULE_PUSH_CONSUMED_KEY):
        result.setdefault(InstallerConstants.MODULE_PUSH_CONSUMED_KEY, latest[InstallerConstants.MODULE_PUSH_CONSUMED_KEY])
        return result
    for key in (
        InstallerConstants.MODULE_PUSH_TARGETS_KEY,
        InstallerConstants.MODULE_PUSH_ACTOR_SCOPE_KEY,
    ):
        if key in latest and key not in result:
            result[key] = latest[key]
    return result


def _add_steps(node_obj, step_items):
    result = node_obj.result or {}
    append_steps(result, clone_steps(step_items, timestamp=_aware_now_iso()))
    result = _preserve_module_push_fields(node_obj, result)
    node_obj.result = result
    node_obj.save(update_fields=["result"])


def _get_execution_phase(node_obj) -> str | None:
    result = node_obj.result or {}
    return result.get(InstallerConstants.EXECUTION_PHASE_KEY)


def _get_execution_attempt(node_obj) -> int:
    result = node_obj.result or {}
    attempt = result.get(InstallerConstants.EXECUTION_ATTEMPT_KEY)
    if isinstance(attempt, int) and attempt > 0:
        return attempt
    return 1


def _matches_install_connectivity_target(task_node, node_id: str, node_ip: str | None = None) -> bool:
    result = task_node.result or {}
    install_node_id = result.get(InstallerConstants.INSTALL_NODE_ID_KEY)
    if install_node_id:
        return install_node_id == node_id
    return bool(node_ip) and task_node.ip == node_ip


def _install_task_node_needs_heartbeat_converge(task_node) -> bool:
    """心跳只在这次调用真的能推进安装记录时入队。

    引导阶段记下连通之后，任务仍是 running，但再投队列只会重写同一个时间戳。
    阶段切到连通等待时，安装流程会同步收敛一次。
    """
    phase = _get_execution_phase(task_node)
    if phase == InstallerConstants.EXECUTION_PHASE_BOOTSTRAP_RUNNING:
        if task_node.connectivity_observed_at is not None:
            return False
        result = task_node.result or {}
        return result.get(InstallerConstants.CONNECTIVITY_OBSERVED_KEY) is not True

    if phase != InstallerConstants.EXECUTION_PHASE_CONNECTIVITY_WAITING:
        return False

    steps = (task_node.result or {}).get("steps") or []
    if not isinstance(steps, list) or not steps:
        return False
    last_step = steps[-1]
    if not isinstance(last_step, dict):
        return False
    return last_step.get("action") == "connectivity_check" and last_step.get("status") == "running"


def _add_step(node_obj, action, status, message, timestamp=None, details=None):
    """添加执行步骤记录并立即持久化"""
    result = node_obj.result or {}
    step = append_step(
        result,
        action,
        status,
        message,
        timestamp=timestamp or _aware_now_iso(),
        details=details,
    )
    result = _preserve_module_push_fields(node_obj, result)
    node_obj.result = result
    node_obj.save(update_fields=["result"])
    return step


def _build_step(action, status, message, timestamp=None, details=None):
    return build_step(
        action,
        status,
        message,
        timestamp=timestamp or _aware_now_iso(),
        details=details,
    )


def _update_step_status(node_obj, status, message, details=None):
    """更新最后一个步骤的状态并立即持久化"""
    result = node_obj.result or {}
    if update_last_running_step(
        result,
        status,
        message,
        details=details,
        timestamp=_aware_now_iso(),
    ):
        result = _preserve_module_push_fields(node_obj, result)
        node_obj.result = result
        node_obj.save(update_fields=["result"])


def _update_step_status_by_action(node_obj, action, status, message, details=None):
    result = node_obj.result or {}
    if update_latest_step_by_action(
        result,
        action,
        status,
        message,
        details=details,
        timestamp=_aware_now_iso(),
    ):
        result = _preserve_module_push_fields(node_obj, result)
        node_obj.result = result
        node_obj.save(update_fields=["result"])
        return True
    return False


def _advance_step(node_obj, status, message, details=None, next_steps=None):
    result = node_obj.result or {}
    advance_step(
        result,
        status,
        message,
        details=details,
        next_steps=next_steps,
        timestamp=_aware_now_iso(),
    )
    result = _preserve_module_push_fields(node_obj, result)
    node_obj.result = result
    node_obj.save(update_fields=["result"])


def _batch_add_step(nodes, action, status, message, timestamp=None, details=None):
    """批量为多个节点添加相同步骤并立即持久化"""
    ts = timestamp or _aware_now_iso()

    for node_obj in nodes:
        result = node_obj.result or {}
        append_step(result, action, status, message, timestamp=ts, details=details)
        result = _preserve_module_push_fields(node_obj, result)
        node_obj.result = result
        node_obj.save(update_fields=["result"])


def _batch_advance_step(nodes, status, message, details=None, next_steps=None):
    timestamp = _aware_now_iso()
    for node_obj in nodes:
        result = node_obj.result or {}
        advance_step(
            result,
            status,
            message,
            details=details,
            next_steps=next_steps,
            timestamp=timestamp,
        )
        result = _preserve_module_push_fields(node_obj, result)
        node_obj.result = result
        node_obj.save(update_fields=["result"])


def _batch_update_step_status(nodes, status, message, details=None):
    """批量更新多个节点最后一个步骤的状态并立即持久化"""
    for node_obj in nodes:
        result = node_obj.result or {}
        if update_last_running_step(
            result,
            status,
            message,
            details=details,
            timestamp=_aware_now_iso(),
        ):
            result = _preserve_module_push_fields(node_obj, result)
            node_obj.result = result
            node_obj.save(update_fields=["result"])


def _save_node_result(node_obj, overall_status, final_message):
    """保存节点最终执行结果"""
    result = node_obj.result or {}
    result = apply_result_envelope(
        result,
        overall_status=normalize_overall_status(overall_status),
        final_message=final_message,
        failure=(_extract_latest_installer_failure_from_steps(result.get("steps")) or _extract_latest_failure_from_steps(result.get("steps"))),
    )
    result[InstallerConstants.EXECUTION_PHASE_KEY] = InstallerConstants.EXECUTION_PHASE_FINISHED
    result["installer_progress"] = summarize_installer_progress(result)
    node_obj.status = "success" if result["overall_status"] == InstallerConstants.OVERALL_STATUS_SUCCESS else "error"
    result = _preserve_module_push_fields(node_obj, result)
    node_obj.result = result
    node_obj.save(update_fields=["status", "result"])


def _save_node_pending_connectivity(node_obj, final_message):
    """保存节点待连通确认状态"""
    result = apply_result_envelope(
        node_obj.result or {},
        overall_status=InstallerConstants.OVERALL_STATUS_RUNNING,
        final_message=final_message,
    )
    result[InstallerConstants.EXECUTION_PHASE_KEY] = InstallerConstants.EXECUTION_PHASE_CONNECTIVITY_WAITING
    result["installer_progress"] = summarize_installer_progress(result)
    node_obj.status = InstallerConstants.STEP_STATUS_RUNNING
    result = _preserve_module_push_fields(node_obj, result)
    node_obj.result = result
    node_obj.save(update_fields=["status", "result"])

    observation = ControllerTaskNode.objects.filter(id=node_obj.id).values("connectivity_observed_at", "connectivity_observed_node_id").first() or {}
    observed_at = observation.get("connectivity_observed_at")
    if observed_at:
        result[InstallerConstants.CONNECTIVITY_OBSERVED_KEY] = True
        result[InstallerConstants.CONNECTIVITY_OBSERVED_NODE_ID_KEY] = observation.get("connectivity_observed_node_id")
        result[InstallerConstants.CONNECTIVITY_OBSERVED_AT_KEY] = observed_at.isoformat()
        result = _preserve_module_push_fields(node_obj, result)
        node_obj.result = result
        node_obj.save(update_fields=["result"])

    # Sidecar may register while the bootstrap result is still being persisted.
    # Reconcile once after entering connectivity_waiting so an early callback is
    # not forced to wait for the next heartbeat.
    install_node_id = result.get(InstallerConstants.INSTALL_NODE_ID_KEY)
    observed_node_id = result.get(InstallerConstants.CONNECTIVITY_OBSERVED_NODE_ID_KEY)
    connectivity_node_id = observed_node_id or install_node_id
    if result.get(InstallerConstants.CONNECTIVITY_OBSERVED_KEY) is True and connectivity_node_id:
        converge_controller_install_connectivity_for_node(connectivity_node_id)
    elif install_node_id and Node.objects.filter(id=install_node_id).exists():
        converge_controller_install_connectivity_for_node(install_node_id)


def _refresh_installer_progress(node_obj):
    result = node_obj.result or {}
    result["installer_progress"] = summarize_installer_progress(result)
    result = _preserve_module_push_fields(node_obj, result)
    node_obj.result = result
    node_obj.save(update_fields=["result"])


def _finalize_non_connectivity_running_steps(node_obj, message="Installer bootstrap completed"):
    result = node_obj.result or {}
    steps = result.get("steps", [])
    if not isinstance(steps, list) or not steps:
        return False

    updated = False
    timestamp = _aware_now_iso()
    for step in steps:
        if not isinstance(step, dict):
            continue
        if step.get("status") != InstallerConstants.STEP_STATUS_RUNNING:
            continue
        if step.get("action") == "connectivity_check":
            continue
        step["status"] = InstallerConstants.STEP_STATUS_SUCCESS
        step["message"] = message if step.get("action") == "run" else (step.get("message") or message)
        step["timestamp"] = timestamp
        updated = True

    if not updated:
        return False

    result["steps"] = steps
    result["installer_progress"] = summarize_installer_progress(result)
    result = _preserve_module_push_fields(node_obj, result)
    node_obj.result = result
    node_obj.save(update_fields=["result"])
    return True


def _fail_controller_dispatch_batch(task_id: int, claimed_items: tuple[tuple[int, int], ...], error: Exception) -> bool:
    """Fail the undispatched batch and queued nodes without recursive broker retries."""
    claimed_attempts = dict(claimed_items)
    with transaction.atomic():
        candidates = list(
            ControllerTaskNode.objects.select_for_update()
            .filter(task_id=task_id)
            .filter(Q(status=InstallerConstants.STEP_STATUS_WAITING) | Q(id__in=claimed_attempts))
            .order_by("id")
        )
        changed = False
        for locked_node in candidates:
            expected_attempt = claimed_attempts.get(locked_node.id)
            if expected_attempt is not None and (
                locked_node.status != InstallerConstants.STEP_STATUS_RUNNING
                or _get_execution_phase(locked_node) != InstallerConstants.EXECUTION_PHASE_BOOTSTRAP_RUNNING
                or _get_execution_attempt(locked_node) != expected_attempt
            ):
                continue
            if expected_attempt is None and locked_node.status != InstallerConstants.STEP_STATUS_WAITING:
                continue
            locked_node.password = ""
            locked_node.private_key = ""
            locked_node.passphrase = ""
            locked_node.save(update_fields=["password", "private_key", "passphrase"])
            _add_step(
                locked_node,
                "dispatch",
                "error",
                "Failed to dispatch controller installation",
                details={"error_type": "dispatch", "error": str(error)},
            )
            _save_node_result(locked_node, "error", "Controller installation dispatch failed")
            changed = True
        return changed


def _installed_controller_node_ids(task_obj, task_nodes) -> list[str]:
    """安装成功的节点 ID。优先用任务上记下的 ID，否则按本区域 IP 回查。"""
    explicit_ids = []
    ips = []
    for task_node in task_nodes:
        if task_node.status != InstallerConstants.STEP_STATUS_SUCCESS:
            continue
        result = task_node.result or {}
        for candidate in (
            result.get(InstallerConstants.INSTALL_NODE_ID_KEY),
            task_node.connectivity_observed_node_id,
            task_node.node_id,
        ):
            if candidate:
                explicit_ids.append(str(candidate))
        if task_node.ip:
            ips.append(task_node.ip)
    resolved = set(explicit_ids)
    if ips:
        resolved.update(Node.objects.filter(cloud_region_id=task_obj.cloud_region_id, ip__in=ips).values_list("id", flat=True))
    return sorted(resolved)


def _dispatch_or_finalize_controller_task(task_id: int):
    dispatch_items = []
    should_refresh_controller_versions = False

    with transaction.atomic(using="default"):
        task_obj = ControllerTask.objects.select_for_update().filter(id=task_id).first()
        if not task_obj or task_obj.type != "install":
            return

        task_nodes = list(ControllerTaskNode.objects.select_for_update().filter(task_id=task_id).order_by("id"))
        bootstrap_running_count = sum(
            1
            for node in task_nodes
            if node.status == InstallerConstants.STEP_STATUS_RUNNING
            and _get_execution_phase(node) == InstallerConstants.EXECUTION_PHASE_BOOTSTRAP_RUNNING
        )
        waiting_nodes = [node for node in task_nodes if node.status == InstallerConstants.STEP_STATUS_WAITING]

        available_slots = max(
            InstallerConstants.CONTROLLER_INSTALL_MAX_PARALLEL - bootstrap_running_count,
            0,
        )

        for node_obj in waiting_nodes[:available_slots]:
            node_obj.refresh_from_db()
            attempt = _get_execution_attempt(node_obj)
            result = dict(node_obj.result or {})
            result[InstallerConstants.EXECUTION_PHASE_KEY] = InstallerConstants.EXECUTION_PHASE_BOOTSTRAP_RUNNING
            result[InstallerConstants.EXECUTION_ATTEMPT_KEY] = attempt
            result[InstallerConstants.EXECUTION_DEADLINE_UNIX_KEY] = int(time.time()) + CONTROLLER_INSTALL_TASK_TIMEOUT_SECONDS
            node_obj.status = InstallerConstants.STEP_STATUS_RUNNING
            node_obj.result = result
            node_obj.save(update_fields=["status", "result"])
            dispatch_items.append((node_obj.id, attempt))

        previous_task_status = task_obj.status
        task_obj.status = "running" if any(node.status in ["waiting", "running"] for node in task_nodes) else "finished"
        should_refresh_controller_versions = (
            previous_task_status != "finished"
            and task_obj.status == "finished"
            and any(node.status == InstallerConstants.STEP_STATUS_SUCCESS for node in task_nodes)
        )
        task_obj.save(update_fields=["status"])

        if dispatch_items:

            def dispatch_claimed_nodes(items=tuple(dispatch_items), current_task_id=task_id):
                for item_index, (task_node_id, attempt) in enumerate(items):
                    try:
                        timeout_controller_install_task.apply_async(
                            args=[current_task_id, attempt, [task_node_id]],
                            countdown=CONTROLLER_INSTALL_TASK_TIMEOUT_SECONDS,
                        )
                    except Exception as exc:
                        logger.exception(
                            "Failed to dispatch controller timeout: task_node_id=%s attempt=%s",
                            task_node_id,
                            attempt,
                        )
                        if _fail_controller_dispatch_batch(current_task_id, items[item_index:], exc):
                            _dispatch_or_finalize_controller_task(current_task_id)
                        return
                    try:
                        install_controller_for_node.delay(task_node_id, attempt)
                    except Exception as exc:
                        logger.exception(
                            "Failed to dispatch controller installer: task_node_id=%s attempt=%s",
                            task_node_id,
                            attempt,
                        )
                        if _fail_controller_dispatch_batch(current_task_id, items[item_index:], exc):
                            _dispatch_or_finalize_controller_task(current_task_id)
                        return

            transaction.on_commit(dispatch_claimed_nodes)

    if should_refresh_controller_versions:
        discover_node_versions.delay(_installed_controller_node_ids(task_obj, task_nodes))


def _parse_exception_details(error_message, exception_obj=None):
    """解析异常详情，提取结构化错误信息"""
    import json
    import re

    details = {
        "exception_type": type(exception_obj).__name__ if exception_obj else "Unknown",
        "error_message": str(exception_obj) if exception_obj else error_message,
    }

    if exception_obj:
        error_str = str(exception_obj)

        json_match = re.search(r'{.*"success".*}', error_str)
        if json_match:
            try:
                go_response = json.loads(json_match.group())
                if isinstance(go_response, dict) and not go_response.get("success", True):
                    if "error" in go_response:
                        details["service_error"] = go_response["error"]
                    if "result" in go_response:
                        details["command_output"] = go_response["result"]
                    if "instance_id" in go_response:
                        details["instance_id"] = go_response["instance_id"]

                    error_text = go_response.get("error", "").lower()
                    if "exit code" in error_text:
                        exit_code_match = re.search(r"exit code (\d+)", error_text)
                        if exit_code_match:
                            details["exit_code"] = int(exit_code_match.group(1))

                    if "timed out" in error_text:
                        details["error_type"] = "timeout"
                    elif "ssh client" in error_text or "connection" in error_text:
                        details["error_type"] = "connection"
                    elif "command execution failed" in error_text:
                        details["error_type"] = "execution"

            except (json.JSONDecodeError, KeyError):
                pass

    return details


def _collect_failure_context_from_node(node_obj):
    result = node_obj.result or {}
    steps = result.get("steps", [])
    latest_installer_details = None

    if isinstance(steps, list):
        for step in reversed(steps):
            if not isinstance(step, dict):
                continue
            details = step.get("details")
            if isinstance(details, dict) and details.get("installer_event"):
                latest_installer_details = details
                break

    context = {}
    if latest_installer_details:
        if latest_installer_details.get("bucket"):
            context["bucket"] = latest_installer_details.get("bucket")
        if latest_installer_details.get("file_key"):
            context["file_key"] = latest_installer_details.get("file_key")
        if latest_installer_details.get("package_name"):
            context["package_name"] = latest_installer_details.get("package_name")

    if getattr(node_obj, "cpu_architecture", ""):
        context["cpu_architecture"] = node_obj.cpu_architecture

    return context


def _handle_step_exception(node_obj, error_message, exception_obj=None, timestamp=None):
    """处理步骤执行异常并立即持久化"""
    details = _parse_exception_details(error_message, exception_obj)
    details.update({k: v for k, v in _collect_failure_context_from_node(node_obj).items() if v not in (None, "")})
    failure = normalize_failure(message=error_message, error=str(exception_obj) if exception_obj else error_message, details=details)
    if failure:
        details["failure"] = failure
    if "error_type" in details and details["error_type"] == "timeout":
        details["timeout"] = True

    result = node_obj.result or {}
    steps = result.get("steps", [])

    if steps and steps[-1]["status"] == "running":
        _update_step_status(node_obj, "error", f"Step failed: {error_message}", details)
    else:
        _add_step(
            node_obj,
            "unknown",
            "error",
            f"Unexpected error: {error_message}",
            timestamp,
            details,
        )


def install_controller_on_nodes(  # noqa: C901
    task_obj,
    nodes,
    package_obj,
    windows_execution_id: str | None = None,
    windows_execution_attempt: int | None = None,
):
    """安装控制器任务调度入口"""
    aes_obj = AESCryptor()
    nodes_list = list(nodes)

    for node_obj in nodes_list:
        overall_status = "success"
        failure_finalized = False
        execution_id = windows_execution_id
        execution_attempt = windows_execution_attempt

        has_password = bool(node_obj.password)
        has_private_key = bool(node_obj.private_key)

        is_windows = getattr(node_obj, "os", "") == NodeConstants.WINDOWS_OS
        if (is_windows and not has_password) or (not is_windows and not has_password and not has_private_key):
            credential_message = "Windows remote installation requires a password." if is_windows else "Password or private key is required."
            _add_step(
                node_obj,
                "credential_check",
                "error",
                f"No authentication method provided. {credential_message}",
            )
            _save_node_result(node_obj, "error", "Credential validation failed")
            continue

        auth_method = "WinRM password" if is_windows else ("private key" if has_private_key else "password")
        _add_steps(
            node_obj,
            [
                _build_step(
                    "credential_check",
                    "success",
                    f"Check credential configuration ({auth_method}); connectivity is not probed in this step",
                ),
                _build_step("run", "running", "Run installer"),
            ],
        )

        try:
            password = aes_obj.decode(node_obj.password) if has_password else None
            private_key = aes_obj.decode(node_obj.private_key) if has_private_key else None
            passphrase = aes_obj.decode(node_obj.passphrase) if node_obj.passphrase else None
        except Exception as e:
            _handle_step_exception(node_obj, "Credential decryption failed", e)
            _save_node_result(node_obj, "error", "Credential decryption failed")
            _dispatch_or_finalize_controller_task(task_obj.id)
            continue

        try:
            resolved_package = package_obj
            resolved_arch = normalize_cpu_architecture(node_obj.cpu_architecture)
            if package_obj.os == NodeConstants.LINUX_OS and not resolved_arch:
                _update_step_status_by_action(
                    node_obj,
                    "run",
                    "running",
                    "Detect target CPU architecture",
                    details={"cpu_architecture": "detecting"},
                )
                detect_output = exec_command_to_remote(
                    task_obj.work_node,
                    node_obj.ip,
                    node_obj.username,
                    password,
                    "uname -m",
                    node_obj.port,
                    private_key=private_key,
                    passphrase=passphrase,
                )
                resolved_arch = normalize_cpu_architecture(str(detect_output).strip())
                if not resolved_arch:
                    raise BaseAppException("Failed to detect target CPU architecture")
                node_obj.cpu_architecture = resolved_arch
                node_obj.save(update_fields=["cpu_architecture"])

            if resolved_arch:
                resolved_package = InstallerService.resolve_package_by_architecture(
                    task_obj.package_version_id,
                    resolved_arch,
                )
                node_obj.resolved_package_version_id = resolved_package.id
                node_obj.save(update_fields=["resolved_package_version_id"])

            _update_step_status_by_action(
                node_obj,
                "run",
                "running",
                "Run installer",
                details={
                    "cpu_architecture": resolved_arch or "",
                    "resolved_package_version_id": node_obj.resolved_package_version_id or resolved_package.id,
                },
            )

            result = node_obj.result or {}
            install_node_id = result.get(InstallerConstants.INSTALL_NODE_ID_KEY) or uuid.uuid4().hex
            result[InstallerConstants.INSTALL_NODE_ID_KEY] = install_node_id
            result = _preserve_module_push_fields(node_obj, result)
            node_obj.result = result
            node_obj.save(update_fields=["result"])

            if resolved_package.os == NodeConstants.WINDOWS_OS:
                execution_id = execution_id or uuid.uuid4().hex
                execution_attempt = execution_attempt or _get_execution_attempt(node_obj)
                if windows_execution_id is None:
                    claimed_result = _claim_installer_execution(node_obj.id, execution_id, execution_attempt)
                    if claimed_result is None:
                        logger.info(
                            "Skip duplicate Windows bootstrap delivery: task_node_id=%s attempt=%s",
                            node_obj.id,
                            execution_attempt,
                        )
                        continue
                    node_obj.result = claimed_result
                active_result = _refresh_installer_execution(node_obj.id, execution_id, execution_attempt)
                if active_result is None:
                    logger.info(
                        "Skip cancelled Windows bootstrap before creating session: task_node_id=%s attempt=%s",
                        node_obj.id,
                        execution_attempt,
                    )
                    continue
                node_obj.result = active_result

            install_command = InstallerService.get_install_command(
                task_obj.created_by,
                node_obj.ip,
                install_node_id,
                resolved_package.os,
                resolved_package.id,
                task_obj.cloud_region_id,
                node_obj.organizations,
                node_obj.node_name,
                install_mode=InstallerService.AUTO_INSTALL_MODE,
                cpu_architecture=resolved_arch,
                task_node_id=node_obj.id if resolved_package.os == NodeConstants.WINDOWS_OS else None,
                execution_id=execution_id if resolved_package.os == NodeConstants.WINDOWS_OS else "",
                execution_attempt=execution_attempt if resolved_package.os == NodeConstants.WINDOWS_OS else None,
                execution_deadline_unix=(node_obj.result or {}).get(InstallerConstants.EXECUTION_DEADLINE_UNIX_KEY)
                if resolved_package.os == NodeConstants.WINDOWS_OS
                else None,
            )

            exec_result = None
            if resolved_package.os == NodeConstants.LINUX_OS:
                execution_id = uuid.uuid4().hex
                stream_log_topic = f"executor.stream.{execution_id}"
                stop_event = threading.Event()
                result_queue, subscribe_runner = subscribe_lines_sync(
                    stream_log_topic,
                    timeout=InstallerConstants.COMMAND_EXECUTE_TIMEOUT,
                    stop_event=stop_event,
                )
                subscribe_thread = threading.Thread(target=subscribe_runner, daemon=True)
                consume_thread = threading.Thread(
                    target=_consume_installer_stream,
                    args=(node_obj, result_queue, stop_event),
                    daemon=True,
                )
                subscribe_thread.start()
                consume_thread.start()
                try:
                    exec_result = exec_command_to_remote_stream(
                        task_obj.work_node,
                        node_obj.ip,
                        node_obj.username,
                        password,
                        install_command,
                        node_obj.port,
                        private_key=private_key,
                        passphrase=passphrase,
                        execution_id=execution_id,
                        stream_log_topic=stream_log_topic,
                    )
                finally:
                    stop_event.set()
                    subscribe_thread.join(timeout=2)
                    consume_thread.join(timeout=2)
            else:
                progress_subject = f"installer.progress.{execution_id}"
                stop_event = threading.Event()

                def event_handler(
                    output,
                    node_id=node_obj.id,
                    current_execution_id=execution_id,
                    current_attempt=execution_attempt,
                ):
                    return _apply_installer_events_for_execution(
                        node_id,
                        output,
                        current_execution_id,
                        current_attempt,
                    )

                result_queue, subscribe_runner = subscribe_lines_sync(
                    progress_subject,
                    timeout=InstallerConstants.COMMAND_EXECUTE_TIMEOUT,
                    stop_event=stop_event,
                )
                subscribe_thread = threading.Thread(target=subscribe_runner, daemon=True)
                consume_thread = threading.Thread(
                    target=_consume_installer_stream,
                    args=(node_obj, result_queue, stop_event, event_handler),
                    daemon=True,
                )
                subscribe_thread.start()
                consume_thread.start()
                try:
                    exec_result = WindowsRemoteBootstrapService().run(
                        cloud_region_id=task_obj.cloud_region_id,
                        task_node_id=node_obj.id,
                        attempt=execution_attempt,
                        cpu_architecture=resolved_arch,
                        session_url=install_command,
                        target=WindowsBootstrapTarget(
                            host=node_obj.ip,
                            port=node_obj.port,
                            user=node_obj.username,
                            password=password,
                            scheme=node_obj.winrm_scheme,
                            transport=node_obj.winrm_transport,
                            validate_certificate=node_obj.winrm_cert_validation,
                        ),
                        timeout=InstallerConstants.COMMAND_EXECUTE_TIMEOUT,
                        execution_id=execution_id,
                        progress_subject=progress_subject,
                        event_callback=event_handler,
                        ownership_validator=lambda: _refresh_installer_execution(
                            node_obj.id,
                            execution_id,
                            execution_attempt,
                        )
                        is not None,
                        execution_deadline_unix=(node_obj.result or {}).get(
                            InstallerConstants.EXECUTION_DEADLINE_UNIX_KEY,
                            0,
                        ),
                    )
                finally:
                    stop_event.set()
                    subscribe_thread.join(timeout=2)
                    consume_thread.join(timeout=2)
            installer_output = ""
            if isinstance(exec_result, dict):
                installer_output = exec_result.get("result") or exec_result.get("output") or ""
            elif isinstance(exec_result, str):
                installer_output = exec_result
            elif exec_result is not None:
                installer_output = str(exec_result)

            if resolved_package.os == NodeConstants.WINDOWS_OS:
                finished_result = _finish_installer_execution(
                    node_obj.id,
                    installer_output,
                    execution_id,
                    execution_attempt,
                )
                if finished_result is None:
                    logger.info(
                        "Ignore stale Windows bootstrap terminal result: task_node_id=%s attempt=%s",
                        node_obj.id,
                        execution_attempt,
                    )
                    continue
                node_obj.result = finished_result
                execution_id = None
            else:
                _apply_installer_events_to_node(node_obj, installer_output)
            _finalize_non_connectivity_running_steps(node_obj)
            _advance_step(
                node_obj,
                "success",
                "Installer bootstrap completed",
                next_steps=[
                    _build_step(
                        "connectivity_check",
                        "running",
                        "Wait for node connection",
                    )
                ],
            )

        except Exception as e:
            if execution_id and execution_attempt:
                failed_result = _fail_installer_execution(
                    node_obj.id,
                    execution_id,
                    execution_attempt,
                    str(e),
                    e,
                )
                if failed_result is None:
                    logger.info(
                        "Ignore stale Windows bootstrap failure: task_node_id=%s attempt=%s",
                        node_obj.id,
                        execution_attempt,
                    )
                    continue
                node_obj.result = failed_result
                failure_finalized = True
            else:
                _handle_step_exception(node_obj, str(e), e)
            overall_status = "error"

        if overall_status == "success":
            _save_node_pending_connectivity(
                node_obj,
                "Installation command succeeded, waiting connectivity confirmation",
            )
        elif not failure_finalized:
            _save_node_result(node_obj, "error", "Installation failed")

        _dispatch_or_finalize_controller_task(task_obj.id)


@shared_task
def install_controller(task_id):
    """安装控制器"""
    task_obj = ControllerTask.objects.filter(id=task_id).first()
    if not task_obj:
        raise BaseAppException("Task not found")
    package_obj = PackageVersion.objects.filter(id=task_obj.package_version_id).first()
    if not package_obj:
        raise BaseAppException("Package version not found")

    task_obj.status = "running"
    task_obj.save()

    _dispatch_or_finalize_controller_task(task_id)


@shared_task
def install_controller_for_node(task_node_id, attempt):
    task_node = ControllerTaskNode.objects.filter(id=task_node_id).first()
    if not task_node:
        return

    if _get_execution_attempt(task_node) != attempt:
        return

    if _get_execution_phase(task_node) != InstallerConstants.EXECUTION_PHASE_BOOTSTRAP_RUNNING:
        return

    task_obj = ControllerTask.objects.filter(id=task_node.task_id).first()
    if not task_obj:
        return

    package_obj = PackageVersion.objects.filter(id=task_obj.package_version_id).first()
    if not package_obj:
        _add_step(task_node, "prepare", "error", "Package version not found")
        _save_node_result(task_node, "error", "Package version not found")
        _dispatch_or_finalize_controller_task(task_node.task_id)
        return

    execution_id = None
    if package_obj.os == NodeConstants.WINDOWS_OS:
        execution_id = uuid.uuid4().hex
        claimed_result = _claim_installer_execution(task_node.id, execution_id, attempt)
        if claimed_result is None:
            logger.info(
                "Skip duplicate controller installer delivery: task_node_id=%s attempt=%s",
                task_node.id,
                attempt,
            )
            return
        task_node.result = claimed_result

    try:
        install_controller_on_nodes(
            task_obj,
            [task_node],
            package_obj,
            windows_execution_id=execution_id,
            windows_execution_attempt=attempt if execution_id else None,
        )
    finally:
        if execution_id:
            _close_installer_execution(task_node.id, execution_id, attempt)
        ControllerTaskNode.objects.filter(
            id=task_node.id,
            result__execution_attempt=attempt,
        ).update(password="", private_key="", passphrase="")
        _dispatch_or_finalize_controller_task(task_node.task_id)


def _converge_controller_install_connectivity_for_node(node_id):
    """根据 sidecar 回调收敛控制器安装任务连通状态"""
    node = Node.objects.filter(id=node_id).first()
    if not node:
        return

    target_filter = Q(**{f"result__{InstallerConstants.INSTALL_NODE_ID_KEY}": node_id})
    if node.ip:
        target_filter |= Q(ip=node.ip)
    running_task_nodes = ControllerTaskNode.objects.filter(
        target_filter,
        status="running",
        task__type="install",
    ).select_related("task")

    affected_task_ids = set()

    for task_node in running_task_nodes:
        if not _matches_install_connectivity_target(task_node, node_id, node.ip):
            continue

        execution_phase = _get_execution_phase(task_node)
        if execution_phase == InstallerConstants.EXECUTION_PHASE_BOOTSTRAP_RUNNING:
            with transaction.atomic():
                locked_node = ControllerTaskNode.objects.select_for_update().get(id=task_node.id)
                if (
                    locked_node.status != InstallerConstants.STEP_STATUS_RUNNING
                    or _get_execution_phase(locked_node) != InstallerConstants.EXECUTION_PHASE_BOOTSTRAP_RUNNING
                    or not _matches_install_connectivity_target(locked_node, node_id, node.ip)
                ):
                    continue
                result = (locked_node.result or {}).copy()
                result[InstallerConstants.CONNECTIVITY_OBSERVED_KEY] = True
                result[InstallerConstants.CONNECTIVITY_OBSERVED_NODE_ID_KEY] = node_id
                observed_at = timezone.now()
                result[InstallerConstants.CONNECTIVITY_OBSERVED_AT_KEY] = observed_at.isoformat()
                locked_node.result = result
                locked_node.connectivity_observed_at = observed_at
                locked_node.connectivity_observed_node_id = node_id
                locked_node.save(
                    update_fields=[
                        "result",
                        "connectivity_observed_at",
                        "connectivity_observed_node_id",
                    ]
                )
            continue

        if execution_phase != InstallerConstants.EXECUTION_PHASE_CONNECTIVITY_WAITING:
            continue

        result = task_node.result or {}
        steps = result.get("steps", [])
        if not steps:
            continue

        last_step = steps[-1]
        if not (last_step.get("action") == "connectivity_check" and last_step.get("status") == "running"):
            continue

        _update_step_status(
            task_node,
            "success",
            "Sidecar connectivity confirmed",
        )
        _finalize_non_connectivity_running_steps(task_node)
        _save_node_result(task_node, "success", "All steps completed successfully")
        affected_task_ids.add(task_node.task_id)

    for task_id in affected_task_ids:
        _dispatch_or_finalize_controller_task(task_id)


@shared_task
def converge_controller_install_connectivity_for_node(node_id, claim_token=None):
    """根据 sidecar 回调收敛控制器安装任务连通状态。"""
    try:
        _converge_controller_install_connectivity_for_node(node_id)
    finally:
        release_converge_slot(install_slot_key(node_id), claim_token)


@shared_task
def timeout_controller_install_task(task_id, expected_attempt=1, task_node_ids=None):
    """控制器安装任务连通检测超时兜底"""
    task_obj = ControllerTask.objects.filter(id=task_id).first()
    if not task_obj:
        return

    if task_obj.type != "install":
        return

    if task_obj.status not in ["waiting", "running"]:
        return

    pending_nodes = ControllerTaskNode.objects.filter(
        task_id=task_id,
        status="running",
    )
    if task_node_ids:
        pending_nodes = pending_nodes.filter(id__in=task_node_ids)

    for task_node in pending_nodes:
        with transaction.atomic():
            locked_node = ControllerTaskNode.objects.select_for_update().get(id=task_node.id)
            if locked_node.status != InstallerConstants.STEP_STATUS_RUNNING:
                continue
            if expected_attempt is not None and _get_execution_attempt(locked_node) != expected_attempt:
                continue

            execution_phase = _get_execution_phase(locked_node)
            if execution_phase == InstallerConstants.EXECUTION_PHASE_BOOTSTRAP_RUNNING:
                result = locked_node.result or {}
                result.pop(InstallerConstants.INSTALLER_EXECUTION_ID_KEY, None)
                result[InstallerConstants.EXECUTION_ATTEMPT_KEY] = _get_execution_attempt(locked_node) + 1
                locked_node.result = result
                locked_node.password = ""
                locked_node.private_key = ""
                locked_node.passphrase = ""
                locked_node.save(update_fields=["result", "password", "private_key", "passphrase"])
                _handle_step_exception(
                    locked_node,
                    "Controller bootstrap timeout",
                    TimeoutError("Controller bootstrap exceeded the task deadline"),
                )
                _save_node_result(locked_node, "error", "Controller bootstrap timeout")
                continue

            if execution_phase != InstallerConstants.EXECUTION_PHASE_CONNECTIVITY_WAITING:
                continue

            result = locked_node.result or {}
            steps = result.get("steps", [])
            if not steps:
                continue

            last_step = steps[-1]
            if not (last_step.get("action") == "connectivity_check" and last_step.get("status") == "running"):
                continue

            _update_step_status(
                locked_node,
                "error",
                "Connectivity check timeout",
                details={
                    "timeout": True,
                    **_collect_failure_context_from_node(locked_node),
                    "failure": normalize_failure(
                        message="Connectivity check timeout",
                        details={
                            "error_type": "timeout",
                            **_collect_failure_context_from_node(locked_node),
                        },
                    ),
                },
            )
            _finalize_non_connectivity_running_steps(locked_node)
            _save_node_result(locked_node, "error", "Connectivity check timeout")

    _dispatch_or_finalize_controller_task(task_id)


def _build_retry_controller_result(previous_result, next_attempt):
    previous_result = previous_result or {}
    result = {
        InstallerConstants.EXECUTION_ATTEMPT_KEY: next_attempt,
    }
    install_node_id = previous_result.get(InstallerConstants.INSTALL_NODE_ID_KEY)
    if install_node_id:
        result[InstallerConstants.INSTALL_NODE_ID_KEY] = install_node_id
    if previous_result.get(InstallerConstants.MODULE_PUSH_CONSUMED_KEY):
        return result
    push_targets = previous_result.get(InstallerConstants.MODULE_PUSH_TARGETS_KEY)
    actor_scope = previous_result.get(InstallerConstants.MODULE_PUSH_ACTOR_SCOPE_KEY)
    if push_targets:
        result[InstallerConstants.MODULE_PUSH_TARGETS_KEY] = push_targets
    if actor_scope:
        result[InstallerConstants.MODULE_PUSH_ACTOR_SCOPE_KEY] = actor_scope
    return result


@shared_task
def retry_controller(
    task_id,
    task_node_ids,
    password=None,
    private_key=None,
    passphrase=None,
    port=None,
    username=None,
    winrm_scheme=None,
    winrm_transport=None,
    winrm_cert_validation=None,
):
    """
    重试控制器安装任务中的特定节点

    Args:
        task_id: 控制器任务ID
        task_node_ids: 需要重试的节点ID列表（支持单个或多个）
        password: 节点密码（明文，将被加密后存储，可选）
        private_key: SSH私钥（PEM格式，将被加密后存储，可选）
        passphrase: 私钥密码短语（明文，将被加密后存储，可选）
        port: 远程连接端口（可选）
        username: 远程连接账号（可选）
        winrm_scheme: Windows WinRM 协议（可选，https 或显式 http）
        winrm_transport: Windows WinRM 认证传输（可选，仅支持 NTLM）
        winrm_cert_validation: 是否校验 WinRM 与安装服务 HTTPS 证书（可选，仅 HTTPS 生效）
    """

    task_obj = ControllerTask.objects.filter(id=task_id).first()
    if not task_obj:
        raise BaseAppException("Task not found")

    package_obj = PackageVersion.objects.filter(id=task_obj.package_version_id).first()
    if not package_obj:
        raise BaseAppException("Package version not found")

    # 确保 task_node_ids 是列表
    if not isinstance(task_node_ids, list):
        task_node_ids = [task_node_ids]

    # 获取需要重试的节点
    retry_nodes = ControllerTaskNode.objects.filter(id__in=task_node_ids, task_id=task_id)

    if not retry_nodes.exists():
        raise BaseAppException("No valid nodes found for retry")
    if any(InstallerService.requires_manual_recovery(node.result) for node in retry_nodes):
        raise BaseAppException("Manual recovery is required before this node can be retried")

    # 加密并更新到节点
    aes_obj = AESCryptor()
    update_data = {}

    if password:
        update_data["password"] = aes_obj.encode(password)
    if port is not None:
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise BaseAppException("Remote connection port must be between 1 and 65535")
        update_data["port"] = port
    if username is not None:
        username = username.strip()
        if not username:
            raise BaseAppException("Remote connection username cannot be empty")
        update_data["username"] = username
    if private_key:
        update_data["private_key"] = aes_obj.encode(private_key)
    if passphrase:
        update_data["passphrase"] = aes_obj.encode(passphrase)
    if winrm_scheme is not None:
        update_data["winrm_scheme"] = winrm_scheme
    if winrm_transport is not None:
        if winrm_transport != "ntlm":
            raise BaseAppException("Windows remote retry requires WinRM NTLM")
        update_data["winrm_transport"] = winrm_transport
    if winrm_cert_validation is not None:
        if not isinstance(winrm_cert_validation, bool):
            raise BaseAppException("WinRM certificate validation must be a boolean")
        update_data["winrm_cert_validation"] = winrm_cert_validation

    if winrm_scheme == "http":
        update_data["winrm_cert_validation"] = False

    for retry_node in retry_nodes:
        if getattr(retry_node, "os", "") != NodeConstants.WINDOWS_OS:
            continue
        effective_scheme = update_data.get("winrm_scheme", retry_node.winrm_scheme or "https")
        effective_port = update_data.get("port", retry_node.port or default_winrm_port(effective_scheme))
        effective_transport = update_data.get("winrm_transport", retry_node.winrm_transport or "ntlm")
        profile_error = winrm_profile_error(effective_scheme, effective_port, effective_transport)
        if profile_error:
            raise BaseAppException(profile_error)

    if update_data:
        retry_nodes.update(**update_data)

    for retry_node in retry_nodes:
        next_attempt = _get_execution_attempt(retry_node) + 1
        retry_node.status = InstallerConstants.STEP_STATUS_WAITING
        retry_node.connectivity_observed_at = None
        retry_node.connectivity_observed_node_id = ""
        retry_node.result = _build_retry_controller_result(retry_node.result, next_attempt)
        retry_node.save(
            update_fields=[
                "status",
                "result",
                "connectivity_observed_at",
                "connectivity_observed_node_id",
            ]
        )

    _dispatch_or_finalize_controller_task(task_id)


@shared_task
def uninstall_controller(task_id):
    """卸载控制器"""
    task_obj = ControllerTask.objects.filter(id=task_id).first()
    if not task_obj:
        return
    task_obj.status = "running"
    task_obj.save()

    nodes = task_obj.controllertasknode_set.all()
    aes_obj = AESCryptor()

    for node_obj in nodes:
        overall_status = "success"

        has_password = bool(node_obj.password)
        has_private_key = bool(node_obj.private_key)
        is_windows = node_obj.os == NodeConstants.WINDOWS_OS

        if (is_windows and not has_password) or (not is_windows and not has_password and not has_private_key):
            _add_step(
                node_obj,
                "credential_check",
                "error",
                "Windows requires a password; Linux requires a password or private key.",
            )
            _save_node_result(node_obj, "error", "Credential validation failed")
            continue

        auth_method = "private key" if has_private_key else "password"
        _add_steps(
            node_obj,
            [
                _build_step(
                    "credential_check",
                    "success",
                    f"Check credential configuration ({auth_method}); connectivity is not probed in this step",
                ),
                _build_step("stop_run", "running", "Stop controller service"),
            ],
        )

        password = None
        if has_password:
            password = aes_obj.decode(node_obj.password)

        private_key = None
        if has_private_key:
            private_key = aes_obj.decode(node_obj.private_key)

        passphrase = None
        if node_obj.passphrase:
            passphrase = aes_obj.decode(node_obj.passphrase)

        try:
            if is_windows:
                WindowsRemoteBootstrapService().uninstall(
                    cloud_region_id=task_obj.cloud_region_id,
                    task_node_id=node_obj.id,
                    target=WindowsBootstrapTarget(
                        host=node_obj.ip,
                        port=node_obj.port,
                        user=node_obj.username,
                        password=password,
                        scheme=node_obj.winrm_scheme,
                        transport=node_obj.winrm_transport,
                        validate_certificate=node_obj.winrm_cert_validation,
                    ),
                    timeout=InstallerConstants.COMMAND_EXECUTE_TIMEOUT,
                )
            else:
                uninstall_command = get_uninstall_command(node_obj.os)
                exec_command_to_remote(
                    task_obj.work_node,
                    node_obj.ip,
                    node_obj.username,
                    password,
                    uninstall_command,
                    node_obj.port,
                    private_key=private_key,
                    passphrase=passphrase,
                )
            _advance_step(
                node_obj,
                "success",
                "Controller service stopped",
                next_steps=[
                    _build_step(
                        "delete_dir",
                        "running",
                        "Remove installation directory",
                    )
                ],
            )
            if not is_windows:
                exec_command_to_remote(
                    task_obj.work_node,
                    node_obj.ip,
                    node_obj.username,
                    password,
                    ControllerConstants.CONTROLLER_DIR_DELETE_COMMAND.get(node_obj.os),
                    node_obj.port,
                    private_key=private_key,
                    passphrase=passphrase,
                )
            _advance_step(
                node_obj,
                "success",
                "Installation directory removed",
                next_steps=[_build_step("delete_node", "running", "Remove node record")],
            )
            if node_obj.node_id:
                targets = list(Node.objects.filter(id=node_obj.node_id, cloud_region_id=task_obj.cloud_region_id))
            else:
                targets = list(Node.objects.filter(cloud_region_id=task_obj.cloud_region_id, ip=node_obj.ip))
            from apps.node_mgmt.services.module_push import ModulePushService
            from apps.node_mgmt.services.module_push_contract import actor_scope_with_instance_orgs
            from apps.node_mgmt.services.node_collection_exit import NodeCollectionExitService

            for target in targets:
                NodeCollectionExitService.apply(target, operator=task_obj.created_by or "system")
                organizations = list(target.nodeorganization_set.values_list("organization", flat=True))
                ModulePushService.best_effort_unlink_cmdb(
                    target,
                    actor_scope=actor_scope_with_instance_orgs(None, organizations),
                )
                target.delete()
            _update_step_status(node_obj, "success", "Node record removed")

        except Exception as e:
            _handle_step_exception(node_obj, str(e), e)
            overall_status = "error"

        final_message = "Controller uninstallation completed" if overall_status == "success" else "Controller uninstallation failed"
        _save_node_result(node_obj, overall_status, final_message)

    task_obj.status = "finished"
    task_obj.save()
    nodes.update(password="", private_key="", passphrase="")


@shared_task
def install_collector(task_id):
    """安装采集器"""
    task_obj = CollectorTask.objects.filter(id=task_id).first()
    if not task_obj:
        logger.error("install_collector: task_id=%s not found", task_id)
        return

    try:
        _install_collector_inner(task_obj)
    except Exception:
        logger.exception("install_collector: unhandled exception for task_id=%s", task_id)
        task_obj.collectortasknode_set.filter(status="waiting").update(
            status="error",
            result=apply_result_envelope(
                {},
                overall_status="error",
                final_message="Collector installation failed due to an unexpected error",
                failure=None,
            ),
        )
        task_obj.status = "finished"
        task_obj.save()


def _install_collector_inner(task_obj):
    package_obj = PackageVersion.objects.filter(id=task_obj.package_version_id).first()
    if not package_obj:
        raise BaseAppException("Package version not found")

    nodes = task_obj.collectortasknode_set.select_related("node").all()
    task_obj.status = "running"
    task_obj.save()

    for node_obj in nodes:
        overall_status = "success"
        try:
            resolved_package = InstallerService.match_collector_package(
                package_obj,
                node_obj.node.operating_system,
                getattr(node_obj.node, "cpu_architecture", ""),
            )
        except BaseAppException as exc:
            _save_node_result(node_obj, "error", exc.message)
            continue

        collector_install_dir = CollectorConstants.DOWNLOAD_DIR.get(resolved_package.os)
        file_key = PackageService.resolve_existing_file_path(resolved_package)

        try:
            _add_step(
                node_obj,
                "download",
                "running",
                "Download collector package",
            )
            download_to_local(
                node_obj.node_id,
                NATS_NAMESPACE,
                file_key,
                resolved_package.name,
                collector_install_dir,
            )
            if resolved_package.name.lower().endswith(".zip"):
                _advance_step(
                    node_obj,
                    "success",
                    "Collector package downloaded",
                    next_steps=[_build_step("unzip", "running", "Extract collector package")],
                )
                unzip_name = unzip_file(
                    node_obj.node_id,
                    f"{collector_install_dir}/{resolved_package.name}",
                    collector_install_dir,
                )
                executable_name = unzip_name
                if resolved_package.os in NodeConstants.LINUX_OS:
                    _advance_step(
                        node_obj,
                        "success",
                        "Collector package extracted",
                        next_steps=[
                            _build_step(
                                "set_executable",
                                "running",
                                "Set executable permissions",
                            )
                        ],
                    )
                else:
                    _update_step_status(
                        node_obj,
                        "success",
                        "Collector package extracted",
                    )
            else:
                executable_name = resolved_package.name
                next_steps = [
                    _build_step(
                        "prepare",
                        "success",
                        "Package ready",
                    )
                ]
                if resolved_package.os in NodeConstants.LINUX_OS:
                    next_steps.append(
                        _build_step(
                            "set_executable",
                            "running",
                            "Set executable permissions",
                        )
                    )
                _advance_step(
                    node_obj,
                    "success",
                    "Collector package downloaded",
                    next_steps=next_steps,
                )

            if resolved_package.os == NodeConstants.LINUX_OS:
                executable_path = f"{collector_install_dir}/{executable_name}"
                set_executable_command = (
                    f"if [ -d '{executable_path}' ]; then "
                    f"find '{executable_path}' -type f -exec chmod +x {{}} \\; ; "
                    f"else chmod +x '{executable_path}'; fi"
                )
                exec_command_to_local(
                    node_obj.node_id,
                    set_executable_command,
                )
                _update_step_status(node_obj, "success", "Executable permissions updated")

        except Exception as e:
            _handle_step_exception(node_obj, str(e), e)
            overall_status = "error"

        final_message = "Collector installation completed" if overall_status == "success" else "Collector installation failed"
        _save_node_result(node_obj, overall_status, final_message)

        collector_obj = PackageService.resolve_collector_by_architecture(
            node_obj.node.operating_system,
            resolved_package.object,
            getattr(node_obj.node, "cpu_architecture", ""),
        )
        if not collector_obj:
            raise BaseAppException(f"Collector definition not found for {resolved_package.object}")
        NodeCollectorInstallStatus.objects.update_or_create(
            node_id=node_obj.node_id,
            collector_id=collector_obj.id,
            defaults={
                "node_id": node_obj.node_id,
                "collector_id": collector_obj.id,
                "status": "success" if overall_status == "success" else "error",
                "result": node_obj.result,
            },
        )
        if overall_status == "success":
            from apps.node_mgmt.models.node_version import NodeComponentVersion
            from apps.node_mgmt.services.version_upgrade import VersionUpgradeService
            from apps.node_mgmt.utils.version_utils import VersionUtils

            # 同一个方法在探针包导入成功后也会调用，那里已经按 object_name 收窄扫描
            # 范围（见 collector_release/service.py 的 F3 说明）；这里同样只关心单个
            # 采集器，顺手一起传，避免留一个一模一样的全表扫描在旁边。
            latest_map = VersionUpgradeService.get_latest_versions_map("collector", object_name=resolved_package.object)
            latest = ((latest_map.get(node_obj.node.operating_system) or {}).get(resolved_package.object) or {}).get(
                getattr(node_obj.node, "cpu_architecture", "") or "", ""
            )
            NodeComponentVersion.objects.update_or_create(
                node=node_obj.node,
                component_type="collector",
                component_id=str(collector_obj.id),
                defaults={
                    "version": resolved_package.version,
                    "latest_version": latest,
                    "upgradeable": VersionUtils.is_upgradeable(resolved_package.version, latest),
                    "message": "Collector installed",
                },
            )

    task_obj.status = "finished"
    task_obj.save()


def _fail_collector_uninstall_node(node_obj, message):
    _add_step(node_obj, "uninstall_collector", "error", message)
    _save_node_result(node_obj, "error", message)


def _run_collector_uninstall(task_id):
    from apps.node_mgmt.services.collector_dispatch import (
        REASON_CLEANUP_FAILED,
        REASON_DELETE_FAILED,
        REASON_NATS_EXECUTOR,
        REASON_NOT_INSTALLED,
        REASON_STOP_FAILED,
        REASON_UNSAFE_PATH,
        commit_collector_operation,
        delete_package_command,
        is_nats_executor,
        present_node_ids,
        release_collector_after_uninstall,
        resolve_collector_package_path,
    )

    task_obj = CollectorTask.objects.filter(id=task_id).first()
    if task_obj is None:
        logger.warning("collector uninstall task missing, task_id=%s", task_id)
        return
    task_obj.status = "running"
    task_obj.save(update_fields=["status"])
    task_nodes = list(task_obj.collectortasknode_set.select_related("node"))
    collector = Collector.objects.filter(id=task_obj.collector_id).first()
    if collector is None or is_nats_executor(collector):
        message = REASON_NATS_EXECUTOR if collector is not None else "采集器不存在"
        for node_obj in task_nodes:
            _fail_collector_uninstall_node(node_obj, message)
        task_obj.status = "finished"
        task_obj.save(update_fields=["status"])
        return

    present = present_node_ids([node_obj.node for node_obj in task_nodes], collector.id)
    for node_obj in task_nodes:
        node = node_obj.node
        if node.id not in present:
            _fail_collector_uninstall_node(node_obj, REASON_NOT_INSTALLED)
            continue
        stage = "stop"
        try:
            commit_collector_operation(node, collector, "stop_component")
            package_path = resolve_collector_package_path(node.operating_system, collector.executable_path)
            if package_path is None:
                _fail_collector_uninstall_node(node_obj, REASON_UNSAFE_PATH)
                continue
            stage = "delete_package"
            command, shell = delete_package_command(node.operating_system, package_path)
            result = exec_command_to_local(node.id, command, shell=shell)
            if isinstance(result, dict) and result.get("success") is False:
                raise RuntimeError("delete failed")
            stage = "cleanup"
            release_collector_after_uninstall(node, collector)
        except Exception as exc:
            logger.warning(
                "collector uninstall node failed, task_id=%s, node_id=%s, failed_stage=%s, error_type=%s",
                task_id,
                node.id,
                stage,
                type(exc).__name__,
            )
            message = REASON_CLEANUP_FAILED if stage == "cleanup" else REASON_DELETE_FAILED if stage == "delete_package" else REASON_STOP_FAILED
            _fail_collector_uninstall_node(node_obj, message)
            continue
        _add_step(node_obj, "uninstall_collector", "success", "卸载成功")
        _save_node_result(node_obj, "success", "卸载成功")
    task_obj.status = "finished"
    task_obj.save(update_fields=["status"])


@shared_task
def uninstall_collector(task_id):
    """卸载采集器"""
    try:
        _run_collector_uninstall(task_id)
    except Exception:
        logger.exception(
            "collector uninstall failed, task_id=%s, failed_stage=uninstall, error_type=Exception",
            task_id,
        )
        CollectorTask.objects.filter(id=task_id).exclude(status="finished").update(status="error")
