from django.db import models

from apps.mlops.models import fields
from apps.mlops.models.base import BaseDataset, BaseDatasetRelease, BaseServing, BaseTrainData, BaseTrainJob
from apps.mlops.models.mixins import TrainDataFileCleanupMixin, TrainJobConfigSyncMixin


class ObjectDetectionDataset(BaseDataset):
    """目标检测数据集"""

    class Meta:
        verbose_name = "目标检测数据集"
        verbose_name_plural = "目标检测数据集"


class ObjectDetectionTrainData(TrainDataFileCleanupMixin, BaseTrainData):
    """目标检测训练数据（重构为 ZIP 上传）"""

    dataset = fields.training_dataset(ObjectDetectionDataset)
    train_data = fields.training_file("存储在 MinIO 中的 YOLO 格式 ZIP 压缩包（images/ + labels/ + classes.txt）")
    is_train_data = fields.split_flag("是否为训练数据")
    is_val_data = fields.split_flag("是否为验证数据")
    is_test_data = fields.split_flag("是否为测试数据")

    metadata = models.JSONField(
        verbose_name="元数据",
        default=dict,
        blank=True,
        help_text="""YOLO 数据集元信息，格式：
        {
            "format": "YOLO",
            "classes": ["person", "car", "dog"],
            "num_classes": 3,
            "num_images": 100,
            "labels": {
                "img001.jpg": [
                    {
                        "class_id": 0,
                        "class_name": "person",
                        "x_center": 0.512345,
                        "y_center": 0.623456,
                        "width": 0.234567,
                        "height": 0.345678
                    }
                ],
                "img002.jpg": []
            },
            "statistics": {
                "total_annotations": 250,
                "images_with_annotations": 95,
                "images_without_annotations": 5,
                "class_distribution": {"person": 120, "car": 80, "dog": 50}
            }
        }
        注意：
        - labels 字段是必需的，包含每张图片的详细标注信息
        - 坐标值（x_center, y_center, width, height）必须是归一化的（0-1范围）
        - class_id 从 0 开始，与 classes 数组索引对应
        - class_name 是冗余字段但建议包含，方便阅读和调试
        """,
    )

    class Meta:
        verbose_name = "目标检测训练数据"
        verbose_name_plural = "目标检测训练数据"


class ObjectDetectionDatasetRelease(BaseDatasetRelease):
    """目标检测数据集发布版本"""

    dataset = fields.release_dataset(ObjectDetectionDataset)
    version = fields.release_version()
    dataset_file = fields.dataset_archive("存储在 MinIO 中的完整 YOLO 数据集 ZIP 压缩包，包含 train/val/test 目录和 data.yaml")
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
            "classes": ["person", "car", "dog"],
            "num_classes": 3,
            "format": "YOLO",
            "splits": {
                "train": {"total": 800, "classes": {"person": 400, "car": 250, "dog": 150}},
                "val": {"total": 100, "classes": {"person": 50, "car": 30, "dog": 20}},
                "test": {"total": 100, "classes": {"person": 50, "car": 30, "dog": 20}}
            }
        }
        """,
    )

    class Meta:
        verbose_name = "目标检测数据集发布版本"
        verbose_name_plural = "目标检测数据集发布版本"
        ordering = ["-created_at"]
        unique_together = [["dataset", "version"]]


class ObjectDetectionTrainJob(TrainJobConfigSyncMixin, BaseTrainJob):
    """目标检测训练任务"""

    _model_prefix = "ObjectDetection"

    algorithm = models.CharField(
        max_length=50,
        verbose_name="算法模型",
        help_text="使用的 YOLOv11 目标检测算法模型",
        default="YOLODetection",
    )

    dataset_version = fields.dataset_version("ObjectDetectionDatasetRelease", help_text="关联的目标检测数据集版本")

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
                "conf_threshold": 0.25,
                "iou_threshold": 0.45,
                "patience": 10,
                "workers": 8,
                "device": "0",
                "augmentation": {...}
            }
        }
        """,
    )

    config_url = fields.config_backup("MinIO 中的完整训练配置 JSON 文件备份")

    max_evals = models.IntegerField(
        default=50, verbose_name="最大评估次数", help_text="超参数优化的最大评估次数"
    )

    class Meta:
        verbose_name = "目标检测训练任务"
        verbose_name_plural = "目标检测训练任务"

    def __str__(self):
        return self.name


class ObjectDetectionServing(BaseServing):
    """目标检测服务"""

    train_job = fields.train_job(ObjectDetectionTrainJob, verbose_name="训练任务", help_text="关联的目标检测训练任务")
    model_version = fields.model_version("模型版本号，latest 或具体版本（1, 2, 3...）")
    port = fields.serving_port()
    status = fields.serving_status()
    container_info = fields.container_info()

    class Meta:
        verbose_name = "目标检测服务"
        verbose_name_plural = "目标检测服务"
        ordering = ["-created_at"]

    def __str__(self):
        return self.name
