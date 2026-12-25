"""apm 对外暴露专用 serializer（schema 即契约，字段只增不删不改名）。"""

from rest_framework import serializers

from apps.core.openapi.serializers import OpenAPIDateTimeField, OpenAPIRequestSerializer, PaginatedRequestSerializer


class ApmPageQuerySerializer(PaginatedRequestSerializer):
    published_examples = ({"page": 1, "page_size": 20},)

    page = serializers.IntegerField(required=False, default=1, min_value=1, help_text="页码，从 1 开始")
    page_size = serializers.IntegerField(required=False, default=20, min_value=1, help_text="每页数量上限，默认 20，最大 500")
    keyword = serializers.CharField(required=False, default="", allow_blank=True, max_length=128, help_text="应用、服务名称或实例标识的查询关键词，空串不筛选")


class ApmApplicationQuerySerializer(ApmPageQuerySerializer):
    """APM 应用列表。组织身份只允许由网关注入。"""


class ApmServiceQuerySerializer(ApmPageQuerySerializer):
    """APM 服务列表。组织身份只允许由网关注入。"""

    application_id = serializers.CharField(required=False, max_length=128, help_text="应用业务标识，按原值精确匹配")


class ApmInstanceQuerySerializer(ApmPageQuerySerializer):
    """APM 服务实例列表。组织身份只允许由网关注入。"""

    application_id = serializers.CharField(required=False, max_length=128, help_text="应用业务标识，按原值精确匹配")


class ApmServiceMetricQuerySerializer(OpenAPIRequestSerializer):
    """服务请求量、错误率和耗时。时间窗最长 7 天。"""

    published_examples = ({"start": "2026-01-01T00:00:00Z", "end": "2026-01-01T00:30:00Z", "service_id": "11111111-1111-4111-8111-111111111111"},)

    service_id = serializers.CharField(max_length=64, help_text="服务记录 UUID")
    start = OpenAPIDateTimeField(help_text="查询起点，ISO 8601，无时区按北京时间")
    end = OpenAPIDateTimeField(help_text="查询终点，ISO 8601，无时区按北京时间")
    environment = serializers.CharField(required=False, default="", allow_blank=True, max_length=256, help_text="部署环境名称")


class ApmTraceQuerySerializer(OpenAPIRequestSerializer):
    """调用摘要。时间窗最长 1 小时，单次最多 100 条。"""

    published_examples = ({"start": "2026-01-01T00:00:00Z", "end": "2026-01-01T00:30:00Z", "limit": 20},)

    start = OpenAPIDateTimeField(help_text="查询起点，ISO 8601，无时区按北京时间")
    end = OpenAPIDateTimeField(help_text="查询终点，ISO 8601，无时区按北京时间")
    service_id = serializers.CharField(required=False, max_length=64, help_text="服务记录 UUID")
    status = serializers.ChoiceField(choices=("ok", "error"), required=False, help_text="调用结果，ok 表示正常，error 表示异常")
    limit = serializers.IntegerField(required=False, default=20, min_value=1, max_value=100, help_text="每次最多返回的调用条数")
    cursor = serializers.CharField(required=False, max_length=512, help_text="上一批 next_cursor 的原值；首次请求省略")


class ApmTraceDetailQuerySerializer(OpenAPIRequestSerializer):
    """单条调用。跨组织按不存在处理。"""

    published_examples = ({"trace_id": "0123456789abcdef"},)

    trace_id = serializers.RegexField(r"^[0-9a-fA-F]{16}(?:[0-9a-fA-F]{16})?$", help_text="调用链十六进制标识，16 或 32 位")


