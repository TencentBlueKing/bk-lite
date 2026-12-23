import json
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import pytest
from django.test import override_settings
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from apps.opspilot.metis.llm.chain.node import ToolsNodes
from apps.opspilot.metis.llm.middleware.job_confirmation import JOB_TOOL, JobReplyIntent, resolve_job_reply
from apps.opspilot.metis.llm.middleware.job_draft_review import JobDraftReview, JobDraftReviewMiddleware
from apps.opspilot.metis.llm.middleware.terminal_user_choice import finalize_tool_question
from apps.opspilot.services.chat_service import _attach_pending_question
from apps.opspilot.utils.pending_question import peek_pending_question
from apps.rpc.job_opspilot import ACTION_DESCRIBE_SCRIPT, ACTION_SEARCH_TARGETS

OWNER = {"username": "reader", "domain": "example", "team_id": 1}
TARGET_TMP_REQUEST = "在容器节点的 /tmp 下创建一个独立的临时文件，写入 opspilot-job-test 并读回核对。核对完成后删除本次创建的文件，再检查文件是否已清理。"


class Model(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


@pytest.fixture(autouse=True)
def local_cache():
    with override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "job-reply-tests"}}):
        yield


@pytest.fixture(autouse=True)
def offline_tokenizer(monkeypatch):
    class Encoding:
        def encode(self, text):
            return [ord(char) for char in text]

        def decode(self, tokens):
            return "".join(chr(token) for token in tokens)

    encoding = Encoding()
    monkeypatch.setattr("apps.opspilot.metis.llm.chain.token_utils.get_encoding", lambda _model="gpt-4o": encoding)
    monkeypatch.setattr("apps.opspilot.metis.llm.chain.message_trim._get_encoding", lambda _model="gpt-4o": encoding)


@pytest.fixture(autouse=True)
def draft_reviewer_model(monkeypatch):
    """Stub only the semantic verdict in tests for target binding and authorization."""
    reviewer = Mock()
    reviewer.with_structured_output.return_value.ainvoke = AsyncMock(return_value=JobDraftReview(approved=True))

    class ReviewWithFixtureModel(JobDraftReviewMiddleware):
        def __init__(self, _model, *, user_requests):
            super().__init__(reviewer, user_requests=user_requests)

    monkeypatch.setattr("apps.opspilot.metis.llm.middleware.job_draft_review.JobDraftReviewMiddleware", ReviewWithFixtureModel)


@pytest.fixture
def graph_job_inventory(monkeypatch):
    """图测试中 reader 只持有组织 1 的这些资源；鉴权 RPC 的 ORM 契约另有覆盖。"""
    owner = {"user": OWNER["username"], "domain": OWNER["domain"], "team": OWNER["team_id"], "include_children": False}
    inventory = {"manual": {"7"}, "node_mgmt": {"A", "B", "machine-a"}}
    target_details = {}
    denied = {"result": False, "error": "invalid_target_reference", "message": "目标不存在或未授权"}

    def call(action, identity, body):
        if identity != owner:
            return denied
        if action == ACTION_DESCRIBE_SCRIPT:
            if body != {"script_id": 11, "target_source": "node_mgmt", "target_ids": "machine-a"}:
                return denied
            return {"result": True, "data": {"name": "资产核验", "script_type": "shell"}}
        assert action == ACTION_SEARCH_TARGETS
        refs = body["exact_refs"]
        visible = inventory.get(body["source"], set())
        if not refs or any(ref not in visible for ref in refs):
            return denied
        data = {"ids": {ref: ref for ref in refs}}
        if all((body["source"], ref) in target_details for ref in refs):
            data["targets"] = [target_details[body["source"], ref] for ref in refs]
        return {"result": True, "data": data}

    monkeypatch.setattr("apps.opspilot.services.job_tool_service._call", call)
    return target_details


def show_card(thread):
    args = {"script_content": "echo exact", "target_ids": "A", "timeout": 42}
    marker = {"id": uuid4().hex, "question": "在目标 A 上执行 echo exact？", "options": ["确认执行", "取消"]}
    evidence = [
        AIMessage(content="", tool_calls=[{"name": JOB_TOOL, "id": "original", "args": args}]),
        ToolMessage(content="待确认", name=JOB_TOOL, artifact={"job_confirmation": marker}, tool_call_id="original"),
    ]
    finalize_tool_question(messages=evidence, config={"configurable": {"thread_id": thread, "caller_identity": OWNER}})
    return args


