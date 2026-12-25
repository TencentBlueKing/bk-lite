"""监控策略、规则与变更预览的公开返回字段。"""

from rest_framework import serializers

from apps.core.openapi.serializers import PageResponseSerializer
from apps.monitor.openapi_responses import NamedRecord


class Condition(serializers.Serializer):
    alert_name = serializers.CharField(allow_blank=True, help_text="告警名称模板。")
    collect_type = serializers.CharField(allow_blank=True, help_text="监控数据采集类型。")
    query_condition = serializers.DictField(help_text="指标查询条件，按 type 区分条件类型。")
    period = serializers.DictField(help_text="每次检测覆盖的数据周期，含时间值和单位。")
    group_algorithm = serializers.CharField(allow_blank=True, help_text="分组聚合算法。")
    algorithm = serializers.CharField(allow_blank=True, help_text="周期内的聚合算法。")
    group_by = serializers.ListField(help_text="参与分组的维度。")
    threshold = serializers.ListField(help_text="各告警级别的比较方式和触发阈值。")
    trigger_count = serializers.IntegerField(help_text="触发告警需连续满足阈值的周期数。")
    recovery_condition = serializers.IntegerField(help_text="恢复告警需连续满足恢复条件的周期数。")
    recovery_threshold = serializers.DictField(help_text="独立恢复阈值设置，为空时使用默认恢复条件。")
    metric_unit = serializers.CharField(allow_blank=True, help_text="指标原始单位。")
    calculation_unit = serializers.CharField(allow_blank=True, help_text="比较和记录结果使用的计算单位。")
    threshold_unit = serializers.CharField(allow_blank=True, help_text="告警阈值单位。")
    compare_mode = serializers.CharField(allow_blank=True, help_text="比较基准，absolute 表示绝对值。")
    compare_value_kind = serializers.CharField(allow_blank=True, help_text="比较值类型。")
    compare_offset_hours = serializers.IntegerField(allow_null=True, help_text="对照偏移小时数，不适用时为 null。")
    compare_offset_days = serializers.IntegerField(allow_null=True, help_text="对照偏移天数，不适用时为 null。")
    compare_baseline_weeks = serializers.IntegerField(allow_null=True, help_text="基线对照周数，不适用时为 null。")
    count_predicate = serializers.DictField(help_text="条件计数使用的内部比较条件。")
    forecast_target = serializers.FloatField(allow_null=True, help_text="容量预测目标值，不适用时为 null。")
    forecast_target_unit = serializers.CharField(allow_blank=True, help_text="容量预测目标值单位。")
    forecast_lookback = serializers.DictField(help_text="计算预测斜率的回看周期。")
    no_data_period = serializers.DictField(help_text="触发无数据告警的持续周期。")
    no_data_level = serializers.CharField(allow_blank=True, help_text="无数据告警级别。")
    no_data_alert_name = serializers.CharField(allow_blank=True, help_text="无数据告警名称。")
    no_data_recovery_period = serializers.DictField(help_text="恢复无数据告警所需的持续采样周期。")
    enable_alerts = serializers.ListField(child=serializers.CharField(), help_text="启用的告警类型。")
    enable = serializers.BooleanField(help_text="策略是否生效。")


class Notice(serializers.Serializer):
    notice = serializers.BooleanField(help_text="是否发送通知。")
    notice_type = serializers.CharField(allow_blank=True, help_text="通知方式。")
    notice_type_ids = serializers.ListField(help_text="通知渠道 ID 列表。")
    notice_users = serializers.ListField(help_text="通知接收人列表。")
    handlers = serializers.ListField(help_text="告警处理人列表。")


class Standalone(NamedRecord):
    kind = serializers.CharField(help_text="策略类型，单策略固定为 standalone。")
    monitor_object_id = serializers.IntegerField(help_text="监控对象 ID。")
    enable = serializers.BooleanField(help_text="策略是否启用。")
    alert_name = serializers.CharField(allow_blank=True, help_text="告警名称模板。")
    organizations = serializers.ListField(child=serializers.IntegerField(), help_text="策略所属组织 ID 列表。")
    read_only = serializers.BooleanField(help_text="当前组织是否只能查看此策略。")


class StandalonePage(PageResponseSerializer):
    published_examples = (
        {
            "count": 1,
            "page": 1,
            "page_size": 20,
            "items": [
                {
                    "kind": "standalone",
                    "id": 42,
                    "name": "主机 CPU 使用率告警",
                    "monitor_object_id": 3,
                    "enable": True,
                    "alert_name": "CPU 使用率过高",
                    "organizations": [1],
                    "read_only": False,
                }
            ],
        },
    )
    items = Standalone(many=True, help_text="符合条件的单策略，不含策略组规则。")
    message = serializers.CharField(required=False, allow_blank=True, help_text="列表查询提示。")


