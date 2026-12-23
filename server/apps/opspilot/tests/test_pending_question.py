"""终止式提问的会话标记：写入、一次性消费、过期与证据顺序。"""

import logging

import pytest
from django.test import override_settings
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from apps.opspilot.utils.pending_question import (
    collect_evidence_messages,
    consume_pending_question,
    deserialize_evidence,
    format_choice_text,
    resolve_conversation_key,
    save_pending_question,
    serialize_evidence,
)

_LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "pending-question-tests",
    }
}


@pytest.fixture(autouse=True)
def _locmem_cache():
    with override_settings(CACHES=_LOCMEM):
        from django.core.cache import cache

        cache.clear()
        yield
        cache.clear()


@pytest.mark.django_db
def test_resolve_conversation_key_for_four_entries():
    assert resolve_conversation_key(bot_id=3, session_id="s-1") == "flow:3:s-1"
    assert resolve_conversation_key(skill_session_id="skill-session") == "skill:skill-session"
    assert resolve_conversation_key(thread_id="thread-debug") == "thread:thread-debug"
    assert resolve_conversation_key(session_id="studio-session") == "session:studio-session"
    assert resolve_conversation_key() == ""
    assert resolve_conversation_key(bot_id=3) == ""


@pytest.mark.django_db
def test_pending_question_is_consumed_once_and_logs_tokens_only(caplog):
    question = "请选择集群"
    evidence = [
        AIMessage(content="", tool_calls=[{"id": "call-1", "name": "list_clusters", "args": {}}]),
        ToolMessage(content="cluster-a", tool_call_id="call-1", name="list_clusters"),
    ]
    caplog.set_level(logging.INFO)
    saved = save_pending_question(
        "thread:debug",
        {
            "kind": "user_choice",
            "execution_id": "exec-1",
            "node_id": "agent-b",
            "question": question,
            "options": [{"key": "cluster-a", "label": "cluster-a"}],
            "question_text": format_choice_text(question, "single_select", ["cluster-a"]),
            "evidence_messages": [],
        },
    )
    saved["evidence_messages"] = []
    first = consume_pending_question("thread:debug")
    second = consume_pending_question("thread:debug")

    assert first["kind"] == "user_choice"
    assert first["node_id"] == "agent-b"
    assert second is None
    rendered = "\n".join(record.getMessage() for record in caplog.records)
    assert "event=pending_question_saved" in rendered
    assert "event=pending_question_hit" in rendered
    assert "evidence_tokens=" in rendered
    assert question not in rendered
    assert "cluster-a" not in rendered
    assert evidence[1].content not in rendered


@pytest.mark.django_db
def test_expired_pending_question_degrades_quietly(caplog):
    save_pending_question(
        "flow:1:s",
        {
            "kind": "limit_continue",
            "question": "是否继续",
            "question_text": "是否继续",
            "created_at": 1,
        },
    )
    caplog.set_level(logging.INFO)
    assert consume_pending_question("flow:1:s") is None
    assert "event=pending_question_expired" in "\n".join(record.getMessage() for record in caplog.records)
    assert consume_pending_question("") is None


def test_choice_evidence_keeps_call_pairs_receipts_and_recent_results():
    reference = "Tool result too large, see /large_tool_results/c0.txt"
    messages = [ToolMessage(content="previous turn", tool_call_id="old"), HumanMessage(content="查询")]
    for i in range(6):
        messages.append(AIMessage(content="", tool_calls=[{"name": "lookup", "args": {"i": i}, "id": f"c{i}"}]))
        content = [{"type": "text", "text": reference + "\n\npreview"}] if i == 0 else f"result-{i}"
        metadata = {"opspilot_result_preview": "preview"} if i == 0 else {}
        messages.append(ToolMessage(content=content, tool_call_id=f"c{i}", name="lookup", artifact={"task_id": i}, response_metadata=metadata))

    evidence = deserialize_evidence(serialize_evidence(collect_evidence_messages(messages)))
    assert len(evidence) == 12
    for i, (call, result) in enumerate(zip(evidence[::2], evidence[1::2])):
        assert call.tool_calls[0]["id"] == result.tool_call_id == f"c{i}"
        assert result.artifact == {"task_id": i}
    assert "失效" in evidence[1].content and "preview" in evidence[1].content and reference not in evidence[1].content
    assert "工具结果已移出上下文" in evidence[3].content
    assert [result.content for result in evidence[5::2]] == [f"result-{i}" for i in range(2, 6)]
    assert messages[5].content == "result-1"


