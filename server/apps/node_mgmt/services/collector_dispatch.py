"""采集器暂不下发、心跳动作和卸载路径。"""

import os
import shlex

from django.core.cache import cache
from django.db import transaction
from django.db.models import Q

from apps.core.logger import node_mgmt_logger as logger
from apps.node_mgmt.constants.collector import CollectorConstants
from apps.node_mgmt.constants.node import NodeConstants
from apps.node_mgmt.constants.package import PackageConstants
from apps.node_mgmt.models.action import CollectorActionTaskNode
from apps.node_mgmt.models.installer import CollectorTaskNode, NodeCollectorInstallStatus
from apps.node_mgmt.models.node_version import NodeComponentVersion
from apps.node_mgmt.models.package import PackageVersion
from apps.node_mgmt.models.sidecar import Action, CollectorConfiguration, CollectorDispatchHold, NodeCollectorConfiguration
from apps.node_mgmt.services.sidecar_cache import NODE_ETAG_CACHE_PREFIX, invalidate_node_etags

REASON_NOT_INSTALLED = "未安装"
REASON_START_FIRST = "请先启动组件"
REASON_UNSAFE_PATH = "路径不在采集器下发目录内"
REASON_NATS_EXECUTOR = "NATS Executor 不能卸载"
REASON_DELETE_FAILED = "删除采集器程序失败"
REASON_CLEANUP_FAILED = "清理采集器安装记录失败"
REASON_COLLECTOR_MISSING = "采集器不存在"
REASON_STOP_FAILED = "停止采集器失败"

NATS_EXECUTOR_NAME = "NATS-Executor"
NATS_EXECUTABLE_NAMES = frozenset({"nats-executor", "nats-executor.exe"})
RUNNING_OR_ABNORMAL = frozenset({0, 2})
IN_FLIGHT_STATUSES = ("waiting", "running")
# 下发给 sidecar 的属性只有这三种。任务动作值可以更细。
SIDECAR_PROPERTY = {
    "start": "start",
    "stop": "stop",
    "restart": "restart",
    "start_component": "start",
    "stop_component": "stop",
}
OPPOSITE_ACTIONS = {
    "start": frozenset({"stop"}),
    "stop": frozenset({"start", "restart"}),
    "restart": frozenset({"stop"}),
}
PROCESS_OPERATIONS = frozenset({"start", "stop", "restart"})
COMPONENT_OPERATIONS = frozenset({"start_component", "stop_component"})
COLLECTOR_OPERATIONS = PROCESS_OPERATIONS | COMPONENT_OPERATIONS
# 补停要认的进行中停止：新的停止组件，以及历史任务里写成 stop 的那一次。
IN_PROGRESS_STOP_ACTIONS = frozenset({"stop", "stop_component"})


def is_nats_executor(collector) -> bool:
    name = str(getattr(collector, "name", "") or "").strip()
    if name == NATS_EXECUTOR_NAME:
        return True
    path = str(getattr(collector, "executable_path", "") or "").replace("\\", "/").rstrip("/").lower()
    base = path.rsplit("/", 1)[-1]
    return base in NATS_EXECUTABLE_NAMES


def resolve_collector_package_path(operating_system, executable_path):
    """返回下发目录内的包路径。目录本身、逃出目录或无法解析时返回 None。"""
    os_name = str(operating_system or "").strip().lower()
    if os_name not in CollectorConstants.DOWNLOAD_DIR:
        return None
    raw = executable_path if isinstance(executable_path, str) else ""
    raw = raw.strip()
    if not raw or any(char in raw for char in ("\x00", "\n", "\r")):
        return None
    root = CollectorConstants.DOWNLOAD_DIR[os_name]
    if os_name == NodeConstants.WINDOWS_OS:
        return _resolve_windows_package_path(root, raw)
    return _resolve_linux_package_path(root, raw)


def delete_package_command(operating_system, package_path):
    os_name = str(operating_system or "").strip().lower()
    if os_name == NodeConstants.LINUX_OS:
        return f"rm -rf -- {shlex.quote(package_path)}", "sh"
    if os_name == NodeConstants.WINDOWS_OS:
        quoted = package_path.replace("'", "''")
        command = f"if (Test-Path -LiteralPath '{quoted}') " f"{{ Remove-Item -LiteralPath '{quoted}' -Force -Recurse }}; exit 0"
        return command, "powershell"
    raise ValueError("unsupported operating system")


