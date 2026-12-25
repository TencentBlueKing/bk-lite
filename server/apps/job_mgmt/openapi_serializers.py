"""作业管理统一 OpenAPI 网关请求契约。"""

from rest_framework import serializers

from apps.core.openapi.serializers import OpenAPIRequestSerializer, PageResponseSerializer
from apps.job_mgmt.constants import OverwriteStrategy
from apps.job_mgmt.openapi_responses import PublicParamResponseSerializer


class FileDistributeTargetSerializer(OpenAPIRequestSerializer):
    """文件分发目标引用；执行端只信任这里声明并校验过的标识。"""

    target_id = serializers.IntegerField(
        required=False,
        min_value=1,
        help_text="目标管理主机 ID。仅 target_source=manual 时填写，不要和 node_id 同时传。主机须已配置登录凭据",
    )
    node_id = serializers.CharField(
        required=False,
        max_length=100,
        help_text="节点管理主机 ID。仅 target_source=node_mgmt 时填写，不要和 target_id 同时传",
    )
    name = serializers.CharField(required=False, max_length=128, help_text="主机显示名称")
    ip = serializers.IPAddressField(required=False, help_text="主机 IP 地址")
    os = serializers.CharField(required=False, max_length=32, help_text="主机操作系统")


def _validate_target_source_ids(attrs):
    id_field = "target_id" if attrs["target_source"] == "manual" else "node_id"
    unexpected_id_field = "node_id" if id_field == "target_id" else "target_id"
    errors = {}
    for index, target in enumerate(attrs["target_list"]):
        if id_field not in target:
            errors[index] = {id_field: ["required"]}
        elif unexpected_id_field in target:
            errors[index] = {unexpected_id_field: ["not allowed for target_source"]}
    if errors:
        raise serializers.ValidationError({"target_list": errors})
    return attrs


_SOURCE_ID_LIMIT = 50


def _validate_file_distribute_request(attrs):
    """两种入口互斥：已上传 file_keys，或按目标来源从源主机拉取。"""
    attrs = _validate_target_source_ids(attrs)
    file_keys = attrs.get("file_keys") or []
    source_node_ids = attrs.get("source_node_ids") or []
    source_target_ids = attrs.get("source_target_ids") or []
    source_path = str(attrs.get("source_file_path") or "").strip()
    has_source = bool(source_node_ids or source_target_ids or source_path or "group_by_source" in attrs)
    if has_source and file_keys:
        raise serializers.ValidationError({"file_keys": ["file_keys 与源目标参数只能选一种"]})
    if not has_source:
        if not file_keys:
            raise serializers.ValidationError({"file_keys": ["required"]})
        return attrs

    errors = {}
    if not source_path:
        errors["source_file_path"] = ["required"]
    else:
        attrs["source_file_path"] = source_path
    mismatch = "源目标与当前目标来源不一致，请重新选择"
    if attrs["target_source"] == "node_mgmt":
        if source_target_ids:
            errors["source_target_ids"] = [mismatch]
        node_ids = [item for item in dict.fromkeys(str(item).strip() for item in source_node_ids) if item]
        if not node_ids:
            errors["source_node_ids"] = ["required"]
        else:
            attrs["source_node_ids"] = node_ids
            attrs.pop("source_target_ids", None)
            if "group_by_source" not in attrs:
                attrs["group_by_source"] = len(node_ids) > 1
    else:
        if source_node_ids:
            errors["source_node_ids"] = [mismatch]
        target_ids = list(dict.fromkeys(source_target_ids))
        if not target_ids:
            errors["source_target_ids"] = ["required"]
        else:
            attrs["source_target_ids"] = target_ids
            attrs.pop("source_node_ids", None)
            if "group_by_source" not in attrs:
                attrs["group_by_source"] = len(target_ids) > 1
    if errors:
        raise serializers.ValidationError(errors)
    return attrs


