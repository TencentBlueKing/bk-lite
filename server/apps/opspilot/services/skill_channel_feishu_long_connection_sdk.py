"""飞书官方 SDK 适配。连接和心跳用官方客户端，重连由外层先断开再建立一条。"""

from __future__ import annotations

import asyncio
import io
import json
import queue
import re
import threading

import lark_oapi as lark
from lark_oapi.api.im.v1 import (
    CreateFileRequest,
    CreateFileRequestBody,
    CreateImageRequest,
    CreateImageRequestBody,
    P2ImMessageReceiveV1,
    ReplyMessageRequest,
    ReplyMessageRequestBody,
    UpdateMessageRequest,
    UpdateMessageRequestBody,
)
from lark_oapi.core.enum import AccessTokenType
from lark_oapi.core.model import BaseRequest
from lark_oapi.ws import client as ws_client

from apps.core.logger import opspilot_logger as logger
from apps.opspilot.services.skill_channel_feishu_long_connection import FeishuDeliveryError, FeishuInbound

_LOOP_READY = threading.Lock()
_LOOP: asyncio.AbstractEventLoop | None = None
_PING_GUARD = threading.Lock()
_PING_TASKS: dict[int, asyncio.Task] = {}
_CONNECT_TIMEOUT_SECONDS = 30


def inbound_from_event(event: P2ImMessageReceiveV1) -> FeishuInbound | None:
    payload = getattr(event, "event", None)
    message = getattr(payload, "message", None)
    sender = getattr(payload, "sender", None)
    if message is None:
        return None
    message_id = message.message_id or ""
    if not message_id:
        return None
    mentions = []
    for item in message.mentions or []:
        identity = getattr(item, "id", None)
        mentions.append(
            {
                "key": item.key or "",
                "open_id": getattr(identity, "open_id", None) or "",
            }
        )
    sender_id = getattr(sender, "sender_id", None)
    return FeishuInbound(
        message_id=message_id,
        chat_id=message.chat_id or "",
        chat_type=message.chat_type or "",
        message_type=message.message_type or "",
        text=_text_content(message.content, message.message_type),
        mentions=mentions,
        sender_open_id=getattr(sender_id, "open_id", None) or "",
        sender_type=getattr(sender, "sender_type", None) or "user",
    )


def _text_content(content: str | None, message_type: str | None) -> str:
    if message_type != "text" or not content:
        return ""
    try:
        payload = json.loads(content)
    except json.JSONDecodeError:
        return ""
    text = payload.get("text") if isinstance(payload, dict) else ""
    return text if isinstance(text, str) else ""


def _ensure_loop() -> asyncio.AbstractEventLoop:
    """官方 Client.start 会独占导入时的事件循环。多应用共用一个循环，才能在同一进程里各连一条。"""
    global _LOOP
    with _LOOP_READY:
        if _LOOP is not None:
            return _LOOP
        loop = asyncio.new_event_loop()

        def _run() -> None:
            asyncio.set_event_loop(loop)
            ws_client.loop = loop
            loop.run_forever()

        threading.Thread(target=_run, name="feishu-long-connection-loop", daemon=True).start()
        _LOOP = loop
        return loop


async def _connect_once(client: lark.ws.Client, abandoned: threading.Event) -> None:
    """只连一次。失败或调用方放弃时先关掉，不进入 SDK 的无限重连。"""
    try:
        await client._connect()
    except BaseException:
        await _disconnect_client(client)
        raise
    if abandoned.is_set():
        await _disconnect_client(client)
        raise TimeoutError("feishu long connection connect abandoned")
    _start_ping(client)


async def _disconnect_client(client: lark.ws.Client) -> None:
    try:
        await client._disconnect()
    except Exception as exc:
        logger.warning("event=feishu_long_connection_sdk_disconnect_failed failed_stage=disconnect error_type=%s", type(exc).__name__)


def _start_ping(client: lark.ws.Client) -> None:
    loop = asyncio.get_running_loop()
    task = loop.create_task(client._ping_loop())
    with _PING_GUARD:
        _PING_TASKS[id(client)] = task


_CLOSE_TIMEOUT_SECONDS = 5


class _OwnedLarkClient(lark.ws.Client):
    """官方协议不变。每个应用自己持有接收、心跳和缓存任务，关闭时一起取消。"""

    def __init__(self, *args, **kwargs):
        self._owned_tasks: set[asyncio.Task] = set()
        super().__init__(*args, **kwargs)

    def _remember_current_task(self) -> None:
        task = asyncio.current_task()
        if task is not None and task not in self._owned_tasks:
            self._owned_tasks.add(task)
            task.add_done_callback(self._owned_tasks.discard)

    async def _receive_message_loop(self):
        self._remember_current_task()
        return await super()._receive_message_loop()

    async def _handle_message(self, message):
        self._remember_current_task()
        return await super()._handle_message(message)


