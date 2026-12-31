"""log 对外暴露专用 serializer（schema 即契约，字段只增不删不改名）。"""

from rest_framework import serializers

from apps.core.openapi.serializers import OpenAPIDateTimeField, OpenAPIRequestSerializer, PaginatedRequestSerializer
from apps.log.utils.locale_text import serializer_text


class LogGroupQuerySerializer(PaginatedRequestSerializer):
    published_examples = [{"page": 1, "page_size": 20}]
    page = serializers.IntegerField(required=False, default=1, min_value=1, help_text="页码，从 1 开始")
    page_size = serializers.IntegerField(required=False, default=20, min_value=1, help_text="每页记录数，默认 20，超过 500 时按 500 返回")
    keyword = serializers.CharField(required=False, default="", allow_blank=True, max_length=128, help_text="按分组名称模糊匹配，留空查询全部可见分组")


class LogSearchQuerySerializer(OpenAPIRequestSerializer):
    pagination = "cursor"
    published_examples = [{"log_group_id": "app", "start": "2026-01-01T00:00:00Z", "end": "2026-01-01T00:30:00Z", "query": "ERROR", "limit": 20}]
    log_group_id = serializers.CharField(max_length=200, help_text="当前组织可见的日志分组 ID，来自 log/groups")
    start = OpenAPIDateTimeField(help_text="检索起点，ISO 8601，无时区时按北京时间")
    end = OpenAPIDateTimeField(help_text="检索终点，ISO 8601，无时区时按北京时间，须晚于起点且跨度不超过 1 小时")
    query = serializers.CharField(
        required=False,
        default="*",
        max_length=512,
        help_text='LogsQL。默认匹配全部。裸词检索正文，结构化字段精确匹配用 service:="api" 这样的表达式，字段名取自日志记录的 fields。单独的 ERROR、WARN 等级别词会同时匹配 level 字段和正文。',
    )
    limit = serializers.IntegerField(required=False, default=20, min_value=1, max_value=100, help_text="每页条数，默认 20，最多 100")
    distinct_by = serializers.CharField(
        required=False, max_length=64, help_text="按 fields 中指定字段对整个查询窗口去重，只返回 aggregation 统计，省略游标。complete 表示是否覆盖全部行，missing 为无有效键的行数。"
    )
    cursor = serializers.CharField(
        required=False, default="", allow_blank=True, max_length=512, help_text="首页省略，后续原样传入上一页 next_cursor。15 分钟有效，其他参数保持不变"
    )


class LogCollectTypeQuerySerializer(LogGroupQuerySerializer):
    keyword = serializers.CharField(required=False, default="", allow_blank=True, max_length=128, help_text="按采集类型名称或描述模糊匹配，留空查询全部")


class LogCollectInstanceCreateSerializer(OpenAPIRequestSerializer):
    published_examples = [{"collect_type_id": 1, "instances": [{"instance_id": "app", "instance_name": "应用日志", "node_ids": ["node-1"]}]}]
    collect_type_id = serializers.IntegerField(min_value=1, help_text="采集类型 ID，来自 log/collect-types")
    instances = serializers.ListField(
        child=serializers.DictField(help_text="采集实例参数，字段由采集类型决定"),
        allow_empty=False,
        help_text="实例清单。instance_id 为实例 ID，instance_name 为名称，node_ids 只填一个本组织节点 ID。组织由令牌决定",
    )
    configs = serializers.ListField(
        child=serializers.DictField(help_text="单个采集器配置对象"), required=False, default=list, help_text="采集配置清单，按采集类型的 fields 填写，content 为配置内容"
    )


class LogCollectConfigUpdateSerializer(OpenAPIRequestSerializer):
    published_examples = [{"instance_id": "app", "collect_type_id": 1, "child": {"id": "config-1", "content": {"path": "/var/log/app.log"}}}]
    instance_id = serializers.CharField(max_length=200, help_text="待更新的采集实例 ID")
    collect_type_id = serializers.IntegerField(min_value=1, help_text="该实例所属的采集类型 ID")
    child = serializers.DictField(required=False, help_text="子配置。id 为本实例的配置 ID，content 为配置内容。与 base 至少提供一项")
    base = serializers.DictField(required=False, help_text="基础配置。id 为本实例的配置 ID，content 为配置内容。与 child 至少提供一项")

    def validate(self, attrs):
        if not attrs.get("child") and not attrs.get("base"):
            raise serializers.ValidationError(serializer_text(self, "error.collect_config_child_or_base"))
        return attrs


