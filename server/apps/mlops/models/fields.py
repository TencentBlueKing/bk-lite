"""各模型独立创建字段实例，保持外键目标、字段顺序与文件存储配置。"""

from django.db import models
from django_minio_backend import MinioBackend, iso_date_prefix

from apps.core.fields import S3JSONField
from apps.mlops.constants import DatasetReleaseStatus


def team():
    return models.JSONField(
        default=list,
        verbose_name="关联组织",
        help_text="关联的组织ID列表，用于权限控制",
    )


def training_dataset(model):
    return models.ForeignKey(
        model,
        on_delete=models.CASCADE,
        related_name="train_data",
        verbose_name="数据集",
    )


def training_file(help_text: str):
    return models.FileField(
        verbose_name="训练数据",
        storage=MinioBackend(bucket_name="munchkin-public"),
        upload_to=iso_date_prefix,
        help_text=help_text,
        blank=True,
        null=True,
        db_index=True,
    )


def training_metadata():
    return S3JSONField(
        bucket_name="munchkin-public",
        compressed=True,
        verbose_name="元数据",
        blank=True,
        null=True,
        help_text="存储在MinIO中的训练数据元信息文件路径",
    )


def split_flag(label: str):
    return models.BooleanField(default=False, verbose_name=label, help_text=label)


def release_dataset(model):
    return models.ForeignKey(
        model,
        on_delete=models.CASCADE,
        related_name="releases",
        verbose_name="数据集",
        help_text="关联的数据集",
    )


def release_version():
    return models.CharField(max_length=50, verbose_name="版本号", help_text="数据集版本号，如 v1.0.0")


def dataset_archive(help_text: str = "存储在MinIO中的数据集ZIP压缩包"):
    return models.FileField(
        verbose_name="数据集压缩包",
        storage=MinioBackend(bucket_name="munchkin-public"),
        upload_to=iso_date_prefix,
        help_text=help_text,
    )


def archive_size():
    return models.BigIntegerField(verbose_name="文件大小", help_text="压缩包文件大小（字节）", default=0)


def release_status():
    return models.CharField(
        max_length=20,
        choices=DatasetReleaseStatus.CHOICES,
        default=DatasetReleaseStatus.PENDING,
        verbose_name="发布状态",
        help_text="数据集发布状态",
    )


def release_metadata():
    return models.JSONField(
        verbose_name="数据集元信息",
        default=dict,
        blank=True,
        help_text="数据集的统计信息和质量指标，不包含训练配置",
    )


def dataset_version(model, help_text: str):
    return models.ForeignKey(
        model,
        on_delete=models.CASCADE,
        related_name="train_jobs",
        verbose_name="数据集版本",
        help_text=help_text,
        null=True,
        blank=True,
    )


def config_backup(help_text: str = "MinIO 中的 JSON 文件备份"):
    return models.FileField(
        storage=MinioBackend(bucket_name="munchkin-public"),
        upload_to=iso_date_prefix,
        blank=True,
        null=True,
        verbose_name="配置文件备份",
        help_text=help_text,
    )


def train_job(model, verbose_name: str, help_text: str):
    return models.ForeignKey(
        model,
        on_delete=models.CASCADE,
        related_name="servings",
        verbose_name=verbose_name,
        help_text=help_text,
    )


def model_version(help_text: str):
    return models.CharField(
        max_length=50,
        default="latest",
        verbose_name="模型版本",
        help_text=help_text,
    )


def serving_port():
    return models.IntegerField(
        null=True,
        blank=True,
        verbose_name="服务端口",
        help_text="用户指定端口，为空则由 docker 自动分配。实际端口以 container_info.port 为准",
    )


def serving_status():
    return models.CharField(
        max_length=20,
        choices=[("active", "Active"), ("inactive", "Inactive")],
        default="inactive",
        verbose_name="服务状态",
        help_text="发布状态(弃用，以容器状态为准)",
    )


def container_info():
    return models.JSONField(
        default=dict,
        blank=True,
        verbose_name="容器状态信息",
        help_text="webhookd 返回的容器实时状态，格式：{status, id, state, port, detail, ...}",
    )
