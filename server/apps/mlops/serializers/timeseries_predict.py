from types import SimpleNamespace

from rest_framework import serializers

from apps.core.utils.serializers import AuthSerializer
from apps.mlops.models.timeseries_predict import (
    TimeSeriesPredictDataset,
    TimeSeriesPredictDatasetRelease,
    TimeSeriesPredictServing,
    TimeSeriesPredictTrainData,
    TimeSeriesPredictTrainJob,
)
from apps.mlops.serializers.dataset_release import BaseDatasetReleaseSerializer
from apps.mlops.serializers.train_data_inline import (
    BoundedInlineTrainDataListSerializer,
    InlineTrainDataLimitExceeded,
    consume_inline_records,
    inline_csv_read_options,
    open_inline_train_data,
)
from apps.mlops.utils.group_scope import (
    assert_dataset_version_scope,
    assert_parent_team_matches,
    assert_team_ownership,
    get_current_team,
    validate_requested_teams,
)
from apps.mlops.utils.i18n import serializer_message
from apps.mlops.utils.serving_port import ServingPortValidationMixin


class TimeSeriesPredictDatasetSerializer(AuthSerializer):
    """时间序列预测数据集序列化器"""

    permission_key = "dataset.timeseries_predict_dataset"

    class Meta:
        model = TimeSeriesPredictDataset
        fields = "__all__"

    def validate_team(self, value):
        return validate_requested_teams(self.context["request"], value)


class TimeSeriesPredictTrainJobSerializer(AuthSerializer):
    """
    时间序列预测训练任务序列化器

    使用双字段方案：
    - hyperopt_config: JSONField，存储在数据库，供API快速返回
    - config_url: FileField，自动同步到MinIO（Model.save()处理）
    """

    permission_key = "train_job.timeseries_predict_train_job"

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

    def validate(self, attrs):
        """
        验证创建时 dataset_version 必须传入
        """
        # 只在创建时验证（更新时不强制要求）
        if not self.instance and not attrs.get("dataset_version"):
            raise serializers.ValidationError({"dataset_version": serializer_message(self, "error.training_task_dataset_version_required")})

        attrs = super().validate(attrs)
        request = self.context["request"]
        dataset_version = attrs.get("dataset_version", getattr(self.instance, "dataset_version", None))
        team = attrs.get("team", getattr(self.instance, "team", None))
        assert_dataset_version_scope(dataset_version, team, request)
        return attrs

    def validate_team(self, value):
        return validate_requested_teams(self.context["request"], value)


