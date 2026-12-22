from types import SimpleNamespace

from apps.core.utils.serializers import AuthSerializer
from apps.mlops.models.image_classification import *
from apps.mlops.serializers.dataset_release import BaseImageDatasetReleaseSerializer
from apps.mlops.utils.i18n import serializer_message
from apps.mlops.utils.serving_port import ServingPortValidationMixin
from rest_framework import serializers
from apps.mlops.utils.group_scope import (
    assert_dataset_version_scope,
    assert_parent_team_matches,
    assert_team_ownership,
    get_current_team,
    validate_requested_teams,
)


class ImageClassificationDatasetSerializer(AuthSerializer):
    """图片分类数据集序列化器"""

    permission_key = "dataset.image_classification_dataset"

    class Meta:
        model = ImageClassificationDataset
        fields = "__all__"

    def validate_team(self, value):
        return validate_requested_teams(self.context["request"], value)


class ImageClassificationTrainDataSerializer(AuthSerializer):
    """图片分类训练数据序列化器"""

    permission_key = "dataset.image_classification_train_data"

    class Meta:
        model = ImageClassificationTrainData
        fields = "__all__"
        extra_kwargs = {
            "train_data": {"required": False},
            "metadata": {"required": False},
        }

    def __init__(self, *args, **kwargs):
        """初始化序列化器，从请求上下文中获取参数"""
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request:
            self.include_train_data = request.query_params.get("include_train_data", "false").lower() == "true"
            self.include_metadata = request.query_params.get("include_metadata", "false").lower() == "true"
        else:
            self.include_train_data = False
            self.include_metadata = False

    def to_representation(self, instance):
        """自定义返回数据，根据参数动态控制字段"""
        representation = super().to_representation(instance)

        # 根据查询参数控制大文件字段返回
        if not self.include_train_data:
            representation.pop("train_data", None)
        if not self.include_metadata:
            representation.pop("metadata", None)

        return representation

    def validate_dataset(self, value):
        request = self.context["request"]
        assert_team_ownership(value, get_current_team(request), "dataset", request=request)
        return value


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


class ImageClassificationTrainJobSerializer(AuthSerializer):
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

    def get_config_url_display(self, obj):
        """获取配置文件的可访问URL"""
        if obj.config_url:
            request = self.context.get("request")
            if request:
                return request.build_absolute_uri(obj.config_url.url)
        return None

    def validate_hyperopt_config(self, value):
        """验证训练配置格式"""
        if not isinstance(value, dict):
            raise serializers.ValidationError(serializer_message(self, "error.hyperopt_config_must_be_object"))

        # 验证必须包含 hyperparams 部分
        if "hyperparams" not in value:
            raise serializers.ValidationError(serializer_message(self, "error.hyperopt_config_hyperparams_required"))

        hyperparams = value["hyperparams"]
        if not isinstance(hyperparams, dict):
            raise serializers.ValidationError(serializer_message(self, "error.hyperparams_must_be_object"))

        return value

    def create(self, validated_data):
        """创建训练任务，自动设置为 pending 状态"""
        validated_data["status"] = "pending"
        return super().create(validated_data)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        request = self.context["request"]
        dataset_version = attrs.get("dataset_version", getattr(self.instance, "dataset_version", None))
        team = attrs.get("team", getattr(self.instance, "team", None))
        assert_dataset_version_scope(dataset_version, team, request)
        return attrs

    def validate_team(self, value):
        return validate_requested_teams(self.context["request"], value)


class ImageClassificationServingSerializer(ServingPortValidationMixin, AuthSerializer):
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

    def validate_train_job(self, value):
        request = self.context["request"]
        assert_team_ownership(value, get_current_team(request), "train_job", request=request)
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)

        train_job = attrs.get("train_job", getattr(self.instance, "train_job", None))
        team = attrs.get("team", getattr(self.instance, "team", None))
        if train_job is not None and team is not None:
            field_name = "train_job" if "train_job" in attrs or "team" not in attrs else "team"
            assert_parent_team_matches(SimpleNamespace(team=team), train_job, field_name, request=self.context.get("request"))

        return attrs

    def get_actual_port(self, obj):
        """从 container_info 中获取实际端口"""
        if obj.container_info and "port" in obj.container_info:
            return obj.container_info["port"]
        return obj.port

    def get_container_status(self, obj):
        """从 container_info 中获取容器状态"""
        if obj.container_info and "status" in obj.container_info:
            return obj.container_info["status"]
        return "unknown"

    def validate_model_version(self, value):
        """验证模型版本格式"""
        if value != "latest" and not value.isdigit():
            raise serializers.ValidationError(serializer_message(self, "error.model_version_invalid"))
        return value

    def validate_team(self, value):
        return validate_requested_teams(self.context["request"], value)
