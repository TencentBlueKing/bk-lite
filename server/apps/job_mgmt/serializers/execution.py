"""作业执行序列化器"""

from rest_framework import serializers

from apps.core.utils.serializers import TeamNameSerializerMixin
from apps.job_mgmt.models import JobExecution, Playbook, Script
from apps.job_mgmt.services.script_normalize import normalize_script_line_endings
from apps.job_mgmt.services.script_params_service import ScriptParamsService
from apps.job_mgmt.utils.i18n import choice_message, localize_execution_name, serializer_message


class JobExecutionListSerializer(TeamNameSerializerMixin, serializers.ModelSerializer):
    """作业执行列表序列化器"""

    job_type_display = serializers.SerializerMethodField()
    trigger_source_display = serializers.SerializerMethodField()
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    duration = serializers.SerializerMethodField(help_text="耗时（秒）")
    team_name = serializers.SerializerMethodField()

    class Meta:
        model = JobExecution
        fields = [
            "id",
            "name",
            "job_type",
            "job_type_display",
            "trigger_source",
            "trigger_source_display",
            "status",
            "status_display",
            "total_count",
            "success_count",
            "failed_count",
            "started_at",
            "finished_at",
            "duration",
            "executor_user",
            "team",
            "team_name",
            "created_by",
            "created_at",
        ]
        read_only_fields = fields

    def get_duration(self, obj) -> int | None:
        """计算耗时（秒）"""
        if obj.started_at and obj.finished_at:
            return int((obj.finished_at - obj.started_at).total_seconds())
        return None

    def get_job_type_display(self, obj):
        return choice_message(self, "job_type", obj.job_type, obj.get_job_type_display())

    def get_trigger_source_display(self, obj):
        return choice_message(self, "trigger_source", obj.trigger_source, obj.get_trigger_source_display())

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["name"] = localize_execution_name(self.context.get("request"), data.get("name"))
        return data


class JobExecutionDetailSerializer(TeamNameSerializerMixin, serializers.ModelSerializer):
    """作业执行详情序列化器"""

    job_type_display = serializers.SerializerMethodField()
    trigger_source_display = serializers.SerializerMethodField()
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    script_type_display = serializers.CharField(source="get_script_type_display", read_only=True)
    duration = serializers.SerializerMethodField(help_text="耗时（秒）")
    team_name = serializers.SerializerMethodField()

    class Meta:
        model = JobExecution
        fields = [
            "id",
            "name",
            "job_type",
            "job_type_display",
            "trigger_source",
            "trigger_source_display",
            "status",
            "status_display",
            "script",
            "playbook",
            "playbook_version",
            "params",
            "script_type",
            "script_type_display",
            "script_content",
            "files",
            "target_path",
            "timeout",
            "started_at",
            "finished_at",
            "duration",
            "total_count",
            "success_count",
            "failed_count",
            "executor_user",
            "team",
            "team_name",
            "target_source",
            "target_list",
            "execution_results",
            "created_by",
            "created_at",
            "updated_by",
            "updated_at",
        ]
        read_only_fields = fields

    def get_duration(self, obj) -> int | None:
        """计算耗时（秒）"""
        if obj.started_at and obj.finished_at:
            return int((obj.finished_at - obj.started_at).total_seconds())
        return None

    def get_job_type_display(self, obj):
        return choice_message(self, "job_type", obj.job_type, obj.get_job_type_display())

    def get_trigger_source_display(self, obj):
        return choice_message(self, "trigger_source", obj.trigger_source, obj.get_trigger_source_display())

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["name"] = localize_execution_name(self.context.get("request"), data.get("name"))
        return data


