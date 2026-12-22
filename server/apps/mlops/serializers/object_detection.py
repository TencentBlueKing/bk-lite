from types import SimpleNamespace

from apps.core.utils.serializers import AuthSerializer
from apps.mlops.models.object_detection import *
from apps.mlops.serializers.dataset_release import BaseImageDatasetReleaseSerializer
from apps.mlops.utils.i18n import serializer_message
from apps.mlops.utils.serving_port import ServingPortValidationMixin
from rest_framework import serializers
from apps.core.logger import mlops_logger as logger
from apps.mlops.utils.group_scope import (
    assert_dataset_version_scope,
    assert_parent_team_matches,
    assert_team_ownership,
    get_current_team,
    validate_requested_teams,
)


class ObjectDetectionDatasetSerializer(AuthSerializer):
    """目标检测数据集序列化器"""

    permission_key = "dataset.object_detection_dataset"

    class Meta:
        model = ObjectDetectionDataset
        fields = "__all__"

    def validate_team(self, value):
        return validate_requested_teams(self.context["request"], value)


class ObjectDetectionTrainDataSerializer(AuthSerializer):
    """目标检测训练数据序列化器（重构为 ZIP 上传）"""

    permission_key = "dataset.object_detection_train_data"

    class Meta:
        model = ObjectDetectionTrainData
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

    def validate_metadata(self, value):
        """验证 metadata 格式是否符合 YOLO 标准"""
        if not value:
            # 允许空 metadata（可能后续填充）
            return value

        if not isinstance(value, dict):
            raise serializers.ValidationError(serializer_message(self, "error.object_metadata_must_be_object"))

        # 验证必需字段
        required_fields = ["format", "classes", "num_classes", "num_images", "labels"]
        missing_fields = [field for field in required_fields if field not in value]
        if missing_fields:
            raise serializers.ValidationError(serializer_message(self, "error.object_metadata_required_fields_missing", fields=", ".join(missing_fields)))

        # 验证 format
        if value.get("format") != "YOLO":
            raise serializers.ValidationError(serializer_message(self, "error.object_metadata_format_must_be_yolo"))

        # 验证 classes
        classes = value.get("classes")
        if not isinstance(classes, list):
            raise serializers.ValidationError(serializer_message(self, "error.object_metadata_classes_must_be_array"))
        if not classes:
            raise serializers.ValidationError(serializer_message(self, "error.object_metadata_classes_required"))
        if not all(isinstance(c, str) for c in classes):
            raise serializers.ValidationError(serializer_message(self, "error.object_metadata_classes_must_be_strings"))

        # 验证 num_classes
        num_classes = value.get("num_classes")
        if not isinstance(num_classes, int) or num_classes <= 0:
            raise serializers.ValidationError(serializer_message(self, "error.object_metadata_num_classes_must_be_positive"))
        if num_classes != len(classes):
            raise serializers.ValidationError(serializer_message(self, "error.object_metadata_num_classes_mismatch", num_classes=num_classes, classes_length=len(classes)))

        # 验证 num_images
        num_images = value.get("num_images")
        if not isinstance(num_images, int) or num_images <= 0:
            raise serializers.ValidationError(serializer_message(self, "error.object_metadata_num_images_must_be_positive"))

        # 验证 labels
        labels = value.get("labels")
        if not isinstance(labels, dict):
            raise serializers.ValidationError(serializer_message(self, "error.object_metadata_labels_must_be_object"))

        # 验证每个图片的标注
        for img_name, annotations in labels.items():
            if not isinstance(img_name, str):
                raise serializers.ValidationError(serializer_message(self, "error.object_metadata_labels_key_must_be_string", type_name=type(img_name).__name__))

            if not isinstance(annotations, list):
                raise serializers.ValidationError(serializer_message(self, "error.object_annotation_must_be_array", image_name=img_name))

            # 验证每个标注框
            for idx, ann in enumerate(annotations):
                if not isinstance(ann, dict):
                    raise serializers.ValidationError(serializer_message(self, "error.object_annotation_must_be_object", image_name=img_name, index=idx + 1))

                # 验证必需字段
                ann_required = [
                    "class_id",
                    "class_name",
                    "x_center",
                    "y_center",
                    "width",
                    "height",
                ]
                ann_missing = [field for field in ann_required if field not in ann]
                if ann_missing:
                    raise serializers.ValidationError(serializer_message(self, "error.object_annotation_required_fields_missing", image_name=img_name, index=idx + 1, fields=", ".join(ann_missing)))

                # 验证 class_id
                class_id = ann.get("class_id")
                if not isinstance(class_id, int):
                    raise serializers.ValidationError(serializer_message(self, "error.object_annotation_class_id_must_be_integer", image_name=img_name, index=idx + 1))
                if class_id < 0 or class_id >= num_classes:
                    raise serializers.ValidationError(
                        serializer_message(self, "error.object_annotation_class_id_out_of_range", image_name=img_name, index=idx + 1, class_id=class_id, max_class_id=num_classes - 1)
                    )

                # 验证 class_name
                class_name = ann.get("class_name")
                if not isinstance(class_name, str):
                    raise serializers.ValidationError(serializer_message(self, "error.object_annotation_class_name_must_be_string", image_name=img_name, index=idx + 1))
                if class_id < len(classes) and class_name != classes[class_id]:
                    raise serializers.ValidationError(
                        serializer_message(self, "error.object_annotation_class_name_mismatch", image_name=img_name, index=idx + 1, class_name=class_name, class_id=class_id, expected_class_name=classes[class_id])
                    )

                # 验证坐标值（归一化，范围 0-1）
                coord_fields = ["x_center", "y_center", "width", "height"]
                for coord_field in coord_fields:
                    coord_value = ann.get(coord_field)
                    if not isinstance(coord_value, (int, float)):
                        raise serializers.ValidationError(serializer_message(self, "error.object_annotation_coordinate_must_be_number", image_name=img_name, index=idx + 1, field=coord_field))
                    if coord_value < 0 or coord_value > 1:
                        raise serializers.ValidationError(
                            serializer_message(self, "error.object_annotation_coordinate_out_of_range", image_name=img_name, index=idx + 1, field=coord_field, value=coord_value)
                        )

        # 验证 statistics（可选，但如果存在则验证格式）
        if "statistics" in value:
            statistics = value["statistics"]
            if not isinstance(statistics, dict):
                raise serializers.ValidationError(serializer_message(self, "error.object_metadata_statistics_must_be_object"))

            # 验证 total_annotations
            if "total_annotations" in statistics:
                total_annotations = statistics["total_annotations"]
                if not isinstance(total_annotations, int) or total_annotations < 0:
                    raise serializers.ValidationError(serializer_message(self, "error.object_metadata_total_annotations_must_be_nonnegative"))

            # 验证 class_distribution
            if "class_distribution" in statistics:
                class_distribution = statistics["class_distribution"]
                if not isinstance(class_distribution, dict):
                    raise serializers.ValidationError(serializer_message(self, "error.object_metadata_class_distribution_must_be_object"))

        logger.info(f"metadata 验证通过: {num_images} 张图片, {num_classes} 个类别, {len(labels)} 个标注文件")

        return value

    def validate_dataset(self, value):
        request = self.context["request"]
        assert_team_ownership(value, get_current_team(request), "dataset", request=request)
        return value


