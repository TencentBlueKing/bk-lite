"""Durable per-owner turn ordering and replay for interactive agent windows."""

import json
import uuid
from datetime import timedelta
from functools import partial

from django.db import transaction
from django.db.models import F, Max, OuterRef, Prefetch, Q, Subquery
from django.db.models.functions import Substr
from django.utils import timezone
from django.utils.crypto import salted_hmac

from apps.opspilot.models import SkillConversationMessage
from apps.opspilot.models.conversation_run import ConversationEvent, ConversationInstruction, ConversationQueue, ConversationRun
from apps.opspilot.services.chat_attachment_service import load_sendable_attachments, serialize_attachment
from apps.opspilot.services.report_recovery import delivery_states, retry_file
from apps.opspilot.services.skill_channel_chat_service import ACTION_EVENTS, replayable_events, saas_external_user_id
from apps.opspilot.services.user_text_limit import refusal_for_user_text

Status = ConversationRun.Status
ACTIVE = (Status.RUNNING, Status.STOPPING)
OUTSTANDING = (*ACTIVE, Status.WAITING, Status.QUEUED)
MAX_QUEUE = 20
MAX_INSTRUCTIONS = 20
MAX_HISTORY = 100
ACTION_FIELDS = ("choice_id", "choice_option", "choice_options", "reply_to_choice_id", "distribute_file_ids")
NON_TEXT_FIELDS = (*ACTION_FIELDS, "attachment_ids")
TURN_ORDER = ("position", "created_at", "id")
PAGE_SIZE = 200
SNAPSHOT_TTL = timedelta(hours=24)
LEASE = timedelta(minutes=2)


class RunConflict(ValueError):
    pass


def authorize_run(*args):
    from apps.opspilot.services.conversation_execution import authorize_run as check

    return check(*args)


def freeze_payload(*args):
    from apps.opspilot.services.conversation_execution import freeze_payload as freeze

    return freeze(*args)


def _uuid(value):
    if not isinstance(value, str):
        raise ValueError("缺少标识")
    return uuid.UUID(value)


def _client_id(command):
    value = command.get("client_id")
    if not isinstance(value, str) or not value.strip() or len(value) > 100:
        raise ValueError("无效消息标识")
    return value


def _validate_message(message, entry, allow_empty=False):
    if not isinstance(message, str) or (not allow_empty and not message.strip()):
        raise ValueError("消息不能为空")
    if len(message) > 65536 or (entry == "platform" and refusal_for_user_text(message)):
        raise ValueError("消息过长，请缩短后重试")
    return message


def _head(queue):
    if queue.paused or queue.runs.filter(status__in=(*ACTIVE, Status.WAITING)).exists():
        return None
    return queue.runs.filter(status=Status.QUEUED).order_by("-priority", *TURN_ORDER).first()


def _dispatch(run_id):
    from apps.opspilot.tasks.conversation_runs import execute_conversation_run

    execute_conversation_run.delay(str(run_id))


def _schedule(queue):
    head = _head(queue)
    if head:
        # Beat rechecks stale queued heads when the broker is unavailable at commit.
        transaction.on_commit(partial(_dispatch, head.id), robust=True)


def _unread(queue, instruction_id):
    return ConversationInstruction.objects.select_for_update().get(run__conversation=queue, pk=_uuid(instruction_id), status="unread")


def _steer_context(queue, snapshot):
    # A poll must not load and decrypt every queued page image. Compare only
    # server-frozen inputs, without exposing a reusable fingerprint to clients.
    if any(snapshot.get(key) for key in NON_TEXT_FIELDS):
        return ""
    context = {key: value for key, value in snapshot.items() if key not in (*NON_TEXT_FIELDS, "message", "user_message")}
    page = context.pop("page_context", None)
    if page:
        context["page_context"] = {key: page[key] for key in ("url", "app", "title", "sections", "images") if key in page}
    return salted_hmac(f"opspilot.steer.{queue.pk}", json.dumps(context, sort_keys=True, ensure_ascii=False), algorithm="sha256").hexdigest()


