from celery import shared_task
from django.core.management import call_command

from apps.workflow.config import CELERY_BEAT_SCHEDULE


@shared_task(ignore_result=True, expires=CELERY_BEAT_SCHEDULE["workflow_trigger_scheduler"]["schedule"])
def run_trigger_scheduler():
    call_command("run_workflow_trigger_scheduler", once=True)


@shared_task(ignore_result=True, expires=CELERY_BEAT_SCHEDULE["workflow_artifact_cleanup"]["schedule"])
def cleanup_artifacts():
    call_command("run_workflow_artifact_cleanup_scheduler", once=True)