class FileDistributeRequestSerializer(OpenAPIRequestSerializer):
    """可信身份文件分发请求；团队身份只允许由网关注入。

    已上传文件传 file_keys。从源主机拉取时不传 file_keys，改为
    source_file_path，以及与 target_source 对应的 source_node_ids 或 source_target_ids。
    """

    published_examples = [
        {
            "name": "分发已上传文件",
            "file_keys": ["job-files/package.tar.gz"],
            "target_source": "manual",
            "target_list": [{"target_id": 1}],
            "target_path": "/tmp/patches/",
        },
        {
            "name": "分发已上传文件到节点",
            "file_keys": ["job-files/package.tar.gz"],
            "target_source": "node_mgmt",
            "target_list": [{"node_id": "node-dst"}],
            "target_path": "/tmp/patches/",
        },
        {
            "name": "从目标管理源主机拉取",
            "target_source": "manual",
            "source_target_ids": [2],
            "source_file_path": "/opt/app.tar",
            "target_list": [{"target_id": 1}],
            "target_path": "/tmp/patches/",
        },
        {
            "name": "从节点管理源主机拉取",
            "target_source": "node_mgmt",
            "source_node_ids": ["node-src"],
            "source_file_path": "/opt/app.tar",
            "target_list": [{"node_id": "node-dst"}],
            "target_path": "/tmp/patches/",
        },
    ]

    name = serializers.CharField(max_length=256, help_text="作业名称")
    file_keys = serializers.ListField(
        child=serializers.CharField(max_length=512),
        required=False,
        min_length=1,
        max_length=100,
        help_text="已上传文件的 file_key。与源主机拉取二选一；不传源目标时必填",
    )
    source_node_ids = serializers.ListField(
        child=serializers.CharField(max_length=100),
        required=False,
        allow_empty=False,
        max_length=_SOURCE_ID_LIMIT,
        help_text="节点管理源主机 ID。仅 target_source=node_mgmt 且从源主机拉取时填写",
    )
    source_target_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        allow_empty=False,
        max_length=_SOURCE_ID_LIMIT,
        help_text="目标管理源主机 ID。仅 target_source=manual 且从源主机拉取时填写",
    )
    source_file_path = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=512,
        help_text="源主机上的文件绝对路径。从源主机拉取时必填，不能和 file_keys 同时传",
    )
    group_by_source = serializers.BooleanField(
        required=False,
        help_text="多源时是否在目标路径下按源主机建子目录。不传时多源为 true，单源为 false",
    )
    target_source = serializers.ChoiceField(
        choices=["node_mgmt", "manual"],
        help_text="node_mgmt 只接受 node_id 和 source_node_ids；manual 只接受 target_id 和 source_target_ids",
    )
    target_list = serializers.ListField(
        child=FileDistributeTargetSerializer(),
        min_length=1,
        max_length=500,
        help_text="接收目标。node_mgmt 每项只填 node_id；manual 每项只填 target_id",
    )
    idempotency_key = serializers.CharField(required=False, max_length=128, help_text="同一组织和调用人提交同一请求的去重标识，重试时复用")
    target_path = serializers.CharField(max_length=512, help_text="接收路径")
    overwrite_strategy = serializers.ChoiceField(
        choices=[choice[0] for choice in OverwriteStrategy.CHOICES],
        required=False,
        default=OverwriteStrategy.OVERWRITE,
        help_text="目标已存在同名文件时的处理策略",
    )
    timeout = serializers.IntegerField(required=False, default=600, min_value=1, max_value=86400, help_text="作业执行超时秒数")

    def validate(self, attrs):
        return _validate_file_distribute_request(attrs)


class ScriptExecuteParamSerializer(OpenAPIRequestSerializer):
    """脚本位置参数；值允许为空以保留占位。"""

    name = serializers.CharField(max_length=128, help_text="位置参数名称")
    value = serializers.CharField(required=False, allow_blank=True, default="", help_text="参数值，传空字符串保留占位")


