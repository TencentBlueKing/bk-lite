from io import StringIO
from types import SimpleNamespace

from rest_framework import serializers

from apps.core.utils.serializers import AuthSerializer
from apps.mlops.models.log_clustering import (
    LogClusteringDataset,
    LogClusteringDatasetRelease,
    LogClusteringServing,
    LogClusteringTrainData,
    LogClusteringTrainJob,
)
from apps.mlops.serializers.dataset_release import BaseDatasetReleaseSerializer
from apps.mlops.serializers.train_data_inline import (
    BoundedInlineTrainDataListSerializer,
    InlineTrainDataLimitExceeded,
    consume_inline_records,
    read_inline_train_data,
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


class LogClusteringDatasetSerializer(AuthSerializer):
    """日志聚类数据集序列化器"""

    permission_key = "dataset.log_clustering_dataset"

    class Meta:
        model = LogClusteringDataset
        fields = "__all__"

    def validate_team(self, value):
        return validate_requested_teams(self.context["request"], value)


class LogClusteringTrainDataSerializer(AuthSerializer):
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

    def to_representation(self, instance):
        """
        自定义返回数据，根据 include_train_data 参数动态控制 train_data 字段
        当 include_train_data=true 时，后端直接读取文本文件并解析为结构化数据返回
        """
        from apps.core.logger import mlops_logger as logger

        representation = super().to_representation(instance)

        # 处理 train_data：后端直接读取文本文件
        if self.include_train_data and instance.train_data:
            try:
                # 读取文本文件内容，每行一条日志
                file_content = read_inline_train_data(instance.train_data, self).decode("utf-8")
                record_count = sum(1 for line in StringIO(file_content) if line.strip())
                consume_inline_records(self, record_count)
                lines = file_content.strip().split("\n")
                data_list = [{"log": line} for line in lines if line.strip()]

                representation["train_data"] = data_list
                logger.info(f"Successfully loaded train_data for instance {instance.id}: {len(data_list)} logs")

            except InlineTrainDataLimitExceeded:
                raise
            except Exception as e:
                logger.error(
                    f"Failed to read train_data for instance {instance.id}: {e}",
                    exc_info=True,
                )
                representation["train_data"] = []
                representation["error"] = f"读取训练数据失败: {str(e)}"
        elif not self.include_train_data:
            representation.pop("train_data", None)

        # 处理 metadata：S3JSONField 自动处理，直接返回对象
        if self.include_metadata and instance.metadata:
            # S3JSONField 会自动从 MinIO 读取并解压
            representation["metadata"] = instance.metadata
        elif not self.include_metadata:
            representation.pop("metadata", None)

        return representation

    def validate_dataset(self, value):
        request = self.context["request"]
        assert_team_ownership(value, get_current_team(request), "dataset", request=request)
        return value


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


class LogClusteringTrainJobSerializer(AuthSerializer):
    """
    日志聚类训练任务序列化器

    使用双字段方案：
    - hyperopt_config: JSONField，存储在数据库，供API快速返回
    - config_url: FileField，自动同步到MinIO（Model.save()处理）
    """

    permission_key = "train_job.log_clustering_train_job"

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


class LogClusteringServingSerializer(ServingPortValidationMixin, AuthSerializer):
    """日志聚类服务序列化器"""

    permission_key = "serving.log_clustering_serving"

    train_job_algorithm = serializers.CharField(source="train_job.algorithm", read_only=True)

    class Meta:
        model = LogClusteringServing
        fields = "__all__"
        extra_kwargs = {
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
