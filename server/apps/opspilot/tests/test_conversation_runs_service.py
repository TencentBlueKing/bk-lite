import json
import uuid
from unittest.mock import Mock

import pytest
from django.test import RequestFactory

from apps.base.models import User
from apps.opspilot.models.conversation_run import ConversationQueue, ConversationRun
from apps.opspilot.services import conversation_runs as runs
from apps.opspilot.tasks import conversation_runs as tasks
from apps.opspilot.views.conversation_runs import conversation_runs

pytestmark = pytest.mark.django_db


@pytest.fixture
def client(monkeypatch):
    actor = User.objects.create_user(username="tester", domain="test.com", group_list=[{"id": 1}, {"id": 2}], roles=["admin"])
    monkeypatch.setattr(runs, "freeze_payload", lambda *args: args[-1])
    monkeypatch.setattr(runs, "authorize_run", lambda *args: None)
    monkeypatch.setattr(tasks.execute_conversation_run, "delay", Mock())

    def post(action="state", *, team=1, owner=actor, code=200, children=False, **fields):
        body = {"action": action, "entry": "test", "target_id": 4, "session_id": "debug-123", **fields}
        req = RequestFactory().post("/", body, content_type="application/json")
        req.COOKIES = {"current_team": str(team), "include_children": "1" if children else "0"}
        req.user = owner
        res = conversation_runs(req)
        assert res.status_code == code, res.content
        return json.loads(res.content).get("data")

    return post


def message(text="hello", **kwargs):
    return {"client_id": str(uuid.uuid4()), "payload": {"user_message": text, **kwargs}}


def test_submit_is_encrypted_deduplicated_and_tenant_scoped(client, django_capture_on_commit_callbacks):
    item = message(skill_prompt="sensitive marker")
    with django_capture_on_commit_callbacks(execute=True):
        data = client("submit", **item)
        assert client("submit", **item) == data
    run = ConversationRun.objects.get()
    assert run.payload == item["payload"]
    assert "sensitive marker" not in run.snapshot
    assert "sensitive marker" not in json.dumps(data)
    assert data["runs"][0]["message"] == "hello"
    tasks.execute_conversation_run.delay.assert_called_once_with(str(run.id))
    assert client(session_id="") == data
    assert not client(team=2)["runs"]
    other = User.objects.create_user(username="other", domain="test.com", group_list=[{"id": 1}])
    assert not client(owner=other)["runs"]
    client("stop", team=2, run_id=str(run.id), code=404)
    client("stop", owner=other, run_id=str(run.id), code=404)
    client(team=3, code=403)


def test_edit_cancel_compare_and_swap(client):
    first = client("submit", **message())["runs"][0]
    second = client("submit", **message("later"))["runs"][1]
    assert runs.claim_run(second["id"]) is None
    assert runs.claim_run(first["id"])
    assert runs.claim_run(first["id"]) is None
    args = {"run_id": second["id"], "version": second["version"]}
    client("edit", **args, message="updated")
    assert ConversationRun.objects.get(pk=second["id"]).payload["user_message"] == "updated"
    client("cancel", **args, code=409)
    client("cancel", run_id=second["id"], version=second["version"] + 1)
    assert not ConversationRun.objects.get(pk=second["id"]).snapshot
    client("clear", code=409)


def test_stop_fences_late_results_and_preserves_queue(client):
    client("submit", **message())
    runs_data = client("submit", **message("next"))["runs"]
    active = runs.claim_run(runs_data[0]["id"])
    client("stop", run_id=str(active.id))
    assert runs.finish_run(active, "completed") == "stopped"
    assert runs.finish_run(active, "completed") is None
    assert client()["paused"]
    assert not runs.claim_run(runs_data[1]["id"])
    client("resume")
    assert runs.claim_run(runs_data[1]["id"])


