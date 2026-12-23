"""request_user_choice 发出即结束；校验失败不终止。"""

import asyncio
import json
from types import SimpleNamespace

import pytest
from django.test import override_settings
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from apps.opspilot.metis.llm.chain.nested_stream import OWNED_EVENT_QUEUE_KEY
from apps.opspilot.metis.llm.middleware.terminal_user_choice import TerminalUserChoiceMiddleware
from apps.opspilot.utils.pending_question import (
    TERMINAL_CHOICE_METADATA,
    consume_pending_question,
    deserialize_evidence,
    messages_include_terminal_choice,
)

_LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "terminal-choice-tests",
    }
}


@pytest.fixture(autouse=True)
def _locmem_cache():
    with override_settings(CACHES=_LOCMEM):
        from django.core.cache import cache

        cache.clear()
        yield


class _Runtime:
    def __init__(self, configurable):
        self.config = {"configurable": configurable}


@pytest.mark.django_db
def test_valid_choice_ends_run_and_writes_visible_text():
    middleware = TerminalUserChoiceMiddleware()
    state = {
        "messages": [
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "call-choice",
                        "name": "request_user_choice",
                        "args": {"question": "选哪个集群", "question_type": "single_select", "options": ["a", "b"]},
                    }
                ],
            )
        ]
    }
    runtime = _Runtime({"execution_id": "exec-1", "node_id": "skill_test", "thread_id": "thread-ut"})
    result = middleware.after_model(state, runtime)

    assert result["jump_to"] == "end"
    assert result["messages"][0].content.startswith("已向用户发出选择")
    assert "选哪个集群" in result["messages"][1].content
    assert "1. a" in result["messages"][1].content
    pending = consume_pending_question("thread:thread-ut")
    assert pending["kind"] == "user_choice"
    assert pending["question_text"] == result["messages"][1].content
    assert result["messages"][1].response_metadata[TERMINAL_CHOICE_METADATA] == pending["choice_id"]
    assert messages_include_terminal_choice(result["messages"])


@pytest.mark.asyncio
async def test_direct_choice_tool_only_stops_for_a_resumable_question():
    from apps.opspilot.metis.llm.chain.approval_tools import ApprovalToolsMixin

    tool = ApprovalToolsMixin()._build_choice_tool()
    call = {"id": "where", "name": tool.name, "type": "tool_call", "args": {"question": "请输入目标路径", "question_type": "text"}}
    queue = asyncio.Queue()
    config = {"configurable": {"thread_id": "direct", OWNED_EVENT_QUEUE_KEY: queue}}
    issued = await tool.ainvoke(call, config=config)
    pending = consume_pending_question("thread:direct")
    assert issued.content == "请输入目标路径"
    assert queue.get_nowait()["data"]["choice_id"] == pending["choice_id"] == issued.artifact[TERMINAL_CHOICE_METADATA]
    assert messages_include_terminal_choice([issued])
    assert not messages_include_terminal_choice([issued.model_copy(update={"name": "inventory_list"})])
    assert not messages_include_terminal_choice([issued.model_copy(update={"status": "error"})])
    assert not messages_include_terminal_choice([AIMessage(content="两点提示\n1. 核对环境\n2. 取得授权")])
    no_session = await tool.ainvoke(call, config={"configurable": {OWNED_EVENT_QUEUE_KEY: queue}})
    assert not messages_include_terminal_choice([no_session])
    assert queue.empty()


