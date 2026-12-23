"""A worker owns the model stream. Disconnecting a reader never cancels this task."""

import asyncio
import json
import time
from contextlib import aclosing
from datetime import timedelta

from asgiref.sync import async_to_sync, sync_to_async
from celery import shared_task
from django.db import transaction
from django.utils import timezone

from apps.opspilot.models.conversation_run import ConversationEvent, ConversationQueue, ConversationRun
from apps.opspilot.services.conversation_runs import ACTIVE, LEASE, SNAPSHOT_TTL, Status, _schedule, claim_run, expire_queued_run, finish_run
from apps.opspilot.services.skill_channel_chat_service import parse_sse_json_payloads

MAX_EVENT_BYTES = 4 * 1024 * 1024
MAX_TURN_BYTES = 32 * 1024 * 1024


def execute_run(run):
    from apps.opspilot.services.conversation_execution import execute_run as execute

    return execute(run)


@transaction.atomic
def _flush(run, frames):
    current = ConversationRun.objects.select_for_update().filter(pk=run.id, execution_id=run.execution_id, status=Status.RUNNING).first()
    if not current:
        return False
    for frame in frames:
        value = frame.get("value")
        if frame.get("type") != "CUSTOM" or not isinstance(value, dict):
            continue
        name = frame.get("name")
        if name == "conversation_steer":
            current.instructions.filter(pk=value["id"], status="read").update(inline=True)
        elif name == "user_choice_request":
            current.waiting_choice = str(value.get("choice_id") or "")
        elif name == "assistant_message_saved":
            current.assistant_message_id = value.get("message_id")
        elif name == "user_message_saved":
            current.user_message_id = value.get("message_id")
    if frames:
        ConversationEvent.objects.bulk_create([ConversationEvent(run=current, event=frame) for frame in frames])
    current.save(update_fields=["waiting_choice", "user_message_id", "assistant_message_id", "updated_at"])
    return True


def _append(frames, event):
    if frames and event.get("type") == "TEXT_MESSAGE_CONTENT" and frames[-1].get("type") == event["type"]:
        last = frames[-1]
        if (last.get("messageId"), last.get("message_id")) == (event.get("messageId"), event.get("message_id")):
            last["delta"] = last.get("delta", "") + event.get("delta", "")
            return
    frames.append(event)


async def _produce(run, inbox):
    # The harness sets and resets ContextVar tokens around the whole stream.
    # Time out queue reads in the consumer, never individual __anext__ calls.
    async with aclosing(execute_run(run)) as stream:
        async for chunk in stream:
            for event in parse_sse_json_payloads(chunk.decode() if isinstance(chunk, bytes) else chunk):
                await inbox.put(event)
    await inbox.put(None)


async def consume(run):
    complete = failed = waiting = saved = False
    frames = []
    total = 0
    tick = time.monotonic()
    inbox = asyncio.Queue(maxsize=16)
    worker = asyncio.create_task(_produce(run, inbox))
    try:
        while True:
            try:
                event = await asyncio.wait_for(inbox.get(), timeout=0.5)
            except asyncio.TimeoutError:
                if worker.done():
                    await worker
                    break
            else:
                if event is None:
                    break
                size = len(json.dumps(event, ensure_ascii=False).encode())
                total += size
                if size > MAX_EVENT_BYTES or total > MAX_TURN_BYTES:
                    raise ValueError("运行事件超过上限")
                complete |= event.get("type") == "RUN_FINISHED"
                failed |= event.get("type") == "RUN_ERROR" or event.get("error") is True
                if event.get("type") == "CUSTOM":
                    name = event.get("name")
                    waiting |= name == "user_choice_request"
                    saved |= name == "assistant_message_saved" and bool((event.get("value") or {}).get("message_id"))
                    if name == "approval_result":
                        result = event.get("value") or {}
                        failed |= result.get("source") == "timeout" or result.get("decision") != "approve"
                _append(frames, event)
            now = time.monotonic()
            if now - tick >= (0.1 if frames else 0.5) or len(frames) >= 50:
                if not await sync_to_async(_flush)(run, frames):
                    return Status.STOPPED
                frames = []
                tick = now
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        if frames:
            await sync_to_async(_flush)(run, frames)
    if failed:
        return Status.FAILED
    if not complete or (run.entry == "platform" and not saved):
        raise ValueError("回复中断或未保存")
    return Status.WAITING if waiting else Status.COMPLETED


@shared_task(name="apps.opspilot.tasks.execute_conversation_run", queue="opspilot_channel", soft_time_limit=1800, time_limit=1830)
def execute_conversation_run(run_id):
    run = claim_run(run_id)
    if not run:
        return
    try:
        result = async_to_sync(consume)(run)
    except Exception:
        finish_run(run, Status.FAILED, "执行中断，请检查权限、配置及已有作业结果")
        return
    finish_run(run, result)


@shared_task(name="apps.opspilot.tasks.recover_conversation_runs", queue="opspilot_maintenance")
def recover_conversation_runs():
    now = timezone.now()
    stalled = ConversationRun.objects.filter(status__in=ACTIVE, updated_at__lt=now - LEASE)
    for run in stalled.order_by("updated_at")[:100]:
        with transaction.atomic():
            queue = ConversationQueue.objects.select_for_update().filter(pk=run.conversation_id).first()
            if queue and stalled.select_for_update().filter(pk=run.pk).exists():
                finish_run(run, Status.FAILED, "后台执行中断，已暂停队列。请核对实际结果。")
    expired = ConversationRun.objects.filter(status=Status.QUEUED, created_at__lt=now - SNAPSHOT_TTL)
    for run in expired.order_by("created_at")[:100]:
        with transaction.atomic():
            queue = ConversationQueue.objects.select_for_update().filter(pk=run.conversation_id).first()
            if queue:
                expire_queued_run(queue, run, now)
    candidates = (
        ConversationQueue.objects.filter(paused=False, runs__status=Status.QUEUED, runs__updated_at__lt=now - timedelta(minutes=1))
        .exclude(runs__status__in=ACTIVE)
        .distinct()
        .order_by("updated_at")
    )
    for queue in candidates[:100]:
        _schedule(queue)