def _submit(queue, actor, include_children, command):
    client_id = _client_id(command)
    if queue.runs.filter(client_id=client_id).exists():
        return
    payload = command.get("payload")
    if not isinstance(payload, dict):
        raise ValueError("缺少消息参数")
    text_key = "message" if queue.entry == "platform" else "user_message"
    attachment_ids = payload.get("attachment_ids")
    message = _validate_message(payload.get(text_key, ""), queue.entry, attachment_ids or payload.get("distribute_file_ids"))
    waiting = queue.runs.filter(status=Status.WAITING).first()
    choice_id = payload.get("choice_id") or payload.get("reply_to_choice_id")
    if waiting:
        if not choice_id or choice_id != waiting.waiting_choice:
            raise RunConflict("请先回答当前问题")
        if waiting.updated_at + timedelta(minutes=30) < timezone.now():
            raise RunConflict("该选择已过期，请停止本轮并重新确认")
    elif queue.runs.filter(status=Status.QUEUED).count() >= MAX_QUEUE:
        raise RunConflict("当前会话排队已满")
    instruction = _unread(queue, command["instruction_id"]) if command.get("instruction_id") else None
    scope = actor, queue.team_id, include_children, queue.entry, queue.target_id, queue.session_id
    if instruction and instruction.snapshot:
        if instruction.run.include_children != include_children or any(payload.get(key) for key in NON_TEXT_FIELDS):
            raise RunConflict("只能在原组织范围内重新发送文字")
        snapshot = ConversationRun(snapshot=instruction.snapshot).payload
        snapshot[text_key] = message
        authorize_run(*scope, snapshot)
    else:
        snapshot = freeze_payload(*scope, payload)
    attachments = []
    if attachment_ids:
        attachments = load_sendable_attachments(attachment_ids, saas_external_user_id(actor), str(queue.team_id))
    if instruction:
        instruction.delete()
    if waiting:
        waiting.status = Status.COMPLETED
        waiting.save(update_fields=["status", "updated_at"])
    if waiting or (queue.paused and not queue.runs.filter(status__in=OUTSTANDING).exists()):
        queue.paused = False
    queue.save(update_fields=["paused", "updated_at"])
    run = queue.runs.create(
        client_id=client_id,
        message=message,
        payload=snapshot,
        position=(queue.runs.aggregate(last=Max("position"))["last"] or 0) + 1,
        steer_context=_steer_context(queue, snapshot),
        include_children=include_children,
        priority=bool(waiting),
        can_replay=not waiting and not any(payload.get(key) for key in ACTION_FIELDS),
        choice={key: payload[key] for key in ("choice_id", "choice_option", "choice_options") if key in payload},
    )
    if attachments:
        run.attachments.add(*attachments)
    if not queue.paused and not queue.runs.filter(status__in=(*ACTIVE, Status.QUEUED)).exclude(pk=run.pk).exists():
        _schedule(queue)
    elif waiting:
        _schedule(queue)


def _queued(queue):
    return list(queue.runs.select_for_update().filter(status=Status.QUEUED).defer("snapshot").order_by("-priority", *TURN_ORDER))


def _save_order(rows):
    # Preserve original submission times for expiry. Legacy turns have position
    # zero and acquire a distinct slot only when the pending queue changes order.
    slots = sorted(row.position for row in rows)
    if slots and slots[0] == 0:
        slots = range(1, len(rows) + 1)
    changed = []
    for row, slot in zip(rows, slots):
        if row.position != slot:
            row.position = slot
            row.version += 1
            changed.append(row)
    ConversationRun.objects.bulk_update(changed, ["position", "version"])


def _move(queue, run, command):
    direction = command.get("direction")
    if direction not in ("up", "down"):
        raise ValueError("无效的移动方向")
    rows = _queued(queue)
    source = rows.index(run)
    target = source + (-1 if direction == "up" else 1)
    if not 0 <= target < len(rows) or rows[target].pk != _uuid(command.get("neighbor_id")):
        raise RunConflict("队列顺序已变化，请刷新后重试")
    if run.priority or run.choice or rows[target].priority or rows[target].choice or rows[target] == _head(queue):
        raise RunConflict("不能移动当前任务或优先答复")
    rows[source], rows[target] = rows[target], rows[source]
    _save_order(rows)


def _can_promote(run, active, include_children):
    return bool(
        active
        and run != active
        and active.status in (Status.RUNNING, Status.QUEUED)
        and not run.priority
        and run.include_children == active.include_children == include_children
        and run.steer_context
        and run.steer_context == active.steer_context
        and run.created_at + SNAPSHOT_TTL >= timezone.now()
    )


def _promote(queue, run, actor, include_children, command):
    active = queue.runs.select_for_update().filter(status=Status.RUNNING).first() or _head(queue)
    if not _can_promote(run, active, include_children) or active.pk != _uuid(command.get("active_id")):
        raise RunConflict("当前任务、上下文或配置已变化，消息仍保留在队列中")
    if active.instructions.count() >= MAX_INSTRUCTIONS:
        raise RunConflict("本轮追加指令已达上限")
    authorize_run(actor, queue.team_id, include_children, queue.entry, queue.target_id, queue.session_id, run.payload)
    # The cancelled turn's unused execution ID identifies a retried promotion
    # without colliding with its queue item in the client.
    active.instructions.create(id=run.execution_id, client_id=str(uuid.uuid4()), message=run.message, snapshot=run.snapshot)
    run.status = Status.CANCELLED
    run.snapshot = ""
    run.steer_context = ""
    run.version += 1
    run.save(update_fields=["status", "snapshot", "steer_context", "version", "updated_at"])


