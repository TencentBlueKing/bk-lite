from django.db import models
from django.db.models import JSONField, Q

from apps.cmdb.models.collect_model import CollectModels


class ImmediateCollectionRun(models.Model):
    """一次立即采集一行。周期采集不写这张表。"""

    STAGE_DISPATCH = "dispatch"
    STAGE_COLLECT = "collect"
    STAGE_UPLOAD = "upload"
    STAGE_SYNC = "sync"
    STAGE_FINISHED = "finished"
    STAGE_FAILED = "failed"

    collect_task = models.ForeignKey(
        CollectModels,
        on_delete=models.CASCADE,
        related_name="immediate_collection_runs",
    )
    stage = models.CharField(max_length=16)
    round_key = models.CharField(max_length=128, blank=True, default="")
    operator = models.CharField(max_length=150, blank=True, default="")
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)
    error_stage = models.CharField(max_length=16, blank=True, default="")
    error_code = models.CharField(max_length=64, blank=True, default="")
    logs = JSONField(default=list, blank=True)

    class Meta:
        db_table = "cmdb_immediate_collection_run"
        constraints = [
            models.UniqueConstraint(
                fields=("collect_task",),
                condition=Q(finished_at__isnull=True),
                name="cmdb_immediate_collect_one_open",
            )
        ]