class ScriptExecuteRequestSerializer(OpenAPIRequestSerializer):
    """可信身份脚本执行请求；团队身份只允许由网关注入。

    两种互斥入口：
    - 内联：name + script_type + script_content
    - 脚本库：script_id（服务端按授权组织解析内容，忽略调用方传入的脚本正文）
    """

    published_examples = [{"script_id": 1, "target_source": "manual", "target_list": [{"target_id": 1}]}]

    name = serializers.CharField(required=False, allow_blank=True, default="", max_length=256, help_text="作业名称")
    target_source = serializers.ChoiceField(choices=["node_mgmt", "manual"], help_text="manual 使用目标管理的 target_id，node_mgmt 使用节点的 node_id")
    target_list = serializers.ListField(
        child=FileDistributeTargetSerializer(), min_length=1, max_length=500, help_text="已授权目标列表，标识字段与 target_source 匹配"
    )
    idempotency_key = serializers.CharField(required=False, max_length=128, help_text="同一组织和调用人提交同一请求的去重标识，重试时复用")
    script_id = serializers.IntegerField(required=False, min_value=1, help_text="脚本库 ID，指定后使用服务器保存的脚本内容")
    script_type = serializers.ChoiceField(
        required=False, allow_blank=True, default="", choices=["shell", "python", "powershell", "bat"], help_text="脚本解释器类型，内联执行必填"
    )
    script_content = serializers.CharField(required=False, allow_blank=True, default="", help_text="内联脚本正文，无 script_id 时必填")
    params = serializers.ListField(child=ScriptExecuteParamSerializer(), required=False, default=list, max_length=100, help_text="按脚本定义顺序传入的位置参数")
    timeout = serializers.IntegerField(required=False, default=600, min_value=1, max_value=86400, help_text="作业执行超时秒数")

    def validate(self, attrs):
        if attrs.get("script_id"):
            return _validate_target_source_ids(attrs)
        errors = {}
        if not (attrs.get("name") or "").strip():
            errors["name"] = ["required"]
        if not attrs.get("script_type"):
            errors["script_type"] = ["required"]
        if not attrs.get("script_content"):
            errors["script_content"] = ["required"]
        if errors:
            raise serializers.ValidationError(errors)
        return _validate_target_source_ids(attrs)


class AsyncCallbackContextSerializer(OpenAPIRequestSerializer):
    """调用方提供的异步完成回调上下文；令牌原样保存，不 trim。"""

    callback_url = serializers.URLField(max_length=1024, help_text="完成后回调地址，须满足出站策略")
    callback_token = serializers.CharField(max_length=256, trim_whitespace=False, help_text="回调令牌，同一执行重试时复用，不同执行不能共用")
    operator = serializers.CharField(max_length=128, help_text="回调上下文操作人，不用于授权")
    timeout = serializers.IntegerField(min_value=1, max_value=86400, help_text="回调超时秒数")


class AsyncScriptExecuteRequestSerializer(ScriptExecuteRequestSerializer):
    """脚本执行异步提交；完成后按 callback_context 回传结果。"""

    published_examples = [
        {
            "script_id": 1,
            "target_source": "manual",
            "target_list": [{"target_id": 1}],
            "callback_context": {
                "callback_url": "https://example.org/callback/",
                "callback_token": "<回调令牌>",
                "operator": "operator",
                "timeout": 3600,
            },
        }
    ]

    callback_context = AsyncCallbackContextSerializer(help_text="作业完成回调配置")


class AsyncAcceptedSerializer(OpenAPIRequestSerializer):
    """异步提交首次受理响应。"""

    published_examples = [{"accepted": True, "execution_id": "1"}]

    accepted = serializers.BooleanField(help_text="是否已受理，不表示作业执行成功")
    execution_id = serializers.CharField(help_text="执行 ID 字符串")


