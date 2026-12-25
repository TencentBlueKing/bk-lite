"""企业微信和公众号工作流共用的消息适配。"""

import io

import xmltodict
from django.http import HttpResponse
from wechatpy.utils import to_text

from apps.core.logger import opspilot_logger as logger
from apps.core.logger import safe_exception_info
from apps.opspilot.utils.base_chat_flow_utils import BaseChatFlowUtils


def parse_wechat_xml(xml, events, messages, unknown):
    if not xml:
        return None
    message = xmltodict.parse(to_text(xml))["xml"]
    kind = message["MsgType"].lower()
    message_class = events.get(message["Event"].lower(), unknown) if kind == "event" else messages.get(kind, unknown)
    return message_class(message)


class WechatFlow(BaseChatFlowUtils):
    def _node_config(self, flow, node_type, required):
        nodes = [node for node in flow.flow_json.get("nodes", []) if node.get("type") == node_type]
        if not nodes:
            logger.warning("event=wechat_node_missing channel=%s bot_id=%s", self.channel_code, self.bot_id)
            return None, HttpResponse("success")
        node = nodes[0]
        config = node.get("data", {}).get("config", {})
        missing = [key for key in required if not config.get(key)]
        config["node_id"] = node["id"]
        if missing:
            logger.warning("event=wechat_config_invalid channel=%s bot_id=%s missing=%s", self.channel_code, self.bot_id, ",".join(missing))
            return None, HttpResponse("success")
        return config, None

    def _signature_params(self, request):
        signature = request.GET.get("signature", "") or request.GET.get("msg_signature", "")
        timestamp = request.GET.get("timestamp", "")
        nonce = request.GET.get("nonce", "")
        if not signature or not timestamp or not nonce:
            logger.warning("event=wechat_signature_missing channel=%s bot_id=%s", self.channel_code, self.bot_id)
            return None
        return signature, timestamp, nonce

    def _text_message(self, msg, timestamp):
        if msg.type != "text":
            logger.debug("event=wechat_non_text_ignored channel=%s bot_id=%s", self.channel_code, self.bot_id)
            return None
        message = getattr(msg, "content", "")
        sender = getattr(msg, "source", "")
        msg_id = getattr(msg, "id", "") or f"{sender}:{hash(message)}:{timestamp}"
        if not message:
            logger.warning("event=wechat_text_empty channel=%s bot_id=%s", self.channel_code, self.bot_id)
            return None
        return msg_id, message, sender

    @staticmethod
    def _upload_image(client, image, *, platform):
        name = f"{(getattr(image, 'alt', None) or 'image').strip() or 'image'}.png"
        media = client.media.upload("image", (name, io.BytesIO(image.content)))
        media_id = media.get("media_id") if isinstance(media, dict) else getattr(media, "media_id", None)
        if not media_id:
            raise RuntimeError(f"{platform}图片上传未返回 media_id")
        return media_id

    def _log_failure(self, stage, error):
        logger.error(
            "event=wechat_flow_failed channel=%s bot_id=%s failed_stage=%s error_type=%s",
            self.channel_code,
            self.bot_id,
            stage,
            type(error).__name__,
            exc_info=safe_exception_info(error),
        )
