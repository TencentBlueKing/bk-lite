"""Copy a conversation prefix without dispatching historical turns."""

import hashlib
import json
import uuid

from django.core.exceptions import PermissionDenied
from django.db.models import Prefetch, Q

from apps.opspilot.models import ChatAttachment, SkillConversation, SkillConversationMessage
from apps.opspilot.models.conversation_run import ConversationEvent, ConversationInstruction, ConversationQueue, ConversationRun
from apps.opspilot.services import conversation_runs as runs
from apps.opspilot.services.chat_attachment_service import load_sendable_attachments, normalize_attachment_ids
from apps.opspilot.services.skill_channel_chat_service import ADMIN_MESSAGE_FETCH_MAX, protect_historical_questions, saas_external_user_id

# Only presentation events belong in a branch. In particular, a pending tool
# approval, menu, or message receipt must never address the source session.
DISPLAY_EVENTS = {
    "agent_step_progress",
    "sub_agent_progress",
    "browser_step_progress",
    "planned_execution_step",
    "planned_execution_activity",
    "planned_execution_status",
    "wiki_citations",
    "assistant_text_retract",
    "conversation_steer",
    "llm_context_usage",
    "job_receipt_reference",
    "job_script_output",
    "job_task_outcome",
    "config_analysis_report",
    "config_diff_report",
    "repair_diff_report",
    "report_file_download",
}


def _display_event(event):
    return isinstance(event, dict) and (event.get("type") != "CUSTOM" or event.get("name") in DISPLAY_EVENTS)


def _display_answer(content):
    if not content.lstrip().startswith("["):
        return content
    try:
        events = json.loads(content)
    except json.JSONDecodeError:
        return content
    if not events or not isinstance(events[0], dict) or not events[0].get("type"):
        return content
    visible = [event for event in events if _display_event(event)]
    return json.dumps(visible, ensure_ascii=False) if visible else ""


def _title(queue, question):
    text = question.strip().replace("\n", " ")[:50]
    return f"分支 {queue.pk} · {text or '新会话'}"


def _validate_turn(turn, role, edit):
    if role == "assistant":
        if turn.status != runs.Status.COMPLETED:
            raise runs.RunConflict("只能从已完成的回答创建分支")
    elif turn.status in (*runs.OUTSTANDING, runs.Status.CANCELLED) or not runs.replayable(turn):
        raise runs.RunConflict("不能重新发送该问题")
    if edit:
        latest = turn.conversation.runs.exclude(status=runs.Status.CANCELLED).order_by("-position", "-created_at", "-id").first()
        if latest != turn or turn.conversation.runs.filter(status__in=runs.OUTSTANDING).exists():
            raise runs.RunConflict("只能编辑最后一条已结束的问题")


def _validate_files(files, owner, team_id):
    for file in files:
        if file.owner_key != owner or file.team_id != str(team_id):
            raise PermissionDenied
        if file.status != ChatAttachment.STATUS_READY:
            raise runs.RunConflict("原会话附件已不可用")
    return files


