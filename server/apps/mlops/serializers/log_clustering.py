from io import StringIO

from rest_framework import serializers

from apps.mlops.models.log_clustering import (
    LogClusteringDataset,
    LogClusteringDatasetRelease,
    LogClusteringServing,
    LogClusteringTrainData,
    LogClusteringTrainJob,
)
from apps.mlops.serializers.dataset_release import BaseDatasetReleaseSerializer
from apps.mlops.serializers.scope import BaseServingSerializer, BaseTrainJobSerializer, TeamResourceSerializer
from apps.mlops.serializers.train_data import InlineTrainDataSerializer
from apps.mlops.serializers.train_data_inline import (
    BoundedInlineTrainDataListSerializer,
    consume_inline_records,
    read_inline_train_data,
)


class LogClusteringDatasetSerializer(TeamResourceSerializer):
    """日志聚类数据集序列化器"""

    permission_key = "dataset.log_clustering_dataset"

    class Meta:
        model = LogClusteringDataset
        fields = "__all__"


class LogClusteringTrainDataSerializer(InlineTrainDataSerializer):
    """日志聚类训练数据序列化器"""

    permission_key = "dataset.log_clustering_train_data"

    class Meta:
        model = LogClusteringTrainData
        fields = "__all__"
        list_serializer_class = BoundedInlineTrainDataListSerializer
        extra_kwargs = {
            "name": {"required": False},
            "train_data": {"required": False},
            "dataset": {"required": False},
        }

    def _read_records(self, instance):
        content = read_inline_train_data(instance.train_data, self).decode("utf-8")
        count = sum(1 for line in StringIO(content) if line.strip())
        consume_inline_records(self, count)
        return [{"log": line} for line in content.strip().split("\n") if line.strip()]

    def _read_error(self, error):
        return f"读取训练数据失败: {error!s}"


class LogClusteringDatasetReleaseSerializer(BaseDatasetReleaseSerializer):
    """日志聚类数据集发布版本序列化器"""

    permission_key = "dataset.log_clustering_dataset_release"
    train_data_model = LogClusteringTrainData

    # 添加只写字段用于接收文件ID
    train_file_id = serializers.IntegerField(write_only=True, required=False)
    val_file_id = serializers.IntegerField(write_only=True, required=False)
    test_file_id = serializers.IntegerField(write_only=True, required=False)

    class Meta:
        model = LogClusteringDatasetRelease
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
        from apps.mlops.tasks.log_clustering import publish_dataset_release_async

        return publish_dataset_release_async


class LogClusteringTrainJobSerializer(BaseTrainJobSerializer):
    """
    日志聚类训练任务序列化器

    使用双字段方案：
    - hyperopt_config: JSONField，存储在数据库，供API快速返回
    - config_url: FileField，自动同步到MinIO（Model.save()处理）
    """

    permission_key = "train_job.log_clustering_train_job"
    require_dataset_version = True

    class Meta:
        model = LogClusteringTrainJob
        fields = "__all__"
        extra_kwargs = {
            "config_url": {
                "write_only": True,  # 前端不需要看到 MinIO 路径
                "required": False,
            },
            "is_builtin": {"read_only": True},
        }


class LogClusteringServingSerializer(BaseServingSerializer):
    """日志聚类服务序列化器"""

    permission_key = "serving.log_clustering_serving"
    supports_builtin = True

    train_job_algorithm = serializers.CharField(source="train_job.algorithm", read_only=True)

    class Meta:
        model = LogClusteringServing
        fields = "__all__"
        extra_kwargs = {
            "is_builtin": {"read_only": True},
        }
