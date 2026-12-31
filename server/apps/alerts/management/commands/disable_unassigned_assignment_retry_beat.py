from django.conf import settings
from django.core.management.base import BaseCommand

PERIODIC_TASK_NAME = "beat_retry_unassigned_assignment"


class Command(BaseCommand):
    help = "停用未分派告警周期兜底任务。没有这条记录或已经停用时不写库。"

    def handle(self, *args, **options):
        if not getattr(settings, "IS_USE_CELERY", False):
            return

        from apps.core.utils.celery_utils import CeleryUtils

        current = CeleryUtils.get_periodic_task(PERIODIC_TASK_NAME)
        if current is None or not current.enabled:
            return
        current.enabled = False
        current.save(update_fields=["enabled"])
