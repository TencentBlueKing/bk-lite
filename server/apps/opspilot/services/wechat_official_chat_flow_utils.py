"""微信公众号 ChatFlow 工具类

继承 BaseChatFlowUtils，实现微信公众号特定的消息发送逻辑
"""

import base64
import time

import xmltodict
from django.http import HttpResponse
from wechatpy import WeChatClient, parse_message
from wechatpy.crypto import PrpCrypto
from wechatpy.events import EVENT_TYPES
from wechatpy.exceptions import InvalidSignatureException
from wechatpy.messages import MESSAGE_TYPES, UnknownMessage
from wechatpy.utils import check_signature, to_binary, to_text

from apps.core.logger import opspilot_logger as logger
from apps.opspilot.tasks import process_wechat_official_message
from apps.opspilot.utils.wechat_flow import WechatFlow, parse_wechat_xml


class WechatOfficialChatFlowUtils(WechatFlow):
    """微信公众号 ChatFlow 工具类"""

    # 渠道配置
    channel_name = "微信公众号"
    channel_code = "wechat_official_account"
    cache_key_prefix = "wechat_official_msg"

    def send_message_chunks(self, openid, text: str, appid, secret):
        """分片发送较长的消息

        Args:
            openid: 用户OpenID
            text: 消息文本
            appid: 公众号AppID
            secret: 公众号Secret
        """
        if not text:
            return

        client = WeChatClient(appid, secret)
        limit = 1800
        for start in range(0, len(text), limit):
            if len(text) > limit:
                time.sleep(0.2)
            client.message.send_text(openid, text[start : start + limit])

    @staticmethod
    def parse_message(xml):
        return parse_wechat_xml(xml, EVENT_TYPES, MESSAGE_TYPES, UnknownMessage)

    def get_wechat_official_node_config(self, bot_chat_flow):
        return self._node_config(bot_chat_flow, "wechat_official", ("token", "appid", "secret", "aes_key"))

    def handle_url_verification(self, signature, timestamp, nonce, echostr, token, aes_key, appid):
        """处理微信公众号URL验证（GET请求）

        Args:
            signature: 微信加密签名
            timestamp: 时间戳
            nonce: 随机数
            echostr: 加密的随机字符串
            token: 公众号Token
            aes_key: 消息加密密钥
            appid: 公众号AppID

        Returns:
            HttpResponse: URL验证响应
        """
        if not echostr:
            logger.warning("event=wechat_echo_missing channel=%s bot_id=%s", self.channel_code, self.bot_id)
            return HttpResponse("fail")
        try:
            check_signature(token, signature, timestamp, nonce)
            return HttpResponse(echostr)
        except InvalidSignatureException:
            logger.warning("event=wechat_signature_rejected channel=%s bot_id=%s", self.channel_code, self.bot_id)
            return HttpResponse("fail")
        except Exception as exc:
            self._log_failure("verify_url", exc)
            return HttpResponse("fail")

    def send_reply(self, reply_text: str, sender_id: str, config: dict):
        """发送回复消息到微信公众号（实现基类抽象方法）

        Args:
            reply_text: 回复文本
            sender_id: 发送者ID（OpenID）
            config: 微信公众号配置，包含 appid, secret
        """
        if not reply_text:
            logger.warning("event=wechat_reply_empty channel=%s bot_id=%s", self.channel_code, self.bot_id)
            return

        appid = config["appid"]
        secret = config["secret"]

        # 处理换行符
        reply_text = reply_text.replace("\r\n", "\n").replace("\r", "\n")

        try:
            # 使用客服消息接口发送
            self.send_message_chunks(sender_id, reply_text, appid, secret)
            logger.info("event=wechat_reply_sent channel=%s bot_id=%s", self.channel_code, self.bot_id)
        except Exception as exc:
            self._log_failure("send_reply", exc)

    def send_image_reply(self, image, sender_id: str, config: dict):
        """公众号客服图片消息。"""

        appid = config["appid"]
        secret = config["secret"]
        client = WeChatClient(appid, secret)
        media_id = self._upload_image(client, image, platform="微信公众号")
        client.message.send_image(sender_id, media_id)

    def decrypt(self, encrypt, aes_key, appid):
        """解密微信公众号消息"""
        encoding_aes_key = to_binary(aes_key + "=")
        key = base64.b64decode(encoding_aes_key)
        pc = PrpCrypto(key)
        return pc.decrypt(encrypt, appid)

    def handle_wechat_message(self, request, wechat_config, bot_chat_flow):
        """处理微信公众号消息（POST请求，安全模式）

        采用异步处理模式：
        1. 立即返回success给微信（避免5秒超时重试）
        2. 使用消息ID去重（防止重试导致重复处理）
        3. 异步执行ChatFlow并通过客服消息接口回复

        Args:
            request: Django request对象
            wechat_config: 微信公众号配置
            bot_chat_flow: Bot工作流对象

        Returns:
            HttpResponse: 消息处理响应
        """
        params = self._signature_params(request)
        if not params:
            return HttpResponse("success")
        signature, timestamp, nonce = params
        stage = "decode"
        try:
            xml_msg = xmltodict.parse(to_text(request.body))["xml"]
            decode_msg = self.decrypt(xml_msg["Encrypt"], wechat_config["aes_key"], wechat_config["appid"])
            msg = parse_message(decode_msg)
            if not msg:
                logger.warning("event=wechat_parse_empty channel=%s bot_id=%s", self.channel_code, self.bot_id)
                return HttpResponse("success")
            text = self._text_message(msg, timestamp)
            if not text:
                return HttpResponse("success")
            msg_id, message, sender_id = text
            stage = "deduplicate"
            if self.is_message_processed(msg_id):
                return HttpResponse("success")

            stage = "dispatch"
            process_wechat_official_message.delay(self.bot_id, msg_id, message, sender_id, wechat_config)
            logger.info("event=wechat_message_queued channel=%s bot_id=%s", self.channel_code, self.bot_id)
        except InvalidSignatureException:
            logger.warning("event=wechat_signature_rejected channel=%s bot_id=%s", self.channel_code, self.bot_id)
        except Exception as exc:
            self._log_failure(stage, exc)
        return HttpResponse("success")
