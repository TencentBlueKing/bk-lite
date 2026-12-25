"""作业管理公开响应，字段保留已发布的类型与可选性。"""

from rest_framework import serializers

from apps.core.openapi.serializers import PageResponseSerializer


class PublicParamResponseSerializer(serializers.Serializer):
    name = serializers.CharField(allow_blank=True, help_text="参数名称")
    required = serializers.BooleanField(help_text="是否必填")
    type = serializers.CharField(help_text="参数类型，缺省 text")
    options = serializers.ListField(help_text="可选值列表，格式由参数类型决定")
    has_default = serializers.BooleanField(help_text="是否配置了默认值")
    encrypted = serializers.BooleanField(help_text="默认值是否加密存储")
    default = serializers.JSONField(required=False, help_text="仅有默认值时返回，加密参数仅显示掩码")


class ScriptDescribeResponseSerializer(serializers.Serializer):
    published_examples = [{"id": "1", "name": "检查主机", "script_type": "shell", "timeout": 60, "params": []}]

    id = serializers.CharField(help_text="脚本 ID 字符串")
    name = serializers.CharField(help_text="脚本名称")
    script_type = serializers.CharField(help_text="脚本解释器类型")
    timeout = serializers.IntegerField(help_text="默认超时秒数")
    params = PublicParamResponseSerializer(many=True, help_text="脚本的参数定义")


class TaskAcceptedResponseSerializer(serializers.Serializer):
    published_examples = [{"task_id": 1}]

    task_id = serializers.IntegerField(help_text="任务 ID，可查询状态或详情，不代表任务已完成")
    idempotent_replay = serializers.BooleanField(required=False, help_text="幂等重试复用原任务时返回 true")


class TargetResponseSerializer(serializers.Serializer):
    target_id = serializers.IntegerField(help_text="目标管理主机 ID")
    name = serializers.CharField(help_text="目标名称")
    ip = serializers.CharField(help_text="目标 IP 地址")
    os_type = serializers.CharField(help_text="目标操作系统类型")
    cloud_region_id = serializers.IntegerField(allow_null=True, help_text="所属云区域 ID，未配置时为空")


class TargetCursorResponseSerializer(serializers.Serializer):
    published_examples = [
        {
            "items": [{"target_id": 1, "name": "web-01", "ip": "192.0.2.1", "os_type": "linux", "cloud_region_id": None}],
            "next_cursor": None,
            "has_more": False,
        }
    ]

    items = TargetResponseSerializer(many=True, help_text="本页可见目标，按目标 ID 降序")
    next_cursor = serializers.IntegerField(allow_null=True, help_text="下一页游标，末页为空")
    has_more = serializers.BooleanField(help_text="是否还有下一页")


class TargetHitResponseSerializer(serializers.Serializer):
    source = serializers.ChoiceField(choices=["manual", "node_mgmt"], help_text="manual 表示作业目标，node_mgmt 表示节点")
    id = serializers.CharField(help_text="主机 ID 字符串，结合来源使用")
    name = serializers.CharField(help_text="主机名称")
    ip = serializers.CharField(help_text="主机 IP 地址")
    os = serializers.CharField(allow_blank=True, help_text="操作系统标识，未知时为空字符串")


class TargetSearchResponseSerializer(serializers.Serializer):
    published_examples = [
        {
            "hits": [{"source": "manual", "id": "1", "name": "web-01", "ip": "192.0.2.1", "os": "linux"}],
            "count": 1,
            "next_cursor": None,
            "has_more": False,
        }
    ]

    hits = TargetHitResponseSerializer(many=True, help_text="本页命中的主机，先作业目标后节点")
    count = serializers.IntegerField(help_text="各来源限量查询后合并的候选数，可大于本页 hits 条数。是否可继续请查看 has_more")
    has_more = serializers.BooleanField(help_text="是否还有下一页")
    next_cursor = serializers.CharField(allow_null=True, help_text="下一页游标，按原条件原样传回，末页为空")