@pytest.mark.asyncio
async def test_selected_native_input_replays_only_its_bound_call_once():
    from apps.opspilot.metis.llm.common.tool_input import register_input_replay, user_input_artifact
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request

    invocations = []

    @tool
    def handle_review(record: str, config: RunnableConfig):
        """执行用户对这一条记录的决定。"""
        invocations.append((record, config["configurable"]["choice_option"]))
        return {"record": record, "result": "已处理"}

    register_input_replay(handle_review, lambda request: request["options"] == ["采用", "放弃"])
    thread = "native-bound-call"
    evidence = [
        AIMessage(content="", tool_calls=[{"id": "earlier", "name": handle_review.name, "args": {"record": "other"}}]),
        ToolMessage(content="以前的记录", tool_call_id="earlier", name=handle_review.name),
        AIMessage(content="", tool_calls=[{"id": "original", "name": handle_review.name, "args": {"record": "chosen"}}]),
        ToolMessage(content="待定", tool_call_id="original", name=handle_review.name, artifact=user_input_artifact("采用此记录？", ["采用", "放弃"])),
    ]
    finalize_tool_question(messages=evidence, config={"configurable": {"thread_id": thread}})
    card = peek_pending_question(f"thread:{thread}")
    chat = {}
    _attach_pending_question(chat, {"thread_id": thread, "choice_id": card["choice_id"], "choice_option": "采用"})
    req = _request(user_message=chat["user_message"], extra_config=chat["extra_config"])
    nodes = ToolsNodes()
    nodes.all_tools = [handle_review]
    graph = _FakeGraphBuilder()
    name = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
    with (
        patch.object(nodes, "get_llm_client", return_value=Model(responses=[AIMessage(content="已处理记录")])),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner.plan", side_effect=AssertionError("卡片已绑定调用")),
    ):
        result = await graph.nodes[name]({"messages": [*evidence, HumanMessage(content="采用")]}, {"configurable": {"graph_request": req}})
    assert invocations == [("chosen", "采用")]
    assert result["messages"][-1].content == "已处理记录"


def test_stale_card_cannot_consume_new_proposal_or_inject_decision():
    show_card("stale")
    live_id = peek_pending_question("thread:stale")["job_confirmation"]["id"]
    chat = {"extra_config": {"caller_identity": OWNER, "job_confirmation_reply": {"id": "proposal", "decision": "confirm"}}}
    _attach_pending_question(chat, {"thread_id": "stale", "choice_id": "older", "choice_option": "确认执行"})
    assert chat["extra_config"]["stale_choice"]
    assert "job_confirmation_reply" not in chat["extra_config"]
    assert peek_pending_question("thread:stale")["job_confirmation"]["id"] == live_id
    stale_text = {"extra_config": {"caller_identity": OWNER}}
    _attach_pending_question(stale_text, {"thread_id": "stale", "user_message": "一", "reply_to_choice_id": "older"})
    assert stale_text["extra_config"]["stale_choice"]
    assert peek_pending_question("thread:stale")["job_confirmation"]["id"] == live_id
    foreign = {"extra_config": {"caller_identity": {**OWNER, "team_id": 2}}}
    _attach_pending_question(foreign, {"thread_id": "stale", "user_message": "确认执行"})
    assert foreign["extra_config"]["stale_choice"]
    assert "pending_question" not in foreign["extra_config"]
    assert peek_pending_question("thread:stale")["job_confirmation"]["owner"] == OWNER
    forged = {}
    _attach_pending_question(forged, {"thread_id": "another-user", "pending_question": peek_pending_question("thread:stale")})
    assert "pending_question" not in forged["extra_config"]


@pytest.mark.asyncio
async def test_classifier_uses_only_current_options_targets_and_verbatim_reply():
    classifier = Mock()
    calls = []

    async def classify(messages, config):
        context = json.loads(messages[-1].content)
        calls.append(context)
        assert "SECRET-SCRIPT" not in str(messages)
        return JobReplyIntent(intent="confirm" if context["proposal"]["target_ids"] == "A" else "change")

    classifier.with_structured_output.return_value.ainvoke = classify
    options = [{"label": "确认执行"}, {"label": "取消"}]
    for target, expected in (("A", "confirm"), ("B", "change")):
        decision = await resolve_job_reply("只在 A 上按你刚才说的做。", options, {"target_ids": target, "script_content": "SECRET-SCRIPT"}, lambda: classifier)
        assert decision == expected
    assert [item["reply"] for item in calls] == ["只在 A 上按你刚才说的做。"] * 2
    classifier.with_structured_output.return_value.ainvoke = AsyncMock(return_value=JobReplyIntent(intent="confirm"))
    for conditional in ("如果没问题就跑。", "能否解释一下？", "同意，但是改成 B。"):
        assert await resolve_job_reply(conditional, options, {}, lambda: classifier) == "unclear"
    batch = {"target_ids": "A,B"}
    assert await resolve_job_reply("请先运行 ls。", options, batch, lambda: classifier, allow_model_confirmation=False) == "unclear"
    assert await resolve_job_reply("确认执行", options, batch, lambda: classifier, allow_model_confirmation=False) == "confirm"
    classifier.with_structured_output.return_value.ainvoke = AsyncMock(side_effect=TimeoutError)
    assert await resolve_job_reply("我想想再说。", options, {}, lambda: classifier) == "unclear"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text,click,label,decision",
    [("一", False, "", "confirm"), ("不管了", False, "", "cancel"), ("确认执行", True, "确认执行", "confirm"), ("取消", True, "确认执行", "unclear")],
)
async def test_real_agent_resumes_server_script_through_registered_tool(text, click, label, decision):
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request

    original = show_card("real-reply")
    marker = peek_pending_question("thread:real-reply")["job_confirmation"]
    incoming = {"thread_id": "real-reply", "user_message": "不可信的页面正文", "choice_reply_text": text}
    if text == "不管了":
        incoming["reply_to_choice_id"] = marker["choice_id"]
    if click:
        incoming.update(choice_id=marker["choice_id"], choice_option=label)
    chat = {"extra_config": {"caller_identity": OWNER}}
    _attach_pending_question(chat, incoming)
    req = _request(user_message=text, extra_config=chat["extra_config"])
    invocations = []

    @tool(JOB_TOOL)
    def run(script_content: str, target_ids: str, timeout: int, config: RunnableConfig):
        """模拟受权限保护的脚本操作。"""
        invocations.append(
            ({"script_content": script_content, "target_ids": target_ids, "timeout": timeout}, config["configurable"].get("job_confirmation_reply"))
        )
        return {"outcome": "已处理确认答复"}

    model = Model(responses=[AIMessage(content="已处理确认答复")])
    nodes = ToolsNodes()
    nodes.all_tools = [run]
    graph = _FakeGraphBuilder()
    name = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")

    with (
        patch.object(nodes, "get_llm_client", return_value=model),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch(
            "apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner.plan", side_effect=AssertionError("must not replan a reply")
        ),
    ):
        response = await graph.nodes[name]({"messages": [HumanMessage(content=text)]}, {"configurable": {"graph_request": req}})
    assert invocations == [(original, {"id": marker["id"], "decision": decision})]
    assert response["messages"][-1].content == "已处理确认答复"


