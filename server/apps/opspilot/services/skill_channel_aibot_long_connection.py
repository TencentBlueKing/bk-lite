"""智能体企微机器人长连接：明文帧、终态回复、环境内单连接。"""

from __future__ import annotations

import os
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from apps.core.logger import opspilot_logger as logger
from apps.opspilot.services.skill_channel_aibot_long_connection_media import WecomMediaRejected, upload_wecom_file
from apps.opspilot.services.skill_channel_im_media import wecom_long_connection_outbound
from apps.opspilot.services.skill_channel_long_connection import (
    EMPTY_ANSWER_TEXT,
    FAILURE_TEXT,
    LEADER_LOCK_TTL_SECONDS as LEADER_LOCK_TTL_SECONDS,
    STREAM_DEADLINE_SECONDS as STREAM_DEADLINE_SECONDS,
    STREAM_FINISH_LEAD_SECONDS as STREAM_FINISH_LEAD_SECONDS,
    TIMEOUT_TEXT as TIMEOUT_TEXT,
    UNSUPPORTED_TEXT,
    WECOM_LEADER_LOCK_KEY as LEADER_LOCK_KEY,
    LeaderLock,
    LongConnectionSession,
    MonotonicClock,
    TurnRequest,
)
from apps.opspilot.utils.enterprise_wechat_aibot_chat_flow_utils import EnterpriseWechatAibotChatFlowUtils


def _file_failure_fields(exc: BaseException, default_stage: str) -> tuple[str, str, str]:
    if isinstance(exc, WecomMediaRejected):
        code = exc.errcode if exc.errcode is not None else "-"
        message = exc.errmsg or exc.reason or type(exc).__name__
        return exc.stage or default_stage, str(code), message[:200]
    matched = re.search(r"errcode=(\d+)", str(exc))
    code = matched.group(1) if matched else "-"
    return default_stage, code, type(exc).__name__


DEFAULT_LONG_CONNECTION_URL = "wss://openws.work.weixin.qq.com"
LONG_CONNECTION_URL_ENV = "WECOM_AIBOT_LONG_CONNECTION_URL"
FILE_DELIVERY_FAILED_TEXT = "文件发送失败，请稍后重试或联系管理员"

HEARTBEAT_SECONDS = 30

NON_TEXT_MSGTYPES = frozenset({"image", "file", "voice", "video", "mixed"})

SUBSCRIBE_LOG_TEMPLATE = "event=wecom_aibot_long_connection_subscribed channel_id=%s"
CONNECT_FAILED_LOG_TEMPLATE = "event=wecom_aibot_long_connection_connect_failed channel_id=%s failed_stage=connect error_type=%s"
TRANSPORT_FAILED_LOG_TEMPLATE = "event=wecom_aibot_long_connection_transport_failed channel_id=%s failed_stage=read error_type=%s"
REPLY_FINISHED_LOG_TEMPLATE = "event=wecom_aibot_long_connection_reply_finished channel_id=%s outcome=%s"
IMAGE_REPLY_LOG_TEMPLATE = "event=wecom_aibot_long_connection_image_reply channel_id=%s image_count=%s"
IMAGE_SENT_LOG_TEMPLATE = "event=wecom_aibot_long_connection_image_sent channel_id=%s"
IMAGE_FAILED_LOG_TEMPLATE = "event=wecom_aibot_long_connection_image_failed channel_id=%s failed_stage=%s error_type=%s error_code=%s error_msg=%s"
IMAGE_DELIVERY_FAILED_TEXT = "图片发送失败，请稍后重试"
FILE_SENT_LOG_TEMPLATE = "event=wecom_aibot_long_connection_file_sent channel_id=%s"
FILE_FAILED_LOG_TEMPLATE = "event=wecom_aibot_long_connection_file_failed channel_id=%s failed_stage=%s error_type=%s error_code=%s error_msg=%s"
FILE_NOTICE_FAILED_LOG_TEMPLATE = "event=wecom_aibot_long_connection_file_notice_failed channel_id=%s failed_stage=notify error_type=%s"