class JobStatusResponseSerializer(serializers.Serializer):
    published_examples = [{"task_id": 1, "status": "success", "total_count": 1, "success_count": 1, "failed_count": 0}]

    published_many = True
    task_id = serializers.IntegerField(help_text="作业任务 ID")
    status = serializers.CharField(help_text="执行状态，不存在或无权查看时为 not_found")
    total_count = serializers.IntegerField(required=False, help_text="可见任务的目标总数")
    success_count = serializers.IntegerField(required=False, help_text="可见任务的成功数")
    failed_count = serializers.IntegerField(required=False, help_text="可见任务的失败数")


class ExecutionSummaryResponseSerializer(serializers.Serializer):
    task_id = serializers.IntegerField(help_text="作业任务 ID")
    name = serializers.CharField(help_text="作业名称")
    job_type = serializers.CharField(help_text="作业类型")
    status = serializers.CharField(help_text="任务执行状态")
    started_at = serializers.DateTimeField(allow_null=True, help_text="ISO 8601 开始时间，未开始为空")
    finished_at = serializers.DateTimeField(allow_null=True, help_text="ISO 8601 完成时间，未结束为空")
    total_count = serializers.IntegerField(help_text="目标总数")
    success_count = serializers.IntegerField(help_text="成功的目标数")
    failed_count = serializers.IntegerField(help_text="失败的目标数")


class ExecutionTargetResponseSerializer(serializers.Serializer):
    target_id = serializers.IntegerField(required=False, help_text="目标管理主机 ID")
    node_id = serializers.CharField(required=False, help_text="节点管理主机 ID")
    name = serializers.CharField(required=False, allow_blank=True, help_text="目标名称")
    ip = serializers.CharField(required=False, allow_blank=True, help_text="目标 IP 地址")
    os = serializers.CharField(required=False, allow_blank=True, help_text="目标操作系统")
    cloud_region_id = serializers.IntegerField(required=False, allow_null=True, help_text="目标所属云区域 ID，无关联时为空")


class DistributionFileResultResponseSerializer(serializers.Serializer):
    file_name = serializers.CharField(allow_blank=True, allow_null=True, help_text="文件名，跳过同机分发时为源主机名")
    success = serializers.BooleanField(help_text="文件是否成功处理，同机跳过也计为成功")
    error = serializers.CharField(allow_blank=True, help_text="失败原因，成功时为空字符串")
    source_dir = serializers.CharField(required=False, help_text="按来源分组时使用的子目录")
    source_target_id = serializers.JSONField(required=False, help_text="同机跳过时的源主机标识，目标管理为整数，节点管理为字符串")
    skipped = serializers.BooleanField(required=False, help_text="是否跳过同机分发")
    reason = serializers.CharField(required=False, help_text="跳过分发的原因")


class ExecutionResultResponseSerializer(serializers.Serializer):
    target_key = serializers.CharField(required=False, help_text="目标主机标识")
    name = serializers.CharField(required=False, allow_blank=True, help_text="目标名称")
    ip = serializers.CharField(required=False, allow_blank=True, help_text="目标 IP 地址")
    status = serializers.CharField(required=False, help_text="该目标的执行状态")
    stdout = serializers.CharField(required=False, allow_blank=True, help_text="标准输出")
    stderr = serializers.CharField(required=False, allow_blank=True, help_text="标准错误输出")
    exit_code = serializers.IntegerField(required=False, allow_null=True, help_text="进程退出码，未取得时可为空")
    error_message = serializers.CharField(required=False, allow_blank=True, help_text="该目标的错误说明")
    started_at = serializers.CharField(required=False, allow_blank=True, help_text="目标开始执行的 ISO 8601 时间，未知时为空字符串")
    finished_at = serializers.CharField(required=False, allow_blank=True, help_text="目标结束执行的 ISO 8601 时间，未完成时为空字符串")
    file_results = DistributionFileResultResponseSerializer(many=True, required=False, help_text="文件分发作业返回的写入及跳过明细")
    skip_only = serializers.BooleanField(required=False, help_text="文件分发中该目标的文件是否全部跳过")


