"""通用渠道和机器人渠道的配置读写。"""

from django.db import models
from django.utils.functional import cached_property

from apps.core.mixinx import EncryptMixin
from apps.opspilot.enum import ChannelChoices


def channel_encryption_config():
    """两个模型独立持有各自的配置，避免一个渠道的修改影响另一个。"""
    return {
        ChannelChoices.GITLAB: {
            "key": "channels.gitlab_review_channel.GitlabReviewChannel",
            "fields": ["secret_token"],
        },
        ChannelChoices.DING_TALK: {
            "key": "channels.dingtalk_channel.DingTalkChannel",
            "fields": ["client_secret"],
        },
        ChannelChoices.ENTERPRISE_WECHAT: {
            "key": "channels.enterprise_wechat_channel.EnterpriseWechatChannel",
            "fields": ["secret_token", "aes_key", "secret", "token"],
        },
        ChannelChoices.WECHAT_OFFICIAL_ACCOUNT: {
            "key": "channels.wechat_official_account_channel.WechatOfficialAccountChannel",
            "fields": ["aes_key", "secret", "token"],
        },
        ChannelChoices.ENTERPRISE_WECHAT_BOT: {
            "key": "channels.enterprise_wechat_bot_channel.EnterpriseWechatBotChannel",
            "fields": ["secret_token"],
        },
    }


class ChannelConfiguration(models.Model, EncryptMixin):
    """不声明数据库字段，保留两个模型各自的字段顺序与关联。"""

    class Meta:
        abstract = True

    def _process_channel_encryption(self, encrypt=True, *, config=None):
        data = self.channel_config if config is None else config
        if data is None:
            return
        spec = self.CHANNEL_ENCRYPT_CONFIG.get(self.channel_type)
        if not spec:
            return
        channel_data = data.get(spec["key"])
        if not channel_data:
            return
        process = self.encrypt_field if encrypt else self.decrypt_field
        for field in spec["fields"]:
            process(field, channel_data)

    def save(self, *args, **kwargs):
        if self.channel_config is not None:
            # 重复保存时先还原已有配置，再按相同字段加密一次。
            self._process_channel_encryption(encrypt=False)
            self._process_channel_encryption(encrypt=True)
        super().save(*args, **kwargs)

    @cached_property
    def decrypted_channel_config(self):
        if self.channel_config is None:
            return None
        config = self.channel_config.copy()
        self._process_channel_encryption(encrypt=False, config=config)
        return config

    def format_channel_config(self):
        return_data = {}
        keys = ["secret", "token", "aes_key", "client_secret"]
        for key, value in self.channel_config.items():
            return_data[key] = {i: "******" if v and i in keys else v for i, v in value.items()}
        return return_data