def test_instruction_read_and_unread_are_distinct(client):
    run = runs.claim_run(client("submit", **message())["runs"][0]["id"])
    cmd = dict(run_id=str(run.id), message="limit to errors", client_id=str(uuid.uuid4()))
    client("steer", **cmd)
    client("steer", **cmd)
    pending = runs.pending_instructions(run.execution_id)
    assert len(pending) == 1
    assert runs.ack_instruction(run.execution_id, pending[0]["id"])
    cmd.update(client_id=str(uuid.uuid4()), message="too late")
    client("steer", **cmd)
    runs.finish_run(run, "completed")
    instructions = client()["instructions"]
    assert [x["status"] for x in instructions] == ["read", "unread"]
    assert not runs.ack_instruction(run.execution_id, instructions[1]["id"])
    resend = dict(instruction_id=instructions[1]["id"], **message("manual send"))
    client("submit", **resend)
    state = client("submit", **resend)
    assert len(state["runs"]) == 2
    assert all(item["status"] == "read" for item in state["instructions"])


def test_worker_event_cursor_and_waiting_question(client, monkeypatch):
    first = client("submit", **message())["runs"][0]
    second = client("submit", **message("next"))["runs"][1]

    async def stream(run):
        yield b'data: {"type":"RUN_STARTED"}\n\n'
        yield 'data: {"type":"CUSTOM","name":"user_choice_request","value":{"choice_id":"card1"}}\n\n'
        yield 'data: {"type":"RUN_FINISHED"}\n\n'

    monkeypatch.setattr(tasks, "execute_run", stream)
    tasks.execute_conversation_run.run(first["id"])
    state = client()
    assert state["runs"][0]["status"] == "waiting"
    assert len(state["events"]) == 3
    assert client(after=state["events"][0]["seq"])["events"] == state["events"][1:]
    assert runs.claim_run(second["id"]) is None
    client("submit", **message("wrong", choice_id="another"), code=409)
    reply = client("submit", **message("ok", choice_id="card1"))
    assert runs.claim_run(second["id"]) is None
    assert reply["runs"][-1]["priority"] is True
    assert runs.claim_run(reply["runs"][-1]["id"])
    assert [item["message"] for item in client()["runs"]] == ["hello", "ok", "next"]


def test_worker_abnormal_eof_requires_explicit_resume(client, monkeypatch):
    async def broken(run):
        yield 'data: {"type":"RUN_STARTED"}\n\n'

    monkeypatch.setattr(tasks, "execute_run", broken)
    first = client("submit", **message())["runs"][0]
    tasks.execute_conversation_run.run(first["id"])
    assert client()["paused"]
    assert client()["runs"][0]["status"] == "failed"
    assert client()["events"][-1]["event"]["type"] == "RUN_ERROR"
    client("clear")
    assert not ConversationQueue.objects.exists()


@pytest.mark.parametrize("saved", [True, False])
def test_platform_stream_keeps_context_and_requires_persistence(client, monkeypatch, saved):
    from contextvars import ContextVar

    inbox = ContextVar("inbox")

    async def stream(run):
        token = inbox.set(run.id)
        try:
            yield 'data: {"type":"CUSTOM","name":"user_message_saved","value":{"message_id":12}}\n\n'
            yield 'data: {"type":"TEXT_MESSAGE_CONTENT","messageId":"a","delta":"A"}\n\n'
            assert inbox.get() == run.id
            yield 'data: {"type":"TEXT_MESSAGE_CONTENT","messageId":"a","delta":"B"}\n\n'
            if saved:
                yield 'data: {"type":"CUSTOM","name":"assistant_message_saved","value":{"message_id":13}}\n\n'
            yield 'data: {"type":"RUN_FINISHED"}\n\n'
        finally:
            inbox.reset(token)

    monkeypatch.setattr(tasks, "execute_run", stream)
    first = client("submit", entry="platform", client_id="first", payload={"message": "test"})["runs"][0]
    tasks.execute_conversation_run.run(first["id"])
    state = client(entry="platform")
    row = state["runs"][0]
    assert row["status"] == ("completed" if saved else "failed")
    assert row["assistant_message_id"] == (13 if saved else None)
    assert row["user_message_id"] == 12
    assert state["paused"] is not saved
    assert "".join(frame["event"].get("delta", "") for frame in state["events"]) == "AB"


