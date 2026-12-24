from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied

from apps.base.models import User
from apps.opspilot.enum import SkillChannelChoices
from apps.opspilot.models import LLMModel, LLMSkill, SkillChannel, SkillConversation
from apps.opspilot.services import conversation_execution as execution

pytestmark = pytest.mark.django_db


@pytest.fixture
def actor():
    return User.objects.create(username="queue-actor", is_superuser=True, group_list=[{"id": 1}])


@pytest.fixture
def skill():
    model = LLMModel.objects.create(name="chat", enabled=True, team=[1])
    return LLMSkill.objects.create(name="original", skill_prompt="old prompt", llm_model=model, team=[1], usage_team=[1])


def test_freeze_test_configuration_filters_untrusted_identity_and_history(actor, skill):
    payload = {
        "user_message": "hello",
        "skill_id": 100,
        "skill_prompt": "unsaved prompt",
        "llm_model": skill.llm_model_id,
        "chat_history": [{"event": "bot", "message": "untrusted history"}],
        "caller_identity": {"username": "other"},
        "execution_id": "another-run",
        "access_token": "sentinel",
    }
    saved = execution.freeze_payload(actor, 1, False, "test", skill.pk, "test-one", payload)
    assert saved["skill_prompt"] == "unsaved prompt"
    assert saved["skill_id"] == skill.id
    assert not {"caller_identity", "execution_id", "access_token", "chat_history"}.intersection(saved)
    with pytest.raises(PermissionDenied):
        execution.authorize_run(actor, 2, False, "test", skill.pk, "test-one", {})
    actor.is_superuser = False
    with pytest.raises(PermissionDenied):
        execution.authorize_run(actor, 1, False, "test", skill.pk, "test-one", {})


def test_platform_freezes_channel_settings_and_page_without_client_overrides(actor, skill):
    channel = SkillChannel.objects.create(skill=skill, channel_type=SkillChannelChoices.PLATFORM, enabled=True, usage_team=[1])
    payload = {"message": "query", "page_context": {"title": "alarms"}, "skill_prompt": "untrusted"}
    frozen = execution.freeze_payload(actor, 1, False, "platform", channel.pk, "first", payload)
    skill.skill_prompt = "changed"
    skill.save()
    assert frozen["skill_prompt"] == "old prompt"
    assert frozen["page_context"]["title"] == "alarms"
    SkillConversation.objects.create(channel=channel, session_id="taken", skill=skill, external_user_id="other-user")
    with pytest.raises(PermissionDenied):
        execution.authorize_run(actor, 1, False, "platform", channel.pk, "taken", {})
    channel.enabled = False
    channel.save()
    with pytest.raises(PermissionDenied):
        execution.authorize_run(actor, 1, False, "platform", channel.pk, "first", {})


def test_revoked_tool_cannot_run_from_snapshot(actor, skill):
    skill.tools = [{"id": 1, "name": "read"}]
    skill.save()
    payload = execution.freeze_payload(actor, 1, False, "test", skill.pk, "test", {"user_message": "read", "llm_model": skill.llm_model_id})
    skill.tools = []
    skill.save()
    with pytest.raises(PermissionDenied):
        execution.authorize_run(actor, 1, False, "test", skill.pk, "test", payload)


def test_background_user_is_not_restored_from_stale_admin_flags(actor):
    with pytest.raises(PermissionDenied):
        execution._current_user(SimpleNamespace(owner_id=actor.pk))


@pytest.mark.parametrize("entry", ["platform", "test"])
def test_worker_drives_existing_agui_stream(actor, skill, monkeypatch, entry):
    from apps.opspilot.services import conversation_runs
    from apps.opspilot.tasks.conversation_runs import execute_conversation_run
    from apps.opspilot.utils import agui_chat

    seen = []

    def prepare(params):
        seen.append((params["skill_prompt"], params["user_message"], params["execution_id"]))
        return {}

    async def stream(*args, **kwargs):
        yield 'data: {"type":"RUN_STARTED"}\n\n'
        yield 'data: {"type":"TEXT_MESSAGE_CONTENT","message_id":"m","delta":"done"}\n\n'
        yield 'data: {"type":"RUN_FINISHED"}\n\n'

    monkeypatch.setattr(execution, "_current_user", lambda run: actor)
    monkeypatch.setattr(agui_chat, "_prepare_agui_chat_kwargs", prepare)
    monkeypatch.setattr(agui_chat, "agui_stream", stream)
    channel = SkillChannel.objects.create(skill=skill, channel_type=SkillChannelChoices.PLATFORM, enabled=True, usage_team=[1])
    target = channel.pk if entry == "platform" else skill.pk
    command = {
        "entry": entry,
        "target_id": target,
        "session_id": "queue-stream",
        "action": "submit",
        "client_id": "1",
        "payload": {"message": "hello", "user_message": "hello", "skill_prompt": "unsaved"},
    }
    state = conversation_runs.handle_command(actor, {"team_id": 1, "include_children": False}, command)
    skill.skill_prompt = "changed after submit"
    skill.save()
    run_id = state["runs"][0]["id"]
    execute_conversation_run(str(run_id))
    run = conversation_runs.ConversationRun.objects.get(pk=run_id)
    assert seen == [("old prompt" if entry == "platform" else "unsaved", "hello", run.execution_id)]
    assert run.status == "completed"
    if entry == "platform":
        assert run.assistant_message_id and run.user_message_id