@pytest.mark.asyncio
@pytest.mark.parametrize("extra", [{"unattended": True}, {"reply_channel": "WECOM_BOT"}])
async def test_direct_tool_does_not_issue_question_on_one_way_channel(extra):
    from apps.opspilot.metis.llm.chain.approval_tools import ApprovalToolsMixin

    tool = ApprovalToolsMixin()._build_choice_tool()
    queue = asyncio.Queue()
    config = {"configurable": {"thread_id": "one-way", OWNED_EVENT_QUEUE_KEY: queue, "graph_request": SimpleNamespace(extra_config=extra)}}
    call = {"id": "blocked", "name": tool.name, "type": "tool_call", "args": {"question": "是否继续？", "question_type": "confirm"}}
    result = await tool.ainvoke(call, config=config)

    assert not messages_include_terminal_choice([result])
    assert consume_pending_question("thread:one-way") is None
    assert queue.empty()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "args",
    [
        {"question": "", "question_type": "confirm"},
        {"question": "选哪一个？", "question_type": "single_select", "options": []},
        {"question": "选哪些？", "question_type": "multi_select", "options": ["a", "a"]},
    ],
)
async def test_unanswerable_model_and_direct_choice_requests_do_not_issue_cards(args):
    from apps.opspilot.metis.llm.chain.approval_tools import ApprovalToolsMixin

    tool = ApprovalToolsMixin()._build_choice_tool()
    queue = asyncio.Queue()
    runtime = _Runtime({"thread_id": "invalid", OWNED_EVENT_QUEUE_KEY: queue})
    call = {"id": "invalid", "name": tool.name, "type": "tool_call", "args": args}
    state = {"messages": [AIMessage(content="", tool_calls=[call])]}
    assert TerminalUserChoiceMiddleware().after_model(state, runtime) is None

    result = await tool.ainvoke(call, config=runtime.config)
    assert not messages_include_terminal_choice([*state["messages"], result])
    assert consume_pending_question("thread:invalid") is None
    assert queue.empty()


def test_missing_session_and_failed_save_never_emit_an_unresumable_question(monkeypatch):
    middleware = TerminalUserChoiceMiddleware()
    queue = asyncio.Queue()
    call = {"id": "ask", "name": "request_user_choice", "args": {"question": "继续吗？", "question_type": "confirm"}}
    state = {"messages": [AIMessage(content="", tool_calls=[call])]}
    outcome = middleware.after_model(state, _Runtime({OWNED_EVENT_QUEUE_KEY: queue}))
    assert "未发出提问" in outcome["messages"][-1].content
    assert not messages_include_terminal_choice(outcome["messages"])
    assert queue.empty()

    def fail_save(*args):
        raise ConnectionError("cache unavailable")

    monkeypatch.setattr("apps.opspilot.metis.llm.middleware.terminal_user_choice.save_pending_question", fail_save)
    with pytest.raises(ConnectionError, match="cache unavailable"):
        middleware.after_model(state, _Runtime({"thread_id": "failed-save", OWNED_EVENT_QUEUE_KEY: queue}))
    assert queue.empty()


def test_choice_after_query_does_not_stop_when_later_steps_remain():
    middleware = TerminalUserChoiceMiddleware()
    state = {
        "messages": [
            ToolMessage(
                content='{"success": true, "data": {"items": [{"name": "web-1"}]}}',
                name="openapi_http",
                tool_call_id="query-1",
                status="success",
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "call-choice",
                        "name": "request_user_choice",
                        "args": {"question": "具体服务名和主机 IP 是什么？", "question_type": "text"},
                    }
                ],
            ),
        ]
    }
    queue = asyncio.Queue()
    result = middleware.after_model(
        state,
        _Runtime(
            {
                "execution_id": "exec-1",
                "node_id": "skill_test",
                "thread_id": "thread-followup",
                "_planned_followup_steps": True,
                OWNED_EVENT_QUEUE_KEY: queue,
            }
        ),
    )

    assert result is None or result.get("jump_to") != "end"
    assert queue.empty()
    assert consume_pending_question("thread:thread-followup") is None


def test_guard_rejection_does_not_end_run():
    middleware = TerminalUserChoiceMiddleware()
    state = {
        "messages": [
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "call-choice",
                        "name": "request_user_choice",
                        "args": {"question": "选集群", "question_type": "single_select", "options": ["fake"]},
                    }
                ],
            )
        ]
    }
    assert middleware.after_model(state, _Runtime({})) is None


@pytest.mark.parametrize("extra", [{"unattended": True}, {"reply_channel": "WECOM_BOT"}])
def test_one_way_choice_does_not_create_pending_question(extra):
    middleware = TerminalUserChoiceMiddleware()
    state = {
        "messages": [
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "choice",
                        "name": "request_user_choice",
                        "args": {"question": "选哪个", "question_type": "single_select", "options": ["a", "b"]},
                    }
                ],
            )
        ]
    }
    runtime = _Runtime({"thread_id": "unattended", "graph_request": SimpleNamespace(extra_config=extra)})
    assert middleware.after_model(state, runtime) is None
    assert consume_pending_question("thread:unattended") is None