def _copy_test(source, branch, owner, role, message_id, edit):
    if not source:
        raise ConversationQueue.DoesNotExist
    anchor = source.runs.get(client_id=message_id) if role == "user" else source.runs.get(pk=runs._uuid(message_id))
    _validate_turn(anchor, role, edit)
    branch.title = _title(branch, anchor.message)
    same_time = Q(pk__lt=anchor.pk) if role == "user" else Q(pk__lte=anchor.pk)
    prefix = (
        source.runs.filter(
            Q(position__lt=anchor.position)
            | (Q(position=anchor.position) & (Q(created_at__lt=anchor.created_at) | (Q(created_at=anchor.created_at) & same_time)))
        )
        .exclude(status__in=(*runs.OUTSTANDING, runs.Status.CANCELLED))
        .defer("snapshot")
        .prefetch_related(
            "events",
            Prefetch("instructions", queryset=ConversationInstruction.objects.filter(status="read").defer("snapshot").order_by("created_at")),
            "attachments",
        )
        .order_by("-position", "-created_at", "-pk")[: runs.MAX_HISTORY]
    )
    for old in reversed(list(prefix)):
        turn = branch.runs.create(
            client_id=str(uuid.uuid4()),
            message=old.message,
            status=old.status,
            snapshot="",
            include_children=False,
            can_replay=runs.replayable(old),
        )
        turn.attachments.add(*_validate_files(old.attachments.all(), owner, branch.team_id))
        copied = {
            str(item.pk): ConversationInstruction(run=turn, client_id=str(uuid.uuid4()), message=item.message, status="read", inline=item.inline)
            for item in old.instructions.all()
        }
        ConversationInstruction.objects.bulk_create(list(copied.values()))
        events = []
        for row in sorted(old.events.all(), key=lambda row: row.id):
            event = row.event
            if not _display_event(event):
                continue
            if event.get("name") == "conversation_steer":
                instruction = copied.get(event["value"]["id"])
                if not instruction:
                    continue
                event = {**event, "value": {"id": str(instruction.pk), "message": instruction.message}}
            events.append(ConversationEvent(run=turn, event=event))
        ConversationEvent.objects.bulk_create(events)
    return list(anchor.attachments.all()) if role == "user" else []


def _copy_file(file, conversation, message):
    return ChatAttachment(
        file=file.file.name,
        original_name=file.original_name,
        mime_type=file.mime_type,
        size=file.size,
        parsed_text=file.parsed_text,
        status=file.status,
        owner_key=file.owner_key,
        team_id=file.team_id,
        conversation=conversation,
        message=message,
    )


def _copy_platform(source, branch, owner, source_id, role, message_id, edit, channel):
    turns = source.runs.all() if source else ConversationRun.objects.none()
    if message_id.isdecimal() and 0 < int(message_id) < 2**63:
        persisted_id = int(message_id)
        turn = turns.filter(**{f"{role}_message_id": persisted_id}).first()
    else:
        turn = turns.get(client_id=message_id) if role == "user" else turns.get(pk=runs._uuid(message_id))
        persisted_id = getattr(turn, f"{role}_message_id")
    if turn:
        _validate_turn(turn, role, edit)
    if edit and not turn and turns.filter(status__in=runs.OUTSTANDING).exists():
        raise runs.RunConflict("请先结束当前任务")
    original = (
        SkillConversation.objects.select_for_update()
        .filter(session_id=source_id, external_user_id=owner, skill_id=channel.skill_id, channel=channel, is_active=True)
        .first()
    )
    # A failed turn can have been refused before its first message was saved.
    if not persisted_id:
        if role != "user" or not turn or turn.status not in (runs.Status.FAILED, runs.Status.STOPPED):
            raise runs.RunConflict("消息未保存")
        anchor = None
        question = turn.message
        draft = list(turn.attachments.all())
        rows = original.messages.all() if original else SkillConversationMessage.objects.none()
    else:
        if not original:
            raise SkillConversation.DoesNotExist
        anchor = original.messages.get(pk=persisted_id, role=role)
        if anchor.organization_id not in (None, branch.team_id):
            raise PermissionDenied
        if edit and original.messages.filter(role="user").last() != anchor:
            raise runs.RunConflict("只能编辑最后一条问题")
        question = anchor.content if role == "user" else original.title
        draft = list(anchor.chat_attachments.all()) if role == "user" else []
        same_time = Q(pk__lt=anchor.pk) if role == "user" else Q(pk__lte=anchor.pk)
        rows = original.messages.filter(Q(created_at__lt=anchor.created_at) | (Q(created_at=anchor.created_at) & same_time))
    prefix = list(rows.prefetch_related("chat_attachments")[: ADMIN_MESSAGE_FETCH_MAX + 1])
    if len(prefix) > ADMIN_MESSAGE_FETCH_MAX:
        raise runs.RunConflict("会话过长，无法完整创建分支")
    if any(row.organization_id not in (None, branch.team_id) for row in prefix):
        raise PermissionDenied
    if anchor and role == "user":
        following = original.messages.filter(Q(created_at__gt=anchor.created_at) | Q(created_at=anchor.created_at, pk__gt=anchor.pk)).first()
        protect_historical_questions([*prefix, anchor, *([following] if following else [])])
        if not anchor.can_replay:
            raise runs.RunConflict("不能重新发送该问题")
    else:
        protect_historical_questions(prefix)
    branch.title = _title(branch, question)
    child, created = SkillConversation.objects.get_or_create(
        session_id=branch.session_id,
        defaults={"channel": channel, "skill_id": channel.skill_id, "external_user_id": owner, "title": branch.title},
    )
    if not created:
        raise runs.RunConflict("会话标识已使用")
    copies = SkillConversationMessage.objects.bulk_create(
        [
            SkillConversationMessage(
                conversation=child,
                role=row.role,
                organization_id=row.organization_id,
                can_replay=row.can_replay,
                content=_display_answer(row.content) if row.role == "assistant" else row.content,
            )
            for row in prefix
        ]
    )
    ChatAttachment.objects.bulk_create(
        [
            _copy_file(file, child, copy)
            for old, copy in zip(prefix, copies)
            for file in _validate_files(old.chat_attachments.all(), owner, branch.team_id)
        ]
    )
    if copies:
        child.memory_written_message_id = copies[-1].pk
        child.save(update_fields=["memory_written_message_id"])
    return [_copy_file(file, child, None) for file in _validate_files(draft, owner, branch.team_id)]


