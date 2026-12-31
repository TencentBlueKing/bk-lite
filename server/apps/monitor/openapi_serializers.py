"""monitor 对外暴露专用 serializer（schema 即契约，字段只增不删不改名）。"""

from rest_framework import serializers

from apps.core.openapi.serializers import OpenAPIDateTimeField, OpenAPIRequestSerializer, PaginatedRequestSerializer


class MonitorPageQuerySerializer(PaginatedRequestSerializer):
    published_examples = ({"keyword": "host", "page": 1, "page_size": 20},)
    page = serializers.IntegerField(required=False, default=1, min_value=1, help_text="页码，从 1 开始。")
    page_size = serializers.IntegerField(required=False, default=20, min_value=1, help_text="每页记录数，默认 20 条，超过 500 条时按 500 条返回。")
    keyword = serializers.CharField(required=False, default="", allow_blank=True, max_length=128, help_text="名称关键字，留空不筛选。")


class MonitorObjectQuerySerializer(MonitorPageQuerySerializer):
    """监控对象目录。组织身份只允许由网关注入。"""


class MonitorInstanceQuerySerializer(MonitorPageQuerySerializer):
    """监控实例列表。组织身份只允许由网关注入。"""

    published_examples = ({"monitor_object_id": 3, "keyword": "web", "page": 1, "page_size": 20},)
    monitor_object_id = serializers.IntegerField(required=False, min_value=1, help_text="监控对象 ID，取自监控对象目录。")


class MonitorPolicyQuerySerializer(MonitorPageQuerySerializer):
    """监控策略列表。组织身份只允许由网关注入。"""

    published_examples = ({"monitor_object_id": 3, "keyword": "CPU", "page": 1, "page_size": 20},)
    monitor_object_id = serializers.IntegerField(required=False, min_value=1, help_text="监控对象 ID，取自监控对象目录。")


class MonitorMetricQuerySerializer(MonitorPageQuerySerializer):
    """监控指标目录。组织身份只允许由网关注入。"""

    published_examples = ({"monitor_object_id": 3, "keyword": "cpu", "page": 1, "page_size": 20},)
    monitor_object_id = serializers.IntegerField(min_value=1, help_text="监控对象 ID，取自监控对象目录。")


class MonitorMetricValueQuerySerializer(OpenAPIRequestSerializer):
    """按指标定义查询实例当前值。不接受原始查询语句。"""

    published_examples = ({"metric_id": 12, "instance_id": "node-a"},)
    instance_id = serializers.CharField(max_length=200, help_text="监控实例 ID。")
    metric_id = serializers.IntegerField(min_value=1, help_text="监控指标 ID，取自指标目录。")


class MonitorMetricRangeQuerySerializer(OpenAPIRequestSerializer):
    """按指标定义查询实例曲线。时间窗最长 6 小时。单个实例和实例列表不能同时出现。"""

    pagination = "window"
    published_examples = (
        {"metric_id": 12, "instance_id": "node-a", "start": "2026-01-01T00:00:00Z", "end": "2026-01-01T01:00:00Z"},
        {"metric_id": 12, "instance_ids": ["node-a", "node-b"], "start": "2026-01-01T00:00:00Z", "end": "2026-01-01T01:00:00Z"},
    )
    metric_id = serializers.IntegerField(min_value=1, help_text="实例所属监控对象的指标 ID。")
    instance_id = serializers.CharField(required=False, allow_blank=True, max_length=200, help_text="单个实例 ID，与 instance_ids 二选一。")
    instance_ids = serializers.ListField(
        child=serializers.CharField(max_length=200, help_text="待查询的实例 ID。"),
        required=False,
        max_length=5,
        help_text="批量查询的实例 ID，逗号分隔，最多 5 个，与 instance_id 二选一。",
    )
    start = OpenAPIDateTimeField(help_text="起始时刻，ISO 8601。未指定时区时按北京时间解释。")
    end = OpenAPIDateTimeField(help_text="结束时刻，ISO 8601。晚于 start 且跨度不超过 6 小时。")
    step = serializers.CharField(required=False, default="5m", max_length=16, help_text="采样间隔，正整数秒或带单位的时长，例如 5m。")

    def validate(self, attrs):
        one = str(attrs.get("instance_id") or "").strip()
        many = [str(item).strip() for item in (attrs.get("instance_ids") or []) if str(item).strip()]
        if one and many:
            raise serializers.ValidationError("instance_id 和 instance_ids 不能同时出现")
        if not one and not many:
            raise serializers.ValidationError("instance_id 或 instance_ids 至少提供一个")
        if one:
            attrs["instance_id"] = one
            attrs.pop("instance_ids", None)
        else:
            attrs.pop("instance_id", None)
            attrs["instance_ids"] = many
        return attrs


