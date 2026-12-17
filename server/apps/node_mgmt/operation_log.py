"""节点操作日志。

网关摘要是端点上的固定句子。页面和网关是同一个动作时用这句，
名称放进 target_name，数量放进 detail。只有页面上的单对象或批量动作才把名称、数量写进摘要。
"""

from apps.system_mgmt.models.operation_log import OperationLog
from apps.system_mgmt.utils.operation_log_utils import log_operation

APP = "node"


def named_summary(base, name=""):
    text = str(name or "").strip()
    if text:
        return f"{base}: {text}"
    return base


def batch_summary(base, count):
    return f"{base}: {int(count)} 个"


def log_node(request, action_type, summary, *, target_type="", target_id="", target_name="", detail=None):
    log_operation(
        request,
        action_type,
        APP,
        summary,
        target_type=target_type,
        target_id="" if target_id is None else target_id,
        target_name=target_name or "",
        detail=detail,
        outcome=OperationLog.OUTCOME_SUCCESS,
    )


def succeeded(response):
    status = getattr(response, "status_code", None)
    return isinstance(status, int) and 200 <= status < 300


def _text(value):
    if value is None:
        return ""
    return str(value)


def _id_list(values):
    return [str(item) for item in values or [] if item not in (None, "")]


def _task_id(result):
    if isinstance(result, dict) and result.get("task_id") not in (None, ""):
        return str(result["task_id"])
    return ""


def describe_controller_install(kwargs, result):
    nodes = [node for node in kwargs.get("nodes") or [] if isinstance(node, dict)]
    node_ids = [str(node["node_id"]) for node in nodes if node.get("node_id")]
    name = ""
    if len(nodes) == 1:
        name = _text(nodes[0].get("node_name") or nodes[0].get("ip"))
    task_id = _task_id(result)
    return {
        "target_type": "controller_task",
        "target_id": task_id if len(nodes) == 1 else "",
        "target_name": name,
        "detail": {
            "task_id": task_id,
            "cloud_region_id": kwargs.get("cloud_region_id"),
            "package_id": kwargs.get("package_id"),
            "node_ids": node_ids,
            "total": len(nodes),
        },
    }


def describe_controller_install_command(kwargs, result):
    del result
    return {
        "target_type": "node",
        "target_id": _text(kwargs.get("node_id")),
        "target_name": _text(kwargs.get("node_name")),
        "detail": {
            "node_id": kwargs.get("node_id"),
            "cloud_region_id": kwargs.get("cloud_region_id"),
            "package_id": kwargs.get("package_id"),
            "os": kwargs.get("os"),
        },
    }


def describe_install_collector(kwargs, result):
    node_ids = _id_list(kwargs.get("node_ids"))
    task_id = _task_id(result)
    return {
        "target_type": "collector_task",
        "target_id": task_id if len(node_ids) == 1 else "",
        "detail": {
            "task_id": task_id,
            "package_id": kwargs.get("package_id"),
            "node_ids": node_ids,
            "total": len(node_ids),
        },
    }


def describe_operate_collector(kwargs, result):
    node_ids = _id_list(kwargs.get("node_ids"))
    task_id = _task_id(result)
    return {
        "target_type": "collector_task",
        "target_id": task_id if len(node_ids) == 1 else "",
        "detail": {
            "task_id": task_id,
            "collector_id": kwargs.get("collector_id"),
            "operation": kwargs.get("operation"),
            "node_ids": node_ids,
            "total": len(node_ids),
        },
    }


def describe_uninstall_collector(kwargs, result):
    node_ids = _id_list(kwargs.get("node_ids"))
    task_id = _task_id(result)
    return {
        "target_type": "collector_task",
        "target_id": task_id if len(node_ids) == 1 else "",
        "detail": {
            "task_id": task_id,
            "collector_id": kwargs.get("collector_id"),
            "node_ids": node_ids,
            "total": len(node_ids),
        },
    }


def describe_bind_configuration(kwargs, result):
    del result
    node_ids = _id_list(kwargs.get("node_ids"))
    configuration_id = _text(kwargs.get("collector_configuration_id"))
    return {
        "target_type": "collector_configuration",
        "target_id": configuration_id if len(node_ids) == 1 else "",
        "detail": {
            "collector_configuration_id": kwargs.get("collector_configuration_id"),
            "node_ids": node_ids,
            "total": len(node_ids),
        },
    }