@pytest.mark.parametrize(
    "decision,source,paused", [("approve", "user", False), ("reject", "user", True), ("skip", "timeout", True), ("approve", "timeout", True)]
)
def test_approval_result_controls_following_turn(client, monkeypatch, decision, source, paused):
    async def stream(run):
        value = {"decision": decision, "source": source}
        yield "data: " + json.dumps({"type": "CUSTOM", "name": "approval_result", "value": value}) + "\n\n"
        yield 'data: {"type":"RUN_FINISHED"}\n\n'

    monkeypatch.setattr(tasks, "execute_run", stream)
    first = client("submit", **message())["runs"][0]
    second = client("submit", **message("next"))["runs"][1]
    tasks.execute_conversation_run.run(first["id"])
    state = client()
    assert state["paused"] is paused
    assert state["runs"][0]["status"] == ("failed" if paused else "completed")
    assert bool(runs.claim_run(second["id"])) is not paused


@pytest.mark.parametrize("status", ["failed", "rejected", "completed"])
def test_saved_tool_failure_pauses_queue_only_if_run_did_not_recover(client, monkeypatch, status):
    from apps.opspilot.harness import delivery
    from apps.opspilot.harness.types import RunEvent, RunRequest, State

    async def events(request):
        yield RunEvent("start", {"id": "current"})
        yield RunEvent("tool_start", {"id": "lookup", "name": "lookup", "args": {}})
        yield RunEvent("tool_end", {"id": "lookup", "name": "lookup", "content": "查询失败", "is_error": True})
        yield RunEvent("done", {"text": "依据已有回执答复" if status == "completed" else "未完成操作", "state": State(status)})

    async def stream(run):
        async for chunk in delivery.agui_stream(RunRequest(user_message="查询")):
            yield chunk
        yield 'data: {"type":"CUSTOM","name":"assistant_message_saved","value":{"message_id":13}}\n\n'

    monkeypatch.setattr(delivery, "run", events)
    monkeypatch.setattr(tasks, "execute_run", stream)
    first = client("submit", entry="platform", client_id="first", payload={"message": "查询"})["runs"][0]
    second = client("submit", entry="platform", client_id="next", payload={"message": "继续"})["runs"][1]
    tasks.execute_conversation_run.run(first["id"])
    state = client(entry="platform")
    recovered = status == "completed"
    assert state["runs"][0]["status"] == ("completed" if recovered else "failed")
    assert state["runs"][0]["assistant_message_id"] == 13
    assert state["paused"] is not recovered
    assert bool(runs.claim_run(second["id"])) is recovered


def test_lease_recovery_fences_stale_events_and_preserves_instructions(client):
    first = client("submit", **message())["runs"][0]
    run = runs.claim_run(first["id"])
    client("steer", run_id=first["id"], message="follow up", client_id="follow")
    ConversationRun.objects.filter(pk=run.pk).update(updated_at=runs.timezone.now() - runs.LEASE)
    tasks.recover_conversation_runs.run()
    assert not tasks._flush(run, [{"type": "RUN_FINISHED"}])
    assert runs.finish_run(run, "completed") is None
    state = client()
    assert state["paused"]
    assert state["instructions"][0]["status"] == "unread"
    assert state["events"][-1]["event"]["type"] == "RUN_ERROR"


def test_expired_queued_turn_is_replayable(client):
    first = client("submit", **message())["runs"][0]
    client("steer", run_id=first["id"], message="clarification", client_id="extra")
    ConversationRun.objects.filter(pk=first["id"]).update(created_at=runs.timezone.now() - runs.SNAPSHOT_TTL)
    tasks.execute_conversation_run.run(first["id"])
    state = client()
    assert state["paused"]
    assert state["runs"][0]["status"] == "failed"
    assert state["instructions"][0]["status"] == "unread"
    assert state["events"][-1]["event"]["type"] == "RUN_ERROR"
    assert not ConversationRun.objects.get().snapshot


def test_invalid_action_cursor_and_version_are_rejected(client):
    first = client("submit", **message())["runs"][0]
    client([], run_id=first["id"], code=400)
    client(after=-1, code=400)
    client("cancel", run_id=first["id"], version=True, code=409)
    assert client()["runs"][0]["status"] == "queued"


