# -- coding: utf-8 --
# @File: action_tasks.py

from celery import shared_task
from celery.exceptions import MaxRetriesExceededError

from apps.core.logger import alert_logger as logger


@shared_task
def process_alert_actions(alert_id: str, event_name: str):
    """异步评估并分派告警动作规则。"""
    try:
        from apps.alerts.action.engine import ActionEngine
        from apps.alerts.models.models import Alert

        alert = Alert.objects.filter(alert_id=alert_id).first()
        if not alert:
            logger.warning("[ActionEngine] 告警不存在 alert=%s", alert_id)
            return
        ActionEngine().evaluate(alert, event_name)
        from apps.alerts.itsm.comments import enqueue_comment

        try:
            # 动作已分派；这里抛错会让整个任务重试，把上面的动作再执行一遍。
            enqueue_comment(alert, event_name)
        except Exception:
            logger.exception("[ITSM] 留言入队失败，不影响告警动作 alert=%s event=%s", alert_id, event_name)
    except Exception:
        logger.exception("[ActionEngine] 处理动作失败 alert=%s event=%s", alert_id, event_name)
        raise


@shared_task(bind=True, max_retries=5, default_retry_delay=2)
def retry_alert_job_result(self, payload):
    """作业终态先于 job_task_id 落库时，短间隔重试写回。"""
    from apps.alerts.action.job_result import apply_job_result

    outcome = apply_job_result(payload if isinstance(payload, dict) else {})
    if outcome != "missing":
        return outcome
    task_id = payload.get("task_id") if isinstance(payload, dict) else None
    try:
        raise self.retry()
    except MaxRetriesExceededError:
        logger.warning(
            "event=alert_job_result_unmatched job_task_id=%s failed_stage=match error_type=not_found",
            task_id,
        )
        return "missing"