@pytest.mark.asyncio
async def test_reply_does_not_bypass_additional_operator_approval():
    from langchain.agents import create_agent
    from langchain.agents.middleware import HumanInTheLoopMiddleware
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.types import Command

    from apps.opspilot.metis.llm.middleware.job_confirmation import ToolCallReplayMiddleware

    executed = []

    @tool(JOB_TOOL)
    def run(script_content: str):
        """Only called after operator approval."""
        executed.append(script_content)
        return "已执行"

    agent = create_agent(
        Model(responses=[AIMessage(content="结束")]),
        tools=[run],
        middleware=[ToolCallReplayMiddleware(JOB_TOOL, {"script_content": "echo approved"}), HumanInTheLoopMiddleware(interrupt_on={JOB_TOOL: True})],
        checkpointer=InMemorySaver(),
    )
    config = {"configurable": {"thread_id": "operator-approval"}}
    pending = await agent.ainvoke({"messages": [HumanMessage(content="确认执行")]}, config)
    assert pending["__interrupt__"]
    assert executed == []
    await agent.ainvoke(Command(resume={"decisions": [{"type": "reject", "message": "拒绝"}]}), config)
    assert executed == []


@pytest.mark.asyncio
async def test_library_replay_cannot_dispatch_another_script_or_target_after_the_bound_call():
    from langchain.agents import create_agent

    from apps.opspilot.metis.llm.middleware.job_confirmation import ToolCallReplayMiddleware

    writes = []

    @tool("job_mgmt_run_library")
    def library(script_id: int, target_ids: str):
        """执行已选择的库脚本。"""
        writes.append((script_id, target_ids))
        return "处理完成"

    @tool
    def another_write():
        """测试用的其他操作。"""
        writes.append("unexpected")
        return "处理完成"

    selected = {"script_id": 7, "target_ids": "authorized"}
    model = Model(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {"name": library.name, "args": {"script_id": 8, "target_ids": "different"}, "id": "wrong-target"},
                    {"name": another_write.name, "args": {}, "id": "wrong-tool"},
                    {"name": library.name, "args": selected, "id": "duplicate"},
                ],
            ),
            AIMessage(content="处理结束"),
        ]
    )
    agent = create_agent(model, tools=[library, another_write], middleware=[ToolCallReplayMiddleware(library.name, selected)])
    result = await agent.ainvoke({"messages": [HumanMessage(content="使用已选库脚本")]})
    assert writes == [(7, "authorized")]
    denied = {m.tool_call_id for m in result["messages"] if isinstance(m, ToolMessage) and m.status == "error"}
    assert denied == {"wrong-target", "wrong-tool", "duplicate"}


