from rest_framework import serializers

from apps.core.openapi.serializers import OpenAPIRequestSerializer, PageResponseSerializer
from apps.workflow.services.validation_messages import render_known_message


class WorkflowTriggerInvokeRequestSerializer(OpenAPIRequestSerializer):
    published_examples = [{"trigger_id": "12345678-1234-1234-1234-123456789abc", "idempotency_key": "demo-run-1", "inputs": {}}]

    trigger_id = serializers.UUIDField(help_text="已启用的 Webhook 触发器 UUID")
    idempotency_key = serializers.CharField(max_length=128, help_text="同一触发器内的请求唯一标识，重试时保持不变")
    inputs = serializers.DictField(required=False, default=dict, help_text="以流程输入定义中的字段名为键的 JSON 对象，默认无输入")

    def validate_inputs(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError(render_known_message(self.context.get("request"), "必须是 JSON 对象"))
        return value


class WorkflowWebhookTestRequestSerializer(OpenAPIRequestSerializer):
    published_examples = [{"token": "<临时监听令牌>", "body": {"message": "测试"}}]

    token = serializers.CharField(max_length=2048, trim_whitespace=True, help_text="临时监听会话令牌，禁止记录或转发")
    body = serializers.DictField(required=False, default=dict, help_text="按触发器约定提交的测试事件对象")

    def validate_body(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError(render_known_message(self.context.get("request"), "必须是 JSON 对象"))
        return value


class WorkflowListRequestSerializer(OpenAPIRequestSerializer):
    """分页查询当前授权组织可执行的已发布流程；团队身份只允许由网关注入。"""

    published_examples = [{"page": 1, "page_size": 20}]

    name = serializers.CharField(required=False, allow_blank=True, default="", max_length=120, help_text="流程名称或描述的模糊匹配词，空值不过滤")
    page = serializers.IntegerField(required=False, default=1, help_text="页码，从 1 开始")
    page_size = serializers.IntegerField(required=False, default=20, help_text="每页流程数，默认 20，最大 100")

    def validate_page(self, value):
        return max(int(value), 1)

    def validate_page_size(self, value):
        return min(max(int(value), 1), 100)


class WorkflowListItemSerializer(OpenAPIRequestSerializer):
    """编排中心流程条目；id 用字符串，方便第三方把选项 key 回传执行接口。"""

    id = serializers.CharField(help_text="流程 ID 字符串，执行时作为 workflow_id")
    name = serializers.CharField(help_text="流程名称")
    description = serializers.CharField(allow_blank=True, help_text="流程说明，空字符串表示未填写")
    current_version = serializers.IntegerField(help_text="当前生效的发布版本号")
    enabled = serializers.BooleanField(help_text="流程是否已启用")


class WorkflowListResponseSerializer(PageResponseSerializer):
    published_examples = [
        {"page": 1, "page_size": 20, "count": 1, "items": [{"id": "12", "name": "巡检", "description": "", "current_version": 1, "enabled": True}]}
    ]

    items = WorkflowListItemSerializer(many=True, help_text="当前页可执行的流程，按更新时间和 ID 降序")


class WorkflowAsyncCallbackContextSerializer(OpenAPIRequestSerializer):
    callback_url = serializers.URLField(max_length=1024, help_text="终态通知的回调地址，须符合出站访问策略")
    callback_token = serializers.CharField(max_length=256, trim_whitespace=False, help_text="回调令牌，同时用于识别重试。不同执行不可复用")
    operator = serializers.CharField(max_length=128, help_text="回调上下文中的操作人，不作为执行授权依据")
    timeout = serializers.IntegerField(min_value=1, max_value=86400, help_text="等待回调的超时秒数")


class WorkflowExecuteAsyncRequestSerializer(OpenAPIRequestSerializer):
    """按流程 ID 异步启动编排中心流程；完成后按 callback_context 回传。"""

    published_examples = [
        {
            "workflow_id": "12",
            "callback_context": {
                "callback_url": "https://example.org/callback/",
                "callback_token": "<回调令牌>",
                "operator": "operator",
                "timeout": 3600,
            },
        }
    ]

    workflow_id = serializers.CharField(max_length=32, help_text="已发布流程的 ID 字符串")
    inputs = serializers.DictField(required=False, default=dict, help_text="以流程输入定义中的字段名为键的 JSON 对象，默认无输入")
    callback_context = WorkflowAsyncCallbackContextSerializer(help_text="流程终态通知配置")

    def validate_inputs(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError(render_known_message(self.context.get("request"), "必须是 JSON 对象"))
        return value


class WorkflowExecuteAsyncResponseSerializer(OpenAPIRequestSerializer):
    published_examples = [{"accepted": True, "execution_id": "443e4b08-754a-42c3-bec0-ee0e0c87e9c7"}]

    accepted = serializers.BooleanField(help_text="执行请求是否已受理，不代表执行成功")
    execution_id = serializers.CharField(help_text="流程执行记录 ID，可用于核对重试结果")


class WorkflowTriggerResponseSerializer(serializers.Serializer):
    published_examples = [
        {"created": True, "execution_id": "443e4b08-754a-42c3-bec0-ee0e0c87e9c7", "status": "ACCEPTED"},
        {"created": True, "execution_id": "443e4b08-754a-42c3-bec0-ee0e0c87e9c7", "status": "SUCCEEDED", "response": {"download_url": "/reports/1"}},
    ]

    execution_id = serializers.CharField(help_text="本次受理或重用的执行记录 ID")
    created = serializers.BooleanField(help_text="是否创建新执行，幂等重试返回 false")
    status = serializers.ChoiceField(choices=["ACCEPTED", "SUCCEEDED"], help_text="ACCEPTED 表示已受理，SUCCEEDED 表示已等待执行成功")
    response = serializers.JSONField(required=False, allow_null=True, help_text="仅等待模式返回，内容由流程输出定义决定，可为空")


class WorkflowWebhookTestResponseSerializer(serializers.Serializer):
    published_examples = [{"captured": True}]

    captured = serializers.BooleanField(help_text="临时监听会话是否已收到测试事件")
