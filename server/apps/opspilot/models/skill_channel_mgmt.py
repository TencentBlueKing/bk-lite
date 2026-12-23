"""智能体渠道发布与独立会话模型。"""

import uuid

from django.db import models
from django.utils.translation import gettext_lazy as _
from django_minio_backend import MinioBackend, iso_date_prefix

from apps.core.models.time_info import TimeInfo
from apps.opspilot.enum import SkillChannelChoices


class SkillChannel(TimeInfo):
    """智能体渠道发布绑定。

    - usage_team 为组副本：创建/更新时从 Skill.usage_team 拷入；改 Skill.usage_team 时全量同步。
    - 同 channel_type 允许多条，但同一智能体下 (channel_type, name) 唯一。
    - 对外回调与嵌入式对话 URL 使用 public_id；整数主键仅内部使用，并保留历史数字路径兼容。
    """

    skill = models.ForeignKey(
        "LLMSkill",
        on_delete=models.CASCADE,
        related_name="channels",
        verbose_name="智能体",
    )
    name = models.CharField(max_length=100, verbose_name=_("name"), blank=True, default="")
    channel_type = models.CharField(
        max_length=64,
        choices=SkillChannelChoices.choices,
        verbose_name=_("channel type"),
        db_index=True,
    )
    account_association = models.ForeignKey(
        "system_mgmt.IMAccountAssociation",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="skill_channels",
        verbose_name="账号关联",
    )
    channel_config = models.JSONField(default=dict, blank=True, verbose_name=_("channel config"))
    enabled = models.BooleanField(default=False, verbose_name=_("enabled"), db_index=True)
    usage_team = models.JSONField(default=list, verbose_name="使用组织")
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False, verbose_name="对外标识")

    class Meta:
        verbose_name = "智能体渠道绑定"
        verbose_name_plural = verbose_name
        db_table = "model_provider_mgmt_skillchannel"
        indexes = [
            models.Index(fields=["skill", "channel_type", "enabled"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["skill", "channel_type", "name"],
                name="uniq_skillchannel_skill_type_name",
            ),
        ]

    def __str__(self):
        return f"{self.skill_id}:{self.channel_type}:{self.id}"


class SkillConversation(TimeInfo):
    """智能体渠道会话元数据（独立于 Bot 会话表）。"""

    session_id = models.CharField(max_length=100, unique=True, verbose_name="会话ID", db_index=True)
    skill = models.ForeignKey(
        "LLMSkill",
        on_delete=models.CASCADE,
        related_name="conversations",
        verbose_name="智能体",
    )
    channel = models.ForeignKey(
        SkillChannel,
        on_delete=models.CASCADE,
        related_name="conversations",
        verbose_name="渠道绑定",
        null=True,
        blank=True,
    )
    external_user_id = models.CharField(max_length=255, blank=True, default="", verbose_name="外部用户标识", db_index=True)
    flow_name = models.CharField(max_length=255, blank=True, default="", verbose_name="来源流程名称")
    title = models.CharField(max_length=255, blank=True, default="", verbose_name="会话标题")
    is_active = models.BooleanField(default=True, verbose_name="是否活跃")
    memory_written_message_id = models.BigIntegerField(default=0, verbose_name="已写入记忆的最后消息ID")

    class Meta:
        verbose_name = "智能体会话"
        verbose_name_plural = verbose_name
        db_table = "model_provider_mgmt_skillconversation"
        indexes = [
            models.Index(fields=["skill", "-created_at"]),
            models.Index(fields=["channel", "external_user_id", "-created_at"]),
        ]

    def __str__(self):
        return self.session_id


class SkillConversationMessage(models.Model):
    """智能体会话消息。"""

    class Feedback(models.TextChoices):
        LIKE = "like", "点赞"
        DISLIKE = "dislike", "点踩"

    FEEDBACK_REASONS = {
        Feedback.LIKE: ("good_content", "well_written", "good_format", "followed_instructions", "fast"),
        Feedback.DISLIKE: (
            "wrong_length",
            "poor_writing",
            "poor_format",
            "off_topic",
            "missed_instructions",
            "wrong_template",
            "inaccurate",
            "safety",
            "incomplete",
            "hard_to_use",
        ),
    }

    feedback_reasons = models.JSONField(default=list, blank=True, verbose_name="评价标签")
    feedback_comment = models.CharField(max_length=500, blank=True, default="", verbose_name="评价说明")

    ROLE_USER = "user"
    ROLE_ASSISTANT = "assistant"
    ROLE_CHOICES = [
        (ROLE_USER, "用户"),
        (ROLE_ASSISTANT, "助手"),
    ]

    conversation = models.ForeignKey(
        SkillConversation,
        on_delete=models.CASCADE,
        related_name="messages",
        verbose_name="会话",
    )
    can_replay = models.BooleanField(default=True)
    feedback = models.CharField(max_length=7, choices=Feedback.choices, null=True, blank=True, verbose_name="回答评价")
    role = models.CharField(max_length=32, choices=ROLE_CHOICES, verbose_name="角色")
    content = models.TextField(verbose_name="内容")
    organization_id = models.IntegerField(null=True, blank=True, verbose_name="对话时的组织ID")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="创建时间", db_index=True)

    class Meta:
        verbose_name = "智能体会话消息"
        verbose_name_plural = verbose_name
        db_table = "model_provider_mgmt_skillconversationmessage"
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(fields=["conversation", "created_at"]),
        ]