def long_connection_url() -> str:
    configured = (os.environ.get(LONG_CONNECTION_URL_ENV) or "").strip()
    return configured or DEFAULT_LONG_CONNECTION_URL


def long_connection_credentials(config: dict[str, Any] | None) -> tuple[str, str] | None:
    """已选长连接且 BotID、长连接 Secret 都有值时返回凭据。"""
    config = config or {}
    if config.get("connectionMode") != "websocket":
        return None
    websocket = config.get("websocket") or {}
    if not isinstance(websocket, dict):
        return None
    bot_id = websocket.get("botId") or websocket.get("bot_id") or ""
    secret = websocket.get("secret") or ""
    if isinstance(bot_id, str):
        bot_id = bot_id.strip()
    else:
        bot_id = ""
    if isinstance(secret, str):
        secret = secret.strip()
    else:
        secret = ""
    if not bot_id or not secret:
        return None
    return bot_id, secret


class AnswerRequest(TurnRequest):
    @property
    def wiki_sender_id(self) -> str:
        return (self.external_user_id or "").strip()


@dataclass
class Turn:
    req_id: str
    stream_id: str
    session_key: str
    session_id: str
    external_user_id: str
    user_message: str
    started_at: float
    generated: str = ""
    closed: bool = False
    request: AnswerRequest | None = None
    files: list[tuple[str, bytes]] = field(default_factory=list)


@dataclass
class LiveConnection:
    bot_id: str
    secret: str
    channel_id: int
    transport: Any
    session: WecomAibotConnection
    last_ping_at: float = 0


