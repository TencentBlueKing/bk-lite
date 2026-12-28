from django.db import models

from apps.mlops.models import fields
from apps.mlops.models.base import BaseDataset, BaseDatasetRelease, BaseServing, BaseTrainData, BaseTrainJob
from apps.mlops.models.mixins import TrainDataFileCleanupMixin, TrainJobConfigSyncMixin


class ClassificationDataset(BaseDataset):
    """分类任务数据集"""

    class Meta:
        verbose_name = "分类任务数据集"
        verbose_name_plural = "分类任务数据集"


class ClassificationTrainData(TrainDataFileCleanupMixin, BaseTrainData):
    """分类任务训练数据模型"""

    dataset = fields.training_dataset(ClassificationDataset)
    train_data = fields.training_file("存储在MinIO中的CSV训练数据文件")
    metadata = fields.training_metadata()
    is_train_data = fields.split_flag("是否为训练数据")
    is_val_data = fields.split_flag("是否为验证数据")
    is_test_data = fields.split_flag("是否为测试数据")

    class Meta:
        verbose_name = "分类任务训练数据"
        verbose_name_plural = "分类任务训练数据"


class ClassificationDatasetRelease(BaseDatasetRelease):
    """分类任务数据集发布版本"""

    dataset = fields.release_dataset(ClassificationDataset)
    version = fields.release_version()
    dataset_file = fields.dataset_archive()
    file_size = fields.archive_size()
    status = fields.release_status()
    metadata = fields.release_metadata()

    class Meta:
        verbose_name = "分类任务数据集发布版本"
        verbose_name_plural = "分类任务数据集发布版本"
        ordering = ["-created_at"]
        unique_together = [["dataset", "version"]]


class ClassificationTrainJob(TrainJobConfigSyncMixin, BaseTrainJob):
    """分类任务训练作业"""

    _model_prefix = "Classification"

    algorithm = models.CharField(
        max_length=50,
        verbose_name="算法模型",
        help_text="使用的分类算法模型",
    )

    dataset_version = fields.dataset_version("ClassificationDatasetRelease", help_text="关联的分类数据集版本")

    # 数据库存储 - 工作数据，供API快速查询
    hyperopt_config = models.JSONField(
        verbose_name="超参数优化配置",
        help_text="用于超参数优化的配置参数",
        default=dict,
    )

    # MinIO 存储 - 归档备份
    config_url = fields.config_backup()

    max_evals = models.IntegerField(
        default=200, verbose_name="最大评估次数", help_text="超参数优化的最大评估次数"
    )

    class Meta:
        verbose_name = "分类任务训练作业"
        verbose_name_plural = "分类任务训练作业"

    def __str__(self):
        return self.name


class ClassificationServing(BaseServing):
    """分类任务服务"""

    train_job = fields.train_job(ClassificationTrainJob, verbose_name="模型ID", help_text="关联的分类训练任务模型ID")
    model_version = fields.model_version("模型版本号，如 1, 2, latest 等")
    port = fields.serving_port()
    status = fields.serving_status()
    container_info = fields.container_info()

    class Meta:
        verbose_name = "分类任务服务"
        verbose_name_plural = "分类任务服务"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name}"
