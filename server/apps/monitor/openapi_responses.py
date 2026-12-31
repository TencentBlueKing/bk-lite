"""监控目录、接入与集群接口的公开返回字段。"""

from rest_framework import serializers

from apps.core.openapi.serializers import PageResponseSerializer
from apps.monitor.openapi_metric_responses import MetricPointSerializer, MetricSeriesSerializer


class CatalogPage(PageResponseSerializer):
    published_examples = ({"count": 0, "page": 1, "page_size": 20, "items": []},)


class NamedRecord(serializers.Serializer):
    id = serializers.IntegerField(help_text="记录 ID。")
    name = serializers.CharField(help_text="记录名称。")


class CatalogEntry(NamedRecord):
    display_name = serializers.CharField(allow_blank=True, help_text="展示名称，未配置时为空。")
    description = serializers.CharField(allow_blank=True, help_text="描述，未配置时为空。")


class MonitorObject(CatalogEntry):
    type = serializers.IntegerField(allow_null=True, help_text="对象分类 ID，未分类为 null。")
    level = serializers.CharField(help_text="对象级别，base 为基础对象，derivative 为衍生对象。")
    parent_id = serializers.IntegerField(allow_null=True, help_text="父对象 ID，根对象为 null。")


class Objects(CatalogPage):
    items = MonitorObject(many=True, help_text="可见监控对象，按展示顺序、ID 升序。")


class Instance(serializers.Serializer):
    id = serializers.CharField(help_text="监控实例 ID。")
    name = serializers.CharField(allow_blank=True, help_text="实例名称。")
    monitor_object_id = serializers.IntegerField(help_text="所属监控对象 ID。")
    ip = serializers.CharField(allow_null=True, allow_blank=True, help_text="接入 IP，未配置时可为空。")
    is_active = serializers.BooleanField(help_text="实例是否启用。")
    interval_seconds = serializers.IntegerField(help_text="实例配置的采集间隔，单位秒。实际采样时间以指标数据为准。")
    node_id = serializers.CharField(allow_null=True, allow_blank=True, help_text="关联节点 ID，未关联时为空。")
    cmdb_id = serializers.CharField(allow_null=True, allow_blank=True, help_text="配置实例 ID，未关联时为空。")
    cloud_region_id = serializers.IntegerField(allow_null=True, help_text="云区域 ID，未配置为 null。")


class InstanceCount(serializers.Serializer):
    monitor_object_id = serializers.IntegerField(help_text="所属监控对象 ID。")
    monitor_object_name = serializers.CharField(allow_null=True, help_text="目录可见时的对象名，不可见时为 null。")
    count = serializers.IntegerField(help_text="当前筛选下该类型的实例总数，与页码无关。")


class Instances(CatalogPage):
    published_examples = ({"count": 0, "page": 1, "page_size": 20, "items": [], "by_monitor_object": []},)
    by_monitor_object = InstanceCount(many=True, help_text="当前筛选下按监控对象统计的实例数，合计等于 count。")
    items = Instance(many=True, help_text="所属组织可见的实例，按 ID 升序。")


class Policy(NamedRecord):
    monitor_object_id = serializers.IntegerField(help_text="所属监控对象 ID。")
    alert_name = serializers.CharField(allow_blank=True, help_text="告警名称模板。")
    enable = serializers.BooleanField(help_text="策略是否已启用。")
    collect_type = serializers.CharField(allow_blank=True, help_text="采集方式，未指定时为空。")


class Policies(CatalogPage):
    items = Policy(many=True, help_text="不含组规则的监控策略，按 ID 升序。")


class Metric(CatalogEntry):
    unit = serializers.CharField(allow_blank=True, help_text="指标单位，未指定时为空。")
    dimensions = serializers.ListField(child=serializers.CharField(), help_text="各维度名称，用于识别同一指标的不同序列。")


class Metrics(CatalogPage):
    items = Metric(many=True, help_text="该对象的指标，按配置顺序和 ID 升序。")


class InstantSeries(MetricSeriesSerializer):
    points = None
    point = MetricPointSerializer(allow_null=True, help_text="当前值，缺少采样时为 null。")


