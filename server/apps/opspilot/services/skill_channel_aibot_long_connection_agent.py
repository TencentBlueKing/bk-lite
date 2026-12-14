"""长连接上的智能体执行：只把最终回答正文推回会话。"""

from __future__ import annotations

import asyncio
import uuid

from apps.core.logger import opspilot_logger as logger
from apps.opspilot.enum import SkillChannelChoices
from apps.opspilot.models.bot_mgmt import WorkflowAttachmentAsset
from apps.opspilot.services import skill_channel_chat_service
from apps.opspilot.services.skill_channel_aibot_long_connection import FAILURE_TEXT, AnswerRequest
from apps.opspilot.services.skill_channel_aibot_long_connection_media import attachment_from_tool_result, generated_file_from_agui_event
from apps.opspilot.services.skill_channel_tool_organization import (
    OrganizationChoiceRequired,
    append_binding_notice,
    attach_server_tool_actor,
    begin_im_turn,
)
from apps.opspilot.services.workflow_attachment_service import resolve_signed_attachment_token

ATTACHMENT_READ_FAILED_LOG_TEMPLATE = "event=wecom_aibot_long_connection_file_failed channel_id=%s failed_stage=read_attachment error_type=%s"
FILE_READY_LOG_TEMPLATE = "event=wecom_aibot_long_connection_file_ready channel_id=%s file_count=%s"


def _files_for_execution(execution_id: str, channel_id: int) -> list[tuple[str, bytes]]:
    """这一轮技能写进附件表的文件。流里没带上工具结果时也能发出去。"""
    files: list[tuple[str, bytes]] = []
    for asset in WorkflowAttachmentAsset.objects.filter(execution_id=execution_id).order_by("id"):
        if not asset.file:
            continue
        try:
            with asset.file.open("rb") as handle:
                content = handle.read()
        except Exception as exc:
            logger.warning(ATTACHMENT_READ_FAILED_LOG_TEMPLATE, channel_id, type(exc).__name__)
            continue
        if content:
            files.append((asset.filename or "file", content))
    return files


_CANCEL_POLL_SECONDS = 0.05

ANSWER_FAILED_LOG_TEMPLATE = "event=wecom_aibot_long_connection_answer_failed channel_id=%s failed_stage=run_agent error_type=%s"


def run_long_connection_answer(request: AnswerRequest) -> None:
    """在后台消费智能体事件，交付本轮结论。"""
    import threading

    threading.Thread(
        target=_run_guarded,
        args=(request,),
        name=f"wecom-aibot-{request.channel.id}",
        daemon=True,
    ).start()


def _run_guarded(request: AnswerRequest) -> None:
    from django.db import close_old_connections

    close_old_connections()
    try:
        _run(request)
    except Exception as exc:
        proxy = RuntimeError(type(exc).__name__)
        proxy.__traceback__ = exc.__traceback__
        logger.error(
            ANSWER_FAILED_LOG_TEMPLATE,
            request.channel.id,
            type(exc).__name__,
            exc_info=(type(proxy), proxy, proxy.__traceback__),
        )
        request.fail()
    finally:
        close_old_connections()


def _read_generated_attachment(channel_id: int, filename: str, token: str) -> tuple[str, bytes] | None:
    try:
        asset = resolve_signed_attachment_token(token)
        if asset is None or not asset.file:
            return None
        with asset.file.open("rb") as handle:
            content = handle.read()
    except Exception as exc:
        logger.warning(ATTACHMENT_READ_FAILED_LOG_TEMPLATE, channel_id, type(exc).__name__)
        return None
    if not content:
        return None
    return filename or asset.filename or "file", content


def user_visible_failure(event: dict) -> str | None:
    """智能体流里已经展示给用户的失败说明。没有这句时由会话回落到渠道固定文案。"""
    if not isinstance(event, dict) or event.get("type") not in {"ERROR", "RUN_ERROR"}:
        return None
    text = event.get("error") or event.get("message") or ""
    if not isinstance(text, str):
        return None
    text = text.strip()
    return text or None


async def _aclose_stream(stream) -> None:
    close = getattr(stream, "aclose", None)
    if close is None:
        return
    try:
        await close()
    except Exception:
        logger.debug("event=wecom_aibot_long_connection_stream_close_ignored")


def _resume_turn(channel, actor, request, conversation, skill):
    """组织指令先于模型。返回空表示这一轮已经直接回复。"""
    decision = begin_im_turn(channel, actor, request.user_message)
    if decision.action == "reply":
        request.publish(decision.reply)
        request.finish()
        return None
    prompt = request.user_message
    history = None
    target = conversation
    if decision.action == "replay":
        found = skill_channel_chat_service.owned_conversation(channel, request.external_user_id or "", decision.replay_conversation_id)
        if found is not None:
            target = found
        prompt, history = skill_channel_chat_service.history_before_last_user_message(target, skill.conversation_window_size or 10)
        if not str(prompt).strip():
            request.publish(decision.reply)
            request.finish()
            return None
    if history is None:
        history = skill_channel_chat_service._history_from_conversation(target, skill.conversation_window_size or 10)
    return prompt, history, target