def test_only_owner_can_answer_pending_approval_once(actor, skill, monkeypatch, mocker):
    from apps.opspilot.services import conversation_runs

    submit = mocker.patch("apps.opspilot.services.approval.submit_approval_decision")
    monkeypatch.setattr(execution, "_current_user", lambda run: actor)
    command = {
        "entry": "test",
        "target_id": skill.id,
        "session_id": "approval",
        "action": "submit",
        "client_id": "1",
        "payload": {"user_message": "hello"},
    }
    state = conversation_runs.handle_command(actor, {"team_id": 1, "include_children": False}, command)
    run = conversation_runs.claim_run(state["runs"][0]["id"])
    decision = {"execution_id": str(run.execution_id), "decision": "reject", "node_id": "skill_test", "tool_call_id": "one"}
    owner = SimpleNamespace(username=actor.username, domain=actor.domain, team=1)
    with pytest.raises(PermissionDenied):
        execution.submit_run_approval(owner, decision)
    run.events.create(event={"type": "CUSTOM", "name": "approval_request", "value": {"node_id": "skill_test", "tool_call_id": "one"}})
    for other in (
        SimpleNamespace(username="other", domain=actor.domain, team=1),
        SimpleNamespace(username=actor.username, domain=actor.domain, team=2),
    ):
        with pytest.raises(PermissionDenied):
            execution.submit_run_approval(other, decision)
    assert execution.submit_run_approval(owner, decision)
    with pytest.raises(PermissionDenied):
        execution.submit_run_approval(owner, decision)
    submit.assert_called_once_with(**decision, decided_by=actor.username)


def test_platform_deletion_preserves_active_queue(actor, skill, rf, monkeypatch):
    from apps.opspilot.services import conversation_runs
    from apps.opspilot.views import skill_channel

    channel = SkillChannel.objects.create(skill=skill, channel_type=SkillChannelChoices.PLATFORM, enabled=True, usage_team=[1])
    command = {
        "entry": "platform",
        "target_id": channel.id,
        "session_id": "delete",
        "action": "submit",
        "client_id": "1",
        "payload": {"message": "hello"},
    }
    state = conversation_runs.handle_command(actor, {"team_id": 1, "include_children": False}, command)
    request = rf.post("/", {"session_id": "delete"}, content_type="application/json")
    request.user = actor
    request.COOKIES["current_team"] = "1"
    monkeypatch.setattr(skill_channel, "delete_skill_session", lambda **kwargs: None)
    assert skill_channel.delete_skill_channel_session(request).status_code == 409
    run = conversation_runs.claim_run(state["runs"][0]["id"])
    conversation_runs.finish_run(run, "completed")
    assert skill_channel.delete_skill_channel_session(request).status_code == 200
    assert not execution.ConversationQueue.objects.filter(session_id="delete").exists()


def test_platform_history_identity_survives_stop_before_stream_receipt(actor, skill, monkeypatch):
    from apps.opspilot.services import conversation_runs

    monkeypatch.setattr(execution, "_current_user", lambda run: actor)
    channel = SkillChannel.objects.create(skill=skill, channel_type=SkillChannelChoices.PLATFORM, enabled=True, usage_team=[1])
    command = {
        "entry": "platform",
        "target_id": channel.id,
        "session_id": "early-stop",
        "action": "submit",
        "client_id": "1",
        "payload": {"message": "hello"},
    }
    identity = {"team_id": 1, "include_children": False}
    state = conversation_runs.handle_command(actor, identity, command)
    run = conversation_runs.claim_run(state["runs"][0]["id"])
    response = execution._start(run)
    conversation_runs.handle_command(actor, identity, {**command, "action": "stop", "run_id": str(run.id)})
    response.close()
    conversation_runs.finish_run(run, "stopped")
    run.refresh_from_db()
    assert run.user_message_id and not run.events.exists()
    assert execution.channels.SkillConversationMessage.objects.get(id=run.user_message_id).content == "hello"