class Instant(serializers.Serializer):
    published_examples = (
        {
            "metric_id": 12,
            "instance_id": "node-a",
            "unit": "%",
            "series": [{"labels": {}, "point": {"timestamp": 1767225600, "value": "42.5"}}],
            "truncated": False,
        },
    )
    metric_id = serializers.IntegerField(help_text="指标 ID。")
    instance_id = serializers.CharField(help_text="监控实例 ID。")
    unit = serializers.CharField(allow_blank=True, help_text="指标单位，未指定时为空。")
    series = InstantSeries(many=True, help_text="本次查询的时序及其最新采样。")
    truncated = serializers.BooleanField(help_text="返回序列是否被裁剪。")


class NamedInstant(Instant):
    published_examples = ({**Instant.published_examples[0], "instance_name": "web-01", "metric_name": "cpu_usage", "object_name": "host"},)
    instance_name = serializers.CharField(help_text="监控实例名称。")
    metric_name = serializers.CharField(help_text="指标名称。")
    object_name = serializers.CharField(help_text="监控对象名称。")


class WindowSeries(MetricSeriesSerializer):
    point = MetricPointSerializer(required=False, allow_null=True, help_text="即时查询的统计值。")
    points = MetricPointSerializer(many=True, required=False, help_text="历史查询按时间排列的统计值。")


class WindowResult(NamedInstant):
    series = WindowSeries(many=True, help_text="按维度分组的即时值或趋势。")
    step = serializers.CharField(required=False, help_text="趋势采样步长。")
    lookback = serializers.CharField(required=False, help_text="趋势每个点的回看时长。")


class Plugin(CatalogEntry):
    collect_type = serializers.CharField(allow_blank=True, help_text="采集类型。")
    collector = serializers.CharField(allow_blank=True, help_text="采集器名称。")


class Plugins(CatalogPage):
    items = Plugin(many=True, help_text="本对象支持的监控插件，按 ID 升序。")


class PluginForm(Plugin):
    published_examples = ({"plugin_id": 7, "name": "host", "display_name": "主机采集", "collect_type": "host", "collector": "Telegraf", "form": {}},)
    id = None
    description = None
    plugin_id = serializers.IntegerField(help_text="当前插件 ID。")
    form = serializers.DictField(help_text="表单配置，键为插件定义的控件或分区，值为对应配置。未配置时为空对象。")


class Rule(NamedRecord):
    plugin_id = serializers.IntegerField(allow_null=True, help_text="规则对应插件 ID，未关联为 null。")
    plugin_name = serializers.CharField(allow_blank=True, help_text="插件名称，缺失时为空。")
    threshold = serializers.ListField(allow_null=True, help_text="告警阈值列表，每项含级别、比较方式及阈值。未关联策略为 null。")
    applies_to_plugin = serializers.BooleanField(required=False, help_text="指定插件时返回该规则是否匹配。")


class PolicyGroup(NamedRecord):
    is_default = serializers.BooleanField(help_text="是否是当前对象的默认组。")
    member_count = serializers.IntegerField(help_text="已加入实例数。")
    rules = Rule(many=True, help_text="组内策略规则。")
    has_applicable_rule = serializers.BooleanField(required=False, help_text="指定插件时返回组内是否存在匹配的规则。")


class PolicyGroups(CatalogPage):
    items = PolicyGroup(many=True, help_text="监控对象下的可用策略组，按 ID 升序。")


class IntegrationResult(serializers.Serializer):
    published_examples = ({"instance_ids": ["node-a"]},)
    instance_ids = serializers.ListField(child=serializers.CharField(), help_text="处理成功的监控实例 ID 列表。")


class Membership(serializers.Serializer):
    instance_id = serializers.CharField(help_text="本次接入的监控实例 ID。")
    outcome = serializers.CharField(help_text="入组结果，joined 已加入，declined 已拒绝，skipped 已跳过，failed 失败，refreshed 已刷新，refresh_failed 刷新失败。")
    group_id = serializers.IntegerField(required=False, help_text="加入的策略组 ID。")
    group_name = serializers.CharField(required=False, allow_blank=True, help_text="加入的策略组名称。")
    reason = serializers.CharField(required=False, help_text="未加入策略组或刷新时的原因说明。")