class ApmApplicationCreateSerializer(OpenAPIRequestSerializer):
    """接入页创建应用。组织归属强制为令牌绑定组织。"""

    published_examples = ({"application_id": "store", "name": "商城"},)

    application_id = serializers.RegexField(regex=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$", max_length=128, help_text="应用业务标识，按原值精确匹配")
    name = serializers.CharField(max_length=128, help_text="应用显示名称")
    description = serializers.CharField(required=False, allow_blank=True, max_length=512, help_text="应用说明，允许空串")


class ApmApplicationResponseSerializer(serializers.Serializer):
    published_examples = ({"id": "11111111-1111-4111-8111-111111111111", "application_id": "store", "name": "商城", "description": ""},)

    id = serializers.UUIDField(help_text="应用记录 UUID")
    application_id = serializers.CharField(max_length=128, help_text="应用业务标识，按原值精确匹配")
    name = serializers.CharField(max_length=128, help_text="应用显示名称")
    description = serializers.CharField(allow_blank=True, max_length=512, help_text="应用说明，允许空串")


class ApmApplicationPageResponseSerializer(serializers.Serializer):
    published_examples = (
        {
            "count": 1,
            "items": [{"id": "11111111-1111-4111-8111-111111111111", "application_id": "store", "name": "商城", "description": ""}],
            "page": 1,
            "page_size": 20,
        },
    )

    count = serializers.IntegerField(min_value=0, help_text="授权范围内匹配的应用总数")
    page = serializers.IntegerField(min_value=1, help_text="页码，从 1 开始")
    page_size = serializers.IntegerField(min_value=1, help_text="每页数量上限，默认 20，最大 500")
    items = ApmApplicationResponseSerializer(many=True, help_text="当前页的应用")


class ApmIntegrationRegionQuerySerializer(PaginatedRequestSerializer):
    """接入页可选云区域，以及该区域能否接收遥测。调用仍须绑定组织。"""

    published_examples = ({"page": 1, "page_size": 20},)

    page = serializers.IntegerField(required=False, min_value=1, help_text="页码，从 1 开始。不传两个分页参数时兼容旧版全量区域选择器")
    page_size = serializers.IntegerField(required=False, min_value=1, help_text="分页时默认每页 20，最大 500")


class ApmIntegrationConfigSerializer(OpenAPIRequestSerializer):
    """按语言、运行时和云区域生成接入配置，不保存。"""

    published_examples = (
        {
            "application_id": "store",
            "cloud_region_id": 1,
            "language": "collector",
            "runtime": "host",
            "service_name": "cart",
            "environment": "staging",
        },
    )

    application_id = serializers.CharField(max_length=128, help_text="应用业务标识，按原值精确匹配")
    cloud_region_id = serializers.IntegerField(min_value=1, help_text="接入目标云区域 ID")
    language = serializers.ChoiceField(
        choices=("python", "nodejs", "java", "go", "dotnet", "php", "obi", "ruby", "cpp", "erlang", "swift", "collector"), help_text="探针使用的语言或采集方式"
    )
    runtime = serializers.ChoiceField(choices=("kubernetes", "docker", "host", "other"), help_text="部署运行环境")
    service_name = serializers.CharField(max_length=256, help_text="上报的服务名称")
    service_version = serializers.CharField(required=False, allow_blank=True, max_length=256, help_text="服务版本")
    environment = serializers.CharField(max_length=256, allow_blank=True, help_text="部署环境名称")
    sample_rate = serializers.IntegerField(required=False, default=100, min_value=1, max_value=100, help_text="采样率，百分比，100 表示全部采集")
    probe_platform = serializers.ChoiceField(choices=("linux", "windows"), required=False, default="linux", help_text="探针所在的操作系统")
    process_executable = serializers.CharField(required=False, allow_blank=True, default="", max_length=4096, help_text="进程可执行文件路径，按探针类型提供")

    def validate(self, attrs):
        from apps.apm.services.probe_artifacts import ProbeSelectionError, validate_probe_selection
        from apps.apm.utils.locale_text import serializer_text

        try:
            validate_probe_selection(
                language=attrs["language"],
                runtime=attrs["runtime"],
                probe_platform=attrs.get("probe_platform", "linux"),
                process_executable=attrs.get("process_executable", ""),
            )
        except ProbeSelectionError as exc:
            raise serializers.ValidationError(serializer_text(self, f"error.{exc.code}")) from exc
        return attrs