def test_choice_tool_description_mentions_turn_end():
    from apps.opspilot.metis.llm.chain.approval_tools import ApprovalToolsMixin

    tool = ApprovalToolsMixin._build_choice_tool(SimpleNamespace())
    assert "本轮对话结束" in tool.description


def test_only_the_answered_question_is_suppressed_and_new_missing_input_can_be_requested():
    from apps.opspilot.metis.llm.common.tool_failure import step_has_unasked_missing_params
    from apps.opspilot.services.chat_service import _attach_pending_question
    from apps.opspilot.utils.pending_question import peek_pending_question

    def ask(question, options, extra):
        call = {"id": "ask", "name": "request_user_choice", "args": {"question": question, "question_type": "single_select", "options": options}}
        state = {"messages": [AIMessage(content="", tool_calls=[call])]}
        runtime = _Runtime({"thread_id": "parameters", "graph_request": SimpleNamespace(extra_config=extra)})
        return TerminalUserChoiceMiddleware().after_model(state, runtime)

    instances = ["数据库", "应用"]
    initial = ask("请选择实例", instances, {})
    card = peek_pending_question("thread:parameters")
    assert initial["jump_to"] == "end"
    chat = {}
    _attach_pending_question(chat, {"thread_id": "parameters", "choice_id": card["choice_id"], "choice_option": "数据库"})
    extra = chat["extra_config"]
    assert ask("请选择实例", instances, extra) is None
    assert peek_pending_question("thread:parameters") is None

    missing = ToolMessage(content="metric is required", tool_call_id="m", name="query")
    assert step_has_unasked_missing_params([missing])
    followup = ask("请选择指标", ["吞吐量", "延迟"], extra)
    assert followup["jump_to"] == "end"
    assert peek_pending_question("thread:parameters")["question"] == "请选择指标"
    assert not step_has_unasked_missing_params([missing, *followup["messages"]])

    free_reply = {"user_message": "先解释一下区别"}
    _attach_pending_question(free_reply, {"thread_id": "parameters"})
    assert not free_reply["extra_config"].get("selected_choice")
    clarification = ask("请选择指标", ["吞吐量", "延迟"], free_reply["extra_config"])
    assert clarification["jump_to"] == "end"


def test_pending_node_skips_intent_and_missing_node_falls_through():
    from apps.opspilot.utils.chat_flow_utils.engine.engine import ChatFlowEngine

    engine = ChatFlowEngine.__new__(ChatFlowEngine)
    nodes = {
        "agent-b": {"id": "agent-b", "type": "agents"},
        "intent": {"id": "intent", "type": "intent_classification"},
    }
    engine._get_node_by_id = lambda node_id: nodes.get(node_id)
    engine._find_target_agent_node = lambda *args, **kwargs: (None, [nodes["intent"]])
    engine.set_start_node_variable = lambda data, start: {**data, "mapped": True}
    called = {"prereq": False}

    def _prereq(nodes_before, data):
        called["prereq"] = True
        return {**data, "intent_result": "other"}

    engine._execute_prerequisite_nodes = _prereq
    engine._find_agent_by_intent = lambda *args, **kwargs: {"id": "agent-a", "type": "agents"}

    target, mapped, error = ChatFlowEngine._resolve_sse_target_agent(
        engine,
        {"pending_question": {"node_id": "agent-b", "kind": "user_choice"}},
        {"id": "start", "type": "embedded_chat"},
        None,
        False,
        False,
    )
    assert error is None
    assert target["id"] == "agent-b"
    assert mapped["mapped"] is True
    assert called["prereq"] is False

    fallback, _, fallback_error = ChatFlowEngine._resolve_sse_target_agent(
        engine,
        {"pending_question": {"node_id": "deleted-node"}},
        {"id": "start", "type": "embedded_chat"},
        None,
        False,
        False,
    )
    assert fallback_error is None
    assert fallback["id"] == "agent-a"
    assert called["prereq"] is True


def test_unrelated_k8s_reply_is_not_a_repair_mode():
    from apps.opspilot.metis.llm.chain.node import ToolsNodes

    assert ToolsNodes._match_repair_group_reply("今天天气怎么样") is None
    assert ToolsNodes._match_repair_group_reply("按空间聚合") == "scope"


