"""企业微信 ChatFlow 工具类

继承 BaseChatFlowUtils，实现企业微信特定的消息发送逻辑
"""

import time

from django.http import HttpResponse
from wechatpy.enterprise import WeChatClient
from wechatpy.enterprise.events import EVENT_TYPES
from wechatpy.enterprise.messages import MESSAGE_TYPES
from wechatpy.messages import UnknownMessage

from apps.core.logger import opspilot_logger as logger
from apps.opspilot.utils.wechat_flow import WechatFlow, parse_wechat_xml


class WechatChatFlowUtils(WechatFlow):
    """企业微信 ChatFlow 工具类"""

    # 渠道配置
    channel_name = "企业微信"
    channel_code = "enterprise_wechat"
    cache_key_prefix = "wechat_msg"

    def send_message_chunks(self, user_id, text: str, agent_id, corp_id, secret):
        """分片发送较长的消息"""
        if not text:
            return
        client = WeChatClient(corp_id, secret)
        limit = 500
        for start in range(0, len(text), limit):
            if len(text) > limit:
                time.sleep(0.2)
            client.message.send_markdown(agent_id, user_id, text[start : start + limit])

    @staticmethod
    def parse_message(xml):
        return parse_wechat_xml(xml, EVENT_TYPES, MESSAGE_TYPES, UnknownMessage)

    def get_wechat_node_config(self, bot_chat_flow):
        return self._node_config(bot_chat_flow, "enterprise_wechat", ("token", "aes_key", "corp_id", "agent_id", "secret"))

    def handle_url_verification(self, crypto, signature, timestamp, nonce, echostr):
        """处理企业微信URL验证

        Returns:
            HttpResponse: URL验证响应
        """
        if not echostr:
            logger.warning("event=wechat_echo_missing channel=%s bot_id=%s", self.channel_code, self.bot_id)
            return HttpResponse("fail")
        try:
            echo_str = crypto.check_signature(signature, timestamp, nonce, echostr)
            return HttpResponse(echo_str)
        except Exception as exc:
            self._log_failure("verify_url", exc)
            return HttpResponse("fail")

    def send_reply(self, reply_text: str, sender_id: str, config: dict):
        """发送回复消息到企业微信（实现基类抽象方法）

        Args:
            reply_text: 回复文本
            sender_id: 发送者ID
            config: 企业微信配置，包含 agent_id, corp_id, secret
        """
        agent_id = config["agent_id"]
        corp_id = config["corp_id"]
        secret = config["secret"]

        # 处理换行符
        reply_text = reply_text.replace("\r\n", "\n").replace("\r", "\n")
        reply_text_list = reply_text.split("\n")

        # 每50行发送一次，避免消息过长
        for i in range(0, len(reply_text_list), 50):
            msg_chunk = "\n".join(reply_text_list[i : i + 50])
            if msg_chunk.strip():  # 只发送非空消息
                try:
                    self.send_message_chunks(sender_id, msg_chunk, agent_id, corp_id, secret)
                except Exception as send_err:
                    self._log_failure("send_reply", send_err)

    def send_image_reply(self, image, sender_id: str, config: dict):
        """上传临时素材并以 image 消息发送。"""

        agent_id = config["agent_id"]
        corp_id = config["corp_id"]
        secret = config["secret"]
        wechat_client = WeChatClient(corp_id, secret)
        media_id = self._upload_image(wechat_client, image, platform="企业微信")
        wechat_client.message.send_image(agent_id, sender_id, media_id)

    def handle_wechat_message(self, request, crypto, bot_chat_flow, wechat_config):
        """处理企业微信消息

        采用 Celery 异步处理模式：
        1. 立即返回 success 给企业微信（避免 5 秒超时重试）
        2. 使用两阶段去重（processing → completed）
        3. 通过 Celery 任务异步执行 ChatFlow 并回复

        Returns:
            HttpResponse: 消息处理响应
        """
        params = self._signature_params(request)
        if not params:
            return HttpResponse("success")
        signature, timestamp, nonce = params
        stage = "decode"
        try:
            decrypted_xml = crypto.decrypt_message(request.body, signature, timestamp, nonce)
            msg = self.parse_message(decrypted_xml)
            text = self._text_message(msg, timestamp)
            if not text:
                return HttpResponse("success")
            msg_id, message, sender_id = text
            stage = "deduplicate"
            if self.is_message_processed(msg_id):
                return HttpResponse("success")

            stage = "dispatch"
            from apps.opspilot.tasks import process_wechat_message

            process_wechat_message.delay(bot_id=self.bot_id, msg_id=msg_id, message=message, sender_id=sender_id, config=wechat_config)
            logger.info("event=wechat_message_queued channel=%s bot_id=%s", self.channel_code, self.bot_id)
        except Exception as exc:
            self._log_failure(stage, exc)
        return HttpResponse("success")