class CreatedIntegrations(IntegrationResult):
    published_examples = ({"instance_ids": ["node-a"], "policy_group_results": [{"instance_id": "node-a", "outcome": "declined"}]},)
    policy_group_results = Membership(many=True, help_text="每个实例的入组结果，失败不撤销已经完成的接入。")


class Collector(serializers.Serializer):
    published_examples = ({"instance_id": "('cluster-a',)"},)
    instance_id = serializers.CharField(help_text="创建的集群采集实例 ID。")


class InstallCommand(serializers.Serializer):
    published_examples = ({"install_command": "<install_command>"},)
    install_command = serializers.CharField(help_text="集群安装命令，包含敏感参数，不得记录。")
    uninstall_command = serializers.CharField(required=False, help_text="K3s 采集器的卸载命令。")


class Signal(serializers.Serializer):
    status = serializers.CharField(allow_null=True, help_text="单个上报信号的校验状态，缺失时为 null。")


class CollectorStatus(serializers.Serializer):
    published_examples = ({"status": "success"},)
    status = serializers.CharField(help_text="采集上报状态，success 表示成功，pending 表示等待上报，partial 表示部分成功，error 表示异常。")
    signals = serializers.DictField(child=Signal(), required=False, help_text="K3s 各上报信号名称与校验结果的映射。")


class CreatedPolicy(NamedRecord):
    published_examples = (
        {"id": 42, "created": True, "name": "主机 CPU 使用率告警", "instance_id": "node-a", "metric_id": 12, "metric_name": "CPU使用率", "threshold": 80},
    )
    created = serializers.BooleanField(help_text="是否新建，false 表示复用已有策略。")
    instance_id = serializers.CharField(help_text="监控实例 ID。")
    metric_id = serializers.IntegerField(help_text="使用的指标 ID。")
    metric_name = serializers.CharField(help_text="指标展示名称。")
    threshold = serializers.FloatField(help_text="触发阈值，单位与指标一致。")


class QueryResult(serializers.Serializer):
    result = serializers.BooleanField(help_text="查询是否执行成功。")
    message = serializers.CharField(allow_blank=True, help_text="查询提示，正常时为空。")


class Snapshot(serializers.Serializer):
    host_count = serializers.IntegerField(help_text="请求范围内的授权主机总数，含无样本主机。")
    cpu_host_count = serializers.IntegerField(help_text="实际参与 CPU 均值计算的主机数。")
    memory_host_count = serializers.IntegerField(help_text="实际参与内存均值计算的主机数。")
    disk_host_count = serializers.IntegerField(help_text="实际参与磁盘均值计算的主机数。")
    avg_cpu = serializers.FloatField(allow_null=True, help_text="CPU 平均使用率，单位 %，无数据为 null。")
    avg_memory = serializers.FloatField(allow_null=True, help_text="内存平均使用率，单位 %，无数据为 null。")
    avg_disk = serializers.FloatField(allow_null=True, help_text="磁盘平均使用率，单位 %，无数据为 null。")
    max_cpu = serializers.FloatField(allow_null=True, help_text="CPU 最高使用率，单位 %，窗口查询或缺数为 null。")
    max_cpu_host = serializers.CharField(allow_null=True, help_text="CPU 使用率最高的主机，窗口查询或缺数为 null。")
    max_memory = serializers.FloatField(allow_null=True, help_text="内存最高使用率，单位 %，窗口查询或缺数为 null。")
    max_memory_host = serializers.CharField(allow_null=True, help_text="内存使用率最高的主机，窗口查询或缺数为 null。")


