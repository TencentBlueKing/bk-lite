import json
import uuid

import pytest
from django.core.exceptions import ObjectDoesNotExist, PermissionDenied

from apps.base.models import User
from apps.opspilot.enum import SkillChannelChoices
from apps.opspilot.models import ChatAttachment, LLMModel, LLMSkill, SkillChannel, SkillConversation
from apps.opspilot.models.conversation_run import ConversationQueue, ConversationRun
from apps.opspilot.services import conversation_runs as runs
from apps.opspilot.services.conversation_execution import _debug_history
from apps.opspilot.services.skill_channel_chat_service import get_skill_session_history, saas_external_user_id

pytestmark = pytest.mark.django_db


@pytest.fixture
def actor():
    return User.objects.create(username="branch-owner", is_superuser=True, group_list=[{"id": 1}])


@pytest.fixture
def skill():
    model = LLMModel.objects.create(name="chat", enabled=True, team=[1])
    return LLMSkill.objects.create(name="original", llm_model=model, team=[1], usage_team=[1])


@pytest.fixture
def conversation(actor, skill):
    channel = SkillChannel.objects.create(skill=skill, channel_type=SkillChannelChoices.PLATFORM, enabled=True, usage_team=[1])
    return SkillConversation.objects.create(channel=channel, skill=skill, session_id="source", external_user_id=saas_external_user_id(actor))


def send(actor, target, action, **command):
    entry = "platform" if isinstance(target, SkillConversation) else "test"
    target_id = target.channel_id if entry == "platform" else target.pk
    return runs.handle_command(
        actor,
        {"team_id": 1, "include_children": False},
        {"action": action, "entry": entry, "target_id": target_id, "session_id": "source", **command},
    )


def complete(actor, skill, client_id, **extra):
    payload = {"user_message": client_id, "llm_model": skill.llm_model_id, **extra}
    turn = send(actor, skill, "submit", client_id=client_id, payload=payload)["runs"][-1]
    run = runs.claim_run(turn["id"])
    run.events.create(event={"type": "TEXT_MESSAGE_CONTENT", "delta": "answer"})
    runs.finish_run(run, "completed")
    return run


def fork(message_id, role="user", **command):
    return {"role": role, "message_id": str(message_id), "fork_session_id": str(uuid.uuid4()), **command}


def test_feedback_requires_owned_completed_run_and_can_be_revoked(actor, skill):
    run = complete(actor, skill, "first")
    for rating in ("like", "dislike", None):
        state = send(actor, skill, "feedback", run_id=str(run.id), feedback=rating)
        assert state["runs"][0]["feedback"] == rating
    with pytest.raises(ValueError):
        send(actor, skill, "feedback", run_id=str(run.id), feedback="invalid")
    other = User.objects.create(username="other", is_superuser=True, group_list=[{"id": 1}])
    with pytest.raises(ObjectDoesNotExist):
        send(other, skill, "feedback", run_id=str(run.id), feedback="like")
    pending = send(actor, skill, "submit", client_id="next", payload={"user_message": "next", "llm_model": skill.llm_model_id})
    with pytest.raises(runs.RunConflict):
        send(actor, skill, "feedback", run_id=pending["runs"][-1]["id"], feedback="like")


def test_debug_branch_replays_only_history_and_is_idempotent(actor, skill):
    first = complete(actor, skill, "first")
    first.instructions.create(client_id="read", status="read", message="steer")
    first.instructions.create(client_id="ignored", status="unread", message="private draft")
    first.events.create(event={"type": "CUSTOM", "name": "approval_request", "value": {"id": "pending"}})
    complete(actor, skill, "second")
    command = fork(first.pk, "assistant")
    branch = send(actor, skill, "fork", **command)
    assert branch["session_id"] == command["fork_session_id"]
    assert len(branch["runs"]) == 1 and branch["runs"][0]["id"] != str(first.id)
    assert [i["message"] for i in branch["instructions"]] == ["steer"]
    assert [e["event"]["type"] for e in branch["events"]] == ["TEXT_MESSAGE_CONTENT"]
    assert send(actor, skill, "fork", **command) == branch
    with pytest.raises(runs.RunConflict):
        send(actor, skill, "fork", **{**command, "role": "user", "message_id": "second"})
    empty = send(actor, skill, "fork", **fork("first"))
    assert not empty["runs"] and len(empty["sessions"]) == 3
    assert len({x["title"] for x in send(actor, skill, "state", session_id="")["sessions"]}) == 3
    assert len(send(actor, skill, "state")["runs"]) == 2


