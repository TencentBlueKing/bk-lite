"""接收作业平台 NATS 终态，写回告警动作执行记录。"""

from django.conf import settings

import nats_client
from apps.alerts.action.job_result import apply_job_result, callback_fields
from apps.core.logger import alert_logger as logger

JOB_RESULT_METHOD = "alert_job_result"


def job_result_subject() -> str:
    """与 nats listener 的注册键一致：{NATS_NAMESPACE}.alert_job_result。"""
    namespace = (getattr(settings, "NATS_NAMESPACE", "") or "bklite").strip() or "bklite"
    return f"{namespace}.{JOB_RESULT_METHOD}"


@nats_client.register
def alert_job_result(data):
    """作业终态 publish 到本方法。记录尚未关联作业号时交给 Celery 稍后重试。"""
    payload = data if isinstance(data, dict) else {}
    outcome = apply_job_result(payload)
    if outcome == "missing":
        from apps.alerts.tasks.action_tasks import retry_alert_job_result

        retry_payload = callback_fields(payload)
        logger.info("[callback] 执行记录尚未关联作业号，稍后重试: job_task_id=%s", retry_payload.get("task_id"))
        retry_alert_job_result.delay(retry_payload)
    return {"result": outcome == "updated", "outcome": outcome}