class HostSnapshot(QueryResult):
    published_examples = (
        {
            "result": True,
            "message": "",
            "data": {
                "host_count": 2,
                "cpu_host_count": 2,
                "memory_host_count": 2,
                "disk_host_count": 1,
                "avg_cpu": 40.5,
                "avg_memory": 60.1,
                "avg_disk": 30.2,
                "max_cpu": 57.0,
                "max_cpu_host": "web-01",
                "max_memory": 75.1,
                "max_memory_host": "web-02",
            },
        },
    )
    data = Snapshot(help_text="各指标仅对有样本主机取均值，指定时间窗时先求每台主机的窗口均值，再按主机等权平均。")


class Ranking(serializers.Serializer):
    rank = serializers.IntegerField(help_text="在授权主机中的排名，从 1 开始。")
    display_name = serializers.CharField(help_text="主机显示名称。")
    usage_percent = serializers.FloatField(help_text="用于排序的聚合值，使用率指标单位为 %，其他指标沿用原单位。")
    peak_percent = serializers.FloatField(help_text="窗口峰值，单位同 usage_percent。")
    avg_percent = serializers.FloatField(help_text="窗口均值，单位同 usage_percent。")
    instance_id = serializers.CharField(allow_blank=True, help_text="监控实例 ID，未匹配时为空。")
    host_name = serializers.CharField(allow_null=True, help_text="主机名称，未配置时为 null。")
    ip = serializers.CharField(allow_null=True, help_text="主机 IP，未配置时为 null。")
    metric_type = serializers.CharField(help_text="本次参与排名的资源指标。")


class HostTop(QueryResult):
    published_examples = (
        {
            "result": True,
            "message": "",
            "data": [
                {
                    "rank": 1,
                    "display_name": "web-01",
                    "usage_percent": 45.5,
                    "peak_percent": 78.2,
                    "avg_percent": 45.5,
                    "instance_id": "node-a",
                    "host_name": "web-01",
                    "ip": "192.0.2.10",
                    "metric_type": "cpu",
                }
            ],
        },
    )
    data = Ranking(many=True, help_text="按指定指标聚合值降序排列的前 N 台主机。")


class InstanceMetric(serializers.Serializer):
    metric_group = NamedRecord(help_text="指标分组。")
    metric = serializers.CharField(help_text="指标名称。")
    display_name = serializers.CharField(allow_blank=True, help_text="指标显示名称。")
    dimensions = serializers.ListField(help_text="指标维度，元素为名称或含 name、description 的维度定义。")
    instance_id_keys = serializers.ListField(child=serializers.CharField(), help_text="用于匹配实例 ID 的标签键名。")
    unit = serializers.CharField(allow_blank=True, help_text="指标单位，未设置时为空。")
    data_type = serializers.CharField(allow_blank=True, help_text="指标值的数据类型。")
    description = serializers.CharField(allow_null=True, allow_blank=True, help_text="指标说明。")


class InstanceMetricPage(PageResponseSerializer):
    monitor_obj_id = serializers.CharField(help_text="所属监控对象 ID 的字符串形式。")
    instance_id = serializers.CharField(help_text="所查询的监控实例标识。")
    count = serializers.IntegerField(help_text="有权查看的候选指标总数，在逐页检查是否有数据之前计算。")
    items = InstanceMetric(many=True, help_text="按分组顺序、指标顺序和 ID 升序分页。只查有数据指标时可能出现空页。")


class InstanceMetrics(QueryResult):
    published_examples = (
        {
            "result": True,
            "message": "",
            "data": {
                "monitor_obj_id": "3",
                "instance_id": "node-a",
                "count": 1,
                "page": 1,
                "page_size": 20,
                "items": [
                    {
                        "metric_group": {"id": 5, "name": "CPU"},
                        "metric": "cpu_usage",
                        "display_name": "CPU使用率",
                        "dimensions": ["instance_id"],
                        "instance_id_keys": ["instance_id"],
                        "unit": "%",
                        "data_type": "float",
                        "description": "主机 CPU 使用率",
                    }
                ],
            },
        },
    )
    data = InstanceMetricPage(help_text="实例指标分页结果。")


