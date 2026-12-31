"""网关返回的告警、事件和操作结果。"""

from rest_framework import serializers

from apps.core.openapi.serializers import PageResponseSerializer


class Resource(serializers.Serializer):
    title = serializers.CharField(help_text="标题")
    level = serializers.CharField(help_text="严重级别")
    status = serializers.CharField(help_text="当前处理状态")
    source_name = serializers.CharField(allow_blank=True, help_text="集成源名称，未记录时为空串")
    resource_id = serializers.CharField(allow_null=True, allow_blank=True, help_text="资源 ID，未知时为空")
    resource_type = serializers.CharField(allow_null=True, allow_blank=True, help_text="资源类型，未知时为空")
    resource_name = serializers.CharField(allow_null=True, allow_blank=True, help_text="资源名称，未知时为空")
    item = serializers.CharField(allow_null=True, allow_blank=True, help_text="监控指标，未提供时为空")


class Alert(Resource):
    alert_id = serializers.CharField(help_text="业务告警 ID")
    content = serializers.CharField(allow_blank=True, help_text="告警正文")
    operator = serializers.ListField(help_text="当前处理人列表")
    owners = serializers.ListField(help_text="关联事件的责任人并集")
    rule_id = serializers.CharField(allow_null=True, allow_blank=True, help_text="告警中心策略 ID，未知时为空。上游规则见关联事件的 source_rule_id")
    fingerprint = serializers.CharField(help_text="告警聚合指纹")
    dimensions = serializers.DictField(help_text="聚合维度名及对应取值")
    first_event_time = serializers.CharField(allow_null=True, allow_blank=True, help_text="首次事件时间，用户时区，未知时为空")
    last_event_time = serializers.CharField(allow_null=True, allow_blank=True, help_text="末次事件时间，用户时区，未知时为空")
    closed_at = serializers.CharField(allow_null=True, allow_blank=True, help_text="关闭时间，用户时区，未关闭时为空")
    created_at = serializers.CharField(help_text="创建时间，用户时区，格式 YYYY-MM-DD HH:mm:ss")
    updated_at = serializers.CharField(help_text="更新时间，用户时区，格式 YYYY-MM-DD HH:mm:ss")
    event_count = serializers.IntegerField(help_text="关联事件数量")
    duration = serializers.CharField(help_text="持续时长的展示文本，无法计算时为 --")


class AlertNotificationCounts(serializers.Serializer):
    total = serializers.IntegerField(help_text="告警生命周期内的通知记录数。")
    success = serializers.IntegerField(help_text="投递成功的记录数，不代表用户已读。")
    partial_success = serializers.IntegerField(help_text="部分成功的记录数。")
    failed = serializers.IntegerField(help_text="投递失败的记录数。")


class AlertDetail(Alert):
    published_examples = (
        {
            "title": "CPU 使用率过高",
            "level": "1",
            "status": "pending",
            "source_name": "monitor",
            "resource_id": "host-1",
            "resource_type": "host",
            "resource_name": "web-01",
            "item": "cpu",
            "alert_id": "ALERT-1001",
            "content": "超过 90%",
            "operator": [],
            "owners": [],
            "rule_id": None,
            "fingerprint": "cpu-host-1",
            "dimensions": {},
            "first_event_time": "2026-01-01 08:00:00",
            "last_event_time": "2026-01-01 08:00:00",
            "closed_at": None,
            "created_at": "2026-01-01 08:00:00",
            "updated_at": "2026-01-01 08:00:00",
            "event_count": 1,
            "duration": "0s",
            "labels": {},
            "enrichment": {},
            "notification_records": None,
        },
    )

    notification_records = AlertNotificationCounts(allow_null=True, help_text="通知投递回执统计。null 表示无记录，无法判断实际投递情况。")
    labels = serializers.DictField(help_text="标签名和标签值")
    enrichment = serializers.DictField(help_text="按来源命名空间组织的补充信息")


class Event(Resource):
    event_id = serializers.CharField(help_text="业务事件 ID")
    description = serializers.CharField(allow_blank=True, help_text="事件描述")
    action = serializers.CharField(help_text="事件动作")
    source = serializers.IntegerField(allow_null=True, help_text="来源记录 ID，未知时为空")
    source_rule_id = serializers.CharField(allow_null=True, allow_blank=True, help_text="来源系统上报的规则标识，内置监控上报策略 ID，缺失时为空")
    value = serializers.FloatField(allow_null=True, help_text="指标值，单位随指标，未采集时为空")
    start_time = serializers.CharField(help_text="开始时间，用户时区，精确到秒")
    end_time = serializers.CharField(allow_null=True, allow_blank=True, help_text="结束时间，用户时区，未结束时为空")
    received_at = serializers.CharField(help_text="平台接收时间，用户时区，精确到秒")


