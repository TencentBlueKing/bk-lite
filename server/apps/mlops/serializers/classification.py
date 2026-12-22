from rest_framework import serializers

from apps.mlops.models.classification import (
    ClassificationDataset,
    ClassificationDatasetRelease,
    ClassificationServing,
    ClassificationTrainData,
    ClassificationTrainJob,
)
from apps.mlops.serializers.dataset_release import BaseDatasetReleaseSerializer
from apps.mlops.serializers.scope import BaseServingSerializer, BaseTrainJobSerializer, TeamResourceSerializer
from apps.mlops.serializers.train_data import CsvTrainDataSerializer
from apps.mlops.serializers.train_data_inline import (
    BoundedInlineTrainDataListSerializer,
)


class ClassificationDatasetSerializer(TeamResourceSerializer):
    """分类任务数据集序列化器"""

    permission_key = "dataset.classification_dataset"

    class Meta:
        model = ClassificationDataset
        fields = "__all__"


class ClassificationServingSerializer(BaseServingSerializer):
    """分类任务服务序列化器"""

    permission_key = "serving.classification_serving"

    train_job_algorithm = serializers.CharField(source="train_job.algorithm", read_only=True)

    class Meta:
        model = ClassificationServing
        fields = "__all__"


class ClassificationTrainDataSerializer(CsvTrainDataSerializer):
    """分类任务训练数据序列化器"""

    permission_key = "dataset.classification_train_data"
    required_columns = ("text", "label")
    non_null_columns = ("text", "label")

    class Meta:
        model = ClassificationTrainData
        fields = "__all__"
        list_serializer_class = BoundedInlineTrainDataListSerializer
        extra_kwargs = {
            "name": {"required": False},
            "train_data": {"required": False},
            "dataset": {"required": False},
        }


class ClassificationTrainJobSerializer(BaseTrainJobSerializer):
    """分类任务训练作业序列化器"""

    permission_key = "train_job.classification_train_job"

    class Meta:
        model = ClassificationTrainJob
        fields = "__all__"
        extra_kwargs = {
            "config_url": {
                "required": False,
                "read_only": True,
                "help_text": "自动生成，无需手动提供",
            }
        }


class ClassificationDatasetReleaseSerializer(BaseDatasetReleaseSerializer):
    """分类任务数据集发布版本序列化器"""

    permission_key = "dataset.classification_dataset_release"
    train_data_model = ClassificationTrainData
    include_task_id = True

    # 添加只写字段用于接收文件ID
    train_file_id = serializers.IntegerField(write_only=True, required=False)
    val_file_id = serializers.IntegerField(write_only=True, required=False)
    test_file_id = serializers.IntegerField(write_only=True, required=False)

    class Meta:
        model = ClassificationDatasetRelease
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
        from apps.mlops.tasks.classification import publish_dataset_release_async

        return publish_dataset_release_async