class JobDetailResponseSerializer(ExecutionSummaryResponseSerializer):
    published_examples = [
        {
            "task_id": 1,
            "name": "检查主机",
            "job_type": "script",
            "status": "pending",
            "started_at": None,
            "finished_at": None,
            "total_count": 1,
            "success_count": 0,
            "failed_count": 0,
            "timeout": 60,
            "detail_limited": False,
            "requires_team": False,
            "script_type": "shell",
            "script_content": "echo ok",
            "target_list": [{"target_id": 1}],
            "execution_results": [],
        }
    ]

    timeout = serializers.IntegerField(help_text="作业超时秒数")
    detail_limited = serializers.BooleanField(help_text="是否限制执行明细")
    requires_team = serializers.BooleanField(help_text="是否需要补充组织上下文")
    script_type = serializers.CharField(allow_blank=True, help_text="脚本类型，不适用时为空字符串")
    script_content = serializers.CharField(allow_blank=True, help_text="脚本正文，不适用时为空字符串，请勿记录")
    target_list = ExecutionTargetResponseSerializer(many=True, help_text="执行目标，字段取决于目标来源")
    execution_results = ExecutionResultResponseSerializer(many=True, help_text="逐目标执行结果，字段取决于作业类型")


class PlaybookResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField(help_text="剧本 ID")
    name = serializers.CharField(help_text="剧本名称")
    version = serializers.CharField(help_text="剧本版本号")
    path = serializers.CharField(allow_blank=True, help_text="首个匹配路径，无匹配时为空字符串")
    paths = serializers.ListField(child=serializers.CharField(), help_text="匹配的剧本文件路径")
    params = PublicParamResponseSerializer(many=True, help_text="剧本参数定义，敏感默认值已遮蔽")


class PlaybookPageResponseSerializer(PageResponseSerializer):
    published_examples = [
        {
            "page": 1,
            "page_size": 20,
            "count": 1,
            "items": [{"id": 1, "name": "巡检", "version": "v1.0.0", "path": "site.yml", "paths": ["site.yml"], "params": []}],
        }
    ]

    items = PlaybookResponseSerializer(many=True, help_text="按更新时间和 ID 降序排列的本页剧本")


class ExecutionHistoryItemResponseSerializer(ExecutionSummaryResponseSerializer):
    script_id = serializers.IntegerField(allow_null=True, help_text="脚本库 ID，不关联脚本时为空")
    scheduled_task_id = serializers.IntegerField(allow_null=True, help_text="关联的定时任务 ID，非定时作业为空")
    trigger_source = serializers.CharField(help_text="任务触发来源")
    created_at = serializers.DateTimeField(help_text="ISO 8601 创建时间")


class ExecutionHistoryResponseSerializer(serializers.Serializer):
    published_examples = [
        {
            "items": [
                {
                    "task_id": 1,
                    "name": "检查主机",
                    "job_type": "script",
                    "status": "pending",
                    "started_at": None,
                    "finished_at": None,
                    "total_count": 1,
                    "success_count": 0,
                    "failed_count": 0,
                    "script_id": 1,
                    "scheduled_task_id": None,
                    "trigger_source": "api",
                    "created_at": "2026-06-07T08:20:00+08:00",
                }
            ],
            "next_cursor": None,
            "start_time": "2026-06-01T09:00:00+08:00",
            "end_time": "2026-06-08T09:00:00+08:00",
        }
    ]

    items = ExecutionHistoryItemResponseSerializer(many=True, help_text="本页作业摘要，按任务 ID 降序")
    next_cursor = serializers.IntegerField(allow_null=True, help_text="下一页游标，末页为空")
    start_time = serializers.DateTimeField(help_text="查询起点，ISO 8601，含该时刻")
    end_time = serializers.DateTimeField(help_text="查询终点，ISO 8601，不含该时刻")
