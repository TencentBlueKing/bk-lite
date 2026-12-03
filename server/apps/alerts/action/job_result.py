"""把作业终态写回告警动作执行记录。HTTP 回调和 NATS 回调共用。"""

from apps.alerts.models.action import ActionExecution
from apps.core.logger import alert_logger as logger

CALLBACK_RESULT_KEYS = ("total_count", "success_count", "failed_count", "finished_at")


def normalize_task_id(value):
    """作业号只接受正整数或其十进制字符串。布尔值不是作业号。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.strip().isdecimal():
        number = int(value.strip())
        return number if number > 0 else None
    return None


def callback_fields(data: dict) -> dict:
    """只保留状态回写需要的字段，执行输出不进入重试载荷。"""
    fields = {"task_id": data.get("task_id"), "status": data.get("status")}
    for key in CALLBACK_RESULT_KEYS:
        fields[key] = data.get(key)
    return fields


def apply_job_result(data) -> str:
    """按作业号回写执行记录。

    返回 ``updated``、``missing`` 或 ``ignored``。
    ``missing`` 表示作业号合法但执行记录尚未写入 job_task_id。
    """
    if not isinstance(data, dict):
        return "ignored"
    task_id = normalize_task_id(data.get("task_id"))
    if task_id is None:
        return "ignored"

    execution = ActionExecution.objects.filter(job_task_id=task_id).order_by("-id").first()
    if execution is None:
        return "missing"

    status_val = "success" if data.get("status") == "success" else "failed"
    existing = execution.result if isinstance(execution.result, dict) else {}
    execution.status = status_val
    execution.result = {
        **existing,
        "total_count": data.get("total_count"),
        "success_count": data.get("success_count"),
        "failed_count": data.get("failed_count"),
        "finished_at": data.get("finished_at"),
        "raw_status": data.get("status"),
    }
    execution.save(update_fields=["status", "result", "updated_at"])
    logger.info(
        "[callback] ActionExecution 状态已更新: id=%s, job_task_id=%s, status=%s",
        execution.id,
        task_id,
        status_val,
    )
    return "updated"
