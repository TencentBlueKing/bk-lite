"""作业模块配置常量与 Celery Beat 调度。

魔法数字集中在此，避免散落在 service / view / task 中。
环境变量可覆盖，便于不同部署灵活调整。
"""

import os

from celery.schedules import crontab


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _bool_env(name: str, default: bool) -> bool:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    return raw_value.strip().lower() in {"1", "true", "yes", "on"}


# 多目标执行时的并发上限（ExecutionTaskBaseService.MAX_WORKERS）
EXECUTION_MAX_WORKERS = _int_env("JOB_EXECUTION_MAX_WORKERS", 10)

# 并发策略 = queue 时，上次未完成的延迟重试间隔（秒）
SCHEDULED_TASK_QUEUE_RETRY_COUNTDOWN = _int_env("JOB_SCHEDULED_TASK_QUEUE_RETRY_COUNTDOWN", 30)

# 存量任务完成只读审计与治理后再显式开启，避免部署即中断历史调度。
SCHEDULED_TASK_TEAM_BOUNDARY_ENFORCED = _bool_env("JOB_SCHEDULED_TASK_TEAM_BOUNDARY_ENFORCED", False)

# 过期分发文件清理的对象存储并发上限；至少保留一个 worker。
DISTRIBUTION_FILE_CLEANUP_MAX_CONCURRENCY = max(1, _int_env("JOB_DISTRIBUTION_FILE_CLEANUP_MAX_CONCURRENCY", 10))

# 单批加载与删除的过期分发文件上限，避免大结果集和超长 id__in 参数。
DISTRIBUTION_FILE_CLEANUP_BATCH_SIZE = max(1, _int_env("JOB_DISTRIBUTION_FILE_CLEANUP_BATCH_SIZE", 500))

# 取消兜底先于真实 Ansible 回调提交时，暂缓终态副作用，允许后到回调纠正占位结果。
CALLBACK_CANCEL_RECONCILE_GRACE_SECONDS = max(0, _int_env("JOB_CALLBACK_CANCEL_RECONCILE_GRACE_SECONDS", 60))

# 取消请求后等待一个独立缓冲窗口，仍无回调才将 CANCELLING 收敛到终态。
CANCEL_CONVERGE_BUFFER_SECONDS = max(0, _int_env("JOB_CANCEL_CONVERGE_BUFFER_SECONDS", 60))

# 执行器达到用户超时后，预留短窗口等待异步回调提交；不改变用户配置的执行超时。
EXECUTION_TIMEOUT_CALLBACK_GRACE_SECONDS = max(0, _int_env("JOB_EXECUTION_TIMEOUT_CALLBACK_GRACE_SECONDS", 60))

# 任务派发后等待 worker 领取的最长时间，与用户配置的远端执行超时相互独立。
EXECUTION_PENDING_TIMEOUT_SECONDS = max(1, _int_env("JOB_EXECUTION_PENDING_TIMEOUT_SECONDS", 300))

# 每轮收敛扫描的上限，避免异常积压时单个 Beat 任务长期占用 worker。
EXECUTION_TIMEOUT_SCAN_BATCH_SIZE = max(1, _int_env("JOB_EXECUTION_TIMEOUT_SCAN_BATCH_SIZE", 200))

# 跨作业同时在途的 Windows Ansible 文件分发远端任务上限。超限后本地排队，不再打满目标机。
WINDOWS_ANSIBLE_DIST_MAX_INFLIGHT = max(1, _int_env("JOB_WINDOWS_ANSIBLE_DIST_MAX_INFLIGHT", 4))

# 短轮询间隔（秒）。worker 只做一次查询后让出槽位，不在进程内 sleep 占住 job 队列。
WINDOWS_ANSIBLE_DIST_POLL_SECONDS = max(1, _int_env("JOB_WINDOWS_ANSIBLE_DIST_POLL_SECONDS", 1))

# 在途名额用尽后的重新排队间隔（秒）。
WINDOWS_ANSIBLE_DIST_SLOT_RETRY_SECONDS = max(1, _int_env("JOB_WINDOWS_ANSIBLE_DIST_SLOT_RETRY_SECONDS", 2))

# 连续查询异常的上限。达到后按“结果未知”收敛，不再无限重试。
WINDOWS_ANSIBLE_DIST_MAX_QUERY_FAILURES = max(1, _int_env("JOB_WINDOWS_ANSIBLE_DIST_MAX_QUERY_FAILURES", 5))

# 同一文件 task_id 的提交次数上限。远端已登记时复用原 id，不会另起新任务。
WINDOWS_ANSIBLE_DIST_MAX_SUBMIT_ATTEMPTS = max(1, _int_env("JOB_WINDOWS_ANSIBLE_DIST_MAX_SUBMIT_ATTEMPTS", 3))

# 一次 RPC 期间占住的调度租约（秒），用于挡住重复投递；进程崩溃后由周期补偿接续。
WINDOWS_ANSIBLE_DIST_RPC_LEASE_SECONDS = max(5, _int_env("JOB_WINDOWS_ANSIBLE_DIST_RPC_LEASE_SECONDS", 70))

# 每轮补偿扫描的调度条数上限。
WINDOWS_ANSIBLE_DIST_COMPENSATION_BATCH = max(1, _int_env("JOB_WINDOWS_ANSIBLE_DIST_COMPENSATION_BATCH", 50))

# 作业执行、定时任务和完成副作用都进这个队列，由作业 Celery worker 单独消费。
JOB_CELERY_QUEUE = "job"


CELERY_BEAT_SCHEDULE = {
    # 恢复 broker 入队失败、worker 崩溃留下的终态副作用
    "dispatch-pending-job-completion-outbox": {
        "task": "apps.job_mgmt.tasks.dispatch_pending_job_completion_outbox",
        "schedule": crontab(minute="*"),
        "options": {"queue": JOB_CELERY_QUEUE},
    },
    # 清理过期分发文件 - 每天 00:00 执行
    "cleanup-expired-distribution-files": {
        "task": "apps.job_mgmt.tasks.cleanup_expired_distribution_files_task",
        "schedule": crontab(hour="0", minute="0"),
        "options": {"queue": JOB_CELERY_QUEUE},
    },
}