@pytest.mark.django_db
@pytest.mark.asyncio
async def test_limit_continue_ends_turn_without_same_run_grant():
    from apps.opspilot.metis.llm.middleware.planned_execution_limits import ask_limit_continue

    queue = asyncio.Queue()
    text, _tool_message = await ask_limit_continue(
        kind="model_calls",
        step_objective="查磁盘",
        config={
            "configurable": {
                "execution_id": "exec-limit",
                "node_id": "agent-b",
                "thread_id": "limit-thread",
                OWNED_EVENT_QUEUE_KEY: queue,
            }
        },
        messages=[],
        summary="磁盘已到 80%",
    )
    assert "1. 继续" in text
    assert "磁盘已到 80%" in text
    event = queue.get_nowait()
    assert event["name"] == "user_choice_request"
    assert event["data"]["options"]
    pending = consume_pending_question("thread:limit-thread")
    assert pending["kind"] == "limit_continue"
    assert pending["node_id"] == "agent-b"


def test_job_confirmation_ends_turn_with_original_script_and_current_card(monkeypatch):
    events = []
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.middleware.terminal_user_choice.emit_choice_request",
        lambda config, payload: events.append(payload),
    )
    proposal = {"id": "proposal-A", "question": "在测试目标上执行只读脚本 echo ok？", "options": ["确认执行", "取消"]}
    tool_call = {"id": "job-call", "name": "job_mgmt_run_custom", "args": {"script_content": "echo ok"}}
    result = ToolMessage(content="待确认", name="job_mgmt_run_custom", tool_call_id="job-call", artifact={"job_confirmation": proposal})
    state = {"messages": [AIMessage(content="", tool_calls=[tool_call]), result]}
    owner = {"username": "tester", "domain": "test", "team_id": 1}
    runtime = _Runtime({"thread_id": "job-card", "caller_identity": {**owner, "include_children": True}})
    answer = TerminalUserChoiceMiddleware().before_model(state, runtime)
    assert answer["jump_to"] == "end"
    assert events[0]["title"] == proposal["question"]
    assert [option["label"] for option in events[0]["options"]] == proposal["options"]
    stored = consume_pending_question("thread:job-card")
    assert stored["job_confirmation"] == {"id": "proposal-A", "choice_id": events[0]["choice_id"], "owner": owner}
    assert answer["messages"][-1].response_metadata[TERMINAL_CHOICE_METADATA] == stored["choice_id"]
    assert "1. 确认执行" in answer["messages"][-1].content == stored["question_text"]
    assert len(stored["evidence_messages"]) == 2

    # 历史提案、其他工具和之后的新用户消息都不能开出确认卡。
    assert TerminalUserChoiceMiddleware().before_model({"messages": [result, HumanMessage(content="一")]}, runtime) is None
    other = result.model_copy(update={"name": "unrelated_tool"})
    assert TerminalUserChoiceMiddleware().before_model({"messages": [other]}, runtime) is None
    assert TerminalUserChoiceMiddleware().before_model({"messages": [result, other]}, runtime)["jump_to"] == "end"


_JOB_OWNER = {"username": "tester", "domain": "test", "team_id": 1}
_JOB_TARGET = {"source": "node_mgmt", "id": "default-container", "name": "默认容器节点", "ip": "172.19.0.13"}


def _ask_about_job_target(question, question_type, options, *, selected=None, targets=None, user_requests=()):
    call = {"id": "ask", "name": "request_user_choice", "args": {"question": question, "question_type": question_type, "options": options}}
    listing = ToolMessage(
        content=json.dumps({"result": True, "data": {"items": [_JOB_TARGET] if targets is None else targets}}),
        name="job_mgmt_list_targets",
        tool_call_id="inventory",
        artifact={"produced_resource": True},
    )
    runtime = _Runtime(
        {
            "thread_id": "job-target-picker",
            "caller_identity": _JOB_OWNER,
            "_selected_job_target": selected,
            "user_requests": user_requests,
        }
    )
    state = {"messages": [listing, AIMessage(content="", tool_calls=[call])]}
    return TerminalUserChoiceMiddleware().after_model(state, runtime)