class MonitorMetricNameQuerySerializer(OpenAPIRequestSerializer):
    """按实例名和指标名查询当前值。不接受主键，不接受原始查询语句。"""

    published_examples = ({"instance_name": "web-01", "metric_name": "cpu_usage", "object_name": "host"},)
    instance_name = serializers.CharField(max_length=200, help_text="实例名称，精确匹配。")
    metric_name = serializers.CharField(max_length=100, help_text="指标名称，精确匹配。")
    object_name = serializers.CharField(required=False, default="", allow_blank=True, max_length=100, help_text="监控对象名称，留空时不限定对象。")


class MonitorMetricNameRangeQuerySerializer(MonitorMetricNameQuerySerializer):
    """按实例名和指标名查询曲线。时间窗最长 6 小时。"""

    published_examples = ({"instance_name": "web-01", "metric_name": "cpu_usage", "start": "2026-01-01T00:00:00Z", "end": "2026-01-01T01:00:00Z"},)
    start = serializers.DateTimeField(help_text="起始时刻，ISO 8601，建议提供时区偏移。")
    end = serializers.DateTimeField(help_text="结束时刻，ISO 8601。晚于 start 且跨度不超过 6 小时。")
    step = serializers.CharField(required=False, default="5m", max_length=16, help_text="采样间隔，正整数秒或带单位的时长，例如 5m。")


class MonitorPluginQuerySerializer(MonitorPageQuerySerializer):
    """集成接入列表里，某个监控对象下可选的插件。"""

    published_examples = ({"monitor_object_id": 3, "page": 1, "page_size": 20},)
    monitor_object_id = serializers.IntegerField(min_value=1, help_text="监控对象 ID，取自监控对象目录。")


class MonitorPluginFormQuerySerializer(OpenAPIRequestSerializer):
    """接入配置页要填写的采集参数，来自插件表单，不含查询语句。"""

    published_examples = ({"plugin_id": 7},)
    plugin_id = serializers.IntegerField(min_value=1, help_text="采集插件 ID，取自监控对象的插件列表。")


class MonitorPolicyGroupQuerySerializer(MonitorPageQuerySerializer):
    """接入配置页的策略组下拉框。只查询，不创建默认组。"""

    published_examples = ({"monitor_object_id": 3, "plugin_id": 7, "page": 1, "page_size": 20},)
    monitor_object_id = serializers.IntegerField(min_value=1, help_text="监控对象 ID，取自监控对象目录。")
    plugin_id = serializers.IntegerField(required=False, min_value=1, help_text="采集插件 ID，取自监控对象的插件列表。")


class MonitorPolicyGroupChoiceSerializer(OpenAPIRequestSerializer):
    """保存接入时是否加入策略组。"""

    join = serializers.BooleanField(help_text="是否在接入时加入策略组。")
    group_id = serializers.IntegerField(required=False, min_value=1, help_text="策略组 ID。")