class Segment(serializers.Serializer):
    active_at_window_end = serializers.BooleanField(required=False, allow_null=True, help_text="该告警在查询截止时是否仍活动，未来或结束时间不明时为 null。status 为当前记录状态。")
    monitor_obj_id = serializers.CharField(required=False, help_text="跨对象查询时返回对应的监控对象 ID。")
    id = serializers.IntegerField(help_text="告警 ID。")
    policy_id = serializers.IntegerField(allow_null=True, help_text="来源监控策略 ID。策略组有独立的组 ID。")
    monitor_instance_id = serializers.CharField(allow_blank=True, help_text="触发告警的监控实例 ID。")
    monitor_instance_name = serializers.CharField(allow_blank=True, help_text="监控实例名称。")
    metric_instance_id = serializers.CharField(allow_blank=True, help_text="指标中的实例标识。")
    dimensions = serializers.DictField(help_text="触发告警的维度名称与值的映射。")
    alert_type = serializers.CharField(help_text="告警类型。")
    level = serializers.CharField(help_text="告警严重级别。")
    value = serializers.FloatField(allow_null=True, help_text="最高告警值，单位随指标，无数据时为 null。")
    content = serializers.CharField(allow_blank=True, help_text="告警内容。")
    status = serializers.CharField(help_text="告警状态，new 表示活动中。")
    start_event_time = serializers.CharField(allow_null=True, help_text="告警开始时间，时间段查询为 ISO 8601，活动告警为本地展示时间。")
    end_event_time = serializers.CharField(allow_null=True, help_text="告警段终点，ISO 8601。缺少结束时间时取更新时间，活动告警接口返回 null。")
    duration_seconds = serializers.IntegerField(allow_null=True, help_text="持续秒数。")
    created_at = serializers.CharField(allow_null=True, help_text="告警创建时间，ISO 8601。")
    updated_at = serializers.CharField(allow_null=True, help_text="告警更新时间，ISO 8601。")


class MonitorQueryScope(serializers.Serializer):
    monitor_object_id = serializers.IntegerField(help_text="本次查询的监控对象 ID。")
    monitor_object_name = serializers.CharField(help_text="目录中的监控对象名称。")


class SegmentPage(PageResponseSerializer):
    scope = serializers.CharField(required=False, help_text="all_authorized 表示跨全部授权监控对象查询。")
    query_scope = MonitorQueryScope(required=False, help_text="目录中可见的查询对象，空页也返回。")
    items = Segment(many=True, help_text="按开始时间、创建时间和 ID 降序的告警时间段。")


class AlertSegments(QueryResult):
    published_examples = ({"result": True, "message": "", "data": {"count": 0, "page": 1, "page_size": 20, "items": []}},)
    data = SegmentPage(help_text="符合时间范围和过滤条件的告警时间段。")


class ActiveAlert(Segment):
    monitor_obj_id = serializers.CharField(allow_null=True, help_text="监控对象 ID 的字符串形式。")
    monitor_object_name = serializers.CharField(allow_null=True, help_text="监控对象名称。")
    metric_name = serializers.CharField(allow_blank=True, help_text="触发告警的指标名称，未解析时为空。")
    duration_text = serializers.CharField(required=False, allow_blank=True, help_text="按严重程度排序时返回的持续时间描述。")


class InstanceSummary(serializers.Serializer):
    instance_id = serializers.CharField(help_text="监控实例 ID。")
    count = serializers.IntegerField(help_text="该实例符合条件的活动告警总数。")
    max_level = serializers.CharField(allow_null=True, help_text="该实例最高告警级别，无告警为 null。")


class ActivePage(PageResponseSerializer):
    max_level = serializers.CharField(allow_null=True, help_text="所有符合条件的活动告警最高级别，无告警为 null。")
    items = ActiveAlert(many=True, help_text="按指定顺序分页的活动告警。")
    instance_summaries = InstanceSummary(many=True, help_text="指定实例的跨页统计，未指定实例时为空列表。")


class ActiveAlerts(QueryResult):
    published_examples = (
        {"result": True, "message": "", "data": {"count": 0, "page": 1, "page_size": 20, "items": [], "max_level": None, "instance_summaries": []}},
    )
    data = ActivePage(help_text="活动告警分页与统计。")