def test_model_target_picker_binds_the_authorized_id_on_the_first_click():
    from apps.opspilot.services.chat_service import _attach_pending_question
    from apps.opspilot.utils.pending_question import peek_pending_question

    answer = _ask_about_job_target(
        "这次作业在默认容器节点（node_mgmt:default-container）执行吗？",
        "single_select",
        ["默认容器节点（172.19.0.13，Linux，容器类型）", "取消本次任务，暂不执行"],
    )
    pending = peek_pending_question("thread:job-target-picker")
    choice = pending["options"][0]
    assert answer["jump_to"] == "end"
    assert choice["label"] == "默认容器节点（172.19.0.13）"
    assert "node_mgmt:" not in answer["messages"][-1].content
    assert pending["options"][-1]["label"] == "取消"
    assert pending["job_target_choice"]["options"][choice["key"]] == _JOB_TARGET

    request = {"extra_config": {"caller_identity": _JOB_OWNER}}
    _attach_pending_question(request, {"thread_id": "job-target-picker", "choice_id": pending["choice_id"], "choice_option": choice["key"]})
    resumed = request["extra_config"]["pending_question"]
    assert resumed["selected_job_target"] == {**_JOB_TARGET, "owner": _JOB_OWNER}
    assert "job_target_inventory" not in resumed


def test_job_target_picker_distinguishes_matching_display_names_and_ips():
    from apps.opspilot.metis.llm.middleware.terminal_user_choice import finalize_job_target_choice
    from apps.opspilot.services.chat_service import _attach_pending_question
    from apps.opspilot.utils.pending_question import peek_pending_question

    scope = {"thread_id": "job-target-picker", "caller_identity": _JOB_OWNER}
    targets = [_JOB_TARGET, {**_JOB_TARGET, "id": "another-container"}]
    finalize_job_target_choice(targets, [], {"configurable": scope})
    card = peek_pending_question("thread:job-target-picker")
    options = card["options"][:2]
    assert [option["label"] for option in options] == ["默认容器节点（172.19.0.13）（选项 1）", "默认容器节点（172.19.0.13）（选项 2）"]

    reply = {"extra_config": {"caller_identity": _JOB_OWNER}}
    _attach_pending_question(reply, {**scope, "user_message": options[1]["label"]})
    assert reply["extra_config"]["pending_question"]["selected_job_target"]["id"] == "another-container"


def test_model_target_picker_does_not_bind_conflicting_model_metadata():
    answer = _ask_about_job_target("这次作业在哪台主机执行？", "single_select", ["默认容器节点（192.0.2.55，Linux）", "取消（不执行）"])
    assert answer["jump_to"] == "end"
    pending = consume_pending_question("thread:job-target-picker")
    assert "job_target_choice" not in pending


def test_bound_target_blocks_a_reworded_host_picker_and_preserves_other_questions():
    selected = {**_JOB_TARGET, "owner": _JOB_OWNER}
    answer = _ask_about_job_target("请选择本次任务的执行主机。", "single_select", ["默认容器节点（172.19.0.13，Linux）", "取消（不执行）"], selected=selected)
    assert answer is None
    assert consume_pending_question("thread:job-target-picker") is None

    answer = _ask_about_job_target("要保存核验报告吗？", "confirm", ["是", "否"], selected=selected)
    pending = consume_pending_question("thread:job-target-picker")
    assert answer["jump_to"] == "end"
    assert [option["label"] for option in pending["options"]] == ["是", "否"]
    assert pending["selected_job_target"] == selected
    assert "job_target_choice" not in pending


def test_single_inventory_target_does_not_turn_an_unrelated_confirmation_into_a_target_picker():
    answer = _ask_about_job_target("要保存核验报告吗？", "confirm", ["是", "否"])
    pending = consume_pending_question("thread:job-target-picker")
    assert answer["jump_to"] == "end"
    assert [option["label"] for option in pending["options"]] == ["是", "否"]
    assert "job_target_choice" not in pending


_CONFIG_REPORT_REQUEST = "获取容器节点的系统配置并分析是否有需要优化的，并梳理成html报告"
_CONTAINER = {**_JOB_TARGET, "node_type": "container", "ip": "172.19.0.7"}
_WINDOWS = {"source": "node_mgmt", "id": "windows-1", "name": "Windows 主机", "ip": "10.10.27.30", "node_type": "host"}