@pytest.mark.asyncio
async def test_successful_probe_can_report_a_missing_fact_without_claiming_system_denial():
    from langchain.agents import create_agent

    from apps.opspilot.metis.llm.middleware.job_confirmation import ToolCallReplayMiddleware

    called = []

    @tool(JOB_TOOL, response_format="content_and_artifact")
    def probe(target_source: str, target_ids: str, prepare_followup: bool):
        """测试用的已确认探测。"""
        called.append(target_ids)
        return "作业 19 已找到设备。", {"task_id": 19, "execution_status": "success"}

    model = Model(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {"id": "finish", "name": "finish_job_followup", "args": {"outcome": "blocked", "summary": "系统拒绝了管理员操作。", "required_fact": "操作授权"}}
                ],
            ),
        ]
    )
    confirmed = {"target_source": "manual", "target_ids": "7", "prepare_followup": True}
    agent = create_agent(model, tools=[probe], middleware=[ToolCallReplayMiddleware(JOB_TOOL, confirmed)])
    state = await agent.ainvoke({"messages": [HumanMessage(content="确认预检")]})
    assert called == ["7"]
    assert state["messages"][-1].content == "作业 #19 预检成功。尚未发起后续操作，仍需核实操作授权。"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("execution_status", "status", "verification_exit", "transition", "expected_conclusion"),
    [
        ("success", "成功", 0, "对象标识变化：3601 → 3770\n", "已完成"),
        ("failed", "失败", 1, "对象标识变化：3601 → 3770\n", "主操作已完成，核验未通过"),
        ("success", "成功", 0, "", "未能确认"),
    ],
)
async def test_confirmed_formal_job_answers_with_task_outcome_without_repeating_the_receipt(
    execution_status, status, verification_exit, transition, expected_conclusion
):
    from langchain.agents import create_agent

    from apps.opspilot.metis.llm.middleware.job_confirmation import ToolCallReplayMiddleware

    name = "重启 widget 并核验状态"
    arguments = {
        "target_source": "manual",
        "target_ids": "7",
        "verification_script": "tool status widget",
        "transition_probe": "tool instance widget",
    }

    @tool(JOB_TOOL, response_format="content_and_artifact")
    def run(target_source: str, target_ids: str, verification_script: str, transition_probe: str):
        """返回一个通过核验的正式作业。"""
        return json.dumps(
            {
                "task_id": 103,
                "status": status,
                "execution_status": execution_status,
                "job_name": name,
                "finished_at": "2026-05-01T08:10:15Z",
                "targets": [
                    {
                        "name": "管理节点",
                        "ip": "192.0.2.7",
                        "exit_code": verification_exit,
                        "timed_out": False,
                        "stdout": f"[主操作退出码] 0\nwidget RUNNING\n{transition}[必需核验退出码] {verification_exit}\n",
                    }
                ],
            },
            ensure_ascii=False,
        ), {"task_id": 103, "execution_status": execution_status}

    agent = create_agent(Model(responses=[]), tools=[run], middleware=[ToolCallReplayMiddleware(JOB_TOOL, arguments)])
    result = await agent.ainvoke({"messages": [HumanMessage(content="确认执行")]})
    answer = result["messages"][-1].content
    assert name in answer and expected_conclusion in answer
    assert "管理节点" in answer and "widget RUNNING" in answer
    if transition:
        assert "3601" in answer and "3770" in answer
    assert "作业 #103" not in answer
    assert "结束时间" not in answer and "查看作业记录" not in answer


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("partial", "verified", "answer_mode"),
    [
        (True, False, "query"),
        (True, True, "query"),
        (False, True, "query"),
        (True, True, "unavailable"),
        (True, True, "not_query"),
        (True, True, "pending_action"),
    ],
)
async def test_terminal_batch_uses_real_read_results_or_the_partial_summary(partial, verified, answer_mode):
    from langchain.agents import create_agent

    from apps.opspilot.metis.llm.middleware.job_confirmation import ToolCallReplayMiddleware

    pending_action = "随后将文件清单保存到 /tmp/data-files" if answer_mode == "pending_action" else ""
    goal = "查看两台主机 /data 下有哪些文件" + (f"，{pending_action}" if pending_action else "")
    arguments = {"target_source": "node_mgmt", "target_ids": "A,B", "script_type": "shell", "script_content": "ls -a /data"}
    if verified:
        arguments["verification_script"] = "test -d /data"
    success = "total 4\n.\n..\n子目录一\n子目录二\n子目录三\nrelease.txt"
    failure = "主机连接超时" if pending_action else "异常: /data 目录不存在"

    def target_stdout(output, code):
        return f"{output}\n[主操作退出码] {code}\n已核对目录状态\n[必需核验退出码] {code}\n" if verified else output

    data = {
        "task_id": 149,
        "job_name": "查看作业数据目录",
        "status": "部分失败" if partial else "成功",
        "execution_status": "failed" if partial else "success",
        "targets": [
            {"name": "主机甲", "ip": "192.0.2.1", "exit_code": 0, "stdout": target_stdout(success, 0)},
            {
                "name": "主机乙",
                "ip": "192.0.2.2",
                "exit_code": None if pending_action else 1 if partial else 0,
                "timed_out": bool(pending_action),
                "stdout": failure
                if pending_action
                else target_stdout(
                    "\n".join(["主机乙", "目标目录 /data", "属性查询", ".", "..", "无法访问", failure]) if partial else "notes.txt", 1 if partial else 0
                ),
            },
        ],
    }
    executions = []
    model_calls = []
    classification_calls = []
    model_answer = f"主机甲：release.txt。主机乙：{failure if partial else 'notes.txt'}。"
    if pending_action:
        model_answer += "尚未保存文件清单。"

    @tool(JOB_TOOL, response_format="content_and_artifact")
    def run(target_source: str, target_ids: str, script_type: str, script_content: str, verification_script: str = ""):
        """返回已提交批次的实际回执。"""
        executions.append(target_ids)
        artifact = {"task_id": 149}
        if not partial or pending_action:
            artifact["execution_status"] = data["execution_status"]
        return json.dumps(data, ensure_ascii=False), artifact

    class ReceiptModel(Model):
        def bind_tools(self, tools, **kwargs):
            assert not tools
            return super().bind_tools(tools, **kwargs)

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            model_calls.append(messages)
            assert any(isinstance(message, ToolMessage) and json.loads(message.content) == data for message in messages)
            assert any(isinstance(message, HumanMessage) and goal in message.content for message in messages)
            if answer_mode == "unavailable":
                raise TimeoutError
            return super()._generate(messages, stop, run_manager, **kwargs)

        def with_structured_output(self, schema, **kwargs):
            async def classify(messages, config):
                classification_calls.append(messages)
                return schema(entire_script_read_only=answer_mode != "not_query", provided_prerequisite=False, pending_action_quote=pending_action)

            return Mock(ainvoke=classify)

    model = ReceiptModel(responses=[AIMessage(content=model_answer)])
    middleware = ToolCallReplayMiddleware(JOB_TOOL, arguments, user_requests=[goal])
    agent = create_agent(model, tools=[run], middleware=[middleware])
    result = await agent.ainvoke({"messages": [HumanMessage(content="确认执行")]})

    assert executions == ["A,B"]
    assert len(classification_calls) == 1
    review_receipt = json.loads(classification_calls[0][-1].content)["receipt"]
    assert review_receipt == {
        "status": data["status"],
        "targets": [{"exit_code": target.get("exit_code"), "timed_out": target.get("timed_out")} for target in data["targets"]],
    }
    assert len(model_calls) == (answer_mode != "not_query")
    answer = result["messages"][-1].content
    assert "release.txt" in answer
    if partial:
        assert failure in answer and ("部分失败" in answer or "仅部分目标" in answer)
        if pending_action:
            assert "尚未保存文件清单" in answer
    else:
        assert "notes.txt" in answer
    assert not any((message.artifact or {}).get("job_confirmation") for message in result["messages"] if isinstance(message, ToolMessage))