class PolicyConfig(Condition, Notice):
    source = serializers.DictField(help_text="策略覆盖范围，type 为资源类型，values 为对应标识列表。")
    schedule = serializers.DictField(help_text="策略执行频率，含时间值和单位。")


class StandaloneDetail(Standalone, PolicyConfig):
    """带告警条件和通知配置的单策略。"""

    published_examples = (
        {
            **StandalonePage.published_examples[0]["items"][0],
            "source": {"type": "instance", "values": ["node-a"]},
            "schedule": {"type": "min", "value": 5},
            "notice": False,
            "notice_type": "",
            "notice_type_ids": [],
            "notice_users": [],
            "handlers": [],
            "collect_type": "host",
            "query_condition": {"type": "metric", "metric_id": 12, "filter": []},
            "period": {"type": "min", "value": 5},
            "group_algorithm": "avg",
            "algorithm": "avg_over_time",
            "group_by": [],
            "threshold": [{"level": "critical", "method": ">", "value": 80}],
            "trigger_count": 1,
            "recovery_condition": 1,
            "recovery_threshold": {},
            "metric_unit": "percent",
            "calculation_unit": "percent",
            "threshold_unit": "percent",
            "compare_mode": "absolute",
            "compare_value_kind": "",
            "compare_offset_hours": None,
            "compare_offset_days": None,
            "compare_baseline_weeks": None,
            "count_predicate": {},
            "forecast_target": None,
            "forecast_target_unit": "",
            "forecast_lookback": {},
            "no_data_period": {},
            "no_data_level": "",
            "no_data_alert_name": "",
            "no_data_recovery_period": {},
            "enable_alerts": ["alert"],
        },
    )


class SearchItem(NamedRecord, PolicyConfig):
    monitor_object = serializers.IntegerField(help_text="监控对象 ID。")
    organizations = serializers.ListField(child=serializers.IntegerField(), help_text="授权范围内的策略所属组织 ID。")
    created_at = serializers.DateTimeField(help_text="策略创建时间，ISO 8601。")
    updated_at = serializers.DateTimeField(help_text="策略修改时间，ISO 8601。")
    created_by = serializers.CharField(allow_blank=True, help_text="策略创建人。")
    updated_by = serializers.CharField(allow_blank=True, help_text="最近修改人。")
    last_run_time = serializers.DateTimeField(allow_null=True, help_text="最近执行时间，ISO 8601，未执行为 null。")
    last_scan_at = serializers.DateTimeField(allow_null=True, help_text="最近扫描时间，ISO 8601，未扫描为 null。")
    last_scan_result = serializers.CharField(allow_null=True, allow_blank=True, help_text="最近扫描结果，未扫描为 null。")
    last_scan_detail = serializers.DictField(help_text="最近扫描的状态明细。")
    source_template = serializers.IntegerField(allow_null=True, help_text="下发策略所用的模板 ID，无模板为 null。")


class PolicySearch(PageResponseSerializer):
    published_examples = ({"count": 0, "page": 1, "page_size": 20, "items": [], "message": ""},)
    items = SearchItem(many=True, help_text="同名策略，按 ID 升序，后续变更需指定唯一策略 ID。")
    message = serializers.CharField(allow_blank=True, help_text="重名或截断提示。")


class Group(NamedRecord):
    kind = serializers.CharField(help_text="策略类型，策略组固定为 policy_group。")
    monitor_object_id = serializers.IntegerField(help_text="监控对象 ID。")
    monitor_object_name = serializers.CharField(help_text="监控对象名称。")
    organization = serializers.IntegerField(help_text="策略组所属组织 ID。")
    read_only = serializers.BooleanField(help_text="当前组织是否只读。")
    is_default = serializers.BooleanField(help_text="是否为默认策略组。")
    origin = serializers.CharField(help_text="策略组的创建来源。")
    member_count = serializers.IntegerField(help_text="已加入的监控实例数。")
    enable = serializers.BooleanField(help_text="组内是否全部启用，混合状态时为 false。")
    enable_uniform = serializers.BooleanField(help_text="组内各规则的启用状态是否一致。")


class GroupSummary(Group):
    rule_count = serializers.IntegerField(help_text="策略组内规则总数。")


class GroupPage(PageResponseSerializer):
    published_examples = ({"count": 0, "page": 1, "page_size": 20, "items": []},)
    items = GroupSummary(many=True, help_text="授权范围内的策略组，按 ID 降序。")


class GroupRule(NamedRecord, Condition):
    policy_id = serializers.IntegerField(help_text="规则对应的策略 ID。")
    plugin_id = serializers.IntegerField(allow_null=True, help_text="关联的采集插件 ID。")
    plugin_name = serializers.CharField(allow_blank=True, help_text="关联的采集插件名称，未关联时为空。")
    metric_names = serializers.ListField(child=serializers.CharField(), help_text="规则使用的指标名称。")
    schedule = serializers.DictField(help_text="规则执行频率，含时间值和单位。")
    open_alert_count = serializers.IntegerField(help_text="规则尚未恢复的告警数。")