class MonitorIntegrationCreateSerializer(OpenAPIRequestSerializer):
    """主机、SNMP、脚本接入配置页的保存动作。组织由令牌决定。"""

    published_examples = (
        {
            "monitor_object_id": 3,
            "monitor_plugin_id": 7,
            "instances": [{"instance_name": "web-01", "node_ids": ["node-a"]}],
            "policy_group": {"join": False},
        },
    )
    monitor_object_id = serializers.IntegerField(min_value=1, help_text="监控对象 ID，取自监控对象目录。")
    monitor_plugin_id = serializers.IntegerField(min_value=1, help_text="接入所用的采集插件 ID。")
    instances = serializers.ListField(child=serializers.DictField(), allow_empty=False, help_text="非空实例列表，每项按插件表单填写实例属性和关联节点 node_ids。")
    configs = serializers.ListField(child=serializers.DictField(), required=False, default=list, help_text="插件采集参数列表，每项按插件表单配置。")
    policy_group = MonitorPolicyGroupChoiceSerializer(required=False, help_text="新接入实例的策略组选择。")
    credential = serializers.DictField(required=False, help_text="插件所需凭据配置，按采集方式填写，禁止记录明文。")
    organization_id = serializers.IntegerField(required=False, min_value=1, help_text="授权范围内的组织 ID，默认使用当前组织。")


class MonitorIntegrationDeleteSerializer(OpenAPIRequestSerializer):
    """删除本组织的监控接入实例。instance_ids 取实例列表返回的 id。"""

    published_examples = ({"instance_ids": ["node-a"]},)
    instance_ids = serializers.ListField(
        child=serializers.CharField(max_length=200),
        allow_empty=False,
        help_text="要删除的本组织监控实例 ID 列表，1 至 500 个。",
        max_length=500,
    )


class MonitorClusterCollectorCreateSerializer(OpenAPIRequestSerializer):
    """Kubernetes 或 K3s 采集器接入向导里创建实例。collector_type 取 kubernetes 或 k3s。"""

    published_examples = ({"collector_type": "kubernetes", "monitor_object_id": 8, "instance_id": "cluster-a", "name": "开发集群", "interval": 60},)
    collector_type = serializers.ChoiceField(choices=("kubernetes", "k3s"), help_text="集群类型，kubernetes 或 k3s。")
    monitor_object_id = serializers.IntegerField(min_value=1, help_text="监控对象 ID，取自监控对象目录。")
    name = serializers.CharField(max_length=200, help_text="新接入集群的显示名称。")
    instance_id = serializers.CharField(max_length=200, help_text="监控实例 ID。")
    interval = serializers.IntegerField(required=False, min_value=1, help_text="采集间隔，单位秒。")


class K8sDaemonSetTolerationSerializer(OpenAPIRequestSerializer):
    """DaemonSet 容忍项。只声明 key、effect、value；服务层继续做 Kubernetes 名称校验。"""

    key = serializers.CharField(help_text="节点污点的键。")
    effect = serializers.ChoiceField(choices=("NoSchedule", "NoExecute"), help_text="容忍的节点污点效果，NoSchedule 或 NoExecute。")
    value = serializers.CharField(required=False, allow_blank=True, help_text="节点污点值，留空时按键匹配。")


class MonitorClusterInstallCommandSerializer(OpenAPIRequestSerializer):
    """生成复制到集群执行的安装命令。collector_type=k3s 时同时返回卸载命令。"""

    published_examples = (
        {
            "collector_type": "kubernetes",
            "instance_id": "('cluster-a',)",
            "cloud_region_id": 1,
            "tolerations": [{"key": "dedicated", "effect": "NoSchedule", "value": "monitor"}],
        },
    )
    collector_type = serializers.ChoiceField(choices=("kubernetes", "k3s"), help_text="集群类型，kubernetes 或 k3s。")
    instance_id = serializers.CharField(max_length=200, help_text="监控实例 ID。")
    cloud_region_id = serializers.IntegerField(min_value=1, help_text="目标云区域 ID。")
    image_registry_prefix = serializers.CharField(required=False, allow_blank=True, max_length=200, help_text="Kubernetes 采集镜像的仓库前缀，K3s 不支持。")
    tolerations = serializers.ListField(
        child=K8sDaemonSetTolerationSerializer(), required=False, max_length=16, help_text="Kubernetes 采集 DaemonSet 的容忍项，最多 16 条，K3s 不支持。"
    )

    def validate(self, attrs):
        if attrs["collector_type"] == "k3s" and ("image_registry_prefix" in self.initial_data or "tolerations" in self.initial_data):
            raise serializers.ValidationError("k3s 不接受镜像仓库前缀或容忍度")
        return attrs