class WecomAibotConnection(LongConnectionSession):
    """一条企微长连接上的入站帧与流式回覆。"""

    reply_finished_log = REPLY_FINISHED_LOG_TEMPLATE

    def __init__(self, channel, transport, agent_runner: Callable[[AnswerRequest], None], clock=None):
        super().__init__(channel, agent_runner, clock)
        self.transport = transport

    def send_subscribe(self, bot_id: str, secret: str) -> None:
        self.transport.send_json(
            {
                "cmd": "aibot_subscribe",
                "headers": {"req_id": uuid.uuid4().hex},
                "body": {"bot_id": bot_id, "secret": secret},
            }
        )
        logger.info(SUBSCRIBE_LOG_TEMPLATE, self.channel.id)

    def handle_frame(self, frame: dict[str, Any]) -> str | None:
        """处理一帧。被新连接踢掉时返回 ``kicked``。"""
        if not isinstance(frame, dict):
            return None
        cmd = frame.get("cmd")
        body = frame.get("body") or {}
        if cmd == "aibot_event_callback":
            eventtype = ((body.get("event") or {}) if isinstance(body, dict) else {}).get("eventtype")
            if eventtype == "disconnected_event":
                return "kicked"
            return None
        if cmd != "aibot_msg_callback" or not isinstance(body, dict):
            return None
        msgtype = body.get("msgtype")
        if msgtype == "event":
            return None
        req_id = ((frame.get("headers") or {}).get("req_id")) or ""
        if msgtype in NON_TEXT_MSGTYPES:
            self._reply_unsupported(req_id)
            return None
        if msgtype != "text":
            return None
        self._start_text_turn(body, req_id)
        return None

    def complete_turn(self, turn: Turn) -> None:
        files: list[tuple[str, bytes]] = []
        images: list[tuple[str, bytes]] = []
        with self._lock:
            if turn.closed or (turn.request and turn.request.cancelled):
                return
            turn.closed = True
            content = (turn.generated or "").strip() or EMPTY_ANSWER_TEXT
            files = list(turn.files)
            images = self._send_final(turn, content)
            self._persist_assistant(turn, content)
            self._turns.pop(turn.session_key, None)
        self._deliver_images(turn, images)
        self._deliver_files(turn, files)
        logger.info(REPLY_FINISHED_LOG_TEMPLATE, self.channel.id, "completed")

    def fail_turn(self, turn: Turn, message: str | None = None) -> None:
        with self._lock:
            if turn.closed or (turn.request and turn.request.cancelled):
                return
            turn.closed = True
            content = message or FAILURE_TEXT
            self._send_final(turn, content)
            self._persist_assistant(turn, content)
            self._turns.pop(turn.session_key, None)
        logger.info(REPLY_FINISHED_LOG_TEMPLATE, self.channel.id, "failed")

    def _start_text_turn(self, body: dict[str, Any], req_id: str) -> None:
        raw = ((body.get("text") or {}) if isinstance(body.get("text"), dict) else {}).get("content") or ""
        cleaned = EnterpriseWechatAibotChatFlowUtils.clean_text_message(raw if isinstance(raw, str) else "")
        session_id, external_user_id = _conversation_identity(body)
        session_key = session_id or external_user_id or req_id
        now = self.clock.now()
        with self._lock:
            previous = self._turns.get(session_key)
            if previous is not None:
                self._interrupt_locked(previous)
            turn = Turn(
                req_id=req_id,
                stream_id=uuid.uuid4().hex,
                session_key=session_key,
                session_id=session_id,
                external_user_id=external_user_id,
                user_message=cleaned,
                started_at=now,
            )
            request = AnswerRequest(self, turn)
            refusal = self._register_locked(request)
        if refusal:
            self._send_final(turn, refusal)
            return
        self.agent_runner(request)

    def _reply_unsupported(self, req_id: str) -> None:
        turn = Turn(
            req_id=req_id,
            stream_id=uuid.uuid4().hex,
            session_key="",
            session_id="",
            external_user_id="",
            user_message="",
            started_at=self.clock.now(),
        )
        self._send_final(turn, UNSUPPORTED_TEXT)

    def _deliver_files(self, turn: Turn, files: list[tuple[str, bytes]]) -> None:
        exchange = getattr(self.transport, "exchange", None)
        if not files or exchange is None:
            return
        for filename, content in files:
            stage = "upload"
            try:
                media_id = upload_wecom_file(exchange, filename=filename, content=content)
                stage = "send"
                exchange(
                    {
                        "cmd": "aibot_respond_msg",
                        "headers": {"req_id": turn.req_id},
                        "body": {"msgtype": "file", "file": {"media_id": media_id}},
                    }
                )
            except Exception as exc:
                failed_stage, error_code, error_msg = _file_failure_fields(exc, stage)
                logger.warning(
                    FILE_FAILED_LOG_TEMPLATE,
                    self.channel.id,
                    failed_stage,
                    type(exc).__name__,
                    error_code,
                    error_msg,
                )
                self._notify_file_delivery_failed(turn, filename, exchange)
                continue
            logger.info(FILE_SENT_LOG_TEMPLATE, self.channel.id)

    def _notify_file_delivery_failed(self, turn: Turn, filename: str, exchange) -> None:
        label = (filename or "file").replace("\\", "/").rsplit("/", 1)[-1].strip() or "文件"
        notice = f"{FILE_DELIVERY_FAILED_TEXT}（{label}）"
        try:
            exchange(
                {
                    "cmd": "aibot_respond_msg",
                    "headers": {"req_id": turn.req_id},
                    "body": {"msgtype": "markdown", "markdown": {"content": notice}},
                }
            )
        except Exception as exc:
            logger.warning(FILE_NOTICE_FAILED_LOG_TEMPLATE, self.channel.id, type(exc).__name__)

    def _send_final(self, turn: Turn, content: str) -> list[tuple[str, bytes]]:
        visible, images = wecom_long_connection_outbound(content)
        text = EnterpriseWechatAibotChatFlowUtils.truncate_markdown(visible or "")
        stream: dict[str, Any] = {"id": turn.stream_id, "finish": True, "content": text}
        if images:
            logger.info(IMAGE_REPLY_LOG_TEMPLATE, self.channel.id, len(images))
        self.transport.send_json(
            {
                "cmd": "aibot_respond_msg",
                "headers": {"req_id": turn.req_id},
                "body": {"msgtype": "stream", "stream": stream},
            }
        )
        return images

    def _deliver_images(self, turn: Turn, images: list[tuple[str, bytes]]) -> None:
        exchange = getattr(self.transport, "exchange", None)
        if not images or exchange is None:
            return
        for filename, content in images:
            stage = "upload"
            try:
                media_id = upload_wecom_file(exchange, filename=filename, content=content, media_type="image")
                stage = "send"
                exchange(
                    {
                        "cmd": "aibot_respond_msg",
                        "headers": {"req_id": turn.req_id},
                        "body": {"msgtype": "image", "image": {"media_id": media_id}},
                    }
                )
            except Exception as exc:
                failed_stage, error_code, error_msg = _file_failure_fields(exc, stage)
                logger.warning(
                    IMAGE_FAILED_LOG_TEMPLATE,
                    self.channel.id,
                    failed_stage,
                    type(exc).__name__,
                    error_code,
                    error_msg,
                )
                self._notify_image_delivery_failed(turn, exchange)
                continue
            logger.info(IMAGE_SENT_LOG_TEMPLATE, self.channel.id)

    def _notify_image_delivery_failed(self, turn: Turn, exchange) -> None:
        try:
            exchange(
                {
                    "cmd": "aibot_respond_msg",
                    "headers": {"req_id": turn.req_id},
                    "body": {"msgtype": "markdown", "markdown": {"content": IMAGE_DELIVERY_FAILED_TEXT}},
                }
            )
        except Exception as exc:
            logger.warning(FILE_NOTICE_FAILED_LOG_TEMPLATE, self.channel.id, type(exc).__name__)


