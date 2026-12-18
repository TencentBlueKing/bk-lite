"""监控操作日志。页面和网关同一动作用同一句摘要。"""

from apps.system_mgmt.models.operation_log import OperationLog
from apps.system_mgmt.utils.operation_log_utils import log_operation

APP = "monitor"


def batch_summary(base, count):
    return f"{base}: {int(count)} 个"


def log_monitor(request, action_type, summary, *, target_type="", target_id="", target_name="", detail=None):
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


def log_saved(request, response, action_type, summary, *, target_type, target_id="", target_name="", detail=None):
    if not succeeded(response):
        return response
    data = response.data if isinstance(getattr(response, "data", None), dict) else {}
    resolved_id = target_id or data.get("id") or ""
    resolved_name = target_name or data.get("name") or ""
    log_monitor(
        request,
        action_type,
        summary,
        target_type=target_type,
        target_id=resolved_id,
        target_name=resolved_name,
        detail=detail if detail is not None else {"id": resolved_id},
    )
    return response


def _reference_id(value):
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return ""
    return str(value).strip()


def credential_id(credential):
    """编辑采集配置的凭据体。只接受 vault 引用 id，不接受标量或 inline 明文。"""
    if not isinstance(credential, dict) or str(credential.get("source") or "") != "vault":
        return ""
    return _reference_id(credential.get("vault_credential_id"))


def onboarding_credential_id(configs):
    """接入配置里的 vault 引用。多条一致时记一个 id，inline 或不一致则不记。"""
    refs = []
    for item in configs or []:
        if not isinstance(item, dict) or str(item.get("credential_source") or "") != "vault":
            continue
        ref = _reference_id(item.get("vault_credential_id"))
        if ref:
            refs.append(ref)
    if not refs or any(item != refs[0] for item in refs[1:]):
        return ""
    return refs[0]


def _ids(values):
    return [str(item) for item in values or [] if item not in (None, "")]


def describe_create_integration(kwargs, result):
    instance_ids = _ids(result.get("instance_ids")) if isinstance(result, dict) else []
    detail = {
        "instance_ids": instance_ids,
        "total": len(instance_ids),
        "monitor_object_id": kwargs.get("monitor_object_id"),
        "monitor_plugin_id": kwargs.get("monitor_plugin_id"),
    }
    ref = onboarding_credential_id(kwargs.get("configs"))
    if ref not in ("", None):
        detail["credential_id"] = ref
    return {
        "target_type": "monitor_instance",
        "target_id": instance_ids[0] if len(instance_ids) == 1 else "",
        "detail": detail,
    }


def describe_delete_integrations(kwargs, result):
    del result
    instance_ids = _ids(kwargs.get("instance_ids"))
    return {
        "target_type": "monitor_instance",
        "target_id": instance_ids[0] if len(instance_ids) == 1 else "",
        "detail": {"instance_ids": instance_ids, "total": len(instance_ids)},
    }


def describe_create_cluster_collector(kwargs, result):
    del result
    return {
        "target_type": "monitor_instance",
        "target_id": str(kwargs.get("instance_id") or ""),
        "target_name": str(kwargs.get("name") or ""),
        "detail": {
            "instance_id": kwargs.get("instance_id"),
            "monitor_object_id": kwargs.get("monitor_object_id"),
            "collector_type": kwargs.get("collector_type"),
        },
    }


def describe_cluster_install_command(kwargs, result):
    del result
    return {
        "target_type": "monitor_instance",
        "target_id": str(kwargs.get("instance_id") or ""),
        "detail": {
            "instance_id": kwargs.get("instance_id"),
            "cloud_region_id": kwargs.get("cloud_region_id"),
            "collector_type": kwargs.get("collector_type"),
            "tolerations_updated": kwargs.get("tolerations") is not None,
        },
    }
