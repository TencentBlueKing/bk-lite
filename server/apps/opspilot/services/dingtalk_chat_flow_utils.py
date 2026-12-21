import hashlib
import hmac
import json
import re
import threading
from base64 import b64encode
from urllib.parse import unquote, urlparse

import dingtalk_stream
import requests
from django.http import JsonResponse

from apps.core.logger import opspilot_logger as logger
from apps.core.logger import safe_exception_info
from apps.opspilot.models import Bot, BotWorkFlow
from apps.opspilot.services.wiki.chat_material_service import WIKI_MATERIAL_ACTOR_KEY, external_actor
from apps.opspilot.utils.base_chat_flow_utils import BaseChatFlowUtils
from apps.opspilot.utils.chat_flow_utils.engine.factory import create_chat_flow_engine
from apps.opspilot.utils.flow_locale import WORKBENCH_DEFAULT_LOCALE
from nats_client.utils import database_sync_to_async

# 钉钉官方域名白名单
DINGTALK_ALLOWED_DOMAINS = [
    "oapi.dingtalk.com",
    "api.dingtalk.com",
]

# 单进程内每个 Bot 只保留一个活动客户端；当前不保证多进程唯一性。
_dingtalk_stream_clients: dict[int, object] = {}
_dingtalk_stream_clients_lock = threading.RLock()


def is_valid_dingtalk_url(url: str) -> bool:
    """验证 URL 是否为钉钉官方域名，防止 SSRF 攻击"""
    if not url:
        return False
    try:
        # 拒绝含反斜杠的 URL（urlparse 与 requests 解析不一致，可绕过域名校验）
        if "\\" in url:
            return False
        parsed = urlparse(url)
        if parsed.scheme not in ("https", "http"):
            return False
        # 拒绝含 userinfo（@）的 URL，防止 user@host 形式的绕过
        if "@" in (parsed.netloc or ""):
            return False
        hostname = parsed.hostname
        if not hostname:
            return False
        # 对 hostname 解码后校验，防止 %23 %00 等编码绕过
        decoded_hostname = unquote(hostname).lower()
        if decoded_hostname != hostname:
            return False
        # hostname 只允许字母、数字、连字符、点号
        if not re.match(r"^[a-z0-9\-\.]+$", hostname):
            return False
        return hostname in DINGTALK_ALLOWED_DOMAINS or hostname.endswith(".dingtalk.com")
    except Exception:
        return False