def present_node_ids(nodes, collector_id):
    node_ids = [node.id for node in nodes]
    if not node_ids or not collector_id:
        return set()
    installed = set(
        NodeCollectorInstallStatus.objects.filter(
            node_id__in=node_ids,
            collector_id=collector_id,
            status="success",
        ).values_list("node_id", flat=True)
    )
    present = set(installed)
    wanted = str(collector_id)
    for node in nodes:
        if node.id in present:
            continue
        if _heartbeat_reports_collector(node.status, wanted):
            present.add(node.id)
    # 停止组件后心跳可能不再上报，安装记录也未必有。暂不下发说明程序还在这台节点上。
    present.update(held_node_ids(node_ids, collector_id))
    return present


def held_node_ids(node_ids, collector_id):
    if not node_ids or not collector_id:
        return set()
    return set(CollectorDispatchHold.objects.filter(node_id__in=node_ids, collector_id=collector_id).values_list("node_id", flat=True))


def commit_collector_operation(node, collector, operation, task_id=None):
    """按动作入队一次性指令。只有启动组件和停止组件改暂不下发。"""
    if operation not in COLLECTOR_OPERATIONS:
        raise ValueError("unsupported collector operation")
    prop = SIDECAR_PROPERTY[operation]
    with transaction.atomic():
        if operation == "start_component":
            CollectorDispatchHold.objects.filter(node=node, collector=collector).delete()
        elif operation == "stop_component":
            CollectorDispatchHold.objects.get_or_create(node=node, collector=collector)
        action, _created = Action.objects.get_or_create(node=node)
        queued = _drop_opposite_actions(list(action.action or []), collector.id, prop)
        item = {"collector_id": collector.id, "properties": {prop: True}}
        if task_id:
            item["task_id"] = task_id
        queued.append(item)
        action.action = queued
        action.save()
    invalidate_assignment_etag([node.id])


def invalidate_assignment_etag(node_ids):
    normalized = [str(node_id) for node_id in node_ids if node_id]
    if not normalized:
        return
    cache.delete_many([f"{NODE_ETAG_CACHE_PREFIX}{node_id}" for node_id in normalized])
    invalidate_node_etags(normalized)


def release_collector_after_uninstall(node, collector):
    """文件已经删除后，一次提交里清掉这台节点的当前安装事实。"""
    with transaction.atomic():
        links = list(
            NodeCollectorConfiguration.objects.filter(
                node_id=node.id,
                collector_config__collector_id=collector.id,
            ).select_related("collector_config")
        )
        for link in links:
            config_id = link.collector_config_id
            shared = NodeCollectorConfiguration.objects.filter(collector_config_id=config_id).exclude(node_id=node.id).exists()
            if shared:
                link.delete()
            else:
                CollectorConfiguration.objects.filter(id=config_id).delete()
        NodeCollectorInstallStatus.objects.filter(node_id=node.id, collector_id=collector.id).delete()
        NodeComponentVersion.objects.filter(
            node_id=node.id,
            component_type="collector",
            component_id=str(collector.id),
        ).delete()
        CollectorDispatchHold.objects.filter(node_id=node.id, collector_id=collector.id).delete()
    invalidate_assignment_etag([node.id])


def supplement_held_collector_stops(node_id, status_payload):
    """暂不下发期间，心跳仍报运行或异常且没有进行中的停止时，再补一次停止。"""
    if not node_id or not isinstance(status_payload, dict):
        return
    collectors = status_payload.get("collectors")
    if not isinstance(collectors, list):
        return
    held = set(CollectorDispatchHold.objects.filter(node_id=node_id).values_list("collector_id", flat=True))
    if not held:
        return
    from apps.node_mgmt.services.node import NodeService

    for item in collectors:
        if not isinstance(item, dict):
            continue
        collector_id = item.get("collector_id")
        if collector_id not in held:
            continue
        if _coerce_status(item.get("status")) not in RUNNING_OR_ABNORMAL:
            continue
        if stop_in_progress(node_id, collector_id):
            continue
        try:
            NodeService.batch_operate_node_collector(
                [node_id],
                collector_id,
                "stop_component",
                created_by="system",
                reported_collector_ids=[collector_id],
            )
        except Exception as exc:
            logger.warning(
                "held collector stop supplement failed, node_id=%s, collector_id=%s, failed_stage=supplement_stop, error_type=%s",
                node_id,
                collector_id,
                type(exc).__name__,
            )