def fork(scope, actor, include_children, command):
    source_id = command["session_id"]
    target_id = str(runs._uuid(command.get("fork_session_id")))
    if target_id == source_id:
        raise runs.RunConflict("会话标识已使用")
    role, message_id = command.get("role"), command.get("message_id")
    if role not in ("user", "assistant") or not isinstance(message_id, str) or not 0 < len(message_id) <= 100:
        raise ValueError("无效的来源消息")
    edit = "payload" in command or "client_id" in command
    payload = command.get("payload")
    if edit:
        runs._client_id(command)
        if role != "user" or not isinstance(payload, dict):
            raise ValueError("只能编辑用户问题")
        if any(payload.get(key) for key in runs.ACTION_FIELDS) or command.get("instruction_id"):
            raise runs.RunConflict("不能重新提交操作指令")
    key = hashlib.sha256(json.dumps([source_id, role, message_id, command.get("client_id"), payload], sort_keys=True).encode()).hexdigest()
    owner = saas_external_user_id(actor)
    queues = ConversationQueue.objects.select_for_update().filter(**scope)
    source = queues.filter(session_id=source_id).first()
    args = actor, scope["team_id"], include_children, scope["entry"], scope["target_id"]
    _, channel = runs.authorize_run(*args, source_id, {})
    runs.authorize_run(*args, target_id, {})
    branch, created = queues.get_or_create(session_id=target_id, defaults={**scope, "fork_key": key})
    if not created:
        if branch.fork_key != key:
            raise runs.RunConflict("会话标识已使用")
        return branch, load_sendable_attachments(branch.fork_attachment_ids, owner, str(branch.team_id))
    if channel:
        files = _copy_platform(source, branch, owner, source_id, role, message_id, edit, channel)
        files = ChatAttachment.objects.bulk_create(files)
    else:
        files = _validate_files(_copy_test(source, branch, owner, role, message_id, edit), owner, branch.team_id)
    branch.fork_attachment_ids = [file.pk for file in files]
    branch.save(update_fields=["title", "fork_attachment_ids"])
    if edit:
        if normalize_attachment_ids(payload.get("attachment_ids")):
            raise runs.RunConflict("编辑只允许使用原问题附件")
        runs._submit(branch, actor, include_children, {**command, "payload": {**payload, "attachment_ids": branch.fork_attachment_ids}})
    return branch, files