class ObjectDetectionDatasetReleaseSerializer(BaseImageDatasetReleaseSerializer):
    """目标检测数据集发布版本序列化器"""

    permission_key = "dataset.object_detection_dataset_release"
    train_data_model = ObjectDetectionTrainData

    dataset_name = serializers.CharField(source="dataset.name", read_only=True)

    train_file_id = serializers.IntegerField(write_only=True, required=False)
    val_file_id = serializers.IntegerField(write_only=True, required=False)
    test_file_id = serializers.IntegerField(write_only=True, required=False)

    class Meta:
        model = ObjectDetectionDatasetRelease
        fields = "__all__"
        validators = []
        extra_kwargs = {
            "name": {"required": False},
            "dataset_file": {"required": False},
            "file_size": {"required": False},
            "status": {"required": False},
        }

    @staticmethod
    def _publish_task():
        from apps.mlops.tasks.object_detection import publish_dataset_release_async

        return publish_dataset_release_async


class ObjectDetectionTrainJobSerializer(AuthSerializer):
    """目标检测训练任务序列化器"""

    permission_key = "train_job.object_detection_train_job"

    dataset_version_name = serializers.CharField(source="dataset_version.name", read_only=True)
    config_url_display = serializers.SerializerMethodField()

    class Meta:
        model = ObjectDetectionTrainJob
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


class ObjectDetectionServingSerializer(ServingPortValidationMixin, AuthSerializer):
    """目标检测服务序列化器"""

    permission_key = "serving.object_detection_serving"

    train_job_name = serializers.CharField(source="train_job.name", read_only=True)
    train_job_algorithm = serializers.CharField(source="train_job.algorithm", read_only=True)
    actual_port = serializers.SerializerMethodField()
    container_status = serializers.SerializerMethodField()

    class Meta:
        model = ObjectDetectionServing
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
