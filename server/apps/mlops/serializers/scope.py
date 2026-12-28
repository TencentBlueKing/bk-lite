"""训练数据、任务与服务复用团队范围校验，权限键和模型字段由具体序列化器声明。"""

from types import SimpleNamespace

from rest_framework import serializers

from apps.core.utils.serializers import AuthSerializer
from apps.mlops.constants import TrainJobStatus
from apps.mlops.utils.group_scope import (
    assert_dataset_version_scope,
    assert_parent_team_matches,
    assert_team_ownership,
    get_current_team,
    validate_requested_teams,
)
from apps.mlops.utils.i18n import serializer_message
from apps.mlops.utils.serving_port import ServingPortValidationMixin


class DatasetChildSerializer(AuthSerializer):
    def validate_dataset(self, value):
        request = self.context["request"]
        assert_team_ownership(value, get_current_team(request), "dataset", request=request)
        return value


class TeamResourceSerializer(AuthSerializer):
    def validate_team(self, value):
        return validate_requested_teams(self.context["request"], value)


class BaseTrainJobSerializer(TeamResourceSerializer):
    require_dataset_version = False

    def validate(self, attrs):
        if self.require_dataset_version and not self.instance and not attrs.get("dataset_version"):
            raise serializers.ValidationError({"dataset_version": serializer_message(self, "error.training_task_dataset_version_required")})
        attrs = super().validate(attrs)
        request = self.context["request"]
        dataset_version = attrs.get("dataset_version", getattr(self.instance, "dataset_version", None))
        team = attrs.get("team", getattr(self.instance, "team", None))
        assert_dataset_version_scope(dataset_version, team, request)
        return attrs


class BaseServingSerializer(ServingPortValidationMixin, TeamResourceSerializer):
    supports_builtin = False

    def validate_train_job(self, value):
        request = self.context["request"]
        assert_team_ownership(value, get_current_team(request), "train_job", request=request)
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if self.supports_builtin and getattr(self.instance, "is_builtin", False):
            return attrs
        train_job = attrs.get("train_job", getattr(self.instance, "train_job", None))
        team = attrs.get("team", getattr(self.instance, "team", None))
        if train_job is not None and team is not None:
            field_name = "train_job" if "train_job" in attrs or "team" not in attrs else "team"
            assert_parent_team_matches(SimpleNamespace(team=team), train_job, field_name, request=self.context.get("request"))
        return attrs


class BaseImageTrainJobSerializer(BaseTrainJobSerializer):
    def get_config_url_display(self, obj):
        if obj.config_url:
            request = self.context.get("request")
            if request:
                return request.build_absolute_uri(obj.config_url.url)
        return None

    def validate_hyperopt_config(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError(serializer_message(self, "error.hyperopt_config_must_be_object"))
        if "hyperparams" not in value:
            raise serializers.ValidationError(serializer_message(self, "error.hyperopt_config_hyperparams_required"))
        if not isinstance(value["hyperparams"], dict):
            raise serializers.ValidationError(serializer_message(self, "error.hyperparams_must_be_object"))
        return value

    def create(self, validated_data):
        validated_data["status"] = TrainJobStatus.PENDING
        return super().create(validated_data)


class BaseImageServingSerializer(BaseServingSerializer):
    def get_actual_port(self, obj):
        if obj.container_info and "port" in obj.container_info:
            return obj.container_info["port"]
        return obj.port

    def get_container_status(self, obj):
        if obj.container_info and "status" in obj.container_info:
            return obj.container_info["status"]
        return "unknown"

    def validate_model_version(self, value):
        if value != "latest" and not value.isdigit():
            raise serializers.ValidationError(serializer_message(self, "error.model_version_invalid"))
        return value