def _steer(queue, run, include_children, starting, command):
    if run.include_children != include_children:
        raise RunConflict("当前组织范围已变化，无法引导该任务")
    client_id = _client_id(command)
    if run.instructions.filter(client_id=client_id).exists():
        return
    if run.instructions.count() >= MAX_INSTRUCTIONS:
        raise RunConflict("本轮追加指令已达上限")
    message = _validate_message(command.get("message"), queue.entry)
    status = "pending" if starting or run.status == Status.RUNNING else "unread"
    run.instructions.create(client_id=client_id, message=message, status=status)


def _control(queue, actor, include_children, command):
    action = command["action"]
    if action == "discard":
        _unread(queue, command.get("instruction_id")).delete()
        return
    if action == "resume":
        if queue.runs.filter(status__in=(*ACTIVE, Status.WAITING)).exists():
            raise RunConflict("当前任务尚未结束")
        queue.paused = False
        queue.save(update_fields=["paused", "updated_at"])
        _schedule(queue)
        return
    run = queue.runs.select_for_update().get(pk=_uuid(command.get("run_id")))
    if action == "feedback":
        if queue.entry != "test" or "feedback" not in command or command["feedback"] not in (None, "like", "dislike"):
            raise ValueError("评价无效")
        if run.status != Status.COMPLETED:
            raise RunConflict("只能评价已完成的回答")
        run.feedback = command["feedback"]
        run.save(update_fields=["feedback"])
        return
    starting = run.status == Status.QUEUED and _head(queue) == run
    if action == "steer":
        return _steer(queue, run, include_children, starting, command)
    if action == "stop":
        if run.status == Status.STOPPING or run.status == Status.STOPPED:
            return
        if not starting and run.status not in (Status.RUNNING, Status.WAITING):
            raise RunConflict("任务未运行或已结束")
        queue.paused = True
        queue.save(update_fields=["paused", "updated_at"])
        run.status = Status.STOPPING if run.status == Status.RUNNING else Status.STOPPED
        if starting:
            run.snapshot = ""
            run.instructions.filter(status="pending").update(status="unread")
    elif action in {"edit", "cancel", "move", "promote"}:
        if action == "promote" and run.status == Status.CANCELLED:
            if ConversationInstruction.objects.filter(pk=run.execution_id, run__conversation=queue, run_id=_uuid(command.get("active_id"))).exists():
                return
        if run.status != Status.QUEUED or type(command.get("version")) is not int or command["version"] != run.version:
            raise RunConflict("排队消息已变化，请刷新后重试")
        if starting and (action != "cancel" or run.instructions.filter(status="pending").exists()):
            raise RunConflict("任务已开始，请刷新后重试")
        if action == "move":
            return _move(queue, run, command)
        if action == "promote":
            return _promote(queue, run, actor, include_children, command)
        if action == "edit":
            if not replayable(run):
                raise RunConflict("此类消息不可编辑")
            payload = run.payload
            run.message = _validate_message(command.get("message"), queue.entry)
            payload["message" if queue.entry == "platform" else "user_message"] = run.message
            run.payload = payload
        else:
            run.status = Status.CANCELLED
            run.snapshot = ""
            run.attachments.clear()
            if run.priority:
                queue.paused = True
                queue.save(update_fields=["paused", "updated_at"])
    else:
        raise ValueError("未知操作")
    run.version += 1
    if not run.snapshot:
        run.steer_context = ""
    run.save(update_fields=["version", "status", "message", "snapshot", "steer_context", "updated_at"])
    if run.status == Status.CANCELLED:
        _schedule(queue)


@transaction.atomic
def clear_queue(owner_id, team_id, entry, target_id, session_id):
    queue = (
        ConversationQueue.objects.select_for_update()
        .filter(owner_id=owner_id, team_id=team_id, entry=entry, target_id=target_id, session_id=session_id)
        .first()
    )
    if queue:
        if queue.runs.filter(status__in=OUTSTANDING).exists():
            raise RunConflict("请先停止当前任务并取消排队消息")
        queue.delete()


def replayable(run):
    return run.can_replay and not (run.choice or run.priority or run.waiting_choice)