class ChatAttachment(models.Model):
    """对话附件。消息正文保持纯文本，文件事实以本表为准。"""

    STATUS_PENDING = "pending"
    STATUS_READY = "ready"
    STATUS_FAILED = "failed"
    STATUS_CHOICES = [
        (STATUS_PENDING, "解析中"),
        (STATUS_READY, "就绪"),
        (STATUS_FAILED, "失败"),
    ]

    file = models.FileField(
        verbose_name="附件文件",
        storage=MinioBackend(bucket_name="munchkin-private"),
        upload_to=iso_date_prefix,
    )
    original_name = models.CharField(max_length=255, verbose_name="原始文件名")
    mime_type = models.CharField(max_length=120, verbose_name="MIME")
    size = models.PositiveIntegerField(verbose_name="字节大小")
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True, verbose_name="状态")
    parsed_text = models.TextField(blank=True, default="", verbose_name="解析文本")
    failure_reason = models.CharField(max_length=255, blank=True, default="", verbose_name="失败原因")
    owner_key = models.CharField(max_length=255, db_index=True, verbose_name="上传者")
    team_id = models.CharField(max_length=64, db_index=True, verbose_name="组织")
    conversation = models.ForeignKey(
        SkillConversation,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="chat_attachments",
        verbose_name="会话",
    )
    message = models.ForeignKey(
        SkillConversationMessage,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="chat_attachments",
        verbose_name="消息",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True, verbose_name="创建时间")

    class Meta:
        verbose_name = "对话附件"
        verbose_name_plural = verbose_name
        db_table = "model_provider_mgmt_chatattachment"
        indexes = [
            models.Index(fields=["status", "created_at"], name="chat_att_status_created_idx"),
            models.Index(fields=["message", "status"], name="chat_att_message_status_idx"),
        ]


class SkillHistoryAnalysis(TimeInfo):
    skill = models.ForeignKey("LLMSkill", on_delete=models.CASCADE, related_name="history_analyses")
    team = models.CharField(max_length=64)
    creator = models.CharField(max_length=255)
    request_id = models.UUIDField()
    name = models.CharField(max_length=120)
    objective = models.CharField(max_length=24)
    focus = models.CharField(max_length=500, blank=True)
    locale = models.CharField(max_length=12)
    scope = models.JSONField()
    # Store references only. Recheck that every source still exists before model invocation.
    snapshot = models.JSONField()
    conversation_count = models.PositiveIntegerField()
    question_count = models.PositiveIntegerField()
    status = models.CharField(max_length=16, default="queued")
    attempt = models.PositiveIntegerField(default=1)
    failure = models.CharField(max_length=32, blank=True)
    findings = models.JSONField(default=list)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["skill", "team", "creator", "request_id"], name="uniq_skill_history_request")]
        indexes = [models.Index(fields=["skill", "team", "-id"], name="skill_history_team_list")]


class SkillChannelToolOrganization(models.Model):
    """一个技能渠道上一个平台用户的内置工具组织。

    无 team_id 且 waiting 为空是未绑定。team_id 有值且 waiting 为空是已绑定。
    waiting 有候选且 team_id 为空是等待选择。两条不同时有值。
    """

    channel = models.ForeignKey(
        SkillChannel,
        on_delete=models.CASCADE,
        related_name="tool_organizations",
        verbose_name="渠道",
    )
    user = models.ForeignKey(
        "system_mgmt.User",
        on_delete=models.CASCADE,
        related_name="skill_channel_tool_organizations",
        verbose_name="平台用户",
    )
    team_id = models.PositiveIntegerField(null=True, blank=True, verbose_name="组织")
    waiting = models.JSONField(null=True, blank=True, verbose_name="待选组织")
    announce_pending = models.BooleanField(default=False, verbose_name="待说明组织")

    class Meta:
        verbose_name = "渠道工具组织"
        verbose_name_plural = verbose_name
        db_table = "opspilot_skill_channel_tool_organization"
        constraints = [
            models.UniqueConstraint(fields=["channel", "user"], name="uniq_skill_channel_tool_org"),
        ]