class MonitorStandalonePolicyCreateSerializer(OpenAPIRequestSerializer):
    """按主机和已有指标创建单告警策略。不接受查询语句。"""

    published_examples = ({"name": "主机 CPU 使用率告警", "host": "web-01", "metric_name": "CPU使用率", "threshold": 80},)
    name = serializers.CharField(max_length=100, help_text="新建的单策略名称。")
    host = serializers.CharField(max_length=128, help_text="目标主机名称或 IP。")
    metric_name = serializers.CharField(required=False, default="CPU使用率", max_length=100, help_text="指标名称，精确匹配。")
    threshold = serializers.FloatField(help_text="触发告警的阈值，单位与指标一致。")
    organization_id = serializers.IntegerField(required=False, min_value=1, help_text="授权范围内的组织 ID，默认使用当前组织。")


class MonitorStandalonePolicyListSerializer(OpenAPIRequestSerializer):
    """单策略列表。组内规则不在这里。page_size 上限与 NATS 一致。"""

    published_examples = ({"monitor_object_id": 3, "instance_id": "node-a", "page": 1, "page_size": 20},)
    page = serializers.IntegerField(required=False, default=1, min_value=1, help_text="页码，从 1 开始。")
    page_size = serializers.IntegerField(required=False, default=20, min_value=1, max_value=50, help_text="每页记录数，默认 20 条，最多 50 条。")
    name = serializers.CharField(required=False, default="", allow_blank=True, max_length=100, help_text="按名称模糊筛选，留空不筛选。")
    monitor_object_id = serializers.IntegerField(required=False, min_value=1, help_text="监控对象 ID，取自监控对象目录。")
    instance_id = serializers.CharField(required=False, default="", allow_blank=True, max_length=200, help_text="监控实例 ID。")
    organization_id = serializers.IntegerField(required=False, min_value=1, help_text="授权范围内的组织 ID，默认使用当前组织。")


class MonitorStandalonePolicyGetSerializer(OpenAPIRequestSerializer):
    """按 policy_id 读取单策略告警条件。"""

    published_examples = ({"policy_id": 42},)
    policy_id = serializers.IntegerField(min_value=1, help_text="单策略 ID，同名时使用 ID 区分。")
    organization_id = serializers.IntegerField(required=False, min_value=1, help_text="授权范围内的组织 ID，默认使用当前组织。")


class MonitorPolicySearchSerializer(PaginatedRequestSerializer):
    """按精确名称查询策略。同名可返回多条，写操作必须用返回的 id。"""

    published_examples = ({"name": "主机 CPU 使用率告警", "page": 1, "page_size": 20},)
    page = serializers.IntegerField(required=False, min_value=1, help_text="按唯一策略 ID 升序，页码从 1 开始。")
    page_size = serializers.IntegerField(required=False, min_value=1, help_text="默认每页 20 条，上限 500 条。分页参数均省略时兼容旧请求，返回前 200 条。")
    name = serializers.CharField(max_length=100, help_text="策略名称，精确匹配。同名结果需通过策略 ID 区分。")
    organization_id = serializers.IntegerField(required=False, min_value=1, help_text="授权范围内的组织 ID，默认使用当前组织。")


class MonitorPolicyAdminConditionMetricsSerializer(PaginatedRequestSerializer):
    published_examples = ({"monitor_object_id": 3, "page": 1, "page_size": 20},)
    monitor_object_id = serializers.IntegerField(min_value=1, help_text="要编写告警条件的监控对象 ID。")
    page = serializers.IntegerField(required=False, min_value=1, help_text="页码，从 1 开始，按指标 ID 升序。")
    page_size = serializers.IntegerField(required=False, min_value=1, help_text="每页默认 20 条，超过 500 时按 500 返回。两个分页参数都省略时兼容旧请求，返回前 500 条。")


class MonitorConditionMetricQuerySerializer(MonitorPolicyAdminConditionMetricsSerializer):
    """编写告警条件时可选的已有指标，不含查询语句。"""

    organization_id = serializers.IntegerField(required=False, min_value=1, help_text="授权范围内的组织 ID，默认使用当前组织。")


