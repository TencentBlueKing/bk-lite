"""APM 网关公开的服务、实例、调用和接入配置字段。"""

from rest_framework import serializers

from apps.core.openapi.serializers import PageResponseSerializer


class Service(serializers.Serializer):
    id = serializers.UUIDField(help_text="服务记录 UUID")
    name = serializers.CharField(help_text="上报的服务名称")
    namespace = serializers.CharField(allow_blank=True, help_text="服务命名空间")
    application_id = serializers.CharField(allow_blank=True, help_text="所属应用标识，尚未关联时为空串")
    language = serializers.CharField(allow_blank=True, help_text="上报语言")
    archived = serializers.BooleanField(help_text="是否已归档")


class ServicePage(PageResponseSerializer):
    published_examples = (
        {
            "count": 1,
            "items": [
                {
                    "id": "11111111-1111-4111-8111-111111111111",
                    "name": "cart",
                    "namespace": "store",
                    "application_id": "store",
                    "language": "python",
                    "archived": False,
                }
            ],
            "page": 1,
            "page_size": 20,
        },
    )

    items = Service(many=True, help_text="当前页服务列表")


class Instance(serializers.Serializer):
    id = serializers.UUIDField(help_text="实例记录 UUID")
    instance_id = serializers.CharField(help_text="上报的实例标识")
    service_id = serializers.UUIDField(help_text="所属服务 UUID")
    environment = serializers.CharField(allow_blank=True, help_text="部署环境")
    version = serializers.CharField(allow_blank=True, help_text="上报版本")


class InstancePage(PageResponseSerializer):
    published_examples = (
        {
            "count": 1,
            "items": [
                {
                    "id": "22222222-2222-4222-8222-222222222222",
                    "instance_id": "cart-01",
                    "service_id": "11111111-1111-4111-8111-111111111111",
                    "environment": "staging",
                    "version": "1.0",
                }
            ],
            "page": 1,
            "page_size": 20,
        },
    )

    items = Instance(many=True, help_text="当前页实例列表")


class Rates(serializers.Serializer):
    request_rate = serializers.FloatField(allow_null=True, help_text="每秒请求数，无数据时为空")
    error_rate = serializers.FloatField(allow_null=True, help_text="错误请求占比，无数据时为空")
    p95_ms = serializers.FloatField(allow_null=True, help_text="耗时第 95 百分位，毫秒，无样本时为空")
    p99_ms = serializers.FloatField(allow_null=True, help_text="耗时第 99 百分位，毫秒，无样本时为空")


class Point(Rates):
    timestamp = serializers.DateTimeField(help_text="采样时间，带时区的 ISO 8601")


class ServiceMetrics(Rates):
    published_examples = (
        {
            "service_id": "11111111-1111-4111-8111-111111111111",
            "environment": "",
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-01T00:30:00Z",
            "request_count": 1800,
            "error_count": 0,
            "timeseries": [{"timestamp": "2026-01-01T00:01:00Z", "request_rate": 1, "error_rate": 0, "p95_ms": 15, "p99_ms": 20}],
            "request_rate": 1,
            "error_rate": 0,
            "p95_ms": 15,
            "p99_ms": 20,
        },
    )

    service_id = serializers.UUIDField(help_text="服务记录 UUID")
    environment = serializers.CharField(allow_blank=True, help_text="环境，空串表示未限定")
    start = serializers.DateTimeField(help_text="查询起点，带时区的 ISO 8601")
    end = serializers.DateTimeField(help_text="查询终点，带时区的 ISO 8601")
    request_count = serializers.IntegerField(allow_null=True, help_text="请求总数，无统计时为空")
    error_count = serializers.IntegerField(allow_null=True, help_text="错误请求数，无统计时为空")
    timeseries = Point(many=True, help_text="窗口内按时间排列的统计采样点")


class Timing(serializers.Serializer):
    started_at = serializers.DateTimeField(help_text="开始时间，带时区的 ISO 8601")
    duration_ms = serializers.FloatField(help_text="耗时，毫秒")
    service_name = serializers.CharField(allow_blank=True, help_text="服务名称")
    status = serializers.CharField(help_text="执行状态")


class Trace(Timing):
    trace_id = serializers.CharField(help_text="调用链 ID")
    environment = serializers.CharField(allow_blank=True, help_text="部署环境")
    root_span_name = serializers.CharField(allow_blank=True, help_text="根跨度名称")
    span_count = serializers.IntegerField(help_text="跨度数量")


class Traces(serializers.Serializer):
    published_examples = (
        {
            "items": [
                {
                    "service_name": "cart",
                    "started_at": "2026-01-01T00:01:00Z",
                    "duration_ms": 15,
                    "status": "ok",
                    "trace_id": "0123456789abcdef",
                    "environment": "staging",
                    "root_span_name": "GET /cart",
                    "span_count": 1,
                }
            ],
            "next_cursor": None,
        },
    )

    items = Trace(many=True, help_text="本批可见调用摘要")
    next_cursor = serializers.CharField(allow_null=True, help_text="下一批游标，空值表示没有后续记录")


class Span(Timing):
    span_id = serializers.CharField(help_text="跨度 ID")
    parent_span_id = serializers.CharField(allow_null=True, allow_blank=True, help_text="父跨度 ID，根节点可为空")
    name = serializers.CharField(help_text="操作名称")
    kind = serializers.CharField(help_text="跨度类型")
    attributes = serializers.DictField(help_text="上报属性名及对应的属性值")


class TraceDetail(serializers.Serializer):
    published_examples = (
        {
            "trace_id": "0123456789abcdef",
            "service_name": "cart",
            "truncated": False,
            "spans": [
                {
                    "service_name": "cart",
                    "started_at": "2026-01-01T00:01:00Z",
                    "duration_ms": 15,
                    "status": "ok",
                    "span_id": "fedcba9876543210",
                    "parent_span_id": None,
                    "name": "GET /cart",
                    "kind": "server",
                    "attributes": {},
                }
            ],
        },
    )

    trace_id = serializers.CharField(help_text="调用链 ID")
    service_name = serializers.CharField(allow_blank=True, help_text="入口服务名")
    truncated = serializers.BooleanField(help_text="跨度明细是否不完整")
    spans = Span(many=True, help_text="可见跨度列表")


class Region(serializers.Serializer):
    id = serializers.IntegerField(help_text="云区域 ID")
    name = serializers.CharField(help_text="云区域名称")


class Regions(serializers.Serializer):
    published_examples = ({"count": 1, "items": [{"id": 1, "name": "默认区域"}], "page": 1, "page_size": 20},)

    count = serializers.IntegerField(required=False, help_text="分页请求返回的区域总数")
    page = serializers.IntegerField(required=False, help_text="分页请求的当前页码")
    page_size = serializers.IntegerField(required=False, help_text="分页请求的每页上限")
    items = Region(many=True, help_text="可供接入选择的云区域")


class Config(serializers.Serializer):
    published_examples = ({"environment": {}, "code": "exporters:\n  otlphttp:\n    endpoint: https://example.org:4318"},)

    environment = serializers.DictField(help_text="接入所需的环境变量名和值")
    code = serializers.CharField(allow_blank=True, help_text="目标语言和运行环境的接入代码")