async def _release_client(client: lark.ws.Client) -> None:
    client._auto_reconnect = False
    tasks: list[asyncio.Task] = []
    with _PING_GUARD:
        ping = _PING_TASKS.pop(id(client), None)
    if ping is not None:
        tasks.append(ping)
    cron = getattr(getattr(client, "_cache", None), "_cron", None)
    if isinstance(cron, asyncio.Task):
        tasks.append(cron)
    tasks.extend(getattr(client, "_owned_tasks", ()))
    running = asyncio.get_running_loop()
    waiting: list[asyncio.Task] = []
    seen: set[asyncio.Task] = set()
    for task in tasks:
        if task in seen or task.done():
            continue
        seen.add(task)
        task.cancel()
        if task.get_loop() is running:
            waiting.append(task)
    if waiting:
        await asyncio.wait(waiting, timeout=_CLOSE_TIMEOUT_SECONDS)
    await _disconnect_client(client)


def _boot(client: lark.ws.Client) -> None:
    loop = _ensure_loop()
    abandoned = threading.Event()
    future = asyncio.run_coroutine_threadsafe(_connect_once(client, abandoned), loop)
    try:
        future.result(timeout=_CONNECT_TIMEOUT_SECONDS)
    except Exception as exc:
        abandoned.set()
        future.cancel()
        _shutdown(client)
        logger.warning("event=feishu_long_connection_sdk_connect_failed failed_stage=connect error_type=%s", type(exc).__name__)
        raise


def _open_owned_client(app_id: str, app_secret: str, handler) -> _OwnedLarkClient:
    """在长连接循环上创建客户端，缓存定时任务才能和接收任务一起取消。"""
    loop = _ensure_loop()

    async def build() -> _OwnedLarkClient:
        return _OwnedLarkClient(
            app_id,
            app_secret,
            event_handler=handler,
            log_level=lark.LogLevel.WARNING,
            domain=lark.FEISHU_DOMAIN,
            auto_reconnect=False,
        )

    client = asyncio.run_coroutine_threadsafe(build(), loop).result(timeout=_CONNECT_TIMEOUT_SECONDS)
    _boot(client)
    return client


def _shutdown(client: lark.ws.Client) -> None:
    loop = _LOOP
    if loop is None:
        return
    future = asyncio.run_coroutine_threadsafe(_release_client(client), loop)
    try:
        future.result(timeout=_CLOSE_TIMEOUT_SECONDS + 1)
    except Exception as exc:
        future.cancel()
        logger.warning("event=feishu_long_connection_sdk_disconnect_failed failed_stage=disconnect error_type=%s", type(exc).__name__)


def _ignore_p2p_chat_entered(_event) -> None:
    """用户打开私聊时飞书会推这个事件。不需要回复，但必须登记，否则 SDK 回失败并打 ERROR。"""
    return None


def build_event_handler(on_message):
    return (
        lark.EventDispatcherHandler.builder("", "")
        .register_p2_im_message_receive_v1(on_message)
        .register_p2_im_chat_access_event_bot_p2p_chat_entered_v1(_ignore_p2p_chat_entered)
        .build()
    )