@pytest.mark.asyncio
async def test_pending_job_report_can_only_resume_with_its_owner_session_and_original_job():
    from apps.opspilot.metis.llm.chain.job_report_delivery import begin_job_report, bind_job_report_receipt, job_report_scope, restore_job_report

    session_id = uuid4().hex

    def report_scope(owner, session=session_id):
        return job_report_scope({"configurable": {"caller_identity": owner, "skill_session_id": session}})

    scope = report_scope(OWNER)
    report = await begin_job_report(scope, approval_id="approved-job", request="分析配置并生成 HTML 报告", file_type="html")
    bound = await bind_job_report_receipt(scope, report, 137)
    assert bound and bound.task_id == 137

    assert await bind_job_report_receipt(scope, report, 138) is None
    restored = await restore_job_report(scope)
    assert restored and restored.task_id == 137
    assert await restore_job_report(report_scope({**OWNER, "team_id": 2})) is None
    assert await restore_job_report(report_scope({**OWNER, "username": "another-reader"})) is None
    assert await restore_job_report(report_scope(OWNER, session=uuid4().hex)) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("receipt", [None, {"task_id": 138, "status": "成功", "targets": [{"stdout": "另一作业的输出"}]}])
async def test_job_report_without_query_permission_cannot_use_missing_or_foreign_receipt(receipt):
    from apps.opspilot.metis.llm.chain.job_report_delivery import begin_job_report, bind_job_report_receipt, deliver_job_report, job_report_scope

    config = {"configurable": {"caller_identity": OWNER, "skill_session_id": uuid4().hex}}
    scope = job_report_scope(config)
    report = await begin_job_report(scope, approval_id="approved-job", request="分析配置并生成 HTML 报告", file_type="html")
    bound = await bind_job_report_receipt(scope, report, 137)
    assert bound and bound.task_id == 137
    model = Mock()
    publisher = Mock()

    with patch("apps.opspilot.services.job_tool_service.query_job") as query:
        outputs, answer, reason = await deliver_job_report(
            scope=scope,
            report=bound,
            config=config,
            model=model,
            publisher=publisher,
            receipt=receipt,
            allow_query=False,
            progress=AsyncMock(),
        )

    query.assert_not_called()
    model.astream.assert_not_called()
    model.with_structured_output.assert_not_called()
    publisher.ainvoke.assert_not_called()
    assert not outputs and "#137" in answer and "授权" in reason