class QuickExecuteSerializer(serializers.Serializer):
    """快速执行序列化器（统一入口）

    支持三种执行模式：
    1. 作业模版 - 脚本库：指定 script_id
    2. 作业模版 - Playbook：指定 playbook_id
    3. 临时输入：指定 script_type + script_content

    按原型设计：
    - 作业名称（必填）
    - 目标来源和目标列表（必填）
    - 内容来源：作业模版 | 临时输入
    - 执行参数：模版模式为 dict，临时输入模式为字符串
    - 超时时间（默认 600 秒）
    """

    name = serializers.CharField(max_length=256, help_text="作业名称")
    target_source = serializers.ChoiceField(choices=["node_mgmt", "manual", "sync"], help_text="目标来源: node_mgmt=节点管理, manual=手动添加, sync=同步")
    target_list = serializers.ListField(
        child=serializers.DictField(),
        min_length=1,
        help_text="目标列表: node_mgmt时为[{node_id, name, ip, os, cloud_region_id}], manual时为[{target_id, name, ip}]",
    )

    # 作业模版模式 - 脚本库
    script_id = serializers.IntegerField(required=False, help_text="脚本ID（作业模版-脚本库）")

    # 作业模版模式 - Playbook
    playbook_id = serializers.IntegerField(required=False, help_text="Playbook ID（作业模版-Playbook）")
    playbook_version = serializers.CharField(required=False, allow_blank=True, max_length=32, help_text="要执行的 Playbook 版本号；为空则用当前版本")
    playbook_as_of = serializers.DateTimeField(required=False, allow_null=True, help_text="再次执行时原执行的创建时间；快照晚于该时间则拒绝")

    # 临时输入模式
    script_type = serializers.ChoiceField(choices=["shell", "bash", "python", "powershell", "bat"], required=False, help_text="脚本类型（临时输入模式必填）")
    script_content = serializers.CharField(required=False, help_text="脚本内容（临时输入模式）")

    # 执行参数（位置参数格式，严格按列表顺序）
    # [{"name": "传递路径", "value": "/tmp", "is_modified": True}, ...]
    # 临时输入脚本场景可省略 is_modified（后端按 True 处理）
    # name 仅用于展示，执行时只使用 value 按顺序拼接
    params = serializers.ListField(
        child=serializers.DictField(),
        required=False,
        default=list,
        help_text="执行参数列表（按顺序），格式: [{name, value, is_modified}]；临时输入可省略 is_modified（默认 True）；name 仅展示",
    )

    # 超时时间
    timeout = serializers.IntegerField(required=False, default=600, min_value=1, max_value=86400, help_text="超时时间（秒）")

    # 团队
    team = serializers.ListField(child=serializers.IntegerField(), required=False, default=list, help_text="团队ID列表")

    def validate(self, attrs):
        """验证执行模式，确保三选一"""
        script_id = attrs.get("script_id")
        playbook_id = attrs.get("playbook_id")
        script_content = attrs.get("script_content")

        # 统计提供了几种模式
        modes = [bool(script_id), bool(playbook_id), bool(script_content)]
        mode_count = sum(modes)

        if mode_count == 0:
            raise serializers.ValidationError(
                {"script_id": serializer_message(self, "error.execution_source_required", "必须提供 script_id、playbook_id 或 script_content 其中之一")}
            )

        if mode_count > 1:
            raise serializers.ValidationError(
                {"script_id": serializer_message(self, "error.execution_source_exclusive", "script_id、playbook_id、script_content 只能提供其中之一")}
            )

        # 验证临时输入模式必须指定脚本类型
        if script_content and not attrs.get("script_type"):
            raise serializers.ValidationError({"script_type": serializer_message(self, "error.temporary_script_type_required", "临时输入模式必须指定脚本类型")})

        # 验证脚本存在
        if script_id:
            if not Script.objects.filter(id=script_id).exists():
                raise serializers.ValidationError({"script_id": serializer_message(self, "error.script_missing", "脚本不存在")})

        # 验证 Playbook 存在
        if playbook_id:
            if not Playbook.objects.filter(id=playbook_id).exists():
                raise serializers.ValidationError({"playbook_id": serializer_message(self, "error.playbook_missing", "Playbook不存在")})

        # 验证 params 格式
        params = attrs.get("params", [])
        if params:
            has_script_template = bool(attrs.get("script_id"))
            ScriptParamsService.validate_params_format(
                params,
                require_is_modified=has_script_template,
                request=self.context.get("request"),
            )

        # 临时输入模式：入库前规范化换行符（CRLF/CR → LF；bat/powershell 保留原样）。
        # script_id / playbook_id 模式不直接处理 script_content，下游 ExecutionService
        # 会从 Script.content 取值（已在 ScriptCreateSerializer 入口规范化）。
        if attrs.get("script_content") and attrs.get("script_type"):
            attrs["script_content"] = normalize_script_line_endings(attrs["script_content"], attrs["script_type"])

        return attrs


