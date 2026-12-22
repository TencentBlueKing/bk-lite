"""APM 操作日志。页面和网关同一动作用同一句摘要。"""

from apps.system_mgmt.utils.operation_log_utils import success_logger_for

APP = "apm"
log_apm = success_logger_for(APP)


def describe_create_application(kwargs, result):
    payload = result if isinstance(result, dict) else {}
    return {
        "target_type": "apm_application",
        "target_id": str(payload.get("id") or ""),
        "target_name": str(kwargs.get("name") or payload.get("name") or ""),
        "detail": {"application_id": payload.get("application_id") or kwargs.get("application_id")},
    }