class MonitorPolicyChangePreviewSerializer(OpenAPIRequestSerializer):
    """预览单策略变更。payload 与对应 NATS 动作一致。"""

    published_examples = (
        {
            "payload": {
                "name": "主机 CPU 使用率告警",
                "monitor_object_id": 3,
                "query_condition": {"type": "metric", "metric_id": 12, "filter": []},
                "threshold": [{"level": "critical", "method": ">", "value": 80}],
                "algorithm": "avg_over_time",
                "schedule": {"type": "min", "value": 5},
                "period": {"type": "min", "value": 5},
                "source": {"type": "instance", "values": ["node-a"]},
                "metric_unit": "percent",
                "calculation_unit": "percent",
                "threshold_unit": "percent",
            }
        },
    )
    payload = serializers.DictField(help_text="变更参数，按动作提供目标 ID 和配置。提交时须与预览内容一致。")
    organization_id = serializers.IntegerField(required=False, min_value=1, help_text="授权范围内的组织 ID，默认使用当前组织。")


class MonitorPolicyChangeApplySerializer(MonitorPolicyChangePreviewSerializer):
    """用预览返回的 confirm_token 落库。payload 必须与预览时一致。"""

    published_examples = ({**MonitorPolicyChangePreviewSerializer.published_examples[0], "confirm_token": "<confirm_token>"},)
    confirm_token = serializers.CharField(max_length=200, help_text="预览时获得的一次性确认令牌，须与原动作和参数一并提交。")


class MonitorPolicyUpdatePreviewSerializer(MonitorPolicyChangePreviewSerializer):
    published_examples = ({"payload": {"policy_id": 42, "enable": False}},)


class MonitorPolicyUpdateApplySerializer(MonitorPolicyChangeApplySerializer):
    published_examples = ({**MonitorPolicyUpdatePreviewSerializer.published_examples[0], "confirm_token": "<confirm_token>"},)


class MonitorPolicyDeletePreviewSerializer(MonitorPolicyChangePreviewSerializer):
    published_examples = ({"payload": {"policy_id": 42}},)


class MonitorPolicyDeleteApplySerializer(MonitorPolicyChangeApplySerializer):
    published_examples = ({**MonitorPolicyDeletePreviewSerializer.published_examples[0], "confirm_token": "<confirm_token>"},)


class MonitorClusterStatusQuerySerializer(OpenAPIRequestSerializer):
    """检查 Kubernetes 或 K3s 采集是否已经上报。kubernetes 要带监控对象，k3s 不带。"""

    published_examples = ({"collector_type": "kubernetes", "instance_id": "('cluster-a',)", "monitor_object_id": 8},)
    collector_type = serializers.ChoiceField(choices=("kubernetes", "k3s"), help_text="集群类型，kubernetes 或 k3s。")
    instance_id = serializers.CharField(max_length=200, help_text="监控实例 ID。")
    monitor_object_id = serializers.IntegerField(required=False, min_value=1, help_text="监控对象 ID，kubernetes 必填，k3s 禁止传入。")

    def validate(self, attrs):
        if attrs["collector_type"] == "kubernetes" and not attrs.get("monitor_object_id"):
            raise serializers.ValidationError({"monitor_object_id": ["kubernetes 状态查询必须提供监控对象"]})
        if attrs["collector_type"] == "k3s" and "monitor_object_id" in self.initial_data:
            raise serializers.ValidationError({"monitor_object_id": ["k3s 状态查询不使用监控对象"]})
        return attrs


class MonitorHostSnapshotQuerySerializer(OpenAPIRequestSerializer):
    published_examples = ({"instance_ids": ["node-a", "node-b"]},)
    pagination = "summary"
    scope = serializers.CharField(required=False, allow_blank=True, max_length=32, help_text="all_authorized 统计全部授权主机并忽略 instance_ids，否则只统计选中的实例。")
    instance_ids = serializers.ListField(child=serializers.CharField(max_length=200), required=False, help_text="待查询的监控实例标识列表，逗号分隔。")
    start = OpenAPIDateTimeField(required=False, help_text="时间窗起点，ISO 8601，与 end 同时提供。无时区按北京时间解释。")
    end = OpenAPIDateTimeField(required=False, help_text="时间窗终点，ISO 8601，与 start 同时提供。无时区按北京时间解释。")

    def validate(self, attrs):
        if ("start" in attrs) != ("end" in attrs):
            raise serializers.ValidationError("start 和 end 必须同时提供")
        return attrs