def stop_in_progress(node_id, collector_id) -> bool:
    if CollectorActionTaskNode.objects.filter(
        node_id=node_id,
        status__in=IN_FLIGHT_STATUSES,
        task__collector_id=collector_id,
        task__action__in=IN_PROGRESS_STOP_ACTIONS,
    ).exists():
        return True
    for action in Action.objects.filter(node_id=node_id):
        for item in action.action or []:
            if not isinstance(item, dict):
                continue
            if str(item.get("collector_id") or "") != str(collector_id):
                continue
            properties = item.get("properties") if isinstance(item.get("properties"), dict) else {}
            if properties.get("stop") is True:
                return True
    return False


def collectors_hidden_after_uninstall(collectors_by_id, node_ids_by_collector):
    """最近一次成功任务是卸载的（节点，采集器）。之后又成功安装的不在其中。"""
    hidden = set()
    for collector_id, node_ids in node_ids_by_collector.items():
        collector = collectors_by_id.get(collector_id)
        if collector is None or not node_ids:
            continue
        for node_id in node_ids_blocked_by_uninstall(collector, node_ids):
            hidden.add((str(node_id), str(collector_id)))
    return hidden


def node_ids_blocked_by_uninstall(collector, node_ids):
    """最近一次成功的安装或卸载任务是卸载的节点。之后又成功安装的不在其中。"""
    if not node_ids:
        return set()
    package_ids = list(
        PackageVersion.objects.filter(
            type=PackageConstants.TYPE_COLLECTOR,
            os=collector.node_operating_system,
            object=collector.name,
            cpu_architecture=collector.cpu_architecture,
        ).values_list("id", flat=True)
    )
    task_match = Q(task__collector_id=collector.id)
    if package_ids:
        task_match |= Q(task__package_version_id__in=package_ids)
    rows = (
        CollectorTaskNode.objects.filter(
            node_id__in=list(node_ids),
            status="success",
            task__type__in=["install", "uninstall"],
        )
        .filter(task_match)
        .values_list("node_id", "task__type", "task__created_at", "task_id")
    )
    latest = {}
    for node_id, task_type, created_at, task_id in rows:
        stamp = created_at.timestamp() if created_at is not None else float("-inf")
        key = (stamp, task_id or 0)
        current = latest.get(node_id)
        if current is None or key > current[0]:
            latest[node_id] = (key, task_type)
    return {node_id for node_id, (_, task_type) in latest.items() if task_type == "uninstall"}


def _resolve_linux_package_path(root, raw):
    if "\\" in raw or any(part == ".." for part in raw.split("/")):
        return None
    normalized = os.path.normpath(raw)
    if not normalized.startswith("/"):
        return None
    root_prefix = root.rstrip("/") + "/"
    if normalized == root or not normalized.startswith(root_prefix):
        return None
    return normalized


def _resolve_windows_package_path(root, raw):
    if "'" in raw or '"' in raw:
        return None
    text = raw.replace("/", "\\")
    if any(part == ".." for part in text.split("\\")):
        return None
    collapsed = "\\".join(part for part in text.split("\\") if part not in ("", "."))
    root_prefix = root.rstrip("\\") + "\\"
    if collapsed.lower() == root.lower() or not collapsed.lower().startswith(root_prefix.lower()):
        return None
    return collapsed


def _heartbeat_reports_collector(status, collector_id) -> bool:
    if not isinstance(status, dict):
        return False
    collectors = status.get("collectors")
    if not isinstance(collectors, list):
        return False
    for item in collectors:
        if isinstance(item, dict) and str(item.get("collector_id") or "") == collector_id:
            return True
    return False


def _drop_opposite_actions(actions, collector_id, operation):
    blocked = OPPOSITE_ACTIONS.get(operation, frozenset())
    wanted = str(collector_id)
    kept = []
    for item in actions:
        if not isinstance(item, dict) or str(item.get("collector_id") or "") != wanted:
            kept.append(item)
            continue
        properties = item.get("properties") if isinstance(item.get("properties"), dict) else {}
        if any(properties.get(name) is True for name in blocked):
            continue
        kept.append(item)
    return kept


def _coerce_status(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