def _sessions(queues):
    first = ConversationRun.objects.filter(conversation=OuterRef("pk")).order_by(*TURN_ORDER).values("message")[:1]
    recent = queues.annotate(question=Substr(Subquery(first), 1, 50)).order_by("-updated_at", "-pk")[:MAX_HISTORY]
    return [{"session_id": q.session_id, "title": q.title or (q.question or "").strip() or "新会话"} for q in recent]


def handle_command(actor, identity, command):
    action, entry, target_id, session_id = (command.get(field) for field in ("action", "entry", "target_id", "session_id"))
    if action not in (
        "state",
        "submit",
        "clear",
        "resume",
        "discard",
        "stop",
        "steer",
        "cancel",
        "edit",
        "move",
        "promote",
        "fork",
        "feedback",
        "retry_file",
    ):
        raise ValueError("未知操作")
    if entry not in ("test", "platform") or type(target_id) is not int or not 0 < target_id < 2**63:
        raise ValueError("无效的智能体或渠道")
    if not isinstance(session_id, str) or len(session_id) > 100 or (not session_id.strip() and (entry != "test" or action != "state")):
        raise ValueError("无效的会话标识")
    after = command.get("after", 0)
    if type(after) is not int or not 0 <= after < 2**63:
        raise ValueError("无效的事件序号")
    team_id, include_children = identity["team_id"], identity["include_children"]
    scope = {"owner_id": actor.pk, "team_id": team_id, "entry": entry, "target_id": target_id}
    queues = ConversationQueue.objects.filter(**scope)
    extra = {}
    if action == "retry_file":
        queue = queues.get(session_id=session_id)
        skill, _ = authorize_run(actor, team_id, include_children, entry, target_id, session_id, {})
        retry_file(queue, actor, include_children, skill, _uuid(command.get("run_id")), command.get("version"))
    elif action == "state":
        queue = queues.filter(session_id=session_id).first() if session_id else queues.order_by("-updated_at").first()
        authorize_run(actor, team_id, include_children, entry, target_id, queue.session_id if queue else session_id, {})
    else:
        with transaction.atomic():
            locked = queues.select_for_update()
            if action == "submit":
                queue, created = locked.get_or_create(session_id=session_id, defaults=scope)
                if not created:
                    authorize_run(actor, team_id, include_children, entry, target_id, session_id, {})
                _submit(queue, actor, include_children, command)
            elif action == "fork":
                from apps.opspilot.services.conversation_branches import fork

                queue, attachments = fork(scope, actor, include_children, command)
                session_id, after = queue.session_id, 0
                extra["fork_attachments"] = [serialize_attachment(item) for item in attachments]
            elif action == "clear" and entry == "test":
                authorize_run(actor, team_id, include_children, entry, target_id, session_id, {})
                clear_queue(**scope, session_id=session_id)
                queue = None
            else:
                queue = locked.get(session_id=session_id)
                authorize_run(actor, team_id, include_children, entry, target_id, session_id, {})
                _control(queue, actor, include_children, command)
    if entry == "test":
        extra["sessions"] = _sessions(queues)
    return {**state(queue, session_id, after, include_children), **extra}


def state(queue, session_id, after, include_children):
    if queue is None:
        return {"session_id": session_id, "paused": False, "runs": [], "instructions": [], "events": [], "has_more": False}
    recent = queue.runs.order_by("-position", "-created_at", "-id").values_list("pk", flat=True)[:MAX_HISTORY]
    rows = (
        queue.runs.filter(Q(id__in=recent) | Q(status__in=OUTSTANDING) | Q(instructions__status="unread"))
        .annotate(paused=F("conversation__paused"))
        .defer("snapshot")
        .prefetch_related("attachments", Prefetch("instructions", queryset=ConversationInstruction.objects.defer("snapshot").order_by("created_at")))
        .distinct()
        .order_by(*TURN_ORDER)
    )
    active = next((row for row in rows if row.status in (*ACTIVE, Status.WAITING)), None)
    if not active and rows and not rows[0].paused:
        active = next((row for row in rows if row.status == Status.QUEUED and row.priority), None)
        active = active or next((row for row in rows if row.status == Status.QUEUED), None)
    turns, instructions = [], []
    deliveries = delivery_states(rows, include_children)
    for row in rows:
        turns.append(
            {
                "id": str(row.id),
                "client_id": row.client_id,
                "message": row.message,
                "status": row.status,
                "execution_id": str(row.execution_id),
                "version": row.version,
                "priority": row.priority,
                **({"can_steer": _can_promote(row, active, include_children)} if row.status == Status.QUEUED else {}),
                "can_replay": replayable(row),
                "feedback": row.feedback,
                "created_at": int(row.created_at.timestamp() * 1000),
                "attachments": [serialize_attachment(item) for item in row.attachments.all()],
                "assistant_message_id": row.assistant_message_id,
                "user_message_id": row.user_message_id,
                **row.choice,
                **({"file_delivery": deliveries[row.pk]} if row.pk in deliveries else {}),
            }
        )
        for item in row.instructions.all():
            instructions.append(
                {
                    "id": str(item.id),
                    "client_id": item.client_id,
                    "run_id": str(row.id),
                    "message": item.message,
                    "status": item.status,
                    "inline": item.inline,
                }
            )
    events = ConversationEvent.objects.filter(run_id__in=[item["id"] for item in turns], id__gt=after).order_by("id")[: PAGE_SIZE + 1]
    frames = [{"seq": event.id, "run_id": str(event.run_id), "event": event.event} for event in events]
    return {
        "session_id": queue.session_id,
        "paused": rows[0].paused if rows else queue.paused,
        "runs": turns,
        "instructions": instructions,
        "events": frames[:PAGE_SIZE],
        "has_more": len(frames) > PAGE_SIZE,
    }