class DingTalkChatFlowUtils(BaseChatFlowUtils):
    """钉钉 ChatFlow 工具类

    继承 BaseChatFlowUtils，实现钉钉特定的消息发送逻辑
    """

    # 渠道配置
    channel_name = "钉钉"
    channel_code = "dingtalk"
    cache_key_prefix = "dingtalk_msg"

    def __init__(self, bot_id):
        """初始化钉钉ChatFlow工具类

        Args:
            bot_id: Bot ID
        """
        super().__init__(bot_id)

    def validate_bot_and_workflow(self):
        """验证Bot和ChatFlow配置

        Returns:
            tuple: (bot_chat_flow, error_response)
                   如果验证失败，error_response不为None
        """
        # 验证Bot对象
        bot_obj = Bot.objects.filter(id=self.bot_id, online=True).first()
        if not bot_obj:
            logger.error(f"钉钉ChatFlow执行失败：Bot {self.bot_id} 不存在或未上线")
            return None, JsonResponse({"success": False, "message": "Bot not found"})

        # 验证工作流配置
        bot_chat_flow = BotWorkFlow.objects.filter(bot_id=bot_obj.id).first()
        if not bot_chat_flow:
            logger.error(f"钉钉ChatFlow执行失败：Bot {self.bot_id} 未配置工作流")
            return None, JsonResponse({"success": False, "message": "Workflow not configured"})

        if not bot_chat_flow.flow_json:
            logger.error(f"钉钉ChatFlow执行失败：Bot {self.bot_id} 工作流配置为空")
            return None, JsonResponse({"success": False, "message": "Workflow config is empty"})

        return bot_chat_flow, None

    def get_dingtalk_node_config(self, bot_chat_flow):
        """从ChatFlow中获取钉钉节点配置

        Returns:
            tuple: (dingtalk_config_dict, error_response)
                   成功时返回配置字典和None，失败时返回None和错误响应
        """
        flow_nodes = bot_chat_flow.flow_json.get("nodes", [])
        dingtalk_nodes = [node for node in flow_nodes if node.get("type") == "dingtalk"]

        if not dingtalk_nodes:
            logger.error(f"钉钉ChatFlow执行失败：Bot {self.bot_id} 工作流中没有钉钉节点")
            return None, JsonResponse({"success": False, "message": "DingTalk node not found"})

        dingtalk_node = dingtalk_nodes[0]
        dingtalk_data = dingtalk_node.get("data", {})
        dingtalk_config = dingtalk_data.get("config", {})

        # 验证必需参数
        required_params = ["client_id", "client_secret"]
        missing_params = [p for p in required_params if not dingtalk_config.get(p)]
        dingtalk_config["node_id"] = dingtalk_node["id"]
        if missing_params:
            logger.error(f"钉钉ChatFlow执行失败：Bot {self.bot_id} 缺少配置参数: {', '.join(missing_params)}")
            return None, JsonResponse(
                {
                    "success": False,
                    "message": f"Missing config: {', '.join(missing_params)}",
                }
            )

        return dingtalk_config, None

    def verify_signature(self, timestamp, sign, app_secret):
        """验证钉钉签名

        Args:
            timestamp: 时间戳
            sign: 签名
            app_secret: 应用密钥

        Returns:
            bool: 签名是否有效
        """
        try:
            # 根据钉钉文档，签名算法：HmacSHA256(timestamp + "\n" + app_secret)
            string_to_sign = f"{timestamp}\n{app_secret}"
            hmac_code = hmac.new(
                app_secret.encode("utf-8"),
                string_to_sign.encode("utf-8"),
                digestmod=hashlib.sha256,
            ).digest()
            calculated_sign = b64encode(hmac_code).decode("utf-8")
            return calculated_sign == sign
        except Exception as e:
            logger.error(f"钉钉签名验证失败，Bot {self.bot_id}，错误: {str(e)}")
            return False

    def execute_chatflow_with_message(self, bot_chat_flow, node_id, message, sender_id, is_third_party=False):
        """执行ChatFlow并返回结果

        Args:
            bot_chat_flow: Bot工作流对象
            node_id: 节点ID
            message: 用户消息
            sender_id: 发送者ID
            is_third_party: 是否为第三方渠道调用，默认False

        Returns:
            str: ChatFlow执行结果文本
        """
        logger.info(f"钉钉执行ChatFlow流程开始，Bot {self.bot_id}, Node {node_id}")

        # 创建ChatFlow引擎
        engine = create_chat_flow_engine(bot_chat_flow, node_id)

        # 准备输入数据
        input_data = {
            "last_message": message,
            "user_id": sender_id,
            "bot_id": self.bot_id,
            "node_id": node_id,
            "channel": "ding_talk",
            "is_third_party": is_third_party,
            "locale": WORKBENCH_DEFAULT_LOCALE,
            WIKI_MATERIAL_ACTOR_KEY: external_actor(sender_id),
        }

        # 执行ChatFlow
        result = engine.execute(input_data)

        # 处理执行结果
        if isinstance(result, dict):
            reply_text = result.get("content") or result.get("data") or str(result)
        else:
            reply_text = str(result) if result else "处理完成"

        logger.info(f"钉钉ChatFlow流程执行完成，Bot {self.bot_id}")

        return reply_text

    def get_access_token(self, app_key, app_secret):
        """获取钉钉access_token

        Args:
            app_key: 应用Key
            app_secret: 应用密钥

        Returns:
            str: access_token
        """
        try:
            url = "https://oapi.dingtalk.com/gettoken"
            params = {"appkey": app_key, "appsecret": app_secret}
            response = requests.get(url, params=params, timeout=10)
            data = response.json()
            if data.get("errcode") != 0:
                raise Exception(f"获取access_token失败: {data.get('errmsg')}")
            return data["access_token"]
        except Exception as e:
            logger.error(f"钉钉获取access_token失败，Bot {self.bot_id}，错误: {str(e)}")
            raise

    def send_message(self, webhook_url, msg_type, content):
        """发送钉钉消息

        Args:
            webhook_url: Webhook URL
            msg_type: 消息类型 (text, markdown等)
            content: 消息内容

        Returns:
            bool: 是否发送成功
        """
        try:
            if not webhook_url:
                logger.error(f"钉钉发送消息失败：缺少webhook_url，Bot {self.bot_id}")
                return False

            if not is_valid_dingtalk_url(webhook_url):
                logger.error(f"钉钉发送消息失败：webhook_url 不是有效的钉钉域名，Bot {self.bot_id}")
                return False

            payload = {"msgtype": msg_type, msg_type: content}

            response = requests.post(webhook_url, json=payload, timeout=10)
            result = response.json()

            if result.get("errcode") != 0:
                logger.error(f"钉钉发送消息失败，Bot {self.bot_id}，错误: {result.get('errmsg')}")
                return False

            logger.info(f"钉钉消息发送成功，Bot {self.bot_id}")
            return True

        except Exception as e:
            logger.error(f"钉钉发送消息异常，Bot {self.bot_id}，错误: {str(e)}")
            return False

    def send_reply(self, reply_text: str, sender_id: str, config: dict):
        """发送回复消息到钉钉（实现基类抽象方法）

        Args:
            reply_text: 回复文本
            sender_id: 发送者ID（钉钉用户ID）
            config: 钉钉配置，包含 webhook_url
        """
        if not reply_text:
            logger.warning(f"钉钉回复消息为空，Bot {self.bot_id}")
            return

        webhook_url = config.get("webhook_url")
        if not webhook_url:
            logger.error(f"钉钉发送回复失败：缺少 webhook_url，Bot {self.bot_id}")
            return

        # 处理换行符
        reply_text = reply_text.replace("\r\n", "\n").replace("\r", "\n")

        # 使用 text 类型发送消息
        self.send_message(webhook_url, "text", {"content": reply_text})

    def handle_dingtalk_message(self, request, bot_chat_flow, dingtalk_config):
        """处理钉钉消息

        采用 Celery 异步处理模式：
        1. 立即返回 success 给钉钉（避免超时重试）
        2. 使用两阶段去重（processing → completed）
        3. 通过 Celery 任务异步执行 ChatFlow 并回复

        Returns:
            JsonResponse: 消息处理响应
        """
        try:
            # 解析请求数据
            data = json.loads(request.body)
            logger.info(f"钉钉收到消息，Bot {self.bot_id}")

            # 验证签名（如果有）
            timestamp = request.headers.get("timestamp")
            sign = request.headers.get("sign")
            if timestamp and sign:
                if not self.verify_signature(timestamp, sign, dingtalk_config["client_secret"]):
                    logger.error(f"钉钉消息签名验证失败，Bot {self.bot_id}")
                    return JsonResponse({"success": False, "message": "Invalid signature"})

            # 获取消息内容
            msg_type = data.get("msgtype")
            if msg_type != "text":
                logger.info(f"钉钉收到非文本消息，类型: {msg_type}，Bot {self.bot_id}，忽略处理")
                return JsonResponse({"success": True})

            text_content = data.get("text", {}).get("content", "")
            sender_id = data.get("senderStaffId", "") or data.get("senderId", "")
            msg_id = data.get("msgId", "") or f"{sender_id}:{hash(text_content)}:{timestamp or ''}"
            webhook_url = data.get("sessionWebhook")

            if not text_content:
                logger.warning(f"钉钉收到空消息，Bot {self.bot_id}")
                return JsonResponse({"success": True})

            # 两阶段去重检查（使用基类原子操作）
            if self.is_message_processed(msg_id):
                logger.info(f"钉钉消息已处理或处理中，跳过，Bot {self.bot_id}，MsgId {msg_id}")
                return JsonResponse({"success": True})

            # 使用 Celery 任务异步处理（替代 daemon 线程）
            from apps.opspilot.tasks import process_dingtalk_message

            process_dingtalk_message.delay(
                bot_id=self.bot_id,
                msg_id=msg_id,
                text_content=text_content,
                sender_id=sender_id,
                webhook_url=webhook_url,
                config=dingtalk_config,
            )

            logger.info(f"钉钉消息已接收，Celery 任务已投递，Bot {self.bot_id}，MsgId {msg_id}")
            return JsonResponse({"success": True})

        except Exception as e:
            logger.error(f"钉钉ChatFlow流程执行失败，Bot {self.bot_id}，错误: {str(e)}")
            logger.exception(e)
            return JsonResponse({"success": False, "message": str(e)})


