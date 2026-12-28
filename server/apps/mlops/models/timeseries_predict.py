import uuid

from django.db import models

from apps.core.models.time_info import TimeInfo
from apps.mlops.models import fields
from apps.mlops.models.base import BaseDataset, BaseDatasetRelease, BaseServing, BaseTrainData, BaseTrainJob
from apps.mlops.models.data_points_features_info import DataPointFeaturesInfo
from apps.mlops.models.mixins import TrainDataFileCleanupMixin, TrainJobConfigSyncMixin


class TimeSeriesPredictDataset(BaseDataset):
    """时间序列预测数据集"""

    class Meta:
        verbose_name = "时间序列预测数据集"
        verbose_name_plural = "时间序列预测数据集"


class TimeSeriesPredictTrainData(TrainDataFileCleanupMixin, BaseTrainData):
    """时间序列预测训练数据模型"""

    dataset = fields.training_dataset(TimeSeriesPredictDataset)
    train_data = fields.training_file("存储在MinIO中的CSV训练数据文件")
    metadata = fields.training_metadata()
    is_train_data = fields.split_flag("是否为训练数据")
    is_val_data = fields.split_flag("是否为验证数据")
    is_test_data = fields.split_flag("是否为测试数据")

    class Meta:
        verbose_name = "时间序列预测训练数据"
        verbose_name_plural = "时间序列预测训练数据"


class TimeSeriesPredictDatasetRelease(BaseDatasetRelease):
    """时间序列预测数据集发布版本"""

    dataset = fields.release_dataset(TimeSeriesPredictDataset)
    version = fields.release_version()
    dataset_file = fields.dataset_archive()
    file_size = fields.archive_size()
    status = fields.release_status()
    metadata = fields.release_metadata()

    class Meta:
        verbose_name = "时间序列预测数据集发布版本"
        verbose_name_plural = "时间序列预测数据集发布版本"
        ordering = ["-created_at"]
        unique_together = [["dataset", "version"]]


class TimeSeriesPredictTrainJob(TrainJobConfigSyncMixin, BaseTrainJob):
    """时间序列预测训练任务"""

    _model_prefix = "TimeseriesPredict"

    algorithm = models.CharField(
        max_length=50,
        verbose_name="算法模型",
        help_text="使用的时间序列预测算法模型",
    )
    is_builtin = models.BooleanField(default=False, verbose_name="内置记录")

    dataset_version = fields.dataset_version("TimeSeriesPredictDatasetRelease", help_text="关联的时间序列预测数据集版本")

    # 数据库存储 - 工作数据，供API快速查询
    hyperopt_config = models.JSONField(
        default=dict,
        blank=True,
        verbose_name="训练配置",
        help_text="存储在数据库中，供API快速返回",
    )

    # MinIO 存储 - 归档备份
    config_url = fields.config_backup()

    max_evals = models.IntegerField(
        default=200, verbose_name="最大评估次数", help_text="超参数优化的最大评估次数"
    )

    class Meta:
        verbose_name = "时间序列预测训练任务"
        verbose_name_plural = "时间序列预测训练任务"


class TimeSeriesPredictServing(BaseServing):
    train_job = fields.train_job(TimeSeriesPredictTrainJob, verbose_name="模型ID", help_text="关联的时间序列预测训练任务模型ID")
    model_version = fields.model_version("模型版本")
    port = fields.serving_port()
    status = fields.serving_status()
    is_builtin = models.BooleanField(default=False, verbose_name="内置记录")
    container_info = fields.container_info()

    class Meta:
        verbose_name = "时间序列预测服务"
        verbose_name_plural = "时间序列预测服务"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name}"


class TimeSeriesRuntimeGuard(models.Model):
    """跨 create/cleanup 生命周期保留的运行时 ID 锁行。"""

    serving_id = models.BigIntegerField(primary_key=True, serialize=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "mlops_timeseries_runtime_guard"


class TimeSeriesRuntimeCleanupIntent(TimeInfo):
    class Status(models.TextChoices):
        PENDING = "pending", "待清理"
        COMPLETED = "completed", "已清理"
        OWNED = "owned", "已被业务记录接管"

    cleanup_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    container_id = models.CharField(max_length=255)
    serving_id = models.BigIntegerField(db_index=True)
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    attempts = models.PositiveIntegerField(default=0)
    next_retry_at = models.DateTimeField(null=True, blank=True, db_index=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True, default="")

    class Meta:
        db_table = "mlops_timeseries_runtime_cleanup_intent"
        indexes = [
            models.Index(
                fields=["status", "next_retry_at"],
                name="mlops_ts_cleanup_retry_idx",
            )
        ]