def test_edit_resubmission_is_atomic_and_does_not_replay_actions(actor, skill, django_capture_on_commit_callbacks):
    complete(actor, skill, "first")
    complete(actor, skill, "second")
    payload = {"user_message": "revised", "llm_model": skill.llm_model_id}
    edit = fork("second", client_id="resend", payload=payload)
    with pytest.raises(runs.RunConflict):
        send(actor, skill, "fork", **{**edit, "message_id": "first"})
    with pytest.raises(runs.RunConflict):
        send(actor, skill, "fork", **{**edit, "payload": {**payload, "distribute_file_ids": [12]}})
    with pytest.raises(ValueError):
        send(actor, skill, "fork", **{**edit, "payload": {**payload, "user_message": ""}})
    assert ConversationQueue.objects.count() == 1
    with django_capture_on_commit_callbacks() as callbacks:
        branch = send(actor, skill, "fork", **edit)
        assert send(actor, skill, "fork", **edit) == branch
    assert len(callbacks) == 1
    assert [r["message"] for r in branch["runs"]] == ["first", "revised"]
    assert _debug_history(ConversationRun.objects.get(pk=branch["runs"][-1]["id"]), 5) == [
        {"event": "user", "message": "first"},
        {"event": "bot", "message": "answer"},
    ]
    complete(actor, skill, "choice", choice_id="abc", choice_option="yes")
    assert send(actor, skill, "state")["runs"][-1]["can_replay"] is False
    with pytest.raises(runs.RunConflict):
        send(actor, skill, "fork", **fork("choice", client_id="another", payload=payload))


def test_platform_legacy_history_ownership_and_attachment_lifetime(actor, conversation, monkeypatch, django_capture_on_commit_callbacks):
    question = conversation.messages.create(role="user", content="first", organization_id=1)
    original = ChatAttachment.objects.create(
        conversation=conversation,
        message=question,
        file="record.txt",
        original_name="record.txt",
        mime_type="text/plain",
        size=5,
        owner_key=conversation.external_user_id,
        team_id="1",
        status="ready",
        parsed_text="notes",
    )
    content = json.dumps([{"type": "CUSTOM", "name": "user_choice_request"}, {"type": "TEXT_MESSAGE_CONTENT", "delta": "done"}])
    reply = conversation.messages.create(role="assistant", content=content, feedback="like", organization_id=1)
    conversation.messages.create(role="user", content="later")
    command = fork(reply.id, "assistant")
    other = User.objects.create(username="stranger", is_superuser=True, group_list=[{"id": 1}])
    with pytest.raises(PermissionDenied):
        send(other, conversation, "fork", **command)
    branch = send(actor, conversation, "fork", **command)
    history, child = get_skill_session_history(session_id=branch["session_id"], external_user_id=conversation.external_user_id)
    assert len(history) == 2
    assert history[1]["feedback"] is None and "user_choice_request" not in history[1]["conversation_content"]
    copy = child.chat_attachments.get()
    assert copy.pk != original.pk and copy.message_id == history[0]["id"]
    assert copy.parsed_text == "notes"
    assert child.memory_written_message_id == history[1]["id"]
    deleted = []
    monkeypatch.setattr(original.file.storage, "delete", deleted.append)
    with django_capture_on_commit_callbacks(execute=True):
        child.delete()
    assert not deleted
    with django_capture_on_commit_callbacks(execute=True):
        original.delete()
    assert deleted == ["record.txt"]


def test_platform_edit_keeps_source_files_and_rejects_foreign_organization(actor, conversation):
    question = conversation.messages.create(role="user", content="first", organization_id=2)
    original = ChatAttachment.objects.create(
        conversation=conversation,
        message=question,
        file="record.txt",
        original_name="record.txt",
        mime_type="text/plain",
        size=5,
        owner_key=conversation.external_user_id,
        team_id="1",
        status="ready",
        parsed_text="notes",
    )
    edit = fork(question.id, client_id="edit", payload={"message": "revised"})
    with pytest.raises(PermissionDenied):
        send(actor, conversation, "fork", **edit)
    question.organization_id = 1
    question.save()
    draft = send(actor, conversation, "fork", **fork(question.pk))
    assert draft["fork_attachments"][0]["id"] != original.pk
    branch = send(actor, conversation, "fork", **edit)
    copy = ConversationRun.objects.get(pk=branch["runs"][0]["id"]).attachments.get()
    assert copy.id != original.id and copy.conversation.session_id == branch["session_id"]
    assert original.message.chat_attachments.get().id == original.id