def test_prior_release_pending_result_notice_is_not_a_readable_file():
    notice = "Tool result too large, the result of this tool call was saved in the filesystem at this path: /large_tool_results/c1"
    result = ToolMessage(content=notice + "\n用 read_file 分段读取，或 grep 搜索。\n摘要", tool_call_id="c1", name="lookup")
    (restored,) = deserialize_evidence(serialize_evidence([result]))
    assert "失效" in restored.text and "摘要" in restored.text
    assert "/large_tool_results/" not in restored.text


def test_terminal_choice_messages_are_detected():
    from apps.opspilot.utils.pending_question import messages_include_terminal_choice

    assert not messages_include_terminal_choice(
        [
            AIMessage(content="", tool_calls=[{"id": "1", "name": "request_user_choice", "args": {}}]),
        ]
    )
    assert not messages_include_terminal_choice([AIMessage(content="请选择\n\n1. 主机\n2. Pod")])
    assert not messages_include_terminal_choice([AIMessage(content="CPU 使用率是 12%")])
    assert not messages_include_terminal_choice([ToolMessage(content="查询结果\n\n1. 数据一\n2. 数据二", tool_call_id="list")])
    assert format_choice_text("继续吗", "confirm", None) == "继续吗\n\n1. 是\n2. 否"
    assert format_choice_text("补充说明", "text", None) == "补充说明"


@pytest.mark.parametrize(("choice_id", "option", "selected"), [("", "", False), ("card", "a", True), ("card", "unknown", False)])
def test_free_reply_and_selected_option_are_distinct(choice_id, option, selected):
    from apps.opspilot.services.chat_service import _attach_pending_question

    question = "请选择来源\n\n1. A\n2. B"
    save_pending_question("thread:reply", {"kind": "user_choice", "choice_id": "card", "question_text": question, "options": [{"key": "a"}]})
    chat = {}
    _attach_pending_question(chat, {"thread_id": "reply", "choice_id": choice_id, "choice_option": option})
    assert (chat["extra_config"].get("selected_choice") is True) is selected


def test_tool_question_uses_saved_option_once_and_preserves_free_text():
    from apps.opspilot.services.chat_service import _attach_pending_question

    card = {"kind": "user_choice", "choice_id": "metric-card", "tool_input_call_id": "lookup", "options": [{"key": "cpu", "label": "CPU 使用率"}]}
    save_pending_question("thread:metrics", card)
    click = {"thread_id": "metrics", "choice_id": "metric-card", "choice_option": "cpu"}
    invalid = {"user_message": "未列出的指标"}
    _attach_pending_question(invalid, {**click, "choice_option": "unknown"})
    assert invalid["extra_config"]["stale_choice"]

    chat = {"user_message": "是"}
    _attach_pending_question(chat, click)
    assert chat["user_message"] == "CPU 使用率"
    assert chat["extra_config"]["selected_choice"]
    replay = {}
    _attach_pending_question(replay, click)
    assert replay["extra_config"]["stale_choice"]

    save_pending_question("thread:metrics", card)
    exact_reply = {"user_message": "CPU 使用率"}
    _attach_pending_question(exact_reply, {"thread_id": "metrics", "reply_to_choice_id": "metric-card"})
    assert exact_reply["extra_config"]["choice_option"] == "cpu"

    save_pending_question("thread:metrics", {**card, "choice_id": "path-card", "options": []})
    typed = {"user_message": "/tmp/metrics"}
    _attach_pending_question(typed, {"thread_id": "metrics", "reply_to_choice_id": "path-card"})
    assert typed["extra_config"]["pending_question"]["choice_id"] == "path-card"
    assert typed["user_message"] == "/tmp/metrics"
    assert not typed["extra_config"].get("selected_choice")


def test_free_text_cannot_bind_a_stale_or_consumed_card():
    from apps.opspilot.services.chat_service import _attach_pending_question

    card = {"kind": "user_choice", "choice_id": "current", "question": "使用哪台机器？", "options": [], "user_requests": ["执行检查。"]}
    save_pending_question("thread:target", card)
    incoming = {"thread_id": "target", "user_message": "节点 A"}
    stale = {}
    _attach_pending_question(stale, {**incoming, "reply_to_choice_id": "older"})
    assert stale["extra_config"]["stale_choice"] and "pending_question" not in stale["extra_config"]
    first = {}
    _attach_pending_question(first, {**incoming, "reply_to_choice_id": "current"})
    assert first["extra_config"]["pending_question"]["text_reply"] == "节点 A"
    repeated = {}
    _attach_pending_question(repeated, {**incoming, "reply_to_choice_id": "current"})
    assert repeated["extra_config"]["stale_choice"] and "pending_question" not in repeated["extra_config"]