class GroupDetail(Group, Notice):
    published_examples = (
        {
            "id": 9,
            "name": "Web 主机",
            "kind": "policy_group",
            "monitor_object_id": 3,
            "monitor_object_name": "host",
            "organization": 1,
            "read_only": False,
            "is_default": False,
            "origin": "custom",
            "member_count": 1,
            "enable": True,
            "enable_uniform": True,
            "schedule": {},
            "schedule_uniform": True,
            "no_data": {"enabled": False, "period": {}, "level": "", "alert_name": "", "recovery_period": {}},
            "no_data_uniform": True,
            "notice": False,
            "notice_type": "",
            "notice_type_ids": [],
            "notice_users": [],
            "handlers": [],
            "notice_uniform": True,
            "handlers_uniform": True,
            "rules": [],
        },
    )
    schedule = serializers.DictField(help_text="全组统一的检测频率，不一致时为空对象。")
    schedule_uniform = serializers.BooleanField(help_text="各规则的检测频率是否一致。")
    no_data = serializers.DictField(help_text="策略组的无数据告警设置，不一致时回退到空配置。")
    no_data_uniform = serializers.BooleanField(help_text="组内无数据告警配置是否一致。")
    notice_uniform = serializers.BooleanField(help_text="组内通知配置是否一致。")
    handlers_uniform = serializers.BooleanField(help_text="组内告警处理人是否一致。")
    rules = GroupRule(many=True, help_text="策略组下的规则，按 ID 升序。")


class InstancePolicy(serializers.Serializer):
    published_examples = (
        {
            "instance_id": "node-a",
            "name": "web-01",
            "monitor_object_id": 3,
            "read_only": False,
            "state": "member",
            "group_id": 9,
            "group_name": "Web 主机",
            "group_organization": 1,
            "standalone_policies": StandalonePage.published_examples[0]["items"],
        },
    )
    instance_id = serializers.CharField(help_text="监控实例 ID。")
    name = serializers.CharField(help_text="监控实例名称。")
    monitor_object_id = serializers.IntegerField(help_text="监控对象 ID。")
    read_only = serializers.BooleanField(help_text="当前组织是否只能查看实例。")
    state = serializers.CharField(allow_null=True, help_text="实例的入组状态，暂无记录为 null。")
    group_id = serializers.IntegerField(allow_null=True, help_text="所属可见策略组 ID，无可见组为 null。")
    group_name = serializers.CharField(allow_blank=True, help_text="所属可见策略组名称，无可见组为空。")
    group_organization = serializers.IntegerField(allow_null=True, help_text="所属可见策略组的组织 ID，无可见组为 null。")
    standalone_policies = Standalone(many=True, help_text="覆盖此实例的前 50 条单策略，完整列表可按 instance_id 分页查询单策略。")


class Preview(serializers.Serializer):
    published_examples = (
        {
            "action": "update_standalone",
            "summary": "将修改单策略 42 主机 CPU 使用率告警",
            "closes_alerts": False,
            "open_alert_count": 0,
            "confirm_token": "<confirm_token>",
        },
    )
    action = serializers.CharField(help_text="本次预览的策略变更动作。")
    summary = serializers.CharField(help_text="将执行的变更说明。")
    closes_alerts = serializers.BooleanField(help_text="预计是否关闭已有告警。")
    open_alert_count = serializers.IntegerField(help_text="预计影响的未恢复告警数。")
    confirm_token = serializers.CharField(help_text="一次性确认令牌，仅可提交同一身份、动作和参数的变更。")


class PreviewCreate(Preview):
    published_examples = ({**Preview.published_examples[0], "action": "create_standalone", "summary": "将创建单策略 主机 CPU 使用率告警"},)


class PreviewDelete(Preview):
    published_examples = ({**Preview.published_examples[0], "action": "delete_standalone", "summary": "将删除单策略 42 主机 CPU 使用率告警"},)


class Applied(serializers.Serializer):
    published_examples = ({"id": 42, "kind": "standalone"},)
    kind = serializers.CharField(help_text="变更对象类型，standalone 为单策略，policy_group 为策略组。")
    id = serializers.IntegerField(required=False, help_text="变更目标 ID，依动作对应策略、组或规则。")
    policy_id = serializers.IntegerField(required=False, help_text="创建组规则时产生的策略 ID。")
    group_id = serializers.IntegerField(required=False, help_text="所变更规则的策略组 ID。")
    closes_alerts = serializers.BooleanField(required=False, help_text="更改组规则时是否关闭已有告警。")
    count = serializers.IntegerField(required=False, help_text="批量修改组成员时影响的实例数。")
