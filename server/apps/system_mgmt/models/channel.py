from django.db import models

from apps.core.mixinx import EncryptMixin
from apps.core.models.maintainer_info import MaintainerInfo


class ChannelChoices(models.TextChoices):
    EMAIL = "email", "Email"
    ENTERPRISE_WECHAT = "enterprise_wechat", "Enterprise Wechat"
    ENTERPRISE_WECHAT_BOT = "enterprise_wechat_bot", "Enterprise Wechat Bot"
    NATS = "nats", "NATS"
    FEISHU_BOT = "feishu_bot", "Feishu Bot"
    DINGTALK_BOT = "dingtalk_bot", "DingTalk Bot"
    TEAMS_BOT = "teams_bot", "Teams Bot"
    CUSTOM_WEBHOOK = "custom_webhook", "Custom Webhook"
    SMS = "sms", "SMS"
    VOICE = "voice", "Voice"


class Channel(MaintainerInfo, EncryptMixin):
    name = models.CharField(max_length=100)
    channel_type = models.CharField(max_length=30, choices=ChannelChoices.choices)
    account_association = models.ForeignKey(
        "system_mgmt.IMAccountAssociation",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="group_channels",
    )
    config = models.JSONField(default=dict)
    description = models.TextField()
    team = models.JSONField(default=list)
    tags = models.ManyToManyField("system_mgmt.NotificationTag", blank=True, related_name="channels")
