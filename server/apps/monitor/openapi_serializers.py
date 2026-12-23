"""monitor 对外暴露专用 serializer（schema 即契约，字段只增不删不改名）。"""

from rest_framework import serializers

from apps.core.openapi.serializers import OpenAPIDateTimeField, OpenAPIRequestSerializer, PaginatedRequestSerializer


class MonitorPageQuerySerializer(PaginatedRequestSerializer):
    page = serializers.IntegerField(required=False, default=1, min_value=1)
    page_size = serializers.IntegerField(required=False, default=20, min_value=1)
    keyword = serializers.CharField(required=False, default="", allow_blank=True, max_length=128)


class MonitorObjectQuerySerializer(MonitorPageQuerySerializer):
    """监控对象目录。组织身份只允许由网关注入。"""


class MonitorInstanceQuerySerializer(MonitorPageQuerySerializer):
    """监控实例列表。组织身份只允许由网关注入。"""

    monitor_object_id = serializers.IntegerField(required=False, min_value=1)


class MonitorPolicyQuerySerializer(MonitorPageQuerySerializer):
    """监控策略列表。组织身份只允许由网关注入。"""

    monitor_object_id = serializers.IntegerField(required=False, min_value=1)


class MonitorMetricQuerySerializer(MonitorPageQuerySerializer):
    """监控指标目录。组织身份只允许由网关注入。"""

    monitor_object_id = serializers.IntegerField(min_value=1)


class MonitorMetricValueQuerySerializer(OpenAPIRequestSerializer):
    """按指标定义查询实例当前值。不接受原始查询语句。"""

    instance_id = serializers.CharField(max_length=200)
    metric_id = serializers.IntegerField(min_value=1)


class MonitorMetricRangeQuerySerializer(MonitorMetricValueQuerySerializer):
    """按指标定义查询实例曲线。时间窗最长 6 小时。单个实例和实例列表不能同时出现。"""

    instance_id = serializers.CharField(required=False, allow_blank=True, max_length=200)
    instance_ids = serializers.ListField(child=serializers.CharField(max_length=200), required=False)
    start = OpenAPIDateTimeField()
    end = OpenAPIDateTimeField()
    step = serializers.CharField(required=False, default="5m", max_length=16)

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

    instance_name = serializers.CharField(max_length=200)
    metric_name = serializers.CharField(max_length=100)
    object_name = serializers.CharField(required=False, default="", allow_blank=True, max_length=100)


class MonitorMetricNameRangeQuerySerializer(MonitorMetricNameQuerySerializer):
    """按实例名和指标名查询曲线。时间窗最长 6 小时。"""

    start = serializers.DateTimeField()
    end = serializers.DateTimeField()
    step = serializers.CharField(required=False, default="5m", max_length=16)


class MonitorPluginQuerySerializer(MonitorPageQuerySerializer):
    """集成接入列表里，某个监控对象下可选的插件。"""

    monitor_object_id = serializers.IntegerField(min_value=1)


class MonitorPluginFormQuerySerializer(OpenAPIRequestSerializer):
    """接入配置页要填写的采集参数，来自插件表单，不含查询语句。"""

    plugin_id = serializers.IntegerField(min_value=1)


class MonitorPolicyGroupQuerySerializer(MonitorPageQuerySerializer):
    """接入配置页的策略组下拉框。只查询，不创建默认组。"""

    monitor_object_id = serializers.IntegerField(min_value=1)
    plugin_id = serializers.IntegerField(required=False, min_value=1)


class MonitorPolicyGroupChoiceSerializer(OpenAPIRequestSerializer):
    """保存接入时是否加入策略组。"""

    join = serializers.BooleanField()
    group_id = serializers.IntegerField(required=False, min_value=1)


class MonitorIntegrationCreateSerializer(OpenAPIRequestSerializer):
    """主机、SNMP、脚本接入配置页的保存动作。组织由令牌决定。"""

    monitor_object_id = serializers.IntegerField(min_value=1)
    monitor_plugin_id = serializers.IntegerField(min_value=1)
    instances = serializers.ListField(child=serializers.DictField(), allow_empty=False)
    configs = serializers.ListField(child=serializers.DictField(), required=False, default=list)
    policy_group = MonitorPolicyGroupChoiceSerializer(required=False)
    credential = serializers.DictField(required=False)
    organization_id = serializers.IntegerField(required=False, min_value=1)


class MonitorIntegrationDeleteSerializer(OpenAPIRequestSerializer):
    """删除本组织的监控接入实例。instance_ids 取实例列表返回的 id。"""

    instance_ids = serializers.ListField(
        child=serializers.CharField(max_length=200),
        allow_empty=False,
        max_length=500,
    )


