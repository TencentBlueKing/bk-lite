from django.db import models

from apps.mlops.models import fields
from apps.mlops.models.base import BaseDataset, BaseDatasetRelease, BaseServing, BaseTrainData, BaseTrainJob
from apps.mlops.models.mixins import TrainDataFileCleanupMixin, TrainJobConfigSyncMixin


class ImageClassificationDataset(BaseDataset):
    """图片分类数据集"""

    class Meta:
        verbose_name = "图片分类数据集"
        verbose_name_plural = "图片分类数据集"


class ImageClassificationTrainData(TrainDataFileCleanupMixin, BaseTrainData):
    """图片分类训练数据模型"""

    dataset = fields.training_dataset(ImageClassificationDataset)
    train_data = fields.training_file("存储在MinIO中的图片压缩包文件（ZIP格式）")

    metadata = models.JSONField(
        verbose_name="元数据",
        default=dict,
        blank=True,
        help_text="图片标签映射和统计信息，格式：{classes: [...], labels: {filename: class}, statistics: {...}}",
    )
    is_train_data = fields.split_flag("是否为训练数据")
    is_val_data = fields.split_flag("是否为验证数据")
    is_test_data = fields.split_flag("是否为测试数据")

    class Meta:
        verbose_name = "图片分类训练数据"
        verbose_name_plural = "图片分类训练数据"


class ImageClassificationDatasetRelease(BaseDatasetRelease):
    """图片分类数据集发布版本"""

    dataset = fields.release_dataset(ImageClassificationDataset)
    version = fields.release_version()
    dataset_file = fields.dataset_archive("存储在MinIO中的完整数据集ZIP压缩包，ImageFolder格式：train/val/test目录，每个类别一个文件夹")
    file_size = fields.archive_size()
    status = fields.release_status()

    metadata = models.JSONField(
        verbose_name="数据集元信息",
        default=dict,
        blank=True,
        help_text="""
        完整数据集的统计信息，格式：
        {
            "total_images": 1000,
            "classes": ["cat", "dog", "bird"],
            "format": "ImageFolder",
            "splits": {
                "train": {"total": 800, "classes": {"cat": 320, "dog": 280, "bird": 200}},
                "val": {"total": 100, "classes": {"cat": 40, "dog": 35, "bird": 25}},
                "test": {"total": 100, "classes": {"cat": 40, "dog": 35, "bird": 25}}
            }
        }
        """,
    )

    class Meta:
        verbose_name = "图片分类数据集发布版本"
        verbose_name_plural = "图片分类数据集发布版本"
        ordering = ["-created_at"]
        unique_together = [["dataset", "version"]]


class ImageClassificationTrainJob(TrainJobConfigSyncMixin, BaseTrainJob):
    """图片分类训练任务"""

    _model_prefix = "ImageClassification"

    algorithm = models.CharField(
        max_length=50,
        verbose_name="算法模型",
        help_text="使用的YOLO分类算法模型",
        default="YOLOClassification",
    )

    dataset_version = fields.dataset_version("ImageClassificationDatasetRelease", help_text="关联的图片分类数据集版本")

    # 数据库存储 - 工作数据，供API快速查询
    hyperopt_config = models.JSONField(
        default=dict,
        blank=True,
        verbose_name="训练配置",
        help_text="""
        前端传递的超参数配置，格式：
        {
            "hyperparams": {
                "epochs": 100,
                "batch_size": 16,
                "img_size": 640,
                "learning_rate": 0.01,
                "optimizer": "Adam",
                "patience": 10,
                "workers": 8,
                "device": "0",
                "augmentation": {
                    "hsv_h": 0.015,
                    "hsv_s": 0.7,
                    "hsv_v": 0.4,
                    "degrees": 0.0,
                    "translate": 0.1,
                    "scale": 0.5,
                    "shear": 0.0,
                    "perspective": 0.0,
                    "flipud": 0.0,
                    "fliplr": 0.5,
                    "mosaic": 1.0,
                    "mixup": 0.0
                }
            }
        }
        """,
    )

    # MinIO 存储 - 归档备份
    config_url = fields.config_backup("MinIO 中的完整训练配置 JSON 文件备份")

    max_evals = models.IntegerField(
        default=50,
        verbose_name="最大评估次数",
        help_text="超参数优化的最大评估次数（YOLO训练通常不需要过多搜索）",
    )

    class Meta:
        verbose_name = "图片分类训练任务"
        verbose_name_plural = "图片分类训练任务"

    def __str__(self):
        return self.name


class ImageClassificationServing(BaseServing):
    """图片分类服务"""

    train_job = fields.train_job(ImageClassificationTrainJob, verbose_name="训练任务", help_text="关联的图片分类训练任务")
    model_version = fields.model_version("模型版本号，latest 或具体版本（1, 2, 3...）")
    port = fields.serving_port()
    status = fields.serving_status()
    container_info = fields.container_info()

    class Meta:
        verbose_name = "图片分类服务"
        verbose_name_plural = "图片分类服务"
        ordering = ["-created_at"]

    def __str__(self):
        return self.name