class FileDistributionSerializer(serializers.Serializer):
    """文件分发序列化器

    使用 JSON 请求体，传入已上传文件的 ID 列表进行分发。

    请求体 (application/json):
    {
        "name": "部署配置文件",
        "file_ids": [1, 2, 3],
        "target_source": "node_mgmt",
        "target_list": [{"node_id": "xxx", "name": "xxx", "ip": "1.2.3.4", ...}],
        "target_path": "/etc/nginx/",
        "overwrite_strategy": "overwrite",
        "timeout": 600,
        "team": [1]
    }
    """

    name = serializers.CharField(max_length=256, help_text="作业名称")
    file_source = serializers.ChoiceField(
        choices=["upload", "target"], required=False, default="upload", help_text="文件来源: upload=本地上传, target=已有目标上的文件"
    )
    file_ids = serializers.ListField(child=serializers.IntegerField(), required=False, default=list, help_text="已上传文件ID列表。本地上传时必填")
    source_target_id = serializers.IntegerField(required=False, help_text="源目标 ID。来源为已有目标时必填")
    source_target_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False, allow_empty=False)
    source_node_ids = serializers.ListField(child=serializers.CharField(max_length=100), required=False, allow_empty=False)
    group_by_source = serializers.BooleanField(required=False)
    source_file_path = serializers.CharField(required=False, allow_blank=True, max_length=512, help_text="源文件绝对路径。来源为已有目标时必填")
    target_source = serializers.ChoiceField(choices=["node_mgmt", "manual", "sync"], help_text="目标来源: node_mgmt=节点管理, manual=手动添加, sync=同步")
    target_list = serializers.ListField(
        child=serializers.DictField(),
        min_length=1,
        help_text="目标列表: node_mgmt时为[{node_id, name, ip, os, cloud_region_id}], manual时为[{target_id, name, ip}]",
    )
    target_path = serializers.CharField(max_length=512, help_text="目标路径")
    overwrite_strategy = serializers.ChoiceField(choices=["overwrite", "skip"], default="overwrite", help_text="覆盖策略：overwrite=覆盖已存在文件, skip=跳过已存在文件")
    timeout = serializers.IntegerField(required=False, default=600, min_value=1, max_value=86400, help_text="超时时间（秒）")
    team = serializers.ListField(child=serializers.IntegerField(), required=False, default=list, help_text="团队ID列表")

    def validate(self, attrs):
        file_source = attrs.get("file_source") or "upload"
        attrs["file_source"] = file_source
        if file_source == "target":
            if attrs.get("file_ids"):
                raise serializers.ValidationError({"file_ids": serializer_message(self, "error.source_and_upload_exclusive", "源目标和本地上传只能选一种")})
            source_path = str(attrs.get("source_file_path") or "").strip()
            if not source_path:
                raise serializers.ValidationError({"source_file_path": serializer_message(self, "error.source_file_path_required", "请填写源文件路径")})
            attrs["source_file_path"] = source_path
            mismatch = serializer_message(self, "error.source_target_source_mismatch", "源目标与当前目标来源不一致，请重新选择")
            if attrs.get("target_source") == "node_mgmt":
                if attrs.get("source_target_ids") or attrs.get("source_target_id"):
                    raise serializers.ValidationError({"source_target_ids": mismatch})
                node_ids = [str(item).strip() for item in attrs.get("source_node_ids") or []]
                node_ids = [item for item in dict.fromkeys(node_ids) if item]
                if not node_ids:
                    raise serializers.ValidationError({"source_node_ids": serializer_message(self, "error.source_target_required", "请选择一台已有目标作为源")})
                attrs["source_node_ids"] = node_ids
                attrs.pop("source_target_ids", None)
                attrs.pop("source_target_id", None)
                attrs.setdefault("group_by_source", len(node_ids) > 1)
                return attrs
            if attrs.get("source_node_ids"):
                raise serializers.ValidationError({"source_node_ids": mismatch})
            ids = attrs.get("source_target_ids", [attrs["source_target_id"]] if attrs.get("source_target_id") else [])
            if not ids:
                raise serializers.ValidationError({"source_target_id": serializer_message(self, "error.source_target_required", "请选择一台已有目标作为源")})
            attrs["source_target_ids"] = list(dict.fromkeys(ids))
            attrs.setdefault("group_by_source", len(attrs["source_target_ids"]) > 1)
            return attrs
        if not attrs.get("file_ids"):
            raise serializers.ValidationError({"file_ids": serializer_message(self, "error.upload_files_required", "请先上传文件")})
        return attrs
