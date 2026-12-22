CELERY_BEAT_SCHEDULE = {
    "workflow_trigger_scheduler": {
        "task": "apps.workflow.tasks.run_trigger_scheduler",
        "schedule": 15,
    },
    "workflow_artifact_cleanup": {
        "task": "apps.workflow.tasks.cleanup_artifacts",
        "schedule": 3600,
    },
}