@pytest.mark.asyncio
@pytest.mark.parametrize("repair", ["single", "partial_progress", "no_progress", "resume", "long_summary"])
async def test_streamed_job_report_repairs_only_findings_with_unverified_evidence(repair):
    from langchain_core.messages import AIMessageChunk

    from apps.opspilot.metis.llm.chain.job_report_delivery import JobReportDraft, JobReportTask, _draft_report

    report = JobReportTask(execution_id="test-report", request="分析节点配置并生成 HTML 报告", file_type="html", task_id=139)
    evidence = ["Mem: 945Mi available", "Swap: 4.3Gi used", "CPU Cores: 4", "Disk free: 10Gi"]
    stdout = "\n".join((f"  {evidence[0]}  ", " ", *evidence[1:]))
    receipt = {"task_id": 139, "status": "成功", "targets": [{"stdout": stdout}]}

    def finding(area, value):
        return {"area": area, "evidence": value, "assessment": f"{area}当前快照见回执。", "recommendation": f"核实{area}变化趋势。"}

    memory, swap, cpu, disk = [finding(area, value) for area, value in zip(("内存", "交换空间", "CPU", "磁盘"), evidence)]
    if repair == "long_summary":
        for item in (memory, swap):
            item["assessment"] *= 40
    unsupported_cpu = {**cpu, "evidence": "CPU Cores: 48"}
    unsupported_disk = {**disk, "evidence": "Disk free: 50Gi"}
    original_findings = [memory, swap, cpu if repair == "resume" else unsupported_cpu]
    if repair in {"partial_progress", "resume"}:
        original_findings.append(unsupported_disk)
    original = {
        "title": "容器节点配置分析",
        "summary": "原概览错误引用了 48 核。",
        "findings": original_findings,
        "limitations": ["这是单次系统快照。"],
    }
    responses = [original]
    remaining_indices = [[3]]

    def replacement(index, item, evidence_id):
        return {"index": index, "evidence_id": evidence_id, **{key: value for key, value in item.items() if key != "evidence"}}

    actions = [
        {**replacement(1, memory, 1), "assessment": "试图改写已通过的内容"},
        {**replacement(3, cpu, 999 if repair == "no_progress" else 3), "evidence": "模型另填的未核实引用"},
    ]
    disk_repair = {"findings": [{**replacement(3, cpu, 3), "recommendation": "试图改写已修好的内容"}, replacement(4, disk, 4)]}
    if repair == "partial_progress":
        actions.append(replacement(4, disk, 999))
    responses.append({"findings": actions})
    if repair == "partial_progress":
        responses.append(disk_repair)
        remaining_indices = [[3, 4], [4]]
    elif repair == "resume":
        report.analysis_draft = JobReportDraft.model_validate(original)
        responses = [disk_repair]
        remaining_indices = [[4]]
    attempts = []

    async def stream_report(messages, config=None):
        content = json.dumps(responses[len(attempts)], ensure_ascii=False)
        attempts.append(list(messages))
        yield AIMessageChunk(content=[{"type": "reasoning", "reasoning": "此块不参与报告 JSON"}])
        yield AIMessageChunk(content=content[:39])
        yield AIMessageChunk(content=content[39:])
        yield AIMessageChunk(content="", response_metadata={"finish_reason": "stop"})

    model = Mock(astream=stream_report)

    draft, reason = await _draft_report(model, {"configurable": {}}, report, receipt, sources=[stdout])

    model.with_structured_output.assert_not_called()
    model.ainvoke.assert_not_called()
    assert len(attempts) == len(responses)
    if repair != "resume":
        assert json.loads(attempts[0][1].content)["job_receipt"] == receipt
    repair_attempts = attempts if repair == "resume" else attempts[1:]
    for messages, indices in zip(repair_attempts, remaining_indices, strict=True):
        indexed_receipt = json.loads(messages[1].content)["job_receipt"]
        assert indexed_receipt["task_id"] == receipt["task_id"] and indexed_receipt["status"] == receipt["status"]
        assert indexed_receipt["targets"][0]["stdout"] == [f"{index}: {quote}" for index, quote in enumerate(evidence, 1)]
        pending_line = next(line for line in messages[-1].content.splitlines() if line.startswith("待修条目："))
        requested = json.loads(pending_line.removeprefix("待修条目："))
        assert requested["findings"] == [{"index": index, **original_findings[index - 1]} for index in indices]
    if repair == "no_progress":
        assert draft is None and "第3条" in reason
        return

    assert draft and not reason
    assert draft.title == original["title"] and draft.limitations == original["limitations"]
    expected = [memory, swap, cpu, disk] if repair in {"partial_progress", "resume"} else [memory, swap, cpu]
    assert [item.model_dump() for item in draft.findings] == expected
    assert "48 核" not in draft.summary
    if repair == "long_summary":
        assert draft.summary == f"- 内存：{memory['assessment']}\n- 其余发现见报告正文。"
    else:
        assert all(item["assessment"] in draft.summary for item in expected)