class TimeSeriesPredictTrainDataSerializer(AuthSerializer):
    """时间序列预测训练数据序列化器"""

    permission_key = "dataset.timeseries_predict_train_data"

    class Meta:
        model = TimeSeriesPredictTrainData
        fields = "__all__"
        list_serializer_class = BoundedInlineTrainDataListSerializer

    def __init__(self, *args, **kwargs):
        """
        初始化序列化器，从请求上下文中获取 include_train_data 参数
        """
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request:
            self.include_train_data = request.query_params.get("include_train_data", "false").lower() == "true"
            self.include_metadata = request.query_params.get("include_metadata", "false").lower() == "true"
        else:
            self.include_train_data = False
            self.include_metadata = False

    def validate_train_data(self, value):
        """校验CSV格式"""
        import pandas as pd

        try:
            df = pd.read_csv(value)

            # 检查必需列
            required_columns = ["timestamp", "value"]
            missing = set(required_columns) - set(df.columns)
            if missing:
                raise serializers.ValidationError(
                    serializer_message(self, "error.training_data_required_columns_missing", columns=", ".join(missing))
                )

            # 检查数据类型
            if df["value"].isnull().any():
                raise serializers.ValidationError(serializer_message(self, "error.training_data_column_contains_null", column="value"))

            # 重置文件指针到开头，以便后续保存时能读取完整内容
            value.seek(0)

            return value
        except pd.errors.ParserError as e:
            raise serializers.ValidationError(serializer_message(self, "error.training_data_csv_invalid", detail=str(e)))

    def validate_dataset(self, value):
        request = self.context["request"]
        assert_team_ownership(value, get_current_team(request), "dataset", request=request)
        return value

    def to_representation(self, instance):
        """
        自定义返回数据，根据 include_train_data 参数动态控制 train_data 字段
        当 include_train_data=true 时，后端直接读取 CSV 并解析为结构化数据返回
        """
        import pandas as pd

        from apps.core.logger import mlops_logger as logger

        representation = super().to_representation(instance)

        # 处理 train_data：后端直接读取并解析 CSV
        if self.include_train_data and instance.train_data:
            try:
                # 读取 CSV 文件
                train_data_stream = open_inline_train_data(instance.train_data, self)
                csv_options, csv_cells = inline_csv_read_options(self, train_data_stream)
                df = pd.read_csv(
                    train_data_stream,
                    **csv_options,
                )
                consume_inline_records(
                    self,
                    len(df),
                    csv_columns=len(df.columns),
                    csv_cells=csv_cells,
                )

                # 🔥 处理 timestamp 字段：转换为 Unix 时间戳（秒）
                if "timestamp" in df.columns:
                    try:
                        # 尝试解析各种日期格式
                        df["timestamp"] = pd.to_datetime(df["timestamp"])
                        # 转换为 Unix 时间戳（秒）
                        df["timestamp"] = (df["timestamp"].astype("int64") / 1e9).astype("int64")
                    except Exception as e:
                        logger.warning(f"Failed to parse timestamp column: {e}")
                        # 如果解析失败，尝试保持原值

                # 转换为字典列表并添加索引
                data_list = df.to_dict("records")
                for i, row in enumerate(data_list):
                    row["index"] = i

                representation["train_data"] = data_list
                logger.info(f"Successfully loaded train_data for instance {instance.id}: {len(data_list)} rows")

            except InlineTrainDataLimitExceeded:
                raise
            except Exception as e:
                logger.error(
                    f"Failed to read train_data for instance {instance.id}: {e}",
                    exc_info=True,
                )
                representation["train_data"] = []
                representation["error"] = serializer_message(self, "error.training_data_read_failed", detail=str(e))
        elif not self.include_train_data:
            representation.pop("train_data", None)

        # 处理 metadata：S3JSONField 自动处理，直接返回对象
        if self.include_metadata and instance.metadata:
            # S3JSONField 会自动从 MinIO 读取并解压
            representation["metadata"] = instance.metadata
        elif not self.include_metadata:
            representation.pop("metadata", None)

        return representation


class TimeSeriesPredictServingSerializer(ServingPortValidationMixin, AuthSerializer):
    """时间序列预测服务序列化器"""

    permission_key = "serving.timeseries_predict_serving"

    train_job_algorithm = serializers.CharField(source="train_job.algorithm", read_only=True)

    class Meta:
        model = TimeSeriesPredictServing
        fields = "__all__"
        extra_kwargs = {
            # 运行时状态和内部 generation 只能由持有运行时锁的服务端流程写入。
            "container_info": {"read_only": True},
            "is_builtin": {"read_only": True},
        }

    def validate_train_job(self, value):
        request = self.context["request"]
        assert_team_ownership(value, get_current_team(request), "train_job", request=request)
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if getattr(self.instance, "is_builtin", False):
            return attrs

        train_job = attrs.get("train_job", getattr(self.instance, "train_job", None))
        team = attrs.get("team", getattr(self.instance, "team", None))
        if train_job is not None and team is not None:
            field_name = "train_job" if "train_job" in attrs or "team" not in attrs else "team"
            assert_parent_team_matches(SimpleNamespace(team=team), train_job, field_name, request=self.context.get("request"))

        return attrs

    def validate_team(self, value):
        return validate_requested_teams(self.context["request"], value)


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
