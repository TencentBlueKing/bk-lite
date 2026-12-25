from rest_framework import serializers

from apps.mlops.models.timeseries_predict import (
    TimeSeriesPredictDataset,
    TimeSeriesPredictDatasetRelease,
    TimeSeriesPredictServing,
    TimeSeriesPredictTrainData,
    TimeSeriesPredictTrainJob,
)
from apps.mlops.serializers.dataset_release import BaseDatasetReleaseSerializer
from apps.mlops.serializers.scope import BaseServingSerializer, BaseTrainJobSerializer, TeamResourceSerializer
from apps.mlops.serializers.train_data import CsvTrainDataSerializer
from apps.mlops.serializers.train_data_inline import (
    BoundedInlineTrainDataListSerializer,
)


class TimeSeriesPredictDatasetSerializer(TeamResourceSerializer):
    """时间序列预测数据集序列化器"""

    permission_key = "dataset.timeseries_predict_dataset"

    class Meta:
        model = TimeSeriesPredictDataset
        fields = "__all__"


class TimeSeriesPredictTrainJobSerializer(BaseTrainJobSerializer):
    """
    时间序列预测训练任务序列化器

    使用双字段方案：
    - hyperopt_config: JSONField，存储在数据库，供API快速返回
    - config_url: FileField，自动同步到MinIO（Model.save()处理）
    """

    permission_key = "train_job.timeseries_predict_train_job"
    require_dataset_version = True

    class Meta:
        model = TimeSeriesPredictTrainJob
        fields = "__all__"
        extra_kwargs = {
            "config_url": {
                "write_only": True,  # 前端不需要看到 MinIO 路径
                "required": False,
            },
            "is_builtin": {"read_only": True},
        }


class TimeSeriesPredictTrainDataSerializer(CsvTrainDataSerializer):
    """时间序列预测训练数据序列化器"""

    permission_key = "dataset.timeseries_predict_train_data"
    required_columns = ("timestamp", "value")
    non_null_columns = ("value",)

    class Meta:
        model = TimeSeriesPredictTrainData
        fields = "__all__"
        list_serializer_class = BoundedInlineTrainDataListSerializer


class TimeSeriesPredictServingSerializer(BaseServingSerializer):
    """时间序列预测服务序列化器"""

    permission_key = "serving.timeseries_predict_serving"
    supports_builtin = True

    train_job_algorithm = serializers.CharField(source="train_job.algorithm", read_only=True)

    class Meta:
        model = TimeSeriesPredictServing
        fields = "__all__"
        extra_kwargs = {
            # 运行时状态和内部 generation 只能由持有运行时锁的服务端流程写入。
            "container_info": {"read_only": True},
            "is_builtin": {"read_only": True},
        }


class TimeSeriesPredictDatasetReleaseSerializer(BaseDatasetReleaseSerializer):
    """时间序列预测数据集发布版本序列化器"""

    permission_key = "dataset.timeseries_predict_dataset_release"
    train_data_model = TimeSeriesPredictTrainData

    # 添加只写字段用于接收文件ID
    train_file_id = serializers.IntegerField(write_only=True, required=False)
    val_file_id = serializers.IntegerField(write_only=True, required=False)
    test_file_id = serializers.IntegerField(write_only=True, required=False)

    class Meta:
        model = TimeSeriesPredictDatasetRelease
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
        from apps.mlops.tasks.timeseries import publish_dataset_release_async

        return publish_dataset_release_async