class DingTalkStreamEventHandler(dingtalk_stream.EventHandler):
    """钉钉Stream模式事件处理器"""

    def __init__(self, bot_id):
        super().__init__()
        self.bot_id = bot_id

    async def process(self, event):
        """处理钉钉Stream事件"""
        logger.info(f"钉钉Stream收到事件，Bot {self.bot_id}")
        return dingtalk_stream.AckMessage.STATUS_OK, "OK"


class DingTalkStreamCallbackHandler(dingtalk_stream.CallbackHandler):
    """钉钉Stream模式回调处理器"""

    def __init__(self, bot_id, node_id, client_id):
        super().__init__()
        self.bot_id = bot_id
        self.node_id = node_id
        self.client_id = client_id
        self.utils = DingTalkChatFlowUtils(bot_id)

    def _execute_online_workflow(self, message, sender_id):
        workflow = BotWorkFlow.objects.select_related("bot").filter(bot_id=self.bot_id, bot__online=True).first()
        if workflow is None:
            return None

        for node in workflow.flow_json.get("nodes", []):
            if node.get("id") != self.node_id or node.get("type") != "dingtalk":
                continue
            if node.get("data", {}).get("config", {}).get("client_id") == self.client_id:
                return self.utils.execute_chatflow_with_message(workflow, self.node_id, message, sender_id, is_third_party=True)
        return None

    async def process(self, callback):
        """处理钉钉机器人消息回调

        Args:
            callback: 钉钉回调消息对象（dingtalk_stream.CallbackMessage）

        Returns:
            tuple: (status, reply_text)
        """
        try:
            # 获取消息内容
            incoming_message = callback.data
            logger.info(f"钉钉Stream收到消息，Bot {self.bot_id}")

            msg_type = incoming_message.get("msgtype")
            if msg_type != "text":
                logger.info(f"钉钉Stream收到非文本消息，类型: {msg_type}，Bot {self.bot_id}，忽略处理")
                return dingtalk_stream.AckMessage.STATUS_OK, "OK"

            text_content = incoming_message.get("text", {}).get("content", "")
            sender_id = incoming_message.get("senderStaffId", "") or incoming_message.get("senderId", "")

            if not text_content:
                logger.warning(f"钉钉Stream收到空消息，Bot {self.bot_id}")
                return dingtalk_stream.AckMessage.STATUS_OK, "OK"

            reply_text = await database_sync_to_async(self._execute_online_workflow, thread_sensitive=False)(text_content, sender_id)
            if reply_text is None:
                return dingtalk_stream.AckMessage.STATUS_OK, "OK"

            logger.info(f"钉钉Stream处理完成，Bot {self.bot_id}")

            # 返回回复消息
            return dingtalk_stream.AckMessage.STATUS_OK, {
                "msgtype": "text",
                "text": {"content": reply_text},
            }

        except Exception as e:
            logger.error(f"钉钉Stream处理消息失败，Bot {self.bot_id}，错误: {str(e)}")
            logger.exception(e)
            return dingtalk_stream.AckMessage.STATUS_SYSTEM_EXCEPTION, str(e)