async def _consume_answer(request: AnswerRequest, stream) -> tuple[str | None, str]:
    messages: dict[str, list[str]] = {}
    failure = None
    finished = False

    async def pump():
        nonlocal failure, finished
        async for line in stream:
            if request.cancelled:
                return
            piece = line.decode("utf-8") if isinstance(line, (bytes, bytearray)) else str(line)
            for event in skill_channel_chat_service.parse_sse_json_payloads(piece):
                generated_file = generated_file_from_agui_event(event)
                if generated_file is not None:
                    request.add_generated_file(*generated_file)
                    continue
                attachment = attachment_from_tool_result(event)
                if attachment is not None:
                    loaded = _read_generated_attachment(request.channel.id, *attachment)
                    if loaded is not None:
                        request.add_generated_file(*loaded)
                    continue
                event_type = event.get("type")
                if event_type in {"ERROR", "RUN_ERROR"}:
                    failure = user_visible_failure(event) or FAILURE_TEXT
                    return
                if event_type == "RUN_FINISHED":
                    finished = True
                if event_type == "CUSTOM" and event.get("name") == "assistant_text_retract":
                    value = event.get("value")
                    if isinstance(value, dict) and isinstance(value.get("message_id"), str):
                        messages.pop(value["message_id"], None)
                    continue
                delta = event.get("delta")
                if event_type == "TEXT_MESSAGE_CONTENT" and isinstance(delta, str) and delta:
                    message_id = event.get("messageId") or event.get("message_id")
                    messages.setdefault(message_id if isinstance(message_id, str) else "", []).append(delta)

    worker = asyncio.create_task(pump())
    try:
        while not worker.done():
            if request.cancelled:
                worker.cancel()
                break
            await asyncio.sleep(_CANCEL_POLL_SECONDS)
        try:
            await worker
        except asyncio.CancelledError:
            if not request.cancelled:
                raise
    finally:
        await _aclose_stream(stream)
    if not finished or failure:
        return failure or FAILURE_TEXT, ""
    complete_messages = ("".join(deltas) for deltas in messages.values())
    return None, "".join(text for text in complete_messages if not skill_channel_chat_service._looks_like_planned_execution_delta(text))


def _run(request: AnswerRequest) -> None:
    from apps.opspilot.models import SkillChannel
    from apps.opspilot.services.skill_channel_account_association import (
        SkillChannelSenderDenied,
        log_sender_denied,
        resolve_skill_channel_actor,
        sender_denied_text,
    )
    from apps.opspilot.services.skill_memory_service import inject_skill_memory_prompt
    from apps.opspilot.utils.agui_chat import _generate_agui_stream

    channel = request.channel
    if isinstance(channel, SkillChannel) and channel.pk:
        channel = SkillChannel.objects.select_related("skill", "account_association", "account_association__integration_instance").get(pk=channel.pk)
    sender_id = getattr(request, "wiki_sender_id", None)
    if sender_id is None:
        sender_id = request.external_user_id or ""
    try:
        actor = resolve_skill_channel_actor(channel, str(sender_id or ""))
    except SkillChannelSenderDenied as exc:
        log_sender_denied(channel, exc)
        request.fail(sender_denied_text(exc.reason))
        return
    skill = channel.skill
    conversation = skill_channel_chat_service.get_or_create_conversation(channel, request.external_user_id, request.session_id or None)
    resumed = _resume_turn(channel, actor, request, conversation, skill)
    if resumed is None:
        return
    prompt, history, target = resumed
    request_user = actor or type("IMUser", (), {"username": request.external_user_id or "", "id": None, "locale": "en"})()
    params = skill_channel_chat_service.build_skill_chat_params(skill, prompt, request_user, wiki_sender_id=str(sender_id or ""))
    inject_skill_memory_prompt(params, skill, request.external_user_id, prompt)
    params["reply_language"] = "match_user"
    params["execution_id"] = str(uuid.uuid4())
    params["chat_history"] = history
    params["skill_session_id"] = target.session_id
    text_choice_channels = {SkillChannelChoices.FEISHU, *skill_channel_chat_service.PLAIN_TEXT_CHOICE_CHANNEL_TYPES}
    if getattr(channel, "channel_type", "") in text_choice_channels:
        params["feishu_text_choice"] = True
    if actor is not None and getattr(target, "id", None):
        attach_server_tool_actor(params, channel_id=channel.id, user_id=actor.id, conversation_id=target.id)
    params["show_think"] = False
    final_stats = {
        "content": [],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        "llm_call_count": 0,
        "usage_calls": [],
    }

    stream = _generate_agui_stream(
        params,
        skill.name,
        skill.skill_type,
        False,
        final_stats,
        {},
        "",
        prompt,
        skill.id,
        None,
    )

    try:
        failure, text = asyncio.run(_consume_answer(request, stream))
    except OrganizationChoiceRequired as exc:
        request.publish(exc.reply)
        request.finish()
        return
    if request.cancelled:
        return
    if failure:
        request.fail(failure)
        return
    if actor is not None:
        text = append_binding_notice(text, channel, actor)
    generated_files = _files_for_execution(params["execution_id"], request.channel.id)
    if generated_files:
        logger.info(FILE_READY_LOG_TEMPLATE, request.channel.id, len(generated_files))
    for filename, content in generated_files:
        request.add_generated_file(filename, content)
    request.publish(text)
    request.finish()