def pending_instructions(execution_id):
    pending = (
        ConversationInstruction.objects.defer("snapshot")
        .filter(run__execution_id=execution_id, run__status=Status.RUNNING, status="pending")
        .order_by("created_at")
    )
    return [{"id": str(item.id), "message": item.message} for item in pending]


def ack_instruction(execution_id, instruction_id):
    return bool(
        ConversationInstruction.objects.filter(
            run__execution_id=execution_id, run__status=Status.RUNNING, status="pending", id=instruction_id
        ).update(status="read", snapshot="")
    )


def expire_queued_run(queue, run, now):
    """Called with the conversation locked, by both pickup and periodic recovery."""
    changed = queue.runs.filter(pk=run.pk, status=Status.QUEUED, created_at__lt=now - SNAPSHOT_TTL).update(
        status=Status.FAILED, snapshot="", steer_context="", updated_at=now
    )
    if changed:
        run.instructions.filter(status="pending").update(status="unread")
        queue.paused = True
        queue.save(update_fields=["paused", "updated_at"])
        run.events.create(event={"type": "RUN_ERROR", "message": "排队时间过长，请重新提交"})


@transaction.atomic
def claim_run(run_id):
    queue = ConversationQueue.objects.select_for_update().filter(runs__pk=run_id).first()
    if not queue:
        return None
    run = _head(queue)
    if not run or str(run.id) != str(run_id):
        return None
    now = timezone.now()
    if run.created_at + SNAPSHOT_TTL < now:
        expire_queued_run(queue, run, now)
        return None
    if run.priority:
        _save_order(_queued(queue))
        run.refresh_from_db(fields=["position", "version"])
    changed = queue.runs.filter(id=run.id, status=Status.QUEUED, version=run.version).update(
        status=Status.RUNNING, updated_at=timezone.now(), version=run.version + 1
    )
    if not changed:
        return None
    run.status = Status.RUNNING
    run.version += 1
    return run


@transaction.atomic
def finish_run(run, status, error_message=None):
    queue = ConversationQueue.objects.select_for_update().filter(pk=run.conversation_id).first()
    if not queue:
        return None
    current = queue.runs.select_for_update().filter(pk=run.pk, execution_id=run.execution_id, status__in=ACTIVE).first()
    if not current:
        return None
    if current.status == Status.STOPPING:
        status = Status.STOPPED
    if error_message and status == Status.FAILED:
        current.events.create(event={"type": "RUN_ERROR", "message": error_message})
    current.status = status
    current.snapshot = ""
    current.steer_context = ""
    actions = Q(event__type="CUSTOM", event__name__in=ACTION_EVENTS) | Q(event__type__startswith="TOOL_CALL_")
    current.can_replay = replayable(current) and replayable_events(
        current.events.filter(actions).order_by("id").values_list("event", flat=True).iterator()
    )
    current.save(update_fields=["status", "snapshot", "steer_context", "can_replay", "updated_at"])
    if queue.entry == "platform" and current.user_message_id and not current.can_replay:
        SkillConversationMessage.objects.filter(pk=current.user_message_id, conversation__session_id=queue.session_id, role="user").update(
            can_replay=False
        )
    current.instructions.filter(status="pending").update(status="unread")
    queue.paused = status != Status.COMPLETED
    queue.save(update_fields=["paused", "updated_at"])
    if not queue.paused:
        _schedule(queue)
    return status