def start_dingtalk_stream_client(bot_id, dingtalk_config):
    """启动钉钉Stream客户端（长连接模式）

    Args:
        bot_id: Bot ID
        dingtalk_config: 钉钉配置字典（需包含client_id和client_secret）

    Returns:
        bool: 是否成功启动
    """
    failed_stage = "read_config"
    try:
        client_id = dingtalk_config.get("client_id")
        client_secret = dingtalk_config.get("client_secret")

        if not client_id or not client_secret:
            logger.warning(
                "event=dingtalk_stream_start_rejected bot_id=%s " "failed_stage=validate_config error_type=missing_credentials",
                bot_id,
            )
            return False

        failed_stage = "acquire_start_lock"
        with _dingtalk_stream_clients_lock:
            if bot_id in _dingtalk_stream_clients:
                logger.debug("event=dingtalk_stream_start_reused bot_id=%s", bot_id)
                return True

            failed_stage = "build_client"
            credential = dingtalk_stream.Credential(client_id, client_secret)
            client = dingtalk_stream.DingTalkStreamClient(credential)
            client.register_all_event_handler(DingTalkStreamEventHandler(bot_id))

            callback_handler = DingTalkStreamCallbackHandler(bot_id, dingtalk_config["node_id"], client_id)
            client.register_callback_handler(dingtalk_stream.ChatbotMessage.TOPIC, callback_handler)

            def start_client():
                try:
                    logger.debug("event=dingtalk_stream_client_starting bot_id=%s", bot_id)
                    client.start_forever()
                except Exception as error:
                    logger.error(
                        "event=dingtalk_stream_runtime_failed bot_id=%s " "failed_stage=start_forever error_type=%s",
                        bot_id,
                        type(error).__name__,
                        exc_info=safe_exception_info(error),
                    )
                finally:
                    with _dingtalk_stream_clients_lock:
                        if _dingtalk_stream_clients.get(bot_id) is client:
                            _dingtalk_stream_clients.pop(bot_id)
                    logger.info("event=dingtalk_stream_client_exited bot_id=%s", bot_id)

            thread = threading.Thread(target=start_client, daemon=True)
            _dingtalk_stream_clients[bot_id] = client
            failed_stage = "thread_start"
            try:
                thread.start()
            except Exception:
                if _dingtalk_stream_clients.get(bot_id) is client:
                    _dingtalk_stream_clients.pop(bot_id)
                raise

        logger.info("event=dingtalk_stream_start_accepted bot_id=%s", bot_id)
        return True

    except Exception as error:
        logger.error(
            "event=dingtalk_stream_start_failed bot_id=%s failed_stage=%s error_type=%s",
            bot_id,
            failed_stage,
            type(error).__name__,
            exc_info=safe_exception_info(error),
        )
        return False
