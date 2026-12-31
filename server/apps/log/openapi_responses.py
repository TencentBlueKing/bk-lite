"""日志网关成功响应。字段均位于统一响应的 data 下。"""

from rest_framework import serializers

from apps.core.openapi.serializers import PageResponseSerializer
from apps.log.openapi_serializers import K8sDaemonSetTolerationSerializer


class LogGroupItem(serializers.Serializer):
    id = serializers.CharField(help_text="日志分组 ID，供检索时指定分组")
    name = serializers.CharField(help_text="分组名称")


class LogGroupResponseSerializer(PageResponseSerializer):
    published_examples = [{"count": 1, "page": 1, "page_size": 20, "items": [{"id": "app", "name": "应用日志"}]}]
    items = LogGroupItem(many=True, help_text="按分组名、ID 升序排列的可见分组")


class LogEventTime(serializers.JSONField):
    published_schema = {"type": ["string", "number"]}


class LogEventField(serializers.JSONField):
    published_schema = {"type": ["string", "number", "boolean"]}


class LogEventItem(serializers.Serializer):
    message = serializers.CharField(allow_blank=True, max_length=2048, help_text="日志正文，最多 2048 个字符，缺失时为空字符串")
    time = LogEventTime(required=False, help_text="事件原始时间，通常是 UTC 时间字符串，也可能是源端数值时间戳，缺失时省略")
    fields = serializers.DictField(child=LogEventField(), help_text="动态字段，最多 32 个，键名最长 64 个字符，字符串值最长 512 个字符")
    truncated = serializers.BooleanField(help_text="正文或附加字段是否触及长度或数量限制，或存在被省略的复杂值")


class LogDistinctResult(serializers.Serializer):
    field = serializers.CharField(help_text="去重字段")
    rows = serializers.IntegerField(help_text="已扫描行数")
    unique = serializers.IntegerField(help_text="已扫描行中非空标量的唯一值数")
    missing = serializers.IntegerField(help_text="缺字段或没有可用标量值的行数")
    complete = serializers.BooleanField(help_text="是否已扫描整个窗口")


class LogSearchResponseSerializer(serializers.Serializer):
    aggregation = LogDistinctResult(required=False, help_text="指定 distinct_by 时返回，覆盖不完整时仅代表已扫描部分")
    published_examples = [
        {
            "limit": 20,
            "items": [{"time": "2026-01-01T00:10:00Z", "message": "ERROR", "fields": {}, "truncated": False}],
            "has_more": False,
            "next_cursor": None,
        }
    ]
    items = LogEventItem(many=True, help_text="按事件时间降序排列的本页日志，同一时刻按日志流和正文排序")
    limit = serializers.IntegerField(help_text="本次生效的每页条数上限，受存储查询上限约束")
    has_more = serializers.BooleanField(help_text="是否检测到更多日志")
    next_cursor = serializers.CharField(allow_null=True, help_text="下一页 cursor，末页为 null。日志位置变化或游标过期时须从首页重试")


class LogCollectTypeItem(serializers.Serializer):
    id = serializers.IntegerField(help_text="采集类型 ID")
    name = serializers.CharField(help_text="采集类型名称")
    collector = serializers.CharField(help_text="执行采集的插件名称")
    description = serializers.CharField(allow_blank=True, help_text="采集类型用途，允许为空")
    display_category = serializers.CharField(allow_blank=True, help_text="界面显示分类，未分类时为空")
    fields = serializers.ListField(child=serializers.DictField(help_text="插件定义的字段描述"), help_text="采集类型定义的配置字段列表，name 表示字段名，其他属性由插件定义")


class LogCollectTypeResponseSerializer(PageResponseSerializer):
    published_examples = [
        {
            "count": 1,
            "page": 1,
            "page_size": 20,
            "items": [{"id": 1, "name": "file", "collector": "Vector", "description": "", "display_category": "", "fields": [{"name": "path"}]}],
        }
    ]
    items = LogCollectTypeItem(many=True, help_text="按 ID 升序排列的本页采集类型")


class LogInstanceBatchResponseSerializer(serializers.Serializer):
    published_examples = [{"instance_ids": ["app"]}]
    instance_ids = serializers.ListField(child=serializers.CharField(help_text="采集实例 ID"), help_text="本次创建或移除的实例 ID 清单")


class LogInstanceResponseSerializer(serializers.Serializer):
    published_examples = [{"instance_id": "cluster-a"}]
    instance_id = serializers.CharField(help_text="本次操作的采集实例 ID")


class LogK8sSettingResponseSerializer(LogInstanceResponseSerializer):
    published_examples = [
        {
            "instance_id": "cluster-a",
            "unknown": False,
            "runtime_profile": "standard",
            "host_log_path": None,
            "docker_container_log_path": None,
            "namespace_patterns": ["prod-*"],
            "pod_patterns": [],
            "tolerations": None,
        }
    ]
    unknown = serializers.BooleanField(help_text="是否尚未配置采集范围。保存成功后为 false")
    runtime_profile = serializers.ChoiceField(choices=("standard", "docker", "custom"), help_text="已保存的运行环境")
    host_log_path = serializers.CharField(allow_null=True, help_text="节点 Pod 日志绝对路径，使用默认配置时为 null")
    docker_container_log_path = serializers.CharField(allow_null=True, help_text="Docker 容器日志目录，未设置时为 null")
    namespace_patterns = serializers.ListField(child=serializers.CharField(help_text="命名空间匹配模式"), help_text="去重后的命名空间模式列表，空数组表示不限")
    pod_patterns = serializers.ListField(child=serializers.CharField(help_text="Pod 匹配模式"), help_text="去重后的 Pod 模式列表，空数组表示不限")
    tolerations = serializers.ListField(child=K8sDaemonSetTolerationSerializer(), allow_null=True, help_text="已保存的 DaemonSet 容忍项，未设置时为 null")


class LogK8sInstallCommandResponseSerializer(serializers.Serializer):
    published_examples = [{"install_command": "<仅向获授权的调用方返回>"}]
    install_command = serializers.CharField(help_text="供集群管理员执行的安装命令，含临时凭据，请勿记录或转发")


class LogK8sStatusResponseSerializer(serializers.Serializer):
    published_examples = [{"status": "pending"}]
    status = serializers.ChoiceField(choices=("success", "pending"), help_text="success 表示已上报，pending 表示尚未检测到上报")
