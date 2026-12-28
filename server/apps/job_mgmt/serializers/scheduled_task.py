"""定时任务序列化器"""

from django.db import transaction
from rest_framework import serializers

from apps.core.utils.serializers import TeamNameSerializerMixin
from apps.job_mgmt.constants import TargetSource
from apps.job_mgmt.models import ScheduledTask
from apps.job_mgmt.serializers.validators import validate_scheduled_task_payload
from apps.job_mgmt.services.manual_target_secret import unconfigured_manual_message_for
from apps.job_mgmt.services.scheduled_task_authz import ScheduledTaskTeamBoundaryError, resolve_single_task_team
from apps.job_mgmt.services.scheduled_task_service import ScheduledTaskService
from apps.job_mgmt.utils.i18n import choice_message, serializer_message

_SCHEDULE_ERROR_DETAIL_LIMIT = 300


def _schedule_failure_message(serializer, key: str, default: str, exc: BaseException) -> str:
    """把调度失败的真实异常写进用户可见文案，避免只剩「请检查 Cron」。"""
    detail = " ".join(str(exc).split()) or type(exc).__name__
    if len(detail) > _SCHEDULE_ERROR_DETAIL_LIMIT:
        detail = detail[: _SCHEDULE_ERROR_DETAIL_LIMIT - 1].rstrip() + "…"
    detail = detail.replace("{", "(").replace("}", ")")
    return serializer_message(serializer, key, default, detail=detail)


class ScheduledTaskListSerializer(TeamNameSerializerMixin, serializers.ModelSerializer):
    """定时任务列表序列化器"""

    job_type_display = serializers.SerializerMethodField()
    schedule_type_display = serializers.CharField(source="get_schedule_type_display", read_only=True)
    target_count = serializers.SerializerMethodField()
    team_name = serializers.SerializerMethodField()
    last_execution_status = serializers.SerializerMethodField()
    last_execution_at = serializers.SerializerMethodField()

    class Meta:
        model = ScheduledTask
        fields = [
            "id",
            "name",
            "description",
            "job_type",
            "job_type_display",
            "schedule_type",
            "schedule_type_display",
            "cron_expression",
            "scheduled_time",
            "is_enabled",
            "concurrency_policy",
            "last_run_at",
            "last_execution_at",
            "last_execution_status",
            "run_count",
            "target_count",
            "team",
            "team_name",
            "created_by",
            "created_at",
        ]
        read_only_fields = fields

    def get_target_count(self, obj):
        target_list = obj.target_list or []
        return len(target_list)

    def get_job_type_display(self, obj):
        return choice_message(self, "job_type", obj.job_type, obj.get_job_type_display())

    def get_last_execution_status(self, obj):
        return getattr(obj, "last_execution_status", None)

    def get_last_execution_at(self, obj):
        return getattr(obj, "last_execution_at", None)


class ScheduledTaskDetailSerializer(TeamNameSerializerMixin, serializers.ModelSerializer):
    """定时任务详情序列化器"""

    job_type_display = serializers.SerializerMethodField()
    schedule_type_display = serializers.CharField(source="get_schedule_type_display", read_only=True)
    script_type_display = serializers.CharField(source="get_script_type_display", read_only=True)
    team_name = serializers.SerializerMethodField()
    script_name = serializers.CharField(source="script.name", read_only=True, default=None)
    playbook_name = serializers.CharField(source="playbook.name", read_only=True, default=None)

    class Meta:
        model = ScheduledTask
        fields = [
            "id",
            "name",
            "description",
            "job_type",
            "job_type_display",
            "schedule_type",
            "schedule_type_display",
            "cron_expression",
            "scheduled_time",
            "script",
            "script_name",
            "playbook",
            "playbook_name",
            "target_source",
            "target_list",
            "params",
            "script_type",
            "script_type_display",
            "script_content",
            "files",
            "target_path",
            "timeout",
            "is_enabled",
            "concurrency_policy",
            "periodic_task_id",
            "last_run_at",
            "run_count",
            "team",
            "team_name",
            "created_by",
            "created_at",
            "updated_by",
            "updated_at",
        ]
        read_only_fields = fields

    def get_job_type_display(self, obj):
        return choice_message(self, "job_type", obj.job_type, obj.get_job_type_display())


