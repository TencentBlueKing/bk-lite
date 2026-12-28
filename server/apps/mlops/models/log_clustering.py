from django.db import models

from apps.mlops.models import fields
from apps.mlops.models.base import BaseDataset, BaseDatasetRelease, BaseServing, BaseTrainData, BaseTrainJob
from apps.mlops.models.mixins import TrainDataFileCleanupMixin, TrainJobConfigSyncMixin


class LogClusteringDataset(BaseDataset):
    """日志聚类数据集"""

    class Meta:
        verbose_name = "日志聚类数据集"
        verbose_name_plural = "日志聚类数据集"


class LogClusteringTrainData(TrainDataFileCleanupMixin, BaseTrainData):
    """日志聚类训练数据模型"""

    dataset = fields.training_dataset(LogClusteringDataset)
    train_data = fields.training_file("存储在MinIO中的日志数据文件")
    metadata = fields.training_metadata()
    is_train_data = fields.split_flag("是否为训练数据")
    is_val_data = fields.split_flag("是否为验证数据")
    is_test_data = fields.split_flag("是否为测试数据")

    class Meta:
        verbose_name = "日志聚类训练数据"
        verbose_name_plural = "日志聚类训练数据"


class LogClusteringDatasetRelease(BaseDatasetRelease):
    """日志聚类数据集发布版本"""

    dataset = fields.release_dataset(LogClusteringDataset)
    version = fields.release_version()
    dataset_file = fields.dataset_archive()
    file_size = fields.archive_size()
    status = fields.release_status()
    metadata = fields.release_metadata()

    class Meta:
        verbose_name = "日志聚类数据集发布版本"
        verbose_name_plural = "日志聚类数据集发布版本"
        ordering = ["-created_at"]
        unique_together = [["dataset", "version"]]


class LogClusteringTrainJob(TrainJobConfigSyncMixin, BaseTrainJob):
    """日志聚类训练任务"""

    _model_prefix = "LogClustering"

    algorithm = models.CharField(
        max_length=50,
        verbose_name="算法模型",
        help_text="使用的日志聚类算法模型",
    )

    dataset_version = fields.dataset_version("LogClusteringDatasetRelease", help_text="关联的日志聚类数据集版本")

    # 数据库存储 - 工作数据，供API快速查询
    hyperopt_config = models.JSONField(
        default=dict,
        blank=True,
        verbose_name="训练配置",
        help_text="存储在数据库中，供API快速返回",
    )

    # MinIO 存储 - 归档备份
    config_url = fields.config_backup()

    max_evals = models.IntegerField(default=200, verbose_name="最大评估次数", help_text="超参数优化的最大评估次数")
    is_builtin = models.BooleanField(default=False, verbose_name="内置记录")

    class Meta:
        verbose_name = "日志聚类训练任务"
        verbose_name_plural = "日志聚类训练任务"

    def __str__(self):
        return self.name


class LogClusteringServing(BaseServing):
    train_job = fields.train_job(LogClusteringTrainJob, verbose_name="模型ID", help_text="关联的日志聚类训练任务模型ID")
    model_version = fields.model_version("模型版本")
    port = fields.serving_port()
    status = fields.serving_status()
    container_info = fields.container_info()
    is_builtin = models.BooleanField(default=False, verbose_name="内置记录")

    class Meta:
        verbose_name = "日志聚类服务"
        verbose_name_plural = "日志聚类服务"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name}"
