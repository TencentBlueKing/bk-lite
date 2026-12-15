from datetime import timedelta

from celery import shared_task
from django.db.models import Count, Q
from django.utils import timezone

from apps.node_mgmt.models.action import CollectorActionTask, CollectorActionTaskNode
from apps.node_mgmt.models.sidecar import Node
from apps.node_mgmt.services.collector_dispatch import SIDECAR_PROPERTY
from apps.node_mgmt.services.converge_slot import action_slot_key, release_converge_slot
from apps.node_mgmt.utils.step_tracker import append_step, now_iso, update_last_running_step, update_step_by_action
from apps.node_mgmt.utils.task_result_schema import _extract_latest_failure_from_steps, apply_result_envelope, normalize_task_details

RUNNING_STATUS = 0
FAILED_STATUS = 2
STOPPED_STATUS = {3, 4}
ACTION_TASK_TIMEOUT_SECONDS = 300


def _normalize_step_details(status, details=None, message=None):
    if status in {"error", "timeout", "cancelled"}:
        return normalize_task_details(details, message=message)
    return normalize_task_details(details)


def _add_step(task_node, action, status, message, details=None):
    result = task_node.result or {}
    append_step(
        result,
        action,
        status,
        message,
        timestamp=now_iso(),
        details=_normalize_step_details(status, details, message),
    )
    task_node.result = result


def _update_step_by_action(task_node, action, status, message, details=None):
    result = task_node.result or {}
    updated = update_step_by_action(
        result,
        action,
        status,
        message,
        details=_normalize_step_details(status, details, message),
        timestamp=now_iso(),
    )
    task_node.result = result
    return updated


def _update_last_running_step(task_node, status, message, details=None):
    result = task_node.result or {}
    update_last_running_step(
        result,
        status,
        message,
        details=_normalize_step_details(status, details, message),
        timestamp=now_iso(),
    )
    task_node.result = result


def _save_node_result(task_node, node_status, overall_status, final_message):
    result = task_node.result or {}
    result = apply_result_envelope(
        result,
        overall_status=overall_status,
        final_message=final_message,
        failure=_extract_latest_failure_from_steps(result.get("steps")),
    )
    task_node.status = node_status
    task_node.result = result
    task_node.save(update_fields=["status", "result"])


def _is_expected_status(action, collector_status):
    if collector_status == FAILED_STATUS:
        return "error"

    prop = SIDECAR_PROPERTY.get(action, action)
    if prop in ("start", "restart") and collector_status == RUNNING_STATUS:
        return "success"

    if prop == "stop" and collector_status in STOPPED_STATUS:
        return "success"

    return "running"


def _extract_collector_message(collector_item):
    if not isinstance(collector_item, dict):
        return ""

    message = collector_item.get("message")
    verbose_message = collector_item.get("verbose_message")

    message_text = ""
    if isinstance(message, dict):
        message_text = message.get("final_message") or message.get("message") or message.get("detail") or ""
    elif isinstance(message, str):
        message_text = message

    if message_text:
        return message_text

    if isinstance(verbose_message, str):
        return verbose_message

    return ""


def _reconcile_collector_action_tasks(task_ids):
    if not task_ids:
        return

    stats = (
        CollectorActionTaskNode.objects.filter(task_id__in=task_ids)
        .values("task_id")
        .annotate(
            success_count=Count("id", filter=Q(status="success")),
            error_count=Count("id", filter=Q(status="error")),
            pending_count=Count("id", filter=Q(status__in=["waiting", "running"])),
        )
    )

    running_ids = []
    finished_ids = []
    success_count_map = {}
    error_count_map = {}

    for item in stats:
        task_id = item["task_id"]
        success_count_map[task_id] = item["success_count"]
        error_count_map[task_id] = item["error_count"]
        if item["pending_count"]:
            running_ids.append(task_id)
        else:
            finished_ids.append(task_id)

    if running_ids:
        CollectorActionTask.objects.filter(id__in=running_ids).update(status="running")
    if finished_ids:
        CollectorActionTask.objects.filter(id__in=finished_ids).update(status="finished")

    for task_id in task_ids:
        CollectorActionTask.objects.filter(id=task_id).update(
            success_count=success_count_map.get(task_id, 0),
            error_count=error_count_map.get(task_id, 0),
        )


def _collector_status_map(node) -> dict:
    collectors = (node.status or {}).get("collectors", [])
    if not isinstance(collectors, list):
        return {}

    collector_status_map = {}
    for collector_item in collectors:
        if not isinstance(collector_item, dict):
            continue
        collector_id = collector_item.get("collector_id")
        if collector_id is None:
            continue
        collector_status_map[collector_id] = collector_item
    return collector_status_map