def test_recovery_redispatches_queued_head_once(client, django_capture_on_commit_callbacks):
    first = client("submit", **message())["runs"][0]
    client("submit", **message("second"))
    ConversationRun.objects.update(updated_at=runs.timezone.now() - runs.LEASE)
    with django_capture_on_commit_callbacks(execute=True):
        tasks.recover_conversation_runs.run()
    tasks.execute_conversation_run.delay.assert_called_once_with(first["id"])
    assert runs.claim_run(first["id"])
    with django_capture_on_commit_callbacks(execute=True):
        tasks.recover_conversation_runs.run()
    tasks.execute_conversation_run.delay.assert_called_once_with(first["id"])


def test_worker_closes_silent_stream_on_stop(client, monkeypatch):
    import asyncio
    from contextvars import ContextVar

    from asgiref.sync import sync_to_async

    closed = []
    marker = ContextVar("stream")

    async def stream(run):
        token = marker.set(run.id)
        try:
            await sync_to_async(client)("stop", run_id=str(run.id))
            await asyncio.wait_for(asyncio.Event().wait(), timeout=3)
            yield 'data: {"type":"RUN_FINISHED"}\n\n'
        finally:
            marker.reset(token)
            closed.append(str(run.id))

    first = client("submit", **message())["runs"][0]
    monkeypatch.setattr(tasks, "execute_run", stream)
    tasks.execute_conversation_run.run(first["id"])
    assert closed == [first["id"]]
    state = client()
    assert state["paused"]
    assert state["runs"][0]["status"] == "stopped"
    assert state["events"] == []


def test_queued_attachments_are_owned_and_replayed_without_content(client):
    from apps.opspilot.models import ChatAttachment

    attachment = ChatAttachment.objects.create(
        original_name="note.txt",
        mime_type="text/plain",
        size=42,
        parsed_text="private marker",
        owner_key=runs.saas_external_user_id(User.objects.get(username="tester")),
        team_id="1",
        status=ChatAttachment.STATUS_READY,
    )
    item = message("", attachment_ids=[attachment.pk])
    client("submit", **item, team=2, code=403)
    assert not ConversationQueue.objects.exists()
    client("submit", **item)
    state = client()
    assert "private marker" not in json.dumps(state)
    row = state["runs"][0]
    assert row["attachments"] == [{"id": attachment.pk, "name": "note.txt", "mime": "text/plain", "size": 42, "status": "ready"}]
    client("cancel", run_id=row["id"], version=row["version"])
    assert not attachment.conversation_runs.exists()


def test_dispatched_head_accepts_steering_and_stop_before_pickup(client):
    first = client("submit", **message())["runs"][0]
    second = client("submit", **message("later"))["runs"][1]
    client("stop", run_id=second["id"], code=409)
    pending = client("steer", run_id=first["id"], message="limit to errors", client_id="first-followup")
    assert pending["instructions"][0]["status"] == "pending"
    stopped = client("stop", run_id=first["id"])
    assert stopped["paused"]
    assert [item["status"] for item in stopped["runs"]] == ["stopped", "queued"]
    assert stopped["instructions"][0]["status"] == "unread"
    assert runs.claim_run(first["id"]) is None
    assert runs.claim_run(second["id"]) is None
    assert not ConversationRun.objects.get(pk=first["id"]).snapshot
    client("resume")
    assert runs.claim_run(second["id"])


def test_steering_during_dispatch_reaches_claimed_turn_once(client):
    first = client("submit", **message())["runs"][0]
    for _ in range(2):
        client("steer", run_id=first["id"], message="new direction", client_id="followup")
    claimed = runs.claim_run(first["id"])
    assert [item["message"] for item in runs.pending_instructions(claimed.execution_id)] == ["new direction"]


