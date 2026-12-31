# -- coding: utf-8 --
# @File: config.py
# @Time: 2025/5/9 14:56
# @Author: windyzhao
from celery.schedules import crontab

CELERY_BEAT_SCHEDULE = {
    "scan_itsm_tickets": {
        "task": "apps.alerts.tasks.itsm_tasks.scan_itsm_tickets",
        "schedule": crontab(minute="*"),
    },
    "event_aggregation_alert": {
        "task": "apps.alerts.tasks.tasks.event_aggregation_alert",
        "schedule": crontab(minute="*"),
    },
    "beat_close_alert": {
        "task": "apps.alerts.tasks.tasks.beat_close_alert",
        "schedule": crontab(minute="*/5"),
    },
    "beat_replay_monitor_shield_events": {
        "task": "apps.alerts.tasks.tasks.beat_replay_monitor_shield_events",
        "schedule": crontab(minute="*/5"),
    },
    "check_and_send_reminders": {
        "task": "apps.alerts.tasks.tasks.check_and_send_reminders",
        "schedule": crontab(minute="*"),
    },
    "cleanup_reminder_tasks": {
        "task": "apps.alerts.tasks.tasks.cleanup_reminder_tasks",
        "schedule": crontab(minute="0", hour="*"),
    },
    "check_and_send_escalations": {
        "task": "apps.alerts.tasks.tasks.check_and_send_escalations",
        "schedule": crontab(minute="*"),
    },
    "dispatch_pending_alert_outbox": {
        "task": "apps.alerts.tasks.tasks.dispatch_pending_alert_outbox",
        "schedule": crontab(minute="*"),
    },
    "dispatch_pending_alert_notification_deliveries": {
        "task": "apps.alerts.tasks.tasks.dispatch_pending_alert_notification_deliveries",
        "schedule": crontab(minute="*"),
    },
    # 周期扫描未分派告警并重试分派。规则变更不回溯历史告警，先停用该节拍；任务实现保留。
    # "beat_retry_unassigned_assignment": {
    #     "task": "apps.alerts.tasks.tasks.beat_retry_unassigned_assignment",
    #     "schedule": crontab(minute="*/5"),
    # },
}
