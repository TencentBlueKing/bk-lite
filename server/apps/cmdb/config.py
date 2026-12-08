# -- coding: utf-8 --
# @File: config.py
# @Time: 2025/4/24 11:06
# @Author: windyzhao
from celery.schedules import crontab

CELERY_BEAT_SCHEDULE = {
    "maintain_cmdb_transfers": {"task": "apps.cmdb.tasks.transfer.maintain_transfers", "schedule": crontab(minute="*")},
    "cleanup_cmdb_transfers": {"task": "apps.cmdb.tasks.transfer.cleanup_transfers", "schedule": crontab(hour="3", minute="0")},
    "cleanup_change_record_retention": {
        "task": "apps.cmdb.tasks.change_record_retention.cleanup_change_record_retention",
        "schedule": crontab(hour=3, minute=20),
    },
    "daily_data_cleanup": {
        "task": "apps.cmdb.tasks.celery_tasks.daily_data_cleanup_task",
        "schedule": crontab(hour=2, minute=0),
    },
    "recover_first_collection_runs": {
        "task": "apps.cmdb.tasks.celery_tasks.recover_first_collection_runs",
        "schedule": crontab(minute="*"),
    },
    "recover_due_scan_executions": {
        "task": "apps.cmdb.tasks.celery_tasks.recover_due_scan_executions",
        "schedule": crontab(minute="*"),
    },
    "node_mgmt_sync_recovery_watchdog": {"task": "apps.cmdb.tasks.node_mgmt_sync.watch_node_mgmt_sync_recovery", "schedule": crontab(minute="*/5")},
    "sync_periodic_update_task_status": {"task": "apps.cmdb.tasks.celery_tasks.sync_periodic_update_task_status", "schedule": crontab(minute="*/5")},
    "sync_collect_tasks_gate": {"task": "apps.cmdb.tasks.celery_tasks.sync_collect_tasks_gate", "schedule": crontab(minute="*/5")},
    "expire_immediate_collection_runs": {
        "task": "apps.cmdb.tasks.celery_tasks.expire_immediate_collection_runs",
        "schedule": crontab(minute="*"),
    },
    "check_subscription_rules": {"task": "apps.cmdb.tasks.celery_tasks.check_subscription_rules", "schedule": crontab(minute="*/5")},
    "reconcile_ipam_task": {"task": "apps.cmdb.tasks.celery_tasks.reconcile_ipam_task", "schedule": crontab(minute="0")},
    "reconcile_config_file_content_task": {
        "task": "apps.cmdb.tasks.celery_tasks.reconcile_config_file_content_task",
        "schedule": crontab(minute="*/15"),
    },
    "cleanup_config_file_orphan_temp_task": {
        "task": "apps.cmdb.tasks.celery_tasks.cleanup_config_file_orphan_temp_task",
        "schedule": crontab(hour=3, minute=40),
    },
    "reconcile_cmdb_operations_task": {"task": "apps.cmdb.tasks.celery_tasks.reconcile_cmdb_operations_task", "schedule": crontab(minute="*/5")},
    "recover_change_record_mirror_outbox_task": {
        "task": "apps.cmdb.tasks.celery_tasks.recover_change_record_mirror_outbox_task",
        "schedule": crontab(minute="*/5"),
    },
    "reconcile_auto_relation_pending_task": {
        "task": "apps.cmdb.tasks.celery_tasks.reconcile_auto_relation_pending_task",
        "schedule": crontab(minute="*/5"),
    },
    "reconcile_ci_context_pending_task": {
        "task": "apps.cmdb.tasks.ci_context.reconcile_ci_context_pending_task",
        "schedule": crontab(minute="*/5"),
    },
}
