"""六类算法模型的共同字段。外键和各自的后续字段在具体模型中按原顺序声明。"""

from django.db import models

from apps.core.models.maintainer_info import MaintainerInfo
from apps.core.models.time_info import TimeInfo
from apps.mlops.constants import TrainJobStatus
from apps.mlops.models import fields


class BaseDataset(MaintainerInfo, TimeInfo):
    name = models.CharField(max_length=100, verbose_name="数据集名称")
    description = models.TextField(blank=True, null=True, verbose_name="数据集描述")
    team = fields.team()

    class Meta:
        abstract = True

    def __str__(self):
        return self.name


class BaseTrainData(MaintainerInfo, TimeInfo):
    name = models.CharField(max_length=100, verbose_name="训练数据名称")

    class Meta:
        abstract = True

    def __str__(self):
        return f"{self.name} - {self.dataset.name}"


class BaseDatasetRelease(MaintainerInfo, TimeInfo):
    name = models.CharField(max_length=100, verbose_name="发布版本名称", help_text="数据集发布版本的名称")
    description = models.TextField(blank=True, null=True, verbose_name="版本描述", help_text="发布版本的详细描述")

    class Meta:
        abstract = True

    def __str__(self):
        return f"{self.dataset.name} - {self.version}"


class BaseTrainJob(MaintainerInfo, TimeInfo):
    name = models.CharField(max_length=100, verbose_name="任务名称")
    description = models.TextField(blank=True, null=True, verbose_name="任务描述")
    team = fields.team()
    status = models.CharField(
        max_length=20,
        choices=TrainJobStatus.CHOICES,
        default=TrainJobStatus.PENDING,
        verbose_name="任务状态",
        help_text="训练任务的当前状态",
    )

    class Meta:
        abstract = True


class BaseServing(MaintainerInfo, TimeInfo):
    name = models.CharField(
        max_length=100,
        verbose_name="服务名称",
        help_text="服务的名称",
    )
    description = models.TextField(
        blank=True,
        null=True,
        verbose_name="服务描述",
        help_text="服务的详细描述",
    )
    team = fields.team()

    class Meta:
        abstract = True