class MonitorHostTopQuerySerializer(OpenAPIRequestSerializer):
    published_examples = (
        {
            "metric_type": "cpu",
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-01T01:00:00Z",
            "aggregation": "avg",
            "limit": 10,
        },
    )
    pagination = "summary"
    metric_type = serializers.CharField(max_length=64, help_text="用于排名的资源指标，例如 cpu、memory 或 disk。")
    start = OpenAPIDateTimeField(help_text="时间窗起点，ISO 8601，与 end 同时提供。无时区按北京时间解释。")
    end = OpenAPIDateTimeField(help_text="时间窗终点，ISO 8601，与 start 同时提供。无时区按北京时间解释。")
    aggregation = serializers.CharField(required=False, allow_blank=True, max_length=16, help_text="窗口聚合方式，max 为峰值（默认），avg 为均值。")
    limit = serializers.IntegerField(required=False, min_value=1, max_value=100, help_text="返回前 N 名，默认 10，最多 100。")


class MonitorInstanceMetricsQuerySerializer(PaginatedRequestSerializer):
    published_examples = ({"monitor_obj_id": 3, "instance_id": "node-a", "page": 1, "page_size": 20},)
    monitor_obj_id = serializers.IntegerField(min_value=1, help_text="监控对象 ID，取自监控对象目录。")
    instance_id = serializers.CharField(max_length=200, help_text="监控实例 ID。")
    only_with_data = serializers.BooleanField(required=False, default=False, help_text="仅保留本页回看窗口内有采样的指标，默认关闭，不改变候选总数。")
    lookback = serializers.CharField(required=False, default="1h", max_length=16, help_text="检查是否有采样的回看时长，默认 1h。")


class MonitorPolicyAlertQuerySerializer(PaginatedRequestSerializer):
    published_examples = ({"monitor_obj_id": 3, "order": "severity", "level": ["warning", "critical"], "page": 1, "page_size": 20},)
    page_size = serializers.IntegerField(
        required=False,
        default=20,
        help_text="每页默认 20 条，上限 500。活动告警不传分页参数时兼容旧请求，按 limit 返回，默认 10 条。",
    )
    monitor_obj_id = serializers.IntegerField(required=False, min_value=1, help_text="监控对象 ID，取自监控对象目录。")
    instance_ids = serializers.ListField(child=serializers.CharField(max_length=200), required=False, help_text="待查询的监控实例标识列表，逗号分隔。")
    level = serializers.ListField(child=serializers.CharField(max_length=32), required=False, help_text="告警级别列表，逗号分隔，例如 critical,error。")
    alert_type = serializers.ListField(child=serializers.CharField(max_length=64), required=False, help_text="告警类型列表，逗号分隔。")
    order = serializers.CharField(required=False, allow_blank=True, max_length=32, help_text="活动告警排序方式，latest 按最新时间（默认），severity 按严重度。时间段查询忽略此项。")
    limit = serializers.IntegerField(required=False, min_value=1, max_value=500, help_text="活动告警的旧版返回上限，最大 100，与 page_size 同传时取较小值。时间段查询忽略此项。")

    def validate(self, attrs):
        if "start" not in attrs and "page" not in self.initial_data and "page_size" not in self.initial_data:
            attrs["page_size"] = attrs.get("limit", 10)
        return attrs


class MonitorPolicyAlertSegmentQuerySerializer(MonitorPolicyAlertQuerySerializer):
    published_examples = (
        {
            "monitor_obj_id": 3,
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-01T01:00:00Z",
            "page": 1,
            "page_size": 20,
        },
    )
    scope = serializers.ChoiceField(choices=["all_authorized"], required=False, help_text="all_authorized 跨全部授权对象查询。指定 monitor_obj_id 时仅查该类型。")
    start = OpenAPIDateTimeField(help_text="时间窗起点，ISO 8601，与 end 同时提供。无时区按北京时间解释。")
    end = OpenAPIDateTimeField(help_text="时间窗终点，ISO 8601，与 start 同时提供。无时区按北京时间解释。")
    instance_id = serializers.CharField(required=False, allow_blank=True, max_length=200, help_text="监控实例 ID。")
    status = serializers.ListField(child=serializers.CharField(max_length=32), required=False, help_text="告警状态列表，逗号分隔，例如 new。")

    def validate(self, attrs):
        if "monitor_obj_id" not in attrs and "scope" not in attrs:
            raise serializers.ValidationError({"monitor_obj_id": "请选择监控对象或指定 scope=all_authorized。"})
        return super().validate(attrs)