def test_yes_no_card_binds_the_only_eligible_container_and_preserves_the_script_approval():
    from apps.opspilot.services.chat_service import _attach_pending_question
    from apps.opspilot.utils.pending_question import peek_pending_question

    answer = _ask_about_job_target(
        "可用目标中只有 1 个容器节点：默认容器节点（172.19.0.7，linux）。是否在该节点上采集系统配置并做优化分析？（另一台 10.10.27.30 是 Windows 主机，不是容器节点）",
        "single_select",
        ["是", "否"],
        targets=[_CONTAINER, _WINDOWS],
        user_requests=[_CONFIG_REPORT_REQUEST],
    )
    assert answer["jump_to"] == "end"
    pending = peek_pending_question("thread:job-target-picker")
    choice = pending["options"][0]
    assert choice["label"] == "是，使用 默认容器节点（172.19.0.7）"
    assert pending["job_target_choice"]["owner"] == _JOB_OWNER
    assert pending["job_target_choice"]["options"] == {choice["key"]: _CONTAINER}
    assert "job_confirmation" not in pending

    request = {"extra_config": {"caller_identity": _JOB_OWNER}}
    _attach_pending_question(request, {"thread_id": "job-target-picker", "choice_id": pending["choice_id"], "choice_option": choice["key"]})
    assert request["extra_config"]["pending_question"]["selected_job_target"] == {**_CONTAINER, "owner": _JOB_OWNER}


@pytest.mark.parametrize("kind", ["confirm", "single_select"])
@pytest.mark.parametrize("question", ["是否保存默认容器节点的核验报告？", "是否使用 HTML 格式导出默认容器节点的报告？"])
def test_report_preference_mentioning_the_container_remains_a_plain_question(kind, question):
    answer = _ask_about_job_target(
        question,
        kind,
        ["是", "否"],
        targets=[_CONTAINER, _WINDOWS],
        user_requests=[_CONFIG_REPORT_REQUEST],
    )
    assert answer["jump_to"] == "end"
    pending = consume_pending_question("thread:job-target-picker")
    assert "job_target_choice" not in pending
    assert pending["job_target_inventory"]["targets"] == [_CONTAINER]


def test_typed_job_scope_rejects_a_model_card_redirecting_to_a_different_type():
    result = _ask_about_job_target(
        "是否在 Windows 主机（10.10.27.30）上采集系统配置？",
        "single_select",
        ["是", "否"],
        targets=[_CONTAINER, _WINDOWS],
        user_requests=[_CONFIG_REPORT_REQUEST],
    )
    assert result is None
    assert consume_pending_question("thread:job-target-picker") is None


def test_tool_picker_filters_stored_job_inventory_by_the_original_task_type():
    from apps.opspilot.metis.llm.middleware.terminal_user_choice import finalize_tool_question

    config = {
        "configurable": {
            "thread_id": "job-target-picker",
            "caller_identity": _JOB_OWNER,
            "user_requests": [_CONFIG_REPORT_REQUEST, "继续"],
            "_unselected_job_targets": [_CONTAINER, _WINDOWS],
        }
    }
    result = ToolMessage(
        content="请选择目标",
        name="job_mgmt_run_custom",
        tool_call_id="pick-target",
        artifact={
            "job_target_options": [_WINDOWS, _CONTAINER],
            "user_input_request": {"question": "请选择执行目标。", "options": ["Windows 主机", "默认容器节点", "取消"]},
        },
    )
    answer = finalize_tool_question(messages=[result], config=config)
    pending = consume_pending_question("thread:job-target-picker")
    assert "Windows 主机" not in answer.content
    assert list(pending["job_target_choice"]["options"].values()) == [_CONTAINER]


