from rest_framework import serializers

from apps.mlops.models.image_classification import (
    ImageClassificationDataset,
    ImageClassificationDatasetRelease,
    ImageClassificationServing,
    ImageClassificationTrainData,
    ImageClassificationTrainJob,
)
from apps.mlops.serializers.dataset_release import BaseImageDatasetReleaseSerializer
from apps.mlops.serializers.scope import BaseImageServingSerializer, BaseImageTrainJobSerializer, TeamResourceSerializer
from apps.mlops.serializers.train_data import BaseTrainDataSerializer


class ImageClassificationDatasetSerializer(TeamResourceSerializer):
    """图片分类数据集序列化器"""

    permission_key = "dataset.image_classification_dataset"

    class Meta:
        model = ImageClassificationDataset
        fields = "__all__"


class ImageClassificationTrainDataSerializer(BaseTrainDataSerializer):
    """图片分类训练数据序列化器"""

    permission_key = "dataset.image_classification_train_data"

    class Meta:
        model = ImageClassificationTrainData
        fields = "__all__"
        extra_kwargs = {
            "train_data": {"required": False},
            "metadata": {"required": False},
        }


class ImageClassificationDatasetReleaseSerializer(BaseImageDatasetReleaseSerializer):
    """图片分类数据集发布版本序列化器"""

    permission_key = "dataset.image_classification_dataset_release"
    train_data_model = ImageClassificationTrainData

    dataset_name = serializers.CharField(source="dataset.name", read_only=True)

    # 添加只写字段用于接收文件ID
    train_file_id = serializers.IntegerField(write_only=True, required=False)
    val_file_id = serializers.IntegerField(write_only=True, required=False)
    test_file_id = serializers.IntegerField(write_only=True, required=False)

    class Meta:
        model = ImageClassificationDatasetRelease
        fields = "__all__"
        validators = []
        extra_kwargs = {
            "name": {"required": False},  # 创建时可选，会自动生成
            "dataset_file": {"required": False},  # 创建时不需要直接提供文件
            "file_size": {"required": False},
            "status": {"required": False},
        }

    @staticmethod
    def _publish_task():
        from apps.mlops.tasks.image_classification import publish_dataset_release_async

        return publish_dataset_release_async


class ImageClassificationTrainJobSerializer(BaseImageTrainJobSerializer):
    """图片分类训练任务序列化器"""

    permission_key = "train_job.image_classification_train_job"

    dataset_version_name = serializers.CharField(source="dataset_version.name", read_only=True)
    config_url_display = serializers.SerializerMethodField()

    class Meta:
        model = ImageClassificationTrainJob
        fields = "__all__"
        extra_kwargs = {
            "status": {"read_only": True},
            "config_url": {"read_only": True},
        }


class ImageClassificationServingSerializer(BaseImageServingSerializer):
    """图片分类服务序列化器"""

    permission_key = "serving.image_classification_serving"

    train_job_name = serializers.CharField(source="train_job.name", read_only=True)
    train_job_algorithm = serializers.CharField(source="train_job.algorithm", read_only=True)
    actual_port = serializers.SerializerMethodField()
    container_status = serializers.SerializerMethodField()

    class Meta:
        model = ImageClassificationServing
        fields = "__all__"
        extra_kwargs = {"container_info": {"read_only": True}}