POLICY_CHANGE_ACTIONS = (
    "create_standalone",
    "update_standalone",
    "delete_standalone",
    "create_group",
    "create_group_rule",
    "update_group_rule",
    "update_group_detection",
    "update_group_notice",
    "update_group_enable",
    "join_group",
    "leave_group",
    "delete_group",
)


class MonitorPolicyAdminPageSerializer(OpenAPIRequestSerializer):
    """策略管理列表。每页最多 50 条，与 NATS 上限一致。"""

    page = serializers.IntegerField(required=False, default=1, min_value=1, help_text="页码，从 1 开始。")
    page_size = serializers.IntegerField(required=False, default=20, min_value=1, max_value=50, help_text="每页记录数，默认 20 条，最多 50 条。")
    name = serializers.CharField(required=False, allow_blank=True, max_length=100, help_text="按名称模糊筛选，留空不筛选。")


class MonitorPolicyAdminGroupListSerializer(MonitorPolicyAdminPageSerializer):
    """当前组织可见的策略组。不要求 monitor_object_id。"""

    published_examples = ({"monitor_object_id": 3, "page": 1, "page_size": 20},)
    monitor_object_id = serializers.IntegerField(required=False, min_value=1, help_text="监控对象 ID，取自监控对象目录。")


class MonitorPolicyAdminGroupQuerySerializer(OpenAPIRequestSerializer):
    published_examples = ({"group_id": 9},)
    group_id = serializers.IntegerField(min_value=1, help_text="策略组 ID。")


class MonitorPolicyAdminStandaloneListSerializer(MonitorPolicyAdminPageSerializer):
    """单策略列表。组内规则不在这里。"""

    published_examples = ({"monitor_object_id": 3, "instance_id": "node-a", "page": 1, "page_size": 20},)
    monitor_object_id = serializers.IntegerField(required=False, min_value=1, help_text="监控对象 ID，取自监控对象目录。")
    instance_id = serializers.CharField(required=False, allow_blank=True, max_length=200, help_text="监控实例 ID。")


class MonitorPolicyAdminStandaloneQuerySerializer(OpenAPIRequestSerializer):
    published_examples = ({"policy_id": 42},)
    policy_id = serializers.IntegerField(min_value=1, help_text="单策略 ID，同名时使用 ID 区分。")


class MonitorPolicyAdminInstanceQuerySerializer(OpenAPIRequestSerializer):
    published_examples = ({"instance_id": "node-a"},)
    instance_id = serializers.CharField(max_length=200, help_text="监控实例 ID。原样传入 monitor/instances 返回的 data.items[].id，保留全部符号，勿传 name。")


class MonitorPolicyAdminPreviewSerializer(OpenAPIRequestSerializer):
    """预览一次策略修改。action 与 payload 组成 PolicyChange。"""

    published_examples = ({"action": "update_standalone", "payload": {"policy_id": 42, "enable": False}},)
    action = serializers.ChoiceField(choices=POLICY_CHANGE_ACTIONS, help_text="策略变更动作，提交时须与预览一致。")
    payload = serializers.DictField(help_text="变更参数，按动作提供目标 ID 和配置。提交时须与预览内容一致。")


class MonitorPolicyAdminApplySerializer(MonitorPolicyAdminPreviewSerializer):
    """保存预览过的策略修改。网关调用方必须带 confirm_token。"""

    published_examples = ({**MonitorPolicyAdminPreviewSerializer.published_examples[0], "confirm_token": "<confirm_token>"},)
    confirm_token = serializers.CharField(max_length=512, help_text="预览时获得的一次性确认令牌，须与原动作和参数一并提交。")