def test_platform_live_ids_and_failed_action_guards(actor, conversation):
    from apps.opspilot.services.skill_channel_chat_service import _append_turn_message, list_skill_conversations_for_user

    def turn(client, **params):
        row = send(actor, conversation, "submit", client_id=client, payload={"message": client, **params})["runs"][-1]
        return runs.claim_run(row["id"])

    first = turn("first")
    for role, content in [("user", "first"), ("assistant", "done")]:
        _append_turn_message(conversation, role, content, organization_id=None, execution_id=first.execution_id)
    runs.finish_run(first, "completed")
    branch = send(actor, conversation, "fork", **fork(first.id, "assistant"))
    history = list_skill_conversations_for_user(
        skill_id=conversation.skill_id, channel_id=conversation.channel_id, external_user_id=conversation.external_user_id
    )
    assert branch["session_id"] in {row["session_id"] for row in history}
    assert not send(actor, conversation, "fork", **fork("first"))["runs"]
    failed = turn("plain")
    runs.finish_run(failed, "failed")
    retry = send(actor, conversation, "fork", **fork("plain", client_id="retry", payload={"message": "fixed"}))
    assert retry["runs"][0]["message"] == "fixed"
    assert SkillConversation.objects.get(session_id=retry["session_id"]).messages.count() == 2
    action = turn("operate")
    question = _append_turn_message(conversation, "user", "operate", organization_id=1, execution_id=action.execution_id)
    action.events.create(event={"type": "CUSTOM", "name": "job_submitted", "value": {"task_id": 1}})
    runs.finish_run(action, "failed")
    assert send(actor, conversation, "state")["runs"][-1]["can_replay"] is False
    for value in (question.pk, "operate"):
        with pytest.raises(runs.RunConflict):
            send(actor, conversation, "fork", **fork(value, client_id="danger", payload={"message": "replay"}))


@pytest.mark.parametrize(
    "params", [{"distribute_file_ids": [1]}, {"reply_to_choice_id": "choice"}, {"choice_id": "choice", "choice_options": ["yes"]}]
)
def test_special_message_cannot_be_retried(actor, skill, params):
    failed = send(actor, skill, "submit", client_id="action", payload={"user_message": "hello", **params})["runs"][0]
    runs.finish_run(runs.claim_run(failed["id"]), "failed")
    assert send(actor, skill, "state")["runs"][0]["can_replay"] is False
    with pytest.raises(runs.RunConflict):
        send(actor, skill, "fork", **fork("action", client_id="retry", payload={"user_message": "retry"}))


def test_foreign_attachment_or_replacement_not_forwarded(actor, conversation):
    question = conversation.messages.create(role="user", content="hello")
    original = ChatAttachment.objects.create(
        conversation=conversation,
        message=question,
        file="record.txt",
        original_name="record.txt",
        mime_type="text/plain",
        size=5,
        owner_key=conversation.external_user_id,
        team_id="2",
        status="ready",
        parsed_text="notes",
    )
    with pytest.raises(PermissionDenied):
        send(actor, conversation, "fork", **fork(question.pk))
    original.team_id = "1"
    original.save()
    with pytest.raises(runs.RunConflict):
        send(actor, conversation, "fork", **fork(question.pk, client_id="edit", payload={"message": "edit", "attachment_ids": [99]}))
    assert SkillConversation.objects.count() == 1
    assert ChatAttachment.objects.count() == 1


def test_migration_blocks_historical_tool_and_approval_actions(actor, conversation):
    from importlib import import_module

    from django.apps import apps
    from django.db import connection

    source = ConversationQueue.objects.create(
        owner=actor, entry="platform", session_id=conversation.session_id, target_id=conversation.channel_id, team_id=1
    )
    for name, event in [
        ("read", {"type": "TEXT_MESSAGE_CONTENT", "delta": "done"}),
        ("tool", {"type": "TOOL_CALL_START", "tool_call_id": "tool"}),
        ("decision", {"type": "CUSTOM", "name": "approval_request"}),
    ]:
        prompt = conversation.messages.create(role="user", content=name)
        turn = source.runs.create(client_id=name, message=name, status="completed", snapshot="", include_children=False, user_message_id=prompt.pk)
        turn.events.create(event=event)
    migration = import_module("apps.opspilot.migrations.0101_conversation_branches")
    migration.protect_historical_actions(apps, connection.schema_editor())
    assert [turn["can_replay"] for turn in send(actor, conversation, "state")["runs"]] == [True, False, False]
    assert list(conversation.messages.values_list("can_replay", flat=True)) == [True, False, False]