class WecomAibotLongConnectionLeader:
    """一个进程维护全部长连接。未持锁时不建立连接。"""

    def __init__(
        self, lock: LeaderLock, opener: Callable[[str], Any], agent_runner: Callable[[AnswerRequest], None], clock=None, url: str | None = None
    ):
        self.lock = lock
        self.opener = opener
        self.agent_runner = agent_runner
        self.clock = clock or MonotonicClock()
        self.url = url if url is not None else long_connection_url()
        self._live: dict[str, LiveConnection] = {}
        self._desired: dict[str, tuple[Any, str]] = {}

    def reconcile(self, channels) -> None:
        if not self.lock.acquire_or_renew():
            self.stop_all()
            return
        desired: dict[str, tuple[Any, str]] = {}
        for channel in channels:
            if not getattr(channel, "enabled", False):
                continue
            creds = long_connection_credentials(getattr(channel, "channel_config", None))
            if creds is None:
                continue
            bot_id, secret = creds
            if bot_id in desired:
                continue
            desired[bot_id] = (channel, secret)
        self._desired = desired
        for bot_id in list(self._live):
            live = self._live[bot_id]
            wanted = desired.get(bot_id)
            if wanted is None or wanted[0].id != live.channel_id or wanted[1] != live.secret:
                self._stop_bot(bot_id)
        for bot_id, (channel, secret) in desired.items():
            if bot_id not in self._live:
                self._connect(channel, bot_id, secret)

    def handle_transport_frame(self, bot_id: str, frame: dict[str, Any]) -> None:
        live = self._live.get(bot_id)
        if live is None:
            return
        outcome = live.session.handle_frame(frame)
        if outcome == "kicked":
            self._on_connection_lost(bot_id)

    def on_transport_closed(self, bot_id: str) -> None:
        self._on_connection_lost(bot_id)

    def pump(self) -> None:
        if not self.lock.held():
            self.stop_all()
            return
        now = self.clock.now()
        for bot_id, live in list(self._live.items()):
            live.session.tick()
            self._maybe_ping(live, now)
            recv = getattr(live.transport, "recv_json", None)
            if recv is None:
                continue
            try:
                frame = recv(0.05)
            except TimeoutError:
                continue
            except Exception as exc:
                logger.warning(
                    TRANSPORT_FAILED_LOG_TEMPLATE,
                    live.channel_id,
                    type(exc).__name__,
                )
                self._on_connection_lost(bot_id)
                continue
            if frame:
                self.handle_transport_frame(bot_id, frame)

    def stop_all(self) -> None:
        for bot_id in list(self._live):
            self._stop_bot(bot_id)

    def _on_connection_lost(self, bot_id: str) -> None:
        wanted = self._desired.get(bot_id)
        self._stop_bot(bot_id)
        if self.lock.held() and wanted is not None:
            self._connect(wanted[0], bot_id, wanted[1])
        elif not self.lock.held():
            self.stop_all()

    def _open_transport(self, bot_id: str, secret: str):
        try:
            return self.opener(self.url, bot_id, secret)
        except TypeError:
            return self.opener(self.url)

    def _connect(self, channel, bot_id: str, secret: str) -> None:
        try:
            transport = self._open_transport(bot_id, secret)
        except Exception as exc:
            logger.warning(CONNECT_FAILED_LOG_TEMPLATE, channel.id, type(exc).__name__)
            return
        session = WecomAibotConnection(channel, transport, self.agent_runner, clock=self.clock)
        try:
            session.send_subscribe(bot_id, secret)
        except Exception as exc:
            logger.warning(CONNECT_FAILED_LOG_TEMPLATE, channel.id, type(exc).__name__)
            _close_transport(transport)
            return
        self._live[bot_id] = LiveConnection(
            bot_id=bot_id,
            secret=secret,
            channel_id=channel.id,
            transport=transport,
            session=session,
            last_ping_at=self.clock.now(),
        )

    def _stop_bot(self, bot_id: str) -> None:
        live = self._live.pop(bot_id, None)
        if live is None:
            return
        _close_transport(live.transport)

    def _maybe_ping(self, live: LiveConnection, now: float) -> None:
        if getattr(live.transport, "owns_heartbeat", False):
            return
        if now - live.last_ping_at < HEARTBEAT_SECONDS:
            return
        try:
            live.transport.send_json({"cmd": "ping", "headers": {"req_id": uuid.uuid4().hex}})
        except Exception as exc:
            logger.warning(TRANSPORT_FAILED_LOG_TEMPLATE, live.channel_id, type(exc).__name__)
            self._on_connection_lost(live.bot_id)
            return
        live.last_ping_at = now


