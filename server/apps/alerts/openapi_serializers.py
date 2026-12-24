"""告警中心对外暴露专用 serializer（schema 即契约，字段只增不删不改名）。"""

from rest_framework import serializers

from apps.alerts.constants.constants import AlertStatus
from apps.core.openapi.serializers import OpenAPIRequestSerializer, PaginatedRequestSerializer

_ACTIONS = ("assign", "acknowledge", "reassign", "close")
_ALERT_STATUS_VALUES = tuple(choice[0] for choice in AlertStatus.CHOICES)
_ALERT_STATUS_HELP = "告警状态，多个用逗号分隔。允许值：" + ",".join(_ALERT_STATUS_VALUES)


class AlertListRequestSerializer(PaginatedRequestSerializer):
    ordering = serializers.ChoiceField(choices=["created_at", "-created_at"], required=False, default="-created_at")
    title = serializers.CharField(required=False, allow_blank=True, default="")
    content = serializers.CharField(required=False, allow_blank=True, default="")
    alert_id = serializers.CharField(required=False, allow_blank=True, default="")
    activate = serializers.CharField(required=False, allow_blank=True, default="")
    my_alert = serializers.CharField(required=False, allow_blank=True, default="")
    level = serializers.CharField(required=False, allow_blank=True, default="")
    status = serializers.CharField(required=False, allow_blank=True, default="", help_text=_ALERT_STATUS_HELP)
    source_name = serializers.CharField(required=False, allow_blank=True, default="")
    created_at_after = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
        help_text="创建时间起始。带时区的 ISO-8601，例如 2026-12-22T00:25:00Z。不带时区时按当前用户展示时区解释。",
    )
    created_at_before = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
        help_text="创建时间结束。带时区的 ISO-8601，例如 2026-12-22T02:25:00Z。不带时区时按当前用户展示时区解释。",
    )
    incident_id = serializers.CharField(required=False, allow_blank=True, default="")
    has_incident = serializers.CharField(required=False, allow_blank=True, default="")
    rule_id = serializers.CharField(required=False, allow_blank=True, default="")
    resource_type = serializers.CharField(required=False, allow_blank=True, default="")
    resource_id = serializers.CharField(required=False, allow_blank=True, default="")
    resource_name = serializers.CharField(required=False, allow_blank=True, default="")
    resource_names = serializers.CharField(required=False, allow_blank=True, default="")

    def validate_status(self, value):
        text = str(value or "").strip()
        if not text:
            return ""
        statuses = [item.strip() for item in text.split(",") if item.strip()]
        unknown = [item for item in statuses if item not in _ALERT_STATUS_VALUES]
        if unknown:
            raise serializers.ValidationError("未知状态 " + ",".join(unknown) + "。允许值：" + ",".join(_ALERT_STATUS_VALUES))
        return ",".join(statuses)


class AlertIdRequestSerializer(OpenAPIRequestSerializer):
    alert_id = serializers.CharField()


class AlertEventsRequestSerializer(PaginatedRequestSerializer):
    alert_id = serializers.CharField()


class AlertAssignRequestSerializer(OpenAPIRequestSerializer):
    alert_id = serializers.CharField()
    assignee = serializers.ListField(child=serializers.CharField(), min_length=1)
    assignment_id = serializers.IntegerField(required=False)


class AlertAcknowledgeRequestSerializer(OpenAPIRequestSerializer):
    alert_id = serializers.CharField()


class AlertCloseRequestSerializer(OpenAPIRequestSerializer):
    alert_id = serializers.CharField()
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class AlertBatchActionRequestSerializer(OpenAPIRequestSerializer):
    action = serializers.ChoiceField(choices=_ACTIONS)
    alert_ids = serializers.ListField(child=serializers.CharField(), min_length=1, max_length=100)
    assignee = serializers.ListField(child=serializers.CharField(), required=False)
    assignment_id = serializers.IntegerField(required=False)
    reason = serializers.CharField(required=False, allow_blank=True, default="")


_SHIELD_MATCH_TYPES = ("all", "filter")


class AlertShieldCreateRequestSerializer(OpenAPIRequestSerializer):
    name = serializers.CharField(max_length=200)
    match_type = serializers.ChoiceField(choices=_SHIELD_MATCH_TYPES)
    match_rules = serializers.JSONField(required=False, default=list)
    suppression_time = serializers.DictField(required=False, default=dict)
    is_active = serializers.BooleanField(required=False, default=True)


class AlertShieldOperateRequestSerializer(OpenAPIRequestSerializer):
    name = serializers.CharField(max_length=200)
    is_active = serializers.BooleanField()


class AlertShieldUpdateRequestSerializer(OpenAPIRequestSerializer):
    name = serializers.CharField(max_length=200)
    match_type = serializers.ChoiceField(choices=_SHIELD_MATCH_TYPES)
    match_rules = serializers.JSONField(required=False, default=list)
    suppression_time = serializers.DictField(required=False, default=dict)


class AlertShieldDeleteRequestSerializer(OpenAPIRequestSerializer):
    name = serializers.CharField(max_length=200)
