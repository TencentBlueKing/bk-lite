CELERY_BEAT_SCHEDULE = {
    "itsm-export-file-cleanup": {"task": "apps.itsm.tasks.export_file_cleanup", "schedule": 300},
    "itsm-knowledge-attachment-cleanup": {
        "task": "apps.itsm.tasks.knowledge_attachment_cleanup",
        "schedule": 60,
    },
    "itsm-schedule-tick": {
        "task": "apps.itsm.tasks.schedule_tick",
        "schedule": 15,
    },
    "itsm-sla-tick": {
        "task": "apps.itsm.tasks.sla_tick",
        "schedule": 60,
    },
    "itsm-email-poll": {
        "task": "apps.itsm.tasks.email_poll",
        "schedule": 300,
    },
    "itsm-trigger-notice-tick": {
        "task": "apps.itsm.tasks.trigger_notice_tick",
        "schedule": 30,
    },
    "itsm-auto-tick": {
        "task": "apps.itsm.tasks.auto_tick",
        "schedule": 30,
    },
}