def test_move_compares_version_and_neighbor_and_preserves_claim_order(client):
    for text in ("first", "second", "third", "fourth"):
        client("submit", **message(text))
    first, second, third, fourth = client()["runs"]
    timestamp = ConversationRun.objects.get(pk=third["id"]).created_at
    move = dict(run_id=third["id"], version=third["version"], direction="up")
    client("move", **move, neighbor_id=first["id"], code=409)
    client("move", run_id=second["id"], version=1, direction="up", neighbor_id=first["id"], code=409)
    client("move", run_id=first["id"], version=1, direction="down", neighbor_id=second["id"], code=409)
    order = client("move", **move, neighbor_id=second["id"])["runs"]
    assert [item["message"] for item in order] == ["first", "third", "second", "fourth"]
    assert [item["version"] for item in order] == [1, 2, 2, 1]
    assert ConversationRun.objects.get(pk=third["id"]).created_at == timestamp
    client("move", **move, neighbor_id=second["id"], code=409)
    client("edit", run_id=second["id"], version=1, message="stale", code=409)
    client("move", **move, neighbor_id=fourth["id"], team=2, code=404)
    runs.finish_run(runs.claim_run(first["id"]), "completed")
    assert runs.claim_run(second["id"]) is None
    claimed = runs.claim_run(third["id"])
    client("move", run_id=third["id"], version=2, direction="down", neighbor_id=second["id"], code=409)
    runs.finish_run(claimed, "completed")
    client("move", run_id=second["id"], version=2, direction="down", neighbor_id=fourth["id"], code=409)
    assert runs.claim_run(second["id"])
    assert [item["message"] for item in client()["runs"]] == ["first", "third", "second", "fourth"]


def test_paused_queue_moves_survive_resume_and_legacy_positions(client):
    first = client("submit", **message())["runs"][0]
    client("submit", **message("two"))
    client("submit", **message("three"))
    client("stop", run_id=first["id"])
    ConversationRun.objects.update(position=0)
    _, a, b = client()["runs"]
    client("move", run_id=a["id"], version=1, direction="down", neighbor_id=b["id"])
    assert [row["message"] for row in client()["runs"]] == ["hello", "three", "two"]
    assert runs.claim_run(b["id"]) is None
    client("resume")
    assert runs.claim_run(b["id"])


def test_promote_moves_snapshot_and_confirms_read_once(client):
    first = client("submit", **message("first", skill_prompt="private"))["runs"][0]
    second = client("submit", **message("additional", skill_prompt="private"))["runs"][1]
    assert second["can_steer"]
    cmd = dict(run_id=second["id"], version=second["version"], active_id=first["id"])
    client("promote", **cmd, team=2, code=404)
    client("promote", **{**cmd, "version": False}, code=409)
    state = client("promote", **cmd)
    assert state == client("promote", **cmd)
    assert "private" not in json.dumps(state)
    assert [row["status"] for row in state["runs"]] == ["queued", "cancelled"]
    assert not ConversationRun.objects.get(pk=second["id"]).snapshot
    active = runs.claim_run(first["id"])
    instruction = active.instructions.get()
    assert instruction.snapshot and "private" not in instruction.snapshot
    assert runs.pending_instructions(active.execution_id) == [{"id": str(instruction.pk), "message": "additional"}]
    assert runs.ack_instruction(active.execution_id, instruction.id)
    assert not runs.ack_instruction(active.execution_id, instruction.id)
    instruction.refresh_from_db()
    assert not instruction.snapshot
    assert not client()["instructions"][0]["inline"]
    frame = {"type": "CUSTOM", "name": "conversation_steer", "value": {"id": str(instruction.id), "message": instruction.message}}
    assert tasks._flush(active, [frame])
    assert client()["instructions"][0]["inline"]
    runs.finish_run(active, "completed")
    assert runs.claim_run(second["id"]) is None
    assert client()["instructions"][0]["status"] == "read"