def load_long_connection_channels():
    from apps.opspilot.enum import SkillChannelChoices
    from apps.opspilot.models import SkillChannel

    channels = (
        SkillChannel.objects.filter(
            channel_type=SkillChannelChoices.ENTERPRISE_WECHAT_AIBOT,
            enabled=True,
        )
        .select_related("skill")
        .order_by("id")
    )
    return [channel for channel in channels if long_connection_credentials(channel.channel_config)]


def redis_client_from_env():
    url = (os.environ.get("REDIS_CACHE_URL") or os.environ.get("REDIS_URL") or "").strip()
    if not url:
        return None
    import redis

    return redis.Redis.from_url(url, decode_responses=True)


def _conversation_identity(body: dict[str, Any]) -> tuple[str, str]:
    sender = ""
    sender_info = body.get("from") or {}
    if isinstance(sender_info, dict):
        sender = sender_info.get("userid") or ""
    if not isinstance(sender, str):
        sender = ""
    chatid = body.get("chatid") or ""
    if not isinstance(chatid, str):
        chatid = ""
    return chatid or sender, sender


def _close_transport(transport) -> None:
    close = getattr(transport, "close", None)
    if close is None:
        return
    try:
        close()
    except Exception:
        logger.debug("event=wecom_aibot_long_connection_close_ignored")