@pytest.mark.asyncio
async def test_job_report_continue_loads_accepted_findings_from_cache_before_publishing():
    from langchain_core.messages import AIMessageChunk

    from apps.opspilot.metis.llm.chain import job_report_delivery as delivery

    config = {"configurable": {"caller_identity": OWNER, "skill_session_id": uuid4().hex}}
    scope = delivery.job_report_scope(config)
    report = await delivery.begin_job_report(scope, approval_id="approved-job", request="分析配置并生成 HTML 报告", file_type="html")
    report = await delivery.bind_job_report_receipt(scope, report, 139)
    measured = ["CPU Cores: 4", "Mem: 945Mi available", "Swap: 4.3Gi used", "Disk free: 10Gi"]
    receipt = {"task_id": 139, "status": "成功", "targets": [{"exit_code": 0, "stdout": "\n".join(measured)}]}
    findings = [
        {"area": area, "evidence": evidence, "assessment": f"{area}以采集结果为准。", "recommendation": "核实使用趋势。"}
        for area, evidence in zip(("CPU", "内存", "交换空间", "磁盘"), (*measured[:2], "Swap: 20Gi used", "Disk free: 99Gi"), strict=True)
    ]

    def replacement(index, evidence_id):
        return {"index": index, "evidence_id": evidence_id, **{key: value for key, value in findings[index - 1].items() if key != "evidence"}}

    responses = iter(
        [
            {"title": "节点配置分析", "summary": "按系统回执分析。", "findings": findings},
            {"findings": [replacement(3, 3)]},
            {"findings": [replacement(4, 999)]},
            {"findings": [replacement(4, 4)]},
        ]
    )
    requested_indices = []

    async def stream_report(messages, config=None):
        pending = next((line.removeprefix("待修条目：") for line in messages[-1].content.splitlines() if line.startswith("待修条目：")), "")
        requested_indices.append([item["index"] for item in json.loads(pending)["findings"]] if pending else [])
        yield AIMessageChunk(content=json.dumps(next(responses), ensure_ascii=False), response_metadata={"finish_reason": "stop"})

    asset = {
        "attachment_id": "job-report",
        "attachment_asset_id": 139,
        "filename": "作业-139-分析报告.html",
        "file_url": "/api/proxy/opspilot/bot_mgmt/workflow_attachment/download/config-139/",
        "mime_type": "text/html",
    }

    async def publish(call, config=None):
        return ToolMessage(content=json.dumps(asset, ensure_ascii=False), name=call["name"], tool_call_id=call["id"])

    publisher = Mock(ainvoke=AsyncMock(side_effect=publish))
    model = Mock(astream=stream_report)

    async def deliver(task, source=None):
        return await delivery.deliver_job_report(
            scope=scope, report=task, config=config, model=model, publisher=publisher, receipt=source, allow_query=True, progress=AsyncMock()
        )

    result, _, reason = await deliver(report, receipt)
    assert result == [] and "第4条" in reason
    publisher.ainvoke.assert_not_called()
    resumed = await delivery.restore_job_report(scope)
    assert resumed and resumed.draft is None and resumed.analysis_draft
    assert [item.evidence for item in resumed.analysis_draft.findings] == [*measured[:3], "Disk free: 99Gi"]

    with patch("apps.opspilot.services.job_tool_service.query_job", return_value=receipt) as query:
        result, _, reason = await deliver(resumed)
        assert not reason and json.loads(result[-1].content)["file_url"] == asset["file_url"]
        with patch.object(delivery, "_saved_attachment", return_value=asset):
            result, _, reason = await deliver(await delivery.restore_job_report(scope))
            assert not reason and json.loads(result[-1].content)["file_url"] == asset["file_url"]
        query.assert_called_once()
        assert query.call_args.args == (config, 139)

    assert requested_indices == [[], [3, 4], [4], [4]]
    publisher.ainvoke.assert_awaited_once()
    content = publisher.ainvoke.await_args.args[0]["args"]["content"]
    assert all(item in content for item in measured) and "Disk free: 99Gi" not in content


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("finish_reason", "truncated", "expected_error"),
    [(None, False, "结束标记前断开"), ("length", False, "停止原因 length"), ("stop", True, "缺少完整 JSON")],
)
async def test_streamed_job_report_requires_provider_completion_and_complete_json(finish_reason, truncated, expected_error):
    from langchain_core.messages import AIMessageChunk

    from apps.opspilot.metis.llm.chain.job_report_delivery import JobReportTask, _draft_report

    report = JobReportTask(execution_id="test-report", request="分析内存并生成 HTML 报告", file_type="html", task_id=139)
    stdout = "Mem: 945Mi available"
    receipt = {"task_id": 139, "status": "成功", "targets": [{"stdout": stdout}]}
    content = json.dumps(
        {
            "title": "内存分析",
            "summary": "可用内存较少",
            "findings": [{"area": "内存", "evidence": stdout, "assessment": "可用内存较少", "recommendation": "核实趋势"}],
        },
        ensure_ascii=False,
    )

    async def stream_report(messages, config=None):
        yield AIMessageChunk(content=content[:-1])
        if not truncated:
            yield AIMessageChunk(content=content[-1:])
        metadata = {"finish_reason": finish_reason} if finish_reason is not None else {}
        yield AIMessageChunk(content="", response_metadata=metadata, chunk_position="last")

    draft, reason = await _draft_report(Mock(astream=stream_report), {"configurable": {}}, report, receipt, sources=[stdout])

    assert draft is None and expected_error in reason


@pytest.mark.asyncio
@pytest.mark.parametrize("failed", [False, True])
async def test_confirmed_named_script_reports_actual_outcome_without_duplicating_logs(failed):
    from langchain.agents import create_agent

    from apps.opspilot.metis.llm.middleware.job_confirmation import ToolCallReplayMiddleware

    arguments = {"target_source": "manual", "target_ids": "7", "script_content": "bundle-admin inspect widget"}
    status = "failed" if failed else "success"

    @tool(JOB_TOOL, response_format="content_and_artifact")
    def run(target_source: str, target_ids: str, script_content: str):
        """返回已执行脚本的结果。"""
        return json.dumps(
            {
                "task_id": 104,
                "job_name": "检查 widget 状态",
                "status": "失败" if failed else "成功",
                "execution_status": status,
                "finished_at": "2026-05-01T08:10:15Z",
                "targets": [
                    {
                        "name": "管理节点",
                        "exit_code": int(failed),
                        "stdout": "widget ready\nfull log placed in receipt",
                        "stderr": "connection refused\nfull diagnostic placed in receipt" if failed else "",
                    }
                ],
            }
        ), {"task_id": 104, "execution_status": status}

    agent = create_agent(Model(responses=[]), tools=[run], middleware=[ToolCallReplayMiddleware(JOB_TOOL, arguments, recovery_only=failed)])
    result = await agent.ainvoke({"messages": [HumanMessage(content="确认执行")]})
    answer = result["messages"][-1].content
    assert "检查 widget 状态" in answer and "管理节点" in answer
    if failed:
        assert "执行失败" in answer and "connection refused" in answer and "widget ready" not in answer
    else:
        assert "已执行" in answer and "widget ready" in answer
    assert "full log" not in answer and "full diagnostic" not in answer
    assert "结束时间" not in answer and "查看作业记录" not in answer


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["goal_met", "blocked", "reported_failure"])
async def test_failed_job_summary_starts_with_trusted_status_and_cannot_claim_verification_passed(outcome):
    from langchain.agents import create_agent

    from apps.opspilot.metis.llm.middleware.job_confirmation import ToolCallReplayMiddleware

    dispatches = []

    @tool(JOB_TOOL, response_format="content_and_artifact")
    def run(target_source: str, target_ids: str, verification_script: str):
        """返回已完成作业的测试回执。"""
        dispatches.append(target_ids)
        return "汇总失败；主操作输出发生变化，必需核验退出码 1。", {"task_id": 30, "execution_status": "failed"}

    finish = AIMessage(content="", tool_calls=[{"id": "end", "name": "finish_job_followup", "args": {"outcome": outcome, "summary": "实测核验通过。"}}])
    model = Model(responses=[finish, finish])
    args = {"target_source": "manual", "target_ids": "7", "verification_script": "unitadmin status"}
    agent = create_agent(model, tools=[run], middleware=[ToolCallReplayMiddleware(JOB_TOOL, args)])
    result = await agent.ainvoke({"messages": [HumanMessage(content="确认执行")]})
    assert result["messages"][-1].content.startswith("作业 #30 执行失败。")
    assert "实测核验通过" not in result["messages"][-1].content
    assert "独立核验" in result["messages"][-1].content
    assert dispatches == ["7"]


