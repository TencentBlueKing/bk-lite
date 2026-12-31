"""告警中心对外暴露专用 serializer（schema 即契约，字段只增不删不改名）。"""

from rest_framework import serializers

from apps.alerts.constants.constants import AlertStatus
from apps.core.openapi.serializers import OpenAPIRequestSerializer, PaginatedRequestSerializer

_ACTIONS = ("assign", "acknowledge", "reassign", "close")
_ALERT_STATUS_VALUES = tuple(choice[0] for choice in AlertStatus.CHOICES)
_ALERT_STATUS_HELP = "告警状态，多个用逗号分隔。允许值：" + ",".join(_ALERT_STATUS_VALUES)


class AlertListRequestSerializer(PaginatedRequestSerializer):
    published_examples = ({"page": 1, "page_size": 20, "status": "pending"},)

    ordering = serializers.ChoiceField(
        choices=["created_at", "-created_at"], required=False, default="-created_at", help_text="按创建时间排序，减号表示降序，同一时间以记录 ID 排序"
    )
    title = serializers.CharField(required=False, allow_blank=True, default="", help_text="标题包含的文字，忽略大小写")
    content = serializers.CharField(required=False, allow_blank=True, default="", help_text="内容包含的文字，忽略大小写")
    alert_id = serializers.CharField(required=False, allow_blank=True, default="", help_text="业务告警 ID，精确匹配")
    activate = serializers.CharField(
        required=False, allow_blank=True, default="", help_text="非空时仅查询活跃告警，状态为 " + "、".join(AlertStatus.ACTIVATE_STATUS)
    )
    my_alert = serializers.CharField(required=False, allow_blank=True, default="", help_text="1、true 或 yes 表示仅查询当前用户处理的告警")
    level = serializers.CharField(required=False, allow_blank=True, default="", help_text="告警级别，多个值用逗号分隔")
    status = serializers.CharField(required=False, allow_blank=True, default="", help_text=_ALERT_STATUS_HELP)
    source_name = serializers.CharField(required=False, allow_blank=True, default="", help_text="集成源名称，多个值用逗号分隔")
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
    incident_id = serializers.CharField(required=False, allow_blank=True, default="", help_text="关联事故的记录 ID")
    has_incident = serializers.CharField(required=False, allow_blank=True, default="", help_text="是否关联事故")
    rule_id = serializers.CharField(required=False, allow_blank=True, default="", help_text="触发告警的规则 ID")
    resource_type = serializers.CharField(required=False, allow_blank=True, default="", help_text="关联资源类型，精确匹配")
    resource_id = serializers.CharField(required=False, allow_blank=True, default="", help_text="关联资源 ID，精确匹配")
    resource_name = serializers.CharField(required=False, allow_blank=True, default="", help_text="资源名称包含的文字，忽略大小写")
    resource_names = serializers.CharField(required=False, allow_blank=True, default="", help_text="资源名称集合，按名称匹配")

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
    published_examples = ({"alert_id": "ALERT-1001"},)

    alert_id = serializers.CharField(help_text="业务告警 ID，精确匹配")


class AlertEventsRequestSerializer(PaginatedRequestSerializer):
    published_examples = ({"alert_id": "ALERT-1001", "page": 1, "page_size": 20},)

    alert_id = serializers.CharField(help_text="业务告警 ID，精确匹配")


class AlertAssignRequestSerializer(OpenAPIRequestSerializer):
    published_examples = ({"alert_id": "ALERT-1001", "assignee": ["operator"]},)

    alert_id = serializers.CharField(help_text="业务告警 ID，精确匹配")
    assignee = serializers.ListField(child=serializers.CharField(), min_length=1, help_text="目标处理人的用户名列表")
    assignment_id = serializers.IntegerField(required=False, help_text="关联分派记录 ID")


class AlertAcknowledgeRequestSerializer(OpenAPIRequestSerializer):
    published_examples = ({"alert_id": "ALERT-1001"},)

    alert_id = serializers.CharField(help_text="业务告警 ID，精确匹配")


class AlertCloseRequestSerializer(OpenAPIRequestSerializer):
    published_examples = ({"alert_id": "ALERT-1001", "reason": "已恢复"},)

    alert_id = serializers.CharField(help_text="业务告警 ID，精确匹配")
    reason = serializers.CharField(required=False, allow_blank=True, default="", help_text="关闭告警的原因")


class AlertBatchActionRequestSerializer(OpenAPIRequestSerializer):
    published_examples = ({"action": "acknowledge", "alert_ids": ["ALERT-1001"]},)

    action = serializers.ChoiceField(choices=_ACTIONS, help_text="操作类型，assign 分派、acknowledge 认领、reassign 转派、close 关闭")
    alert_ids = serializers.ListField(child=serializers.CharField(), min_length=1, max_length=100, help_text="待操作的业务告警 ID 列表，最多 100 条")
    assignee = serializers.ListField(child=serializers.CharField(), required=False, help_text="目标处理人的用户名列表")
    assignment_id = serializers.IntegerField(required=False, help_text="关联分派记录 ID")
    reason = serializers.CharField(required=False, allow_blank=True, default="", help_text="关闭告警的原因")


_SHIELD_MATCH_TYPES = ("all", "filter")


class AlertShieldCreateRequestSerializer(OpenAPIRequestSerializer):
    published_examples = ({"name": "例行维护", "match_type": "all", "is_active": False},)

    name = serializers.CharField(max_length=200, help_text="当前用户的屏蔽策略名称")
    match_type = serializers.ChoiceField(choices=_SHIELD_MATCH_TYPES, help_text="all 匹配全部，filter 按筛选规则匹配")
    match_rules = serializers.JSONField(required=False, default=list, help_text="filter 模式下的条件组，指定字段、比较方式和匹配值")
    suppression_time = serializers.DictField(required=False, default=dict, help_text="屏蔽生效的时间配置，空对象表示未指定")
    is_active = serializers.BooleanField(required=False, default=True, help_text="是否启用屏蔽策略")


class AlertShieldOperateRequestSerializer(OpenAPIRequestSerializer):
    published_examples = ({"name": "例行维护", "is_active": False},)

    name = serializers.CharField(max_length=200, help_text="当前用户的屏蔽策略名称")
    is_active = serializers.BooleanField(help_text="是否启用屏蔽策略")


class AlertShieldUpdateRequestSerializer(OpenAPIRequestSerializer):
    published_examples = ({"name": "例行维护", "match_type": "all"},)

    name = serializers.CharField(max_length=200, help_text="当前用户的屏蔽策略名称")
    match_type = serializers.ChoiceField(choices=_SHIELD_MATCH_TYPES, help_text="all 匹配全部，filter 按筛选规则匹配")
    match_rules = serializers.JSONField(required=False, default=list, help_text="filter 模式下的条件组，指定字段、比较方式和匹配值")
    suppression_time = serializers.DictField(required=False, default=dict, help_text="屏蔽生效的时间配置，空对象表示未指定")


class AlertShieldDeleteRequestSerializer(OpenAPIRequestSerializer):
    published_examples = ({"name": "例行维护"},)

    name = serializers.CharField(max_length=200, help_text="当前用户的屏蔽策略名称")