class JobStatusRequestSerializer(OpenAPIRequestSerializer):
    """批量查询作业状态；团队身份只允许由网关注入。"""

    pagination = "batch"
    published_examples = [{"task_ids": [1, 2]}]

    task_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), min_length=1, max_length=100, help_text="按给定顺序查询的任务 ID 列表，最多 100 项")


class JobDetailRequestSerializer(OpenAPIRequestSerializer):
    """查询单个作业详情；团队身份只允许由网关注入。"""

    published_examples = [{"task_id": 1}]

    task_id = serializers.IntegerField(min_value=1, help_text="需要查询的作业任务 ID")


class TargetListV2RequestSerializer(OpenAPIRequestSerializer):
    """统一网关目标列表 v2 请求；调用方身份与团队只由网关注入。"""

    published_examples = [{"page_size": 20}]

    name = serializers.CharField(required=False, allow_blank=True, max_length=128, default="", help_text="按主机名模糊匹配")
    ip = serializers.CharField(required=False, allow_blank=True, max_length=45, default="", help_text="按主机 IP 模糊匹配")
    os_type = serializers.ChoiceField(required=False, allow_blank=True, choices=["", "linux", "windows"], default="", help_text="精确匹配操作系统，空字符串不过滤")
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=100, default=20, help_text="每页数量，默认 20，最大 100")
    cursor = serializers.IntegerField(required=False, min_value=1, allow_null=True, default=None, help_text="上一页返回的 next_cursor，首次查询省略")


class ScriptListRequestSerializer(OpenAPIRequestSerializer):
    """分页查询当前授权组织的脚本库；团队身份只允许由网关注入。"""

    published_examples = [{"page": 1, "page_size": 20}]

    name = serializers.CharField(required=False, allow_blank=True, default="", max_length=128, help_text="按脚本名称筛选，空字符串不过滤")
    page = serializers.IntegerField(required=False, default=1, help_text="页码，从 1 开始")
    page_size = serializers.IntegerField(required=False, default=20, help_text="每页数量，默认 20，最大 100")

    def validate_page(self, value):
        return max(int(value), 1)

    def validate_page_size(self, value):
        return min(max(int(value), 1), 100)


class ScriptListItemResponseSerializer(OpenAPIRequestSerializer):
    """脚本库条目；id 用字符串，方便第三方把选项 key 直接回传执行接口。不含脚本内容。"""

    id = serializers.CharField(help_text="脚本 ID 字符串，执行时转为整数传给 script_id")
    name = serializers.CharField(help_text="脚本名称")
    description = serializers.CharField(allow_blank=True, help_text="脚本说明，空字符串表示未填写")
    script_type = serializers.CharField(help_text="脚本解释器类型")
    timeout = serializers.IntegerField(help_text="作业执行超时秒数")
    is_built_in = serializers.BooleanField(help_text="是否为内置脚本")
    params = PublicParamResponseSerializer(many=True, required=False, help_text="脚本声明的参数，敏感默认值已遮蔽")


class ScriptDescribeRequestSerializer(OpenAPIRequestSerializer):
    published_examples = [{"script_id": 1}]

    script_id = serializers.IntegerField(min_value=1, help_text="脚本库 ID")


class TargetSearchRequestSerializer(OpenAPIRequestSerializer):
    published_examples = [{"source": "manual", "page_size": 20}]

    keyword = serializers.CharField(required=False, allow_blank=True, default="", max_length=128, help_text="按主机名称或 IP 模糊匹配")
    source = serializers.ChoiceField(
        required=False,
        allow_blank=True,
        choices=["", "manual", "node_mgmt"],
        default="",
        help_text="manual 为作业目标，node_mgmt 为节点，目标列表必须指定来源，搜索可留空",
    )
    os_type = serializers.ChoiceField(required=False, allow_blank=True, choices=["", "linux", "windows"], default="", help_text="精确匹配操作系统，空字符串不过滤")
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=100, default=20, help_text="每页数量，默认 20，最大 100")
    cursor = serializers.CharField(required=False, allow_blank=True, default="", max_length=102, help_text="上一页返回的 next_cursor，首次查询省略")