class LarkFeishuTransport:
    """一个飞书应用的长连接和开放接口。事件回调只入队。"""

    def __init__(self, app_id: str, app_secret: str):
        self._events: queue.Queue[FeishuInbound] = queue.Queue()
        handler = build_event_handler(self._on_message)
        self._api = lark.Client.builder().app_id(app_id).app_secret(app_secret).domain(lark.FEISHU_DOMAIN).build()
        self._bot_open_id = ""
        self._ws = _open_owned_client(app_id, app_secret, handler)

    def poll(self, timeout: float) -> FeishuInbound | None:
        try:
            return self._events.get(timeout=timeout)
        except queue.Empty:
            return None

    def close(self) -> None:
        _shutdown(self._ws)

    def connected(self) -> bool:
        return getattr(self._ws, "_conn", None) is not None

    def bot_open_id(self) -> str:
        if self._bot_open_id:
            return self._bot_open_id
        request = BaseRequest.builder().http_method(lark.HttpMethod.GET).uri("/open-apis/bot/v3/info").token_types({AccessTokenType.TENANT}).build()
        response = self._api.request(request)
        if not response.success():
            raise FeishuDeliveryError("bot info rejected")
        try:
            payload = json.loads(response.raw.content.decode("utf-8"))
        except (AttributeError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise FeishuDeliveryError("bot info unreadable") from exc
        open_id = ((payload.get("bot") or {}).get("open_id")) or ""
        if not isinstance(open_id, str) or not open_id:
            raise FeishuDeliveryError("bot info missing open_id")
        self._bot_open_id = open_id
        return open_id

    def reply_markdown(self, message_id: str, text: str) -> str:
        body = ReplyMessageRequestBody.builder().msg_type("post").content(_markdown_body(text)).build()
        request = ReplyMessageRequest.builder().message_id(message_id).request_body(body).build()
        response = self._api.im.v1.message.reply(request)
        if not response.success() or response.data is None or not response.data.message_id:
            raise FeishuDeliveryError("reply rejected")
        return response.data.message_id

    def update_markdown(self, message_id: str, text: str) -> None:
        body = UpdateMessageRequestBody.builder().msg_type("post").content(_markdown_body(text)).build()
        request = UpdateMessageRequest.builder().message_id(message_id).request_body(body).build()
        response = self._api.im.v1.message.update(request)
        if not response.success():
            raise FeishuDeliveryError("update rejected")

    def reply_image(self, message_id: str, filename: str, content: bytes, content_type: str) -> None:
        image_key = self._upload_image(filename, content, content_type)
        body = ReplyMessageRequestBody.builder().msg_type("image").content(json.dumps({"image_key": image_key})).build()
        request = ReplyMessageRequest.builder().message_id(message_id).request_body(body).build()
        response = self._api.im.v1.message.reply(request)
        if not response.success():
            _reject(response, "image_reply")

    def reply_file(self, message_id: str, filename: str, content: bytes) -> None:
        file_key = self._upload(filename, content)
        body = ReplyMessageRequestBody.builder().msg_type("file").content(json.dumps({"file_key": file_key})).build()
        request = ReplyMessageRequest.builder().message_id(message_id).request_body(body).build()
        response = self._api.im.v1.message.reply(request)
        if not response.success():
            _reject(response, "file_reply")

    def _upload_image(self, filename: str, content: bytes, content_type: str) -> str:
        response = self._api.im.v1.image.create(upload_image_request(filename, content, content_type))
        if not response.success() or response.data is None or not response.data.image_key:
            _reject(response, "image_upload")
        return response.data.image_key

    def _upload(self, filename: str, content: bytes) -> str:
        response = self._api.im.v1.file.create(upload_file_request(filename, content))
        if not response.success() or response.data is None or not response.data.file_key:
            _reject(response, "upload")
        return response.data.file_key

    def _on_message(self, event: P2ImMessageReceiveV1) -> None:
        try:
            inbound = inbound_from_event(event)
        except Exception as exc:
            logger.warning("event=feishu_long_connection_event_ignored failed_stage=parse error_type=%s", type(exc).__name__)
            return
        if inbound is not None:
            self._events.put(inbound)


def _safe_filename(filename: str) -> str:
    name = (filename or "file").replace("\\", "/").rsplit("/", 1)[-1].strip() or "file"
    name = "".join(ch for ch in name if ch not in '\\/:*?"<>|')
    return name or "file.txt"


def upload_image_request(filename: str, content: bytes, content_type: str) -> CreateImageRequest:
    """图片分段必须带文件名。飞书拒收没有 filename 的上传。"""
    safe_name = _image_filename(filename, content_type)
    payload = (safe_name, io.BytesIO(content), content_type or "image/png")
    body = CreateImageRequestBody.builder().image_type("message").image(payload).build()
    return CreateImageRequest.builder().request_body(body).build()


def _image_filename(filename: str, content_type: str) -> str:
    name = _safe_filename(filename)
    if "." in name:
        return name
    extension = {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/gif": ".gif",
        "image/webp": ".webp",
    }.get((content_type or "").split(";", 1)[0].strip().lower(), ".png")
    return f"{name}{extension}"


def upload_file_request(filename: str, content: bytes) -> CreateFileRequest:
    """文件分段必须带文件名。只传 BytesIO 时官方 SDK 不会写 filename，飞书会拒收。"""
    safe_name = _safe_filename(filename)
    payload = (safe_name, io.BytesIO(content), "application/octet-stream")
    body = CreateFileRequestBody.builder().file_type("stream").file_name(safe_name).file(payload).build()
    return CreateFileRequest.builder().request_body(body).build()


def _reject(response, stage: str) -> None:
    code = getattr(response, "code", None)
    detail = getattr(response, "msg", None) or ""
    if not isinstance(detail, str):
        detail = ""
    raise FeishuDeliveryError(stage, code=str(code if code is not None else "-"), detail=detail)


_FEISHU_COMMANDS = ("/切换组织", "/取消")


def _keep_feishu_commands_tight(text: str) -> str:
    """飞书会在半角斜杠和汉字之间插空格。放进行内代码后不再改写。"""
    for command in _FEISHU_COMMANDS:
        wrapped = f"`{command}`"
        text = text.replace(wrapped, command)
        text = text.replace(command, wrapped)
    return text


def _markdown_body(text: str) -> str:
    text = re.sub(r"<(?=/?at(?:\s|>))", "&lt;", text, flags=re.IGNORECASE)
    text = _keep_feishu_commands_tight(text)
    return json.dumps({"zh_cn": {"content": [[{"tag": "md", "text": text}]]}}, ensure_ascii=False)


def open_feishu_sdk_transport(app_id: str, app_secret: str) -> LarkFeishuTransport:
    return LarkFeishuTransport(app_id, app_secret)
