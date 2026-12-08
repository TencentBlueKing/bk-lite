import asyncio
from uuid import uuid4

import pytest
from django.test import override_settings
from langchain_core.messages import AIMessage, ToolMessage

from apps.opspilot.metis.llm.chain.graph import BasicGraph
from apps.opspilot.metis.llm.chain.nested_stream import OWNED_EVENT_QUEUE_KEY
from apps.opspilot.metis.llm.middleware.job_confirmation import JOB_TOOL, saved_job_arguments
from apps.opspilot.metis.llm.middleware.terminal_user_choice import finalize_tool_question
from apps.opspilot.services.chat_service import _attach_pending_question
from apps.opspilot.utils.pending_question import TERMINAL_CHOICE_METADATA, deserialize_evidence, peek_pending_question

_LOCAL_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "job-followup-confirmation-state"}}
_OWNER = {"username": "reader", "domain": "example", "team_id": 1}


@pytest.mark.parametrize(
    ("state", "timeout"),
    [(None, None), ({"attempts": 2}, None), ({"attempts": 2}, 37)],
    ids=["legacy-card", "followup-card", "operation-card"],
)
@override_settings(CACHES=_LOCAL_CACHE)
def test_confirmation_carries_followup_state_only_in_its_private_marker(state, timeout):
    session = uuid4().hex
    queue = asyncio.Queue()
    scope = {"skill_session_id": session, "caller_identity": _OWNER}
    config = {"configurable": {**scope, OWNED_EVENT_QUEUE_KEY: queue}}
    arguments = {"script_type": "shell", "script_content": "uname -s", "target_source": "manual", "target_ids": "host-a"}
    marker = {"id": uuid4().hex, "question": "确认在目标 7 上查看系统类型？", "options": ["确认执行", "取消"], "target_ids": "7"}
    if timeout:
        marker["timeout"] = timeout
    artifact = {"job_confirmation": marker}
    if state is not None:
        artifact["job_followup_state"] = state
    result = ToolMessage(content="待确认", name=JOB_TOOL, artifact=artifact, tool_call_id="probe")
    call = AIMessage(content="", tool_calls=[{"name": JOB_TOOL, "id": "probe", "args": arguments}])

    response = finalize_tool_question(messages=[call, result], config=config)
    pending = peek_pending_question(f"skill:{session}")
    saved_marker = pending["job_confirmation"]
    if state is None:
        assert "followup_state" not in saved_marker
    else:
        assert saved_marker["followup_state"] == state
        assert result.artifact["job_followup_state"] == state
    evidence = deserialize_evidence(pending["evidence_messages"])
    assert evidence[-1].artifact == {"job_confirmation": marker}
    expected_arguments = {**arguments, "target_ids": "7"}
    if timeout:
        expected_arguments["timeout"] = timeout
    assert saved_job_arguments(pending) == expected_arguments
    card = queue.get_nowait()["data"]
    assert card["choice_id"] == saved_marker["choice_id"]
    assert "followup_state" not in card and "job_followup_state" not in card
    assert response.response_metadata == {TERMINAL_CHOICE_METADATA: card["choice_id"]}
    assert BasicGraph._normalize_tool_result_content(result) == "待确认"

    accept = card["options"][0]
    incoming = {
        "skill_session_id": session,
        "choice_id": card["choice_id"],
        "choice_option": accept["key"],
        "user_message": accept["label"],
        "pending_question": {"job_confirmation": {"followup_state": {"attempts": 0}}},
    }
    foreign = {"extra_config": {"caller_identity": {**_OWNER, "team_id": 2}}}
    _attach_pending_question(foreign, incoming)
    assert foreign["extra_config"]["stale_choice"]

    chat = {"extra_config": {"caller_identity": _OWNER}}
    _attach_pending_question(chat, incoming)
    assert chat["extra_config"]["pending_question"]["job_confirmation"] == saved_marker
    assert peek_pending_question(f"skill:{session}") is None
    _attach_pending_question(chat, incoming)
    if timeout:
        replay = chat["extra_config"]["pending_question"]
        assert replay["job_recovery_only"] is True
        assert saved_job_arguments(replay) == expected_arguments
    else:
        assert chat["extra_config"]["stale_choice"]