class LogCollectInstanceDeleteSerializer(OpenAPIRequestSerializer):
    published_examples = [{"instance_ids": ["app"]}]
    instance_ids = serializers.ListField(
        child=serializers.CharField(max_length=200, help_text="采集实例 ID"), allow_empty=False, help_text="要移除的实例 ID 列表，自动去重，所有实例均须属于当前组织"
    )


class LogK8sCollectorCreateSerializer(OpenAPIRequestSerializer):
    published_examples = [{"collect_type_id": 2, "name": "cluster-a"}]
    collect_type_id = serializers.IntegerField(min_value=1, help_text="Kubernetes 日志采集类型 ID")
    name = serializers.CharField(max_length=200, help_text="用于识别集群的采集实例名称")
    instance_id = serializers.CharField(required=False, allow_blank=False, max_length=200, help_text="采集实例 ID，省略时使用名称")


class K8sDaemonSetTolerationSerializer(OpenAPIRequestSerializer):
    key = serializers.CharField(help_text="节点污点键")
    effect = serializers.ChoiceField(choices=("NoSchedule", "NoExecute"), help_text="需容忍的污点效果，分别表示禁止调度或驱逐")
    value = serializers.CharField(required=False, allow_blank=True, help_text="匹配的污点值，允许为空")


class LogK8sSettingSerializer(OpenAPIRequestSerializer):
    published_examples = [{"instance_id": "cluster-a", "runtime_profile": "standard", "namespace_patterns": "prod-*"}]
    instance_id = serializers.CharField(max_length=200, help_text="Kubernetes 采集实例 ID")
    runtime_profile = serializers.ChoiceField(choices=("standard", "docker", "custom"), help_text="运行环境，分别为标准、Docker 或自定义路径")
    host_log_path = serializers.CharField(required=False, allow_blank=True, max_length=500, help_text="节点 Pod 日志根目录的绝对路径，custom 模式必填")
    docker_container_log_path = serializers.CharField(required=False, allow_blank=True, max_length=500, help_text="custom 模式可选的 Docker 容器日志目录绝对路径")
    namespace_patterns = serializers.CharField(required=False, allow_blank=True, max_length=2000, help_text="命名空间匹配模式，每行一个，支持 * 和 ?，留空不限")
    pod_patterns = serializers.CharField(required=False, allow_blank=True, max_length=2000, help_text="Pod 名匹配模式，每行一个，支持 * 和 ?，留空不限")
    tolerations = serializers.ListField(
        child=K8sDaemonSetTolerationSerializer(), required=False, max_length=16, help_text="DaemonSet 容忍项，最多 16 条，省略时保留原值"
    )


class LogK8sInstallCommandSerializer(OpenAPIRequestSerializer):
    published_examples = [{"instance_id": "cluster-a", "cloud_region_id": 1}]
    instance_id = serializers.CharField(max_length=200, help_text="Kubernetes 采集实例 ID")
    cloud_region_id = serializers.IntegerField(min_value=1, help_text="安装目标云区域 ID")
    image_registry_prefix = serializers.CharField(required=False, allow_blank=True, max_length=200, help_text="可选的镜像仓库前缀")
    tolerations = serializers.ListField(
        child=K8sDaemonSetTolerationSerializer(), required=False, max_length=16, help_text="生成命令前保存的 DaemonSet 容忍项，最多 16 条，省略时沿用已保存配置"
    )


class LogK8sStatusQuerySerializer(OpenAPIRequestSerializer):
    published_examples = [{"instance_id": "cluster-a"}]
    instance_id = serializers.CharField(max_length=200, help_text="要检查上报状态的 Kubernetes 采集实例 ID")