class _ScheduledTaskWriteSerializer(serializers.ModelSerializer):
    class Meta:
        model = ScheduledTask
        fields = (
            "name",
            "description",
            "job_type",
            "schedule_type",
            "cron_expression",
            "scheduled_time",
            "script",
            "playbook",
            "target_source",
            "target_list",
            "params",
            "script_type",
            "script_content",
            "files",
            "target_path",
            "timeout",
            "is_enabled",
            "concurrency_policy",
            "team",
        )

    def _validate_task(self, attrs, *, creating):
        instance = None if creating else self.instance
        attrs = validate_scheduled_task_payload(attrs, instance=instance, serializer=self)
        try:
            resolve_single_task_team(attrs, instance=instance)
        except ScheduledTaskTeamBoundaryError as exc:
            raise serializers.ValidationError({exc.field: exc.message}) from exc
        source = attrs.get("target_source", None if creating else instance.target_source)
        targets = attrs.get("target_list", None if creating else instance.target_list)
        blocked = unconfigured_manual_message_for(source, targets)
        if blocked:
            raise serializers.ValidationError({"target_list": blocked})
        return attrs

    def _save_periodic_task(self, instance, *, creating):
        try:
            if creating:
                periodic_task = ScheduledTaskService.create_periodic_task(instance)
            else:
                periodic_task = ScheduledTaskService.update_periodic_task(instance)
        except Exception as exc:
            if creating:
                detail = _schedule_failure_message(self, "error.schedule_create_failed_detail", "创建定时调度任务失败：{detail}", exc)
            else:
                detail = _schedule_failure_message(self, "error.schedule_update_failed_detail", "更新定时调度任务失败：{detail}", exc)
            raise serializers.ValidationError({"non_field_errors": [detail]}) from exc

        if periodic_task:
            instance.periodic_task_id = periodic_task.id
            instance.save(update_fields=["periodic_task_id"])
        elif creating:
            message = serializer_message(self, "error.schedule_create_failed", "创建定时调度任务失败，请检查 Cron 表达式或计划执行时间")
            raise serializers.ValidationError({"non_field_errors": [message]})
        elif instance.is_enabled:
            # 仅更新已禁用任务可以不绑定调度。
            message = serializer_message(self, "error.schedule_update_failed", "更新定时调度任务失败，请检查配置")
            raise serializers.ValidationError({"non_field_errors": [message]})


class ScheduledTaskCreateSerializer(_ScheduledTaskWriteSerializer):
    """定时任务创建序列化器"""

    target_source = serializers.ChoiceField(
        choices=[TargetSource.NODE_MGMT, TargetSource.MANUAL, TargetSource.SYNC],
        help_text="目标来源: node_mgmt=节点管理, manual=手动添加, sync=同步",
    )
    target_list = serializers.ListField(
        child=serializers.DictField(),
        min_length=1,
        write_only=True,
        help_text="目标列表: node_mgmt时为[{node_id, name, ip, os, cloud_region_id}], manual时为[{target_id, name, ip}]",
    )
    team = serializers.ListField(child=serializers.IntegerField(), required=False, default=list, help_text="团队ID列表，用于高危规则匹配")

    def validate(self, attrs):
        return self._validate_task(attrs, creating=True)

    def create(self, validated_data):
        request = self.context.get("request")

        if request and request.user:
            validated_data["created_by"] = request.user.username
            validated_data["updated_by"] = request.user.username

        with transaction.atomic():
            instance = ScheduledTask.objects.create(**validated_data)
            self._save_periodic_task(instance, creating=True)
        return instance


class ScheduledTaskUpdateSerializer(_ScheduledTaskWriteSerializer):
    """定时任务更新序列化器"""

    target_source = serializers.ChoiceField(
        choices=[TargetSource.NODE_MGMT, TargetSource.MANUAL, TargetSource.SYNC],
        required=False,
        help_text="目标来源: node_mgmt=节点管理, manual=手动添加, sync=同步",
    )
    target_list = serializers.ListField(
        child=serializers.DictField(),
        required=False,
        write_only=True,
        help_text="目标列表: node_mgmt时为[{node_id, name, ip, os, cloud_region_id}], manual时为[{target_id, name, ip}]",
    )
    team = serializers.ListField(child=serializers.IntegerField(), required=False, help_text="团队ID列表，用于高危规则匹配")

    def validate(self, attrs):
        """验证定时任务配置（共用校验见 :mod:`serializers.validators`）"""
        if attrs.get("is_enabled") is False and set(attrs) == {"is_enabled"}:
            return attrs
        return self._validate_task(attrs, creating=False)

    def update(self, instance, validated_data):
        request = self.context.get("request")

        if request and request.user:
            validated_data["updated_by"] = request.user.username

        with transaction.atomic():
            for attr, value in validated_data.items():
                setattr(instance, attr, value)
            instance.save()
            self._save_periodic_task(instance, creating=False)
        return instance


class ScheduledTaskToggleSerializer(serializers.Serializer):
    """定时任务启用/禁用序列化器"""

    is_enabled = serializers.BooleanField(help_text="是否启用")


class ScheduledTaskBatchDeleteSerializer(serializers.Serializer):
    """定时任务批量删除序列化器"""

    ids = serializers.ListField(child=serializers.IntegerField(), min_length=1, help_text="定时任务ID列表")