class PlaybookListRequestSerializer(OpenAPIRequestSerializer):
    published_examples = [{"page": 1, "page_size": 20}]

    name = serializers.CharField(required=False, allow_blank=True, default="", max_length=128, help_text="按剧本名称模糊匹配")
    path = serializers.CharField(required=False, allow_blank=True, default="", max_length=256, help_text="按剧本包内文件路径匹配，使用正斜杠")
    page = serializers.IntegerField(required=False, default=1, help_text="页码，从 1 开始")
    page_size = serializers.IntegerField(required=False, default=20, help_text="每页数量，默认 20，最大 100")


class PlaybookExecuteRequestSerializer(OpenAPIRequestSerializer):
    published_examples = [{"playbook_id": 1, "target_source": "manual", "target_list": [{"target_id": 1}]}]

    name = serializers.CharField(required=False, allow_blank=True, default="", max_length=256, help_text="作业名称")
    target_source = serializers.ChoiceField(choices=["manual"], help_text="剧本只支持目标管理主机 manual")
    target_list = serializers.ListField(
        child=FileDistributeTargetSerializer(), min_length=1, max_length=500, help_text="已授权目标列表，标识字段与 target_source 匹配"
    )
    playbook_id = serializers.IntegerField(required=False, min_value=1, help_text="当前组织的剧本 ID，执行时必填")
    script_id = serializers.IntegerField(required=False, min_value=1, help_text="兼容字段，执行剧本时请勿传入")
    script_content = serializers.CharField(required=False, allow_blank=True, default="", help_text="兼容字段，执行剧本时留空")
    playbook_version = serializers.CharField(required=False, allow_blank=True, default="", max_length=32, help_text="指定版本标签，空字符串使用当前版本")
    params = serializers.ListField(
        child=serializers.DictField(),
        required=False,
        default=list,
        max_length=100,
        help_text="剧本参数对象，name 指定名称、value 指定值、is_modified 表示是否覆盖默认值",
    )
    timeout = serializers.IntegerField(required=False, default=600, min_value=1, max_value=86400, help_text="作业执行超时秒数")

    def validate(self, attrs):
        modes = [bool(attrs.get("script_id")), bool(attrs.get("playbook_id")), bool(attrs.get("script_content"))]
        if sum(modes) != 1 or not attrs.get("playbook_id"):
            raise serializers.ValidationError("script_id、playbook_id、script_content 只能有一个")
        return _validate_target_source_ids(attrs)


class ExecutionHistoryRequestSerializer(OpenAPIRequestSerializer):
    published_examples = [{"days": 7, "limit": 20}]

    script_id = serializers.IntegerField(required=False, min_value=1, help_text="限定脚本库 ID")
    scheduled_task_id = serializers.IntegerField(required=False, min_value=1, help_text="限定定时任务 ID")
    days = serializers.IntegerField(required=False, default=7, min_value=1, max_value=3650, help_text="从当前时间回溯的天数")
    limit = serializers.IntegerField(required=False, default=20, min_value=1, max_value=100, help_text="每次返回的记录上限")
    cursor = serializers.IntegerField(required=False, min_value=1, help_text="上一页返回的 next_cursor，首次查询省略")


class ScriptListResponseSerializer(PageResponseSerializer):
    """脚本库分页结果。"""

    published_examples = [
        {
            "page": 1,
            "page_size": 20,
            "count": 1,
            "items": [{"id": "1", "name": "检查主机", "script_type": "shell", "timeout": 60, "params": [], "description": "", "is_built_in": False}],
        }
    ]

    items = ScriptListItemResponseSerializer(many=True, help_text="本页脚本，省略脚本正文")