class MonitorClusterCollectorCreateSerializer(OpenAPIRequestSerializer):
    """Kubernetes 或 K3s 采集器接入向导里创建实例。collector_type 取 kubernetes 或 k3s。"""

    collector_type = serializers.ChoiceField(choices=("kubernetes", "k3s"))
    monitor_object_id = serializers.IntegerField(min_value=1)
    name = serializers.CharField(max_length=200)
    instance_id = serializers.CharField(max_length=200)
    interval = serializers.IntegerField(required=False, min_value=1)


class K8sDaemonSetTolerationSerializer(OpenAPIRequestSerializer):
    """DaemonSet 容忍项。只声明 key、effect、value；服务层继续做 Kubernetes 名称校验。"""

    key = serializers.CharField()
    effect = serializers.ChoiceField(choices=("NoSchedule", "NoExecute"))
    value = serializers.CharField(required=False, allow_blank=True)


class MonitorClusterInstallCommandSerializer(OpenAPIRequestSerializer):
    """生成复制到集群执行的安装命令。collector_type=k3s 时同时返回卸载命令。"""

    collector_type = serializers.ChoiceField(choices=("kubernetes", "k3s"))
    instance_id = serializers.CharField(max_length=200)
    cloud_region_id = serializers.IntegerField(min_value=1)
    image_registry_prefix = serializers.CharField(required=False, allow_blank=True, max_length=200)
    tolerations = serializers.ListField(child=K8sDaemonSetTolerationSerializer(), required=False, max_length=16)

    def validate(self, attrs):
        if attrs["collector_type"] == "k3s" and ("image_registry_prefix" in self.initial_data or "tolerations" in self.initial_data):
            raise serializers.ValidationError("k3s 不接受镜像仓库前缀或容忍度")
        return attrs


class MonitorStandalonePolicyCreateSerializer(OpenAPIRequestSerializer):
    """按主机和已有指标创建单告警策略。不接受查询语句。"""

    name = serializers.CharField(max_length=100)
    host = serializers.CharField(max_length=128)
    metric_name = serializers.CharField(required=False, default="CPU使用率", max_length=100)
    threshold = serializers.FloatField()
    organization_id = serializers.IntegerField(required=False, min_value=1)


class MonitorStandalonePolicyListSerializer(OpenAPIRequestSerializer):
    """单策略列表。组内规则不在这里。page_size 上限与 NATS 一致。"""

    page = serializers.IntegerField(required=False, default=1, min_value=1)
    page_size = serializers.IntegerField(required=False, default=20, min_value=1, max_value=50)
    name = serializers.CharField(required=False, default="", allow_blank=True, max_length=100)
    monitor_object_id = serializers.IntegerField(required=False, min_value=1)
    instance_id = serializers.CharField(required=False, default="", allow_blank=True, max_length=200)
    organization_id = serializers.IntegerField(required=False, min_value=1)


class MonitorStandalonePolicyGetSerializer(OpenAPIRequestSerializer):
    """按 policy_id 读取单策略告警条件。"""

    policy_id = serializers.IntegerField(min_value=1)
    organization_id = serializers.IntegerField(required=False, min_value=1)


class MonitorPolicySearchSerializer(OpenAPIRequestSerializer):
    """按精确名称查询策略。同名可返回多条，写操作必须用返回的 id。"""

    name = serializers.CharField(max_length=100)
    organization_id = serializers.IntegerField(required=False, min_value=1)


class MonitorConditionMetricQuerySerializer(OpenAPIRequestSerializer):
    """编写告警条件时可选的已有指标，不含查询语句。"""

    monitor_object_id = serializers.IntegerField(min_value=1)
    organization_id = serializers.IntegerField(required=False, min_value=1)


class MonitorPolicyChangePreviewSerializer(OpenAPIRequestSerializer):
    """预览单策略变更。payload 与对应 NATS 动作一致。"""

    payload = serializers.DictField()
    organization_id = serializers.IntegerField(required=False, min_value=1)


class MonitorPolicyChangeApplySerializer(MonitorPolicyChangePreviewSerializer):
    """用预览返回的 confirm_token 落库。payload 必须与预览时一致。"""

    confirm_token = serializers.CharField(max_length=200)


class MonitorClusterStatusQuerySerializer(OpenAPIRequestSerializer):
    """检查 Kubernetes 或 K3s 采集是否已经上报。kubernetes 要带监控对象，k3s 不带。"""

    collector_type = serializers.ChoiceField(choices=("kubernetes", "k3s"))
    instance_id = serializers.CharField(max_length=200)
    monitor_object_id = serializers.IntegerField(required=False, min_value=1)

    def validate(self, attrs):
        if attrs["collector_type"] == "kubernetes" and not attrs.get("monitor_object_id"):
            raise serializers.ValidationError({"monitor_object_id": ["kubernetes 状态查询必须提供监控对象"]})
        if attrs["collector_type"] == "k3s" and "monitor_object_id" in self.initial_data:
            raise serializers.ValidationError({"monitor_object_id": ["k3s 状态查询不使用监控对象"]})
        return attrs