def _close_collector_action_from_status(task_node, collector_status_map) -> bool:
    task_obj = task_node.task
    collector_item = collector_status_map.get(task_obj.collector_id)
    if not collector_item:
        return False

    collector_status = collector_item.get("status")
    if collector_status is None:
        return False

    expected_node_status = _is_expected_status(task_obj.action, collector_status)
    if expected_node_status not in ["success", "error"]:
        return False

    collector_message = _extract_collector_message(collector_item)
    step_message = "Collector action completed" if expected_node_status == "success" else (collector_message or "Collector action failed")
    final_message = "Collector action completed" if expected_node_status == "success" else (collector_message or "Collector action failed")
    _update_last_running_step(
        task_node,
        expected_node_status,
        step_message,
        details=normalize_task_details(
            {
                "collector_status": collector_status,
                "operation": task_obj.action,
            },
            message=step_message if expected_node_status == "error" else None,
        ),
    )
    _save_node_result(
        task_node,
        expected_node_status,
        expected_node_status,
        final_message,
    )
    return True


def _close_stop_when_collector_left_heartbeat(task_node, node) -> bool:
    """停止已经生效时，心跳名单里不再有这个采集器。没有名单时不能当成停掉了。"""
    prop = SIDECAR_PROPERTY.get(task_node.task.action, task_node.task.action)
    if prop != "stop":
        return False
    status = node.status if isinstance(node.status, dict) else {}
    collectors = status.get("collectors")
    if not isinstance(collectors, list):
        return False
    wanted = str(task_node.task.collector_id)
    if any(isinstance(item, dict) and str(item.get("collector_id") or "") == wanted for item in collectors):
        return False
    _update_last_running_step(
        task_node,
        "success",
        "Collector action completed",
        details={"collector_id": task_node.task.collector_id, "operation": task_node.task.action},
    )
    _save_node_result(
        task_node,
        "success",
        "success",
        "Collector action completed",
    )
    return True


def _collector_action_timed_out(task_node, now) -> bool:
    created_at = task_node.task.created_at
    if created_at is None:
        return False
    return now - created_at >= timedelta(seconds=ACTION_TASK_TIMEOUT_SECONDS)


def _mark_collector_action_node_timed_out(task_node):
    _update_last_running_step(
        task_node,
        "timeout",
        "Collector action timed out",
        details=normalize_task_details(
            {"error_type": "timeout"},
            message="Collector action timed out",
        ),
    )
    _add_step(
        task_node,
        "callback_or_timeout",
        "timeout",
        "Collector action timeout",
        details=normalize_task_details(
            {"error_type": "timeout"},
            message="Collector action timeout",
        ),
    )
    _save_node_result(
        task_node,
        "error",
        "timeout",
        "Collector action timed out",
    )


def _converge_collector_action_task_for_node(node_id):
    node = Node.objects.filter(id=node_id).first()
    if not node:
        return

    running_task_nodes = list(
        CollectorActionTaskNode.objects.filter(
            node_id=node_id,
            status="running",
        ).select_related("task")
    )
    if not running_task_nodes:
        return

    collector_status_map = _collector_status_map(node)
    now = timezone.now()
    affected_task_ids = set()

    for task_node in running_task_nodes:
        if _close_collector_action_from_status(task_node, collector_status_map):
            affected_task_ids.add(task_node.task_id)
            continue
        if _close_stop_when_collector_left_heartbeat(task_node, node):
            affected_task_ids.add(task_node.task_id)
            continue
        if _collector_action_timed_out(task_node, now):
            _mark_collector_action_node_timed_out(task_node)
            affected_task_ids.add(task_node.task_id)

    _reconcile_collector_action_tasks(affected_task_ids)


@shared_task
def converge_collector_action_task_for_node(node_id, claim_token=None):
    try:
        _converge_collector_action_task_for_node(node_id)
    finally:
        release_converge_slot(action_slot_key(node_id), claim_token)


@shared_task
def timeout_collector_action_task(task_id):
    task_obj = CollectorActionTask.objects.filter(id=task_id).first()
    if not task_obj:
        return

    if task_obj.status not in ["waiting", "running"]:
        return

    pending_nodes = CollectorActionTaskNode.objects.filter(
        task_id=task_id,
        status__in=["waiting", "running"],
    )

    for task_node in pending_nodes:
        _mark_collector_action_node_timed_out(task_node)

    _reconcile_collector_action_tasks({task_id})
