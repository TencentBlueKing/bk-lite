"""监控 OpenAPI 的指标目录、曲线响应契约。"""

from rest_framework import serializers

from apps.core.openapi.serializers import PageResponseSerializer


class MetricDimensionSerializer(serializers.Serializer):
    name = serializers.CharField(help_text="指标维度名称。")
    label = serializers.CharField(help_text="维度显示名称，缺少描述时使用维度名称。")


class ConditionMetricSerializer(serializers.Serializer):
    id = serializers.IntegerField(help_text="告警条件引用的指标 ID。")
    name = serializers.CharField(help_text="指标名称。")
    display_name = serializers.CharField(help_text="当前语言下的指标显示名称。")
    unit = serializers.CharField(allow_blank=True, help_text="指标单位，空字符串表示未配置。")
    data_type = serializers.CharField(allow_blank=True, help_text="指标数据类型，空字符串表示未配置。")
    plugin_id = serializers.IntegerField(allow_null=True, help_text="采集插件 ID，未绑定插件时为 null。")
    plugin_name = serializers.CharField(allow_blank=True, help_text="采集插件名称，未绑定时为空字符串。")
    dimensions = MetricDimensionSerializer(many=True, help_text="指标的可用维度，没有维度时为空数组。")


class ConditionMetricsResponseSerializer(PageResponseSerializer):
    published_examples = ({"count": 0, "page": 1, "page_size": 20, "items": []},)
    items = ConditionMetricSerializer(many=True, help_text="本页指标，按指标 ID 升序排列。")
    message = serializers.CharField(required=False, help_text="旧版条件查询省略分页参数且超过 500 条时的截断提示。")


class MetricPointSerializer(serializers.Serializer):
    timestamp = serializers.FloatField(help_text="采样时间，Unix 时间戳，单位为秒。")
    value = serializers.CharField(allow_null=True, help_text="指标原始数值字符串，缺少采样时为 null，单位见 unit。")


class MetricSeriesSerializer(serializers.Serializer):
    labels = serializers.DictField(
        child=serializers.CharField(allow_blank=True, help_text="当前序列对应的标签值。"),
        help_text="序列标签，键为标签名，值为标签值，不返回内部标签。",
    )
    points = MetricPointSerializer(many=True, help_text="按采样时间排列的指标点。")


class MetricRangeItemSerializer(serializers.Serializer):
    instance_id = serializers.CharField(help_text="本项查询的实例 ID。")
    result = serializers.BooleanField(help_text="本项是否查询成功。")
    code = serializers.CharField(required=False, help_text="失败时的业务错误码 BUSINESS_REJECTED。")
    message = serializers.CharField(required=False, help_text="本项查询失败时返回的原因。")
    unit = serializers.CharField(required=False, allow_blank=True, help_text="成功时的指标单位，空字符串表示未配置。")
    series = MetricSeriesSerializer(many=True, required=False, help_text="成功时返回的指标序列，无采样时为空数组。")
    truncated = serializers.BooleanField(required=False, help_text="成功时返回，表示序列数量是否超过单次查询上限。")
    step = serializers.CharField(required=False, help_text="成功时实际采用的采样间隔，点数超限时可能增大。")


class MetricRangeResponseSerializer(serializers.Serializer):
    published_examples = (
        {
            "metric_id": 12,
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-01T01:00:00Z",
            "instance_id": "node-a",
            "unit": "%",
            "step": "5m",
            "series": [{"labels": {"device": "sda"}, "points": [{"timestamp": 1767225600, "value": "12"}]}],
            "truncated": False,
        },
        {
            "metric_id": 12,
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-01T01:00:00Z",
            "items": [
                {"instance_id": "node-a", "result": True, "unit": "%", "step": "5m", "series": [], "truncated": False},
                {"instance_id": "node-b", "result": False, "code": "BUSINESS_REJECTED", "message": "监控实例不存在"},
            ],
        },
    )
    metric_id = serializers.IntegerField(help_text="本次查询的指标 ID。")
    start = serializers.DateTimeField(help_text="查询起始时刻，含时区偏移的 ISO 8601 时间。")
    end = serializers.DateTimeField(help_text="查询结束时刻，含时区偏移的 ISO 8601 时间。")
    instance_id = serializers.CharField(required=False, help_text="单实例查询返回的实例 ID。")
    unit = serializers.CharField(required=False, allow_blank=True, help_text="单实例查询返回的指标单位，空字符串表示未配置。")
    step = serializers.CharField(required=False, help_text="单实例查询实际采用的采样间隔，点数超限时可能增大。")
    series = MetricSeriesSerializer(many=True, required=False, help_text="单实例查询返回的指标序列，无采样时为空数组。")
    truncated = serializers.BooleanField(required=False, help_text="单实例查询的序列数量是否超过单次查询上限。")
    items = MetricRangeItemSerializer(many=True, required=False, help_text="批量查询时按输入顺序返回每个实例的结果。")


class MetricNameRangeResponseSerializer(MetricRangeResponseSerializer):
    items = None
    published_examples = (
        {**MetricRangeResponseSerializer.published_examples[0], "instance_name": "web-01", "metric_name": "cpu_usage", "object_name": "host"},
    )
    instance_name = serializers.CharField(help_text="实例名称。")
    metric_name = serializers.CharField(help_text="指标名称。")
    object_name = serializers.CharField(help_text="实例所属的监控对象名称。")