class AlertPage(PageResponseSerializer):
    published_examples = (
        {
            "count": 1,
            "items": [
                {
                    "title": "CPU 使用率过高",
                    "level": "1",
                    "status": "pending",
                    "source_name": "monitor",
                    "resource_id": "host-1",
                    "resource_type": "host",
                    "resource_name": "web-01",
                    "item": "cpu",
                    "alert_id": "ALERT-1001",
                    "content": "超过 90%",
                    "operator": [],
                    "owners": [],
                    "rule_id": None,
                    "fingerprint": "cpu-host-1",
                    "dimensions": {},
                    "first_event_time": "2026-01-01 08:00:00",
                    "last_event_time": "2026-01-01 08:00:00",
                    "closed_at": None,
                    "created_at": "2026-01-01 08:00:00",
                    "updated_at": "2026-01-01 08:00:00",
                    "event_count": 1,
                    "duration": "0s",
                }
            ],
            "page": 1,
            "page_size": 20,
        },
    )

    items = Alert(many=True, help_text="本页有权查看的告警")


class EventPage(PageResponseSerializer):
    published_examples = (
        {
            "count": 1,
            "items": [
                {
                    "title": "CPU 使用率过高",
                    "level": "1",
                    "status": "pending",
                    "source_name": "monitor",
                    "resource_id": "host-1",
                    "resource_type": "host",
                    "resource_name": "web-01",
                    "item": "cpu",
                    "event_id": "EVENT-1",
                    "source_rule_id": "42",
                    "description": "超过 90%",
                    "action": "created",
                    "source": 1,
                    "value": 93,
                    "start_time": "2026-01-01 08:00:00",
                    "end_time": None,
                    "received_at": "2026-01-01 08:00:00",
                }
            ],
            "page": 1,
            "page_size": 20,
        },
    )

    items = Event(many=True, help_text="关联事件，按接收时间倒序")


class Operation(serializers.Serializer):
    published_examples = ({"alert_id": "ALERT-1001", "status": "processing", "updated_at": "2026-01-01 08:00:00"},)

    alert_id = serializers.CharField(help_text="已操作的告警 ID")
    status = serializers.CharField(help_text="操作后的告警状态")
    updated_at = serializers.CharField(help_text="更新时刻，格式 YYYY-MM-DD HH:mm:ss，本地时区")


class Assigned(Operation):
    published_examples = ({"alert_id": "ALERT-1001", "status": "processing", "updated_at": "2026-01-01 08:00:00", "operator": ["operator"]},)

    operator = serializers.ListField(help_text="分派后的处理人")


class Reassigned(Operation):
    published_examples = (
        {
            "alert_id": "ALERT-1001",
            "status": "processing",
            "updated_at": "2026-01-01 08:00:00",
            "old_operator": ["oncall"],
            "new_operator": ["operator"],
        },
    )

    old_operator = serializers.ListField(help_text="转派前的处理人")
    new_operator = serializers.ListField(help_text="转派后的处理人")


class Closed(Operation):
    published_examples = ({"alert_id": "ALERT-1001", "status": "closed", "updated_at": "2026-01-01 08:00:00", "close_reason": "已恢复"},)

    close_reason = serializers.CharField(allow_blank=True, help_text="关闭原因")


class Failure(serializers.Serializer):
    alert_id = serializers.CharField(help_text="未完成操作的告警 ID")
    code = serializers.CharField(help_text="该告警的业务错误码")
    message = serializers.CharField(help_text="该告警的失败原因")


class BatchResult(serializers.Serializer):
    published_examples = ({"succeeded": ["ALERT-1001"], "failed": []},)

    succeeded = serializers.ListField(child=serializers.CharField(), help_text="操作成功的告警 ID")
    failed = Failure(many=True, help_text="逐项失败明细，全部成功时为空数组")


class Shield(serializers.Serializer):
    published_examples = ({"name": "例行维护", "match_type": "all", "match_rules": [], "suppression_time": {}, "is_active": False},)

    name = serializers.CharField(help_text="屏蔽策略名称")
    match_type = serializers.CharField(help_text="all 为全部，filter 为条件匹配")
    match_rules = serializers.ListField(help_text="匹配条件组，按字段、比较方式和匹配值筛选")
    suppression_time = serializers.DictField(help_text="屏蔽生效时间配置")
    is_active = serializers.BooleanField(help_text="策略是否启用")