@pytest.mark.asyncio
async def test_agent_emits_job_card_even_when_model_never_calls_choice():
    from langchain.agents import create_agent
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.tools import tool

    class Model(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    @tool("job_mgmt_run_custom", response_format="content_and_artifact")
    def propose(script_content: str):
        """Prepare a test proposal without executing a script."""
        return "待确认", {"job_confirmation": {"id": "job-A", "question": "在测试目标上运行 echo ok？", "options": ["确认执行", "取消"]}}

    model = Model(
        responses=[
            AIMessage(content="", tool_calls=[{"id": "job-call", "name": propose.name, "args": {"script_content": "echo ok"}}]),
            AIMessage(content="没有生成选择卡"),
        ]
    )
    agent = create_agent(model, tools=[propose], middleware=[TerminalUserChoiceMiddleware()])
    response = await agent.ainvoke(
        {"messages": [HumanMessage(content="检查测试目标")]},
        config={"configurable": {"thread_id": "job-real-loop"}},
    )
    pending = consume_pending_question("thread:job-real-loop")
    assert pending["job_confirmation"]["id"] == "job-A"
    assert response["messages"][-1].content == pending["question_text"]
    assert [m.name for m in response["messages"] if isinstance(m, ToolMessage)] == [propose.name]


def test_delayed_card_answer_never_consumes_replacement():
    from apps.opspilot.utils.pending_question import consume_pending_question, peek_pending_question, save_pending_question

    key = "thread:job-reissued"
    first = save_pending_question(key, {"kind": "user_choice", "job_confirmation": {"id": "first"}})
    next_card = save_pending_question(key, {"kind": "user_choice", "job_confirmation": {"id": "second"}})
    assert consume_pending_question(key, expected=first) is None
    assert peek_pending_question(key) == next_card
    assert consume_pending_question(key, expected=next_card) == next_card
    assert consume_pending_question(key, expected=next_card) is None
    assert peek_pending_question(key) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("options", [["指标 A", "指标 B"], []])
async def test_tool_declared_question_ends_agent_and_preserves_original_evidence(options):
    from langchain.agents import create_agent
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.tools import tool

    class Model(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    @tool(response_format="content_and_artifact")
    def select_metric():
        """取得指标选项，或请用户输入指标名称。"""
        return "工具结果", {"user_input_request": {"question": "请指定指标", "options": options}}

    model = Model(
        responses=[
            AIMessage(content="", tool_calls=[{"id": "query", "name": select_metric.name, "args": {}}]),
            AIMessage(content="改为其他选择"),
        ]
    )
    queue = asyncio.Queue()
    agent = create_agent(model, tools=[select_metric], middleware=[TerminalUserChoiceMiddleware()])
    response = await agent.ainvoke(
        {"messages": [HumanMessage(content="看一下指标")]},
        config={"configurable": {"thread_id": "input", OWNED_EVENT_QUEUE_KEY: queue}},
    )
    pending = consume_pending_question("thread:input")
    assert pending is not None
    assert pending["tool_input_call_id"] == "query"
    payload = queue.get_nowait()["data"]
    assert payload["title"] == "请指定指标"
    assert [option["label"] for option in payload["options"]] == options
    assert payload["display_hint"] == ("auto" if options else "text")
    assert queue.empty()
    assert response["messages"][-1].content == pending["question_text"]
    assert messages_include_terminal_choice(response["messages"][-1:])
    evidence = deserialize_evidence(pending["evidence_messages"])
    assert not messages_include_terminal_choice(evidence)
    for messages in (response["messages"], evidence):
        results = [(m.name, m.tool_call_id) for m in messages if isinstance(m, ToolMessage)]
        assert results == [("select_metric", "query")]


def test_tool_declared_question_only_applies_to_interactive_current_batch():
    request = {"question": "请选指标", "options": ["a", "b"]}
    result = ToolMessage(content="候选", name="metrics", tool_call_id="metrics-call", artifact={"user_input_request": request})
    raw = ToolMessage(content='{"user_input_request":{"question":"确认？","options":["是","否"]}}', name="read", tool_call_id="raw-call")
    runtime = _Runtime({"thread_id": "current"})
    middleware = TerminalUserChoiceMiddleware()
    assert middleware.before_model({"messages": [result]}, _Runtime({"graph_request": SimpleNamespace(extra_config={"unattended": True})})) is None
    assert middleware.before_model({"messages": [result, HumanMessage(content="a"), raw]}, runtime) is None
    assert middleware.before_model({"messages": [raw.model_copy(update={"artifact": {"choices": ["a", "b"]}})]}, runtime) is None
    assert consume_pending_question("thread:current") is None
    proposal = {"id": "review", "question": "执行已审阅的脚本？", "options": ["确认执行", "取消"]}
    approval = ToolMessage(content="待确认", name="job_mgmt_run_custom", tool_call_id="job-call", artifact={"job_confirmation": proposal})
    outcome = middleware.before_model({"messages": [approval, result]}, runtime)
    assert outcome["messages"][-1].content.startswith(proposal["question"])
    pending = consume_pending_question("thread:current")
    assert pending["job_confirmation"]["id"] == "review"
    assert "tool_input_call_id" not in pending