@pytest.mark.parametrize(
    "invalid", ["unknown", "duplicate", "mixed_source", "cancel_with_target", "different_owner", "wrong_first_key", "stale_keys", "stale_labels"]
)
def test_job_target_picker_keeps_card_pending_when_a_batch_reply_is_invalid(invalid):
    from apps.opspilot.metis.llm.middleware.terminal_user_choice import finalize_job_target_choice

    scope = {"skill_session_id": uuid4().hex, "caller_identity": OWNER}
    conversation = "skill:" + scope["skill_session_id"]
    targets = [
        {"source": source, "id": target_id, "name": f"节点{target_id}", "ip": f"192.0.2.{index}"}
        for index, (source, target_id) in enumerate((("node_mgmt", "A"), ("node_mgmt", "B"), ("manual", "7")), 1)
    ]
    finalize_job_target_choice(targets, [], {"configurable": scope})
    card = peek_pending_question(conversation)
    first, second, manual = [option["key"] for option in card["options"][:3]]
    if invalid == "different_owner":
        scope = {**scope, "caller_identity": {**OWNER, "team_id": 2}}
    last = {"unknown": "伪造目标", "duplicate": first, "mixed_source": manual, "cancel_with_target": "取消"}.get(invalid, second)
    chat = {"extra_config": dict(scope)}
    reply = {**scope, "choice_id": card["choice_id"], "choice_option": second if invalid == "wrong_first_key" else first}
    if invalid in {"stale_keys", "stale_labels"}:
        field = "key" if invalid == "stale_keys" else "label"
        reply["user_message"] = ", ".join(option[field] for option in card["options"][:2])
    else:
        reply["choice_options"] = [first, last]
    _attach_pending_question(chat, reply)
    assert not chat["extra_config"].get("pending_question")
    assert chat["extra_config"].get("target_choice_hint") or chat["extra_config"].get("stale_choice")
    assert peek_pending_question(conversation)["choice_id"] == card["choice_id"]


@pytest.mark.asyncio
async def test_declining_target_does_not_invoke_planner_or_write():
    from apps.opspilot.metis.llm.middleware.terminal_user_choice import finalize_user_choice
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request

    scope = {"skill_session_id": uuid4().hex, "caller_identity": OWNER}
    row = {"source": "node_mgmt", "id": "node", "ip": "192.0.2.8", "name": "容器"}
    config = {"configurable": {**scope, "_job_target_candidates": [row]}}
    finalize_user_choice(question="是 192.0.2.8 吗？", question_type="confirm", options=None, messages=[], config=config, tool_call_id="choose")
    card = peek_pending_question("skill:" + scope["skill_session_id"])
    chat = {"extra_config": dict(scope)}
    _attach_pending_question(chat, {**scope, "choice_id": card["choice_id"], "choice_option": "no", "user_message": "否"})
    nodes = ToolsNodes()
    graph = _FakeGraphBuilder()
    name = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
    req = _request(user_message="否", extra_config=chat["extra_config"])
    with (
        patch.object(nodes, "get_llm_client", return_value=Model(responses=[])),
        patch("apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner.plan", side_effect=AssertionError("cancelled")),
    ):
        result = await graph.nodes[name]({"messages": [HumanMessage(content="否")]}, {"configurable": {**scope, "graph_request": req}})
    assert "已取消" in result["messages"][-1].content
    assert peek_pending_question("skill:" + scope["skill_session_id"]) is None


@pytest.mark.parametrize(
    ("user_text", "expected"),
    [
        (TARGET_TMP_REQUEST, True),
        ("获取容器节点的系统配置并分析是否有需要优化的，并梳理成html报告", True),
        ("容器节点的配置报告应该怎么写？", False),
        ("在 192.0.2.41 上删除临时文件。", True),
        ("Read the configuration file on 192.0.2.41.", True),
        ("读取远程节点已落盘的大结果文件 large_tool_results/node.json", False),
        ("在监控平台查询 192.0.2.41 主机的 CPU 使用率", False),
        ("在监控平台查看主机的磁盘使用率", False),
    ],
)
def test_explicit_target_routing_distinguishes_remote_execution_from_workspace_analysis(user_text, expected):
    from apps.opspilot.metis.llm.agent.tool_execution_planner import requests_target_command

    assert requests_target_command(user_text) is expected
