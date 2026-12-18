"""APM 操作日志。页面和网关同一动作用同一句摘要。"""

from apps.system_mgmt.models.operation_log import OperationLog
from apps.system_mgmt.utils.operation_log_utils import log_operation

APP = "apm"


def log_apm(request, action_type, summary, *, target_type="", target_id="", target_name="", detail=None):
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


def describe_create_application(kwargs, result):
    payload = result if isinstance(result, dict) else {}
    return {
        "target_type": "apm_application",
        "target_id": str(payload.get("id") or ""),
        "target_name": str(kwargs.get("name") or payload.get("name") or ""),
        "detail": {"application_id": payload.get("application_id") or kwargs.get("application_id")},
    }
