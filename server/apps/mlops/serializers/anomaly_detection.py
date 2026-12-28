from rest_framework import serializers

from apps.mlops.models.anomaly_detection import (
    AnomalyDetectionDataset,
    AnomalyDetectionDatasetRelease,
    AnomalyDetectionServing,
    AnomalyDetectionTrainData,
    AnomalyDetectionTrainJob,
)
from apps.mlops.serializers.dataset_release import BaseDatasetReleaseSerializer
from apps.mlops.serializers.scope import BaseServingSerializer, BaseTrainJobSerializer, TeamResourceSerializer
from apps.mlops.serializers.train_data import CsvTrainDataSerializer
from apps.mlops.serializers.train_data_inline import (
    BoundedInlineTrainDataListSerializer,
)
from apps.mlops.utils.i18n import serializer_message


class AnomalyDetectionDatasetSerializer(TeamResourceSerializer):
    """异常检测数据集序列化器"""

    permission_key = "dataset.anomaly_detection_dataset"

    class Meta:
        model = AnomalyDetectionDataset
        fields = "__all__"


class AnomalyDetectionTrainDataSerializer(CsvTrainDataSerializer):
    permission_key = "dataset.anomaly_detection_train_data"
    required_columns = ("timestamp", "value", "label")
    non_null_columns = ("value", "label")

    class Meta:
        model = AnomalyDetectionTrainData
        fields = "__all__"  # 允许新增时包含所有字段
        list_serializer_class = BoundedInlineTrainDataListSerializer
        extra_kwargs = {
            "name": {"required": False},
            "train_data": {"required": False},
            "dataset": {"required": False},
        }


class AnomalyDetectionDatasetReleaseSerializer(BaseDatasetReleaseSerializer):
    """异常检测数据集发布版本序列化器"""

    permission_key = "dataset.anomaly_detection_dataset_release"
    train_data_model = AnomalyDetectionTrainData

    # 添加只写字段用于接收文件ID
    train_file_id = serializers.IntegerField(write_only=True, required=False)
    val_file_id = serializers.IntegerField(write_only=True, required=False)
    test_file_id = serializers.IntegerField(write_only=True, required=False)

    class Meta:
        model = AnomalyDetectionDatasetRelease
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
        from apps.mlops.tasks.anomaly_detection import publish_dataset_release_async

        return publish_dataset_release_async


class AnomalyDetectionTrainJobSerializer(BaseTrainJobSerializer):
    permission_key = "train_job.anomaly_detection_train_job"
    require_dataset_version = True

    class Meta:
        model = AnomalyDetectionTrainJob
        fields = "__all__"
        extra_kwargs = {
            "config_url": {
                "write_only": True,  # 前端不需要看到 MinIO 路径
                "required": False,
            }
        }


class TimeSeriesDataSerializer(serializers.Serializer):
    """时序数据点序列化器"""

    timestamp = serializers.CharField(help_text="时间戳，格式: YYYY-MM-DD HH:MM:SS")
    value = serializers.FloatField(help_text="数值")
    label = serializers.IntegerField(required=False, help_text="标签（可选）")


class AnomalyDetectionPredictRequestSerializer(serializers.Serializer):
    """异常检测预测请求序列化器"""

    model_name = serializers.CharField(max_length=100, help_text="模型名称")
    model_version = serializers.CharField(max_length=50, default="latest", help_text="模型版本，默认为latest")
    algorithm = serializers.ChoiceField(choices=[("RandomForest", "RandomForest")], help_text="算法类型")
    data = TimeSeriesDataSerializer(many=True, help_text="时序数据列表")
    anomaly_threshold = serializers.FloatField(default=0.5, min_value=0.0, max_value=1.0, help_text="异常判定阈值，范围[0,1]")

    def validate_data(self, value):
        """验证时序数据"""
        if not value:
            raise serializers.ValidationError(serializer_message(self, "error.predict_data_empty"))
        if len(value) < 2:
            raise serializers.ValidationError(serializer_message(self, "error.predict_data_min_points"))
        return value


class PredictionResultSerializer(serializers.Serializer):
    """单个预测结果序列化器"""

    timestamp = serializers.CharField(help_text="时间戳")
    value = serializers.FloatField(help_text="原始数值")
    anomaly_probability = serializers.FloatField(help_text="异常概率")
    is_anomaly = serializers.IntegerField(help_text="是否异常，1为异常，0为正常")


class AnomalyDetectionPredictResponseSerializer(serializers.Serializer):
    """异常检测预测响应序列化器"""

    success = serializers.BooleanField(help_text="预测是否成功")
    model_name = serializers.CharField(help_text="使用的模型名称")
    model_version = serializers.CharField(help_text="使用的模型版本")
    algorithm = serializers.CharField(help_text="使用的算法")
    anomaly_threshold = serializers.FloatField(help_text="异常判定阈值")
    total_points = serializers.IntegerField(help_text="总数据点数")
    anomaly_count = serializers.IntegerField(help_text="异常点数量")
    predictions = PredictionResultSerializer(many=True, help_text="预测结果列表")


class AnomalyDetectionServingSerializer(BaseServingSerializer):
    permission_key = "serving.anomaly_detection_serving"

    train_job_algorithm = serializers.CharField(source="train_job.algorithm", read_only=True)

    class Meta:
        model = AnomalyDetectionServing
        fields = "__all__"