class MonitorMetricTrendQuerySerializer(OpenAPIRequestSerializer):
    monitor_obj_id = serializers.IntegerField(min_value=1)
    metric = serializers.CharField(max_length=200)
    lookback_days = serializers.IntegerField(required=False, min_value=1, max_value=30)
    horizon_days = serializers.IntegerField(required=False, min_value=1, max_value=90)
    threshold = serializers.FloatField(required=False)
    instance_ids = serializers.ListField(child=serializers.CharField(max_length=200), required=False)


class MonitorHostSnapshotQuerySerializer(OpenAPIRequestSerializer):
    scope = serializers.CharField(required=False, allow_blank=True, max_length=32)
    instance_ids = serializers.ListField(child=serializers.CharField(max_length=200), required=False)
    start = OpenAPIDateTimeField(required=False)
    end = OpenAPIDateTimeField(required=False)

    def validate(self, attrs):
        if ("start" in attrs) != ("end" in attrs):
            raise serializers.ValidationError("start 和 end 必须同时提供")
        return attrs


class MonitorHostTopQuerySerializer(OpenAPIRequestSerializer):
    metric_type = serializers.CharField(max_length=64)
    start = OpenAPIDateTimeField()
    end = OpenAPIDateTimeField()
    aggregation = serializers.CharField(required=False, allow_blank=True, max_length=16)
    limit = serializers.IntegerField(required=False, min_value=1, max_value=100)


class MonitorInstanceMetricsQuerySerializer(PaginatedRequestSerializer):
    monitor_obj_id = serializers.IntegerField(min_value=1)
    instance_id = serializers.CharField(max_length=200)
    only_with_data = serializers.BooleanField(required=False, default=False)
    lookback = serializers.CharField(required=False, default="1h", max_length=16)


class MonitorPolicyAlertQuerySerializer(PaginatedRequestSerializer):
    monitor_obj_id = serializers.IntegerField(required=False, min_value=1)
    instance_ids = serializers.ListField(child=serializers.CharField(max_length=200), required=False)
    level = serializers.ListField(child=serializers.CharField(max_length=32), required=False)
    alert_type = serializers.ListField(child=serializers.CharField(max_length=64), required=False)
    order = serializers.CharField(required=False, allow_blank=True, max_length=32)
    limit = serializers.IntegerField(required=False, min_value=1, max_value=500)


class MonitorPolicyAlertSegmentQuerySerializer(MonitorPolicyAlertQuerySerializer):
    monitor_obj_id = serializers.IntegerField(min_value=1)
    start = OpenAPIDateTimeField()
    end = OpenAPIDateTimeField()
    instance_id = serializers.CharField(required=False, allow_blank=True, max_length=200)
    status = serializers.ListField(child=serializers.CharField(max_length=32), required=False)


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

    page = serializers.IntegerField(required=False, default=1, min_value=1)
    page_size = serializers.IntegerField(required=False, default=20, min_value=1, max_value=50)
    name = serializers.CharField(required=False, allow_blank=True, max_length=100)


class MonitorPolicyAdminGroupListSerializer(MonitorPolicyAdminPageSerializer):
    """当前组织可见的策略组。不要求 monitor_object_id。"""

    monitor_object_id = serializers.IntegerField(required=False, min_value=1)


class MonitorPolicyAdminGroupQuerySerializer(OpenAPIRequestSerializer):
    group_id = serializers.IntegerField(min_value=1)


class MonitorPolicyAdminStandaloneListSerializer(MonitorPolicyAdminPageSerializer):
    """单策略列表。组内规则不在这里。"""

    monitor_object_id = serializers.IntegerField(required=False, min_value=1)
    instance_id = serializers.CharField(required=False, allow_blank=True, max_length=200)


class MonitorPolicyAdminStandaloneQuerySerializer(OpenAPIRequestSerializer):
    policy_id = serializers.IntegerField(min_value=1)


class MonitorPolicyAdminInstanceQuerySerializer(OpenAPIRequestSerializer):
    instance_id = serializers.CharField(max_length=200)


class MonitorPolicyAdminConditionMetricsSerializer(OpenAPIRequestSerializer):
    monitor_object_id = serializers.IntegerField(min_value=1)


class MonitorPolicyAdminPreviewSerializer(OpenAPIRequestSerializer):
    """预览一次策略修改。action 与 payload 组成 PolicyChange。"""

    action = serializers.ChoiceField(choices=POLICY_CHANGE_ACTIONS)
    payload = serializers.DictField()


class MonitorPolicyAdminApplySerializer(MonitorPolicyAdminPreviewSerializer):
    """保存预览过的策略修改。网关调用方必须带 confirm_token。"""

    confirm_token = serializers.CharField(max_length=512)