def test_promote_preserves_unread_snapshot_until_explicit_resend(client, monkeypatch):
    active = runs.claim_run(client("submit", **message("first", llm_model=8))["runs"][0]["id"])
    second = client("submit", **message("additional", llm_model=8))["runs"][1]
    client("promote", run_id=second["id"], active_id=str(active.id), version=second["version"])
    runs.finish_run(active, "completed")
    assert runs.claim_run(second["id"]) is None
    pending = client()["instructions"][0]
    assert pending["status"] == "unread"
    item = dict(instruction_id=pending["id"], **message("new text", llm_model=12))
    client("submit", instruction_id=pending["id"], **message("file", distribute_file_ids=[1]), code=409)
    from django.core.exceptions import PermissionDenied

    def deny(*args):
        if args[-1]:
            raise PermissionDenied

    monkeypatch.setattr(runs, "authorize_run", deny)
    client("submit", **item, code=403)
    assert client()["instructions"] == [pending]
    monkeypatch.setattr(runs, "authorize_run", lambda *args: None)
    data = client("submit", **item)
    assert not data["instructions"]
    assert data == client("submit", **item)
    rerun = runs.claim_run(data["runs"][-1]["id"])
    assert rerun.payload == {"llm_model": 8, "user_message": "new text"}


@pytest.mark.parametrize("different", [dict(llm_model=2), dict(tools=[{"id": 2}]), dict(choice_id="card"), dict(distribute_file_ids=[1])])
def test_promote_rejects_different_context_actions_and_stale_target(client, different):
    active = runs.claim_run(client("submit", **message("first"))["runs"][0]["id"])
    queued = client("submit", **message("second", **different))["runs"][1]
    assert not queued["can_steer"]
    cmd = dict(run_id=queued["id"], version=queued["version"])
    client("promote", **cmd, active_id=str(active.id), code=409)
    runs.finish_run(active, "completed")
    client("promote", **cmd, active_id=str(active.id), code=409)
    assert not client()["instructions"]
    assert runs.claim_run(queued["id"])


def test_promote_uses_effective_page_and_matches_active_id(client):
    def submit(name, **page):
        return client("submit", entry="platform", client_id=name, payload={"message": name, "page_context": page})["runs"][-1]

    first = submit("first", url="/host/A", captured_at=1)
    second = submit("second", url="/host/B", captured_at=1)
    third = submit("third", url="/host/A", captured_at=2)
    assert not second["can_steer"]
    assert third["can_steer"]
    client("promote", entry="platform", active_id=first["id"], run_id=second["id"], version=1, code=409)
    client("promote", entry="platform", active_id=second["id"], run_id=third["id"], version=1, code=409)
    active = runs.claim_run(first["id"])
    runs.finish_run(active, "completed")
    client("promote", entry="platform", active_id=first["id"], run_id=third["id"], version=1, code=409)
    assert not client(entry="platform")["instructions"]


def test_promote_respects_caller_scope_and_discard_after_stop(client):
    active = client("submit", **message())["runs"][0]
    second = client("submit", **message("same"))["runs"][1]
    third = client("submit", **message("other"), children=True)["runs"][2]
    cmd = dict(active_id=active["id"], run_id=second["id"], version=1)
    assert not client(children=True)["runs"][1]["can_steer"]
    client("promote", **cmd, children=True, code=409)
    client("promote", **{**cmd, "run_id": third["id"]}, code=409)
    client("steer", run_id=active["id"], message="unsafe", client_id="unsafe", children=True, code=409)
    client("promote", **cmd)
    pending = client("stop", run_id=active["id"])["instructions"][0]
    assert pending["id"] != second["id"]
    client("submit", instruction_id=pending["id"], **message("different"), children=True, code=409)
    client("discard", instruction_id=pending["id"])
    assert not client()["instructions"]
    assert runs.claim_run(second["id"]) is None


def test_promote_stale_version_preserves_new_text_and_checks_target(client):
    active = runs.claim_run(client("submit", **message())["runs"][0]["id"])
    queued = client("submit", **message("original"))["runs"][1]
    cmd = dict(run_id=queued["id"], version=1)
    client("edit", **cmd, message="revised")
    client("promote", **cmd, active_id=str(active.id), code=409)
    assert not client()["instructions"]
    state = client("promote", run_id=queued["id"], version=2, active_id=str(active.id))
    assert state["instructions"][0]["message"] == "revised"
    assert runs.claim_run(queued["id"]) is None