def test_legacy_platform_choices_remain_read_only_after_copy(actor, conversation):
    question = conversation.messages.create(role="user", content="deploy?")
    conversation.messages.create(role="assistant", content=json.dumps([{"type": "CUSTOM", "name": "user_choice_request"}]))
    decision = conversation.messages.create(role="user", content="yes")
    answer = conversation.messages.create(role="assistant", content="finished")
    for prompt in [question, decision]:
        with pytest.raises(runs.RunConflict):
            send(actor, conversation, "fork", **fork(prompt.pk))
    branch = send(actor, conversation, "fork", **fork(answer.pk, "assistant"))
    history, _ = get_skill_session_history(session_id=branch["session_id"], external_user_id=conversation.external_user_id)
    assert all(not question["can_replay"] for question in history if question["conversation_role"] == "user")
    assert "user_choice_request" not in json.dumps(history)
    with pytest.raises(runs.RunConflict):
        send(
            actor,
            conversation,
            "fork",
            session_id=branch["session_id"],
            **fork(history[2]["id"], client_id="again", payload={"message": "again"}),
        )


def test_test_attachment_reuse_and_source_immutability(actor, skill):
    attachment = ChatAttachment.objects.create(
        file="record.txt",
        original_name="record.txt",
        mime_type="text/plain",
        size=5,
        owner_key=saas_external_user_id(actor),
        team_id="1",
        status="ready",
        parsed_text="notes",
    )
    source = complete(actor, skill, "first", attachment_ids=[attachment.pk])
    branch = send(actor, skill, "fork", **fork("first", client_id="edited", payload={"user_message": "read file"}))
    edited = ConversationRun.objects.get(pk=branch["runs"][0]["id"])
    assert edited.payload["attachment_ids"] == [attachment.pk]
    assert source.attachments.get() == attachment
    assert edited.attachments.get() == attachment
    assert send(actor, skill, "state")["runs"][0]["message"] == "first"


def test_inline_instruction_replayed_once_in_branch(actor, skill):
    from apps.opspilot.tasks.conversation_runs import _flush

    turn = send(actor, skill, "submit", client_id="ask", payload={"user_message": "initial", "llm_model": skill.llm_model_id})["runs"][0]
    run = runs.claim_run(turn["id"])
    item = run.instructions.create(client_id="steer", status="read", message="only active")
    assert _flush(
        run,
        [
            {"type": "RUN_STARTED", "rawEvent": {"inline_activity": True}},
            {"type": "TEXT_MESSAGE_CONTENT", "delta": "draft"},
            {"type": "CUSTOM", "name": "conversation_steer", "value": {"id": str(item.id), "message": item.message}},
            {"type": "TEXT_MESSAGE_CONTENT", "delta": "answer"},
        ],
    )
    runs.finish_run(run, "completed")
    branch = send(actor, skill, "fork", **fork(run.pk, "assistant"))
    (instruction,) = branch["instructions"]
    assert instruction["inline"] and instruction["id"] != str(item.pk)
    assert branch["events"][2]["event"]["value"]["id"] == instruction["id"]
    assert _debug_history(ConversationRun.objects.get(pk=branch["runs"][0]["id"]), 5) == [
        {"event": "user", "message": "initial"},
        {"event": "user", "message": "only active"},
        {"event": "bot", "message": "answer"},
    ]


@pytest.mark.parametrize("case", ["read", "mixed", "approval", "incomplete", "unknown"])
def test_replay_requires_all_calls_verified(actor, skill, case):
    from types import SimpleNamespace

    from apps.opspilot.services.skill_channel_chat_service import protect_historical_questions

    turn = send(actor, skill, "submit", client_id="ask", payload={"user_message": "查指标", "llm_model": skill.llm_model_id})["runs"][0]
    run = runs.claim_run(turn["id"])
    events = [
        {"type": "TOOL_CALL_START", "toolCallId": "a", "rawEvent": {"read_only": True}},
        {"type": "TOOL_CALL_END", "toolCallId": "a"},
        {"type": "TOOL_CALL_RESULT", "toolCallId": "a"},
    ]
    if case == "mixed":
        events.append({"type": "TOOL_CALL_START", "toolCallId": "b"})
    elif case == "unknown":
        events[0].pop("rawEvent")
    elif case == "approval":
        events.append({"type": "CUSTOM", "name": "approval_request"})
    elif case == "incomplete":
        events.pop()
    for event in events:
        run.events.create(event=event)
    runs.finish_run(run, "completed")
    question = SimpleNamespace(role="user", can_replay=True)
    protect_historical_questions([question, SimpleNamespace(role="assistant", content=json.dumps(events))])
    assert send(actor, skill, "state")["runs"][0]["can_replay"] == question.can_replay == (case == "read")
