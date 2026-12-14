import asyncio
import json
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import pytest
from django.test import override_settings
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from pydantic import ValidationError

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


@pytest.mark.asyncio
async def test_probe_confirmations_keep_scope_and_evidence_until_the_formal_task_outcome(graph_job_inventory):
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request
    from apps.opspilot.tests.test_job_followup_semantics import verdict

    goal = "用托管接口发布 widget 并核验就绪"
    scope = {"target_source": "manual", "target_ids": "7"}
    initial = {
        **scope,
        "script_type": "shell",
        "script_content": "command -v componentctl",
        "prepare_followup": True,
        "requires_execution_evidence": True,
        "name": "探查 widget 发布环境",
    }
    supplement = {"script_type": "shell", "script_content": "componentctl status widget", "prepare_followup": True, "name": "查询 widget 托管状态"}
    operation = {
        "script_type": "shell",
        "script_content": "componentctl publish widget",
        "verification_script": "componentctl ready widget",
        "prepare_followup": False,
        "name": "发布 widget 并核验就绪",
    }
    context = {"caller_identity": {**OWNER, "include_children": False}, "skill_session_id": uuid4().hex}
    config = {"configurable": {**context, "user_requests": [goal], "user_message": goal}}
    initial_call = {"name": JOB_TOOL, "type": "tool_call", "id": "first", "args": initial}
    first = await job_mgmt_run_custom.ainvoke(initial_call, config=config)
    finalize_tool_question(messages=[AIMessage(content="", tool_calls=[initial_call]), first], config=config)
    key = f"skill:{context['skill_session_id']}"

    def receipt(task, status, output, job_name):
        return json.dumps(
            {
                "task_id": task,
                "execution_status": status,
                "status": "成功" if status == "success" else "失败",
                "job_name": job_name,
                "targets": [
                    {
                        "name": "节点甲",
                        "ip": "192.0.2.7",
                        "exit_code": 0 if status == "success" else 1,
                        "stdout": output,
                    }
                ],
            },
            ensure_ascii=False,
        )

    def proposal(args):
        return AIMessage(content="", tool_calls=[{"name": JOB_TOOL, "id": uuid4().hex, "args": args}])

    discovery_attempts = []

    class EvidenceModel(Model):
        def with_structured_output(self, schema, **kwargs):
            async def review(messages, config):
                if "proposal" in schema.model_fields:
                    prompt = str(messages[-1].content)
                    if "JobEvidenceDraft" in schema.model_json_schema()["$defs"]:
                        discovery_attempts.append(prompt)
                        assert "原目标" in prompt and "只读" in prompt and "缺失" in prompt
                        read_only = {"script_content": supplement["script_content"], "name": supplement["name"]}
                        with pytest.raises(ValidationError):
                            schema(proposal={**read_only, "target_ids": "8"})
                        with pytest.raises(ValidationError):
                            schema(proposal={**read_only, "verification_script": "test -f result"})
                        return None if len(discovery_attempts) == 1 else schema(proposal=read_only)
                    assert "一次只起草一个正式脚本" in prompt
                    assert "verification_script" in schema.model_json_schema()["$defs"]["JobScriptRevision"]["required"]
                    return schema(proposal=operation)
                if "read_only" in schema.model_fields:
                    return schema(read_only=True, obtains_missing_fact=True, necessary_before_draft=True, reason="需要对象归属")
                content = str(messages[-1].content)
                assert "/usr/bin/componentctl" in content and "widget RUNNING owner=componentctl" in content
                if schema.__name__ == "SupplementalProbeResult":
                    return schema(target_1_evidence=1, target_1_object="widget")
                return schema(**verdict(evidence=[2]))

            return Mock(ainvoke=review)

    nodes = ToolsNodes()
    nodes.all_tools = [job_mgmt_run_custom]
    graph = _FakeGraphBuilder()
    name = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")

    async def confirm(model):
        chat = {"extra_config": dict(context)}
        _attach_pending_question(chat, {"user_message": "确认执行", "skill_session_id": context["skill_session_id"]})
        req = _request(user_message="确认执行", extra_config=chat["extra_config"])
        with patch.object(nodes, "get_llm_client", return_value=model), patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None):
            return await graph.nodes[name]({"messages": [HumanMessage(content="确认执行")]}, {"configurable": {**context, "graph_request": req}})

    with patch(
        "apps.opspilot.services.job_tool_service._submit_script",
        side_effect=[
            receipt(101, "success", "/usr/bin/componentctl", initial["name"]),
            receipt(102, "success", "widget RUNNING owner=componentctl", supplement["name"]),
            receipt(103, "success", "[主操作退出码] 0\nwidget ready\n[必需核验退出码] 0", operation["name"]),
        ],
    ) as submit:
        discovery = await confirm(EvidenceModel(responses=[AIMessage(content="先试"), proposal(supplement)]))
        second = peek_pending_question(key)
        assert second and supplement["script_content"] in second["question"], discovery["messages"][-1].content
        assert supplement["name"] in second["question"]
        assert second["job_confirmation"]["followup_state"]["attempts"] == 2
        assert second["job_confirmation"]["followup_state"]["supplements"] == 1
        assert submit.call_count == 1

        # The scoped receipt proves the managed object. Only the formal operation is next.
        operation_draft = await confirm(EvidenceModel(responses=[proposal({**supplement, "script_content": "inspect-mode widget"})]))
        formal = peek_pending_question(key)
        assert (
            formal and operation["script_content"] in formal["question"] and operation["verification_script"] in formal["question"]
        ), operation_draft["messages"][-1].content
        assert operation["name"] in formal["question"]
        assert formal["job_confirmation"]["id"] != second["job_confirmation"]["id"]
        assert formal["job_confirmation"]["followup_state"]["attempts"] == 3
        assert formal["job_confirmation"]["followup_state"]["supplements"] == 1
        assert submit.call_count == 2

        final = await confirm(EvidenceModel(responses=[]))
        assert submit.call_count == 3
        assert [call.args[2]["name"] for call in submit.call_args_list] == [initial["name"], supplement["name"], operation["name"]]
        assert [call.args[2]["target_ids"] for call in submit.call_args_list] == ["7"] * 3
        assert final["messages"][-1].content.startswith(f"**已完成「{operation['name']}」**")
        assert "widget ready" in final["messages"][-1].content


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


@pytest.mark.parametrize(
    ("options", "can_replay"),
    [(["使用脚本 资产核验", "不使用这个脚本"], True), (["确认重跑", "不重跑"], False), (["确认高危执行", "取消"], False)],
)
def test_library_only_replays_receipts_for_choosing_a_script(options, can_replay):
    from apps.opspilot.metis.llm.common.tool_input import user_input_artifact
    from apps.opspilot.metis.llm.middleware.job_confirmation import saved_input_replay
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_library

    name = job_mgmt_run_library.name
    args = {"script_id": 11, "target_ids": "primary", "target_source": "节点管理目标"}
    thread = f"library-{options[0]}"
    evidence = [
        AIMessage(content="", tool_calls=[{"id": "bound", "name": name, "args": args}]),
        ToolMessage(content="待选择", tool_call_id="bound", name=name, artifact=user_input_artifact("请选择", options)),
    ]
    finalize_tool_question(messages=evidence, config={"configurable": {"thread_id": thread}})
    card = peek_pending_question(f"thread:{thread}")
    replay = saved_input_replay(card, options[0], [job_mgmt_run_library])
    if can_replay:
        assert replay["name"] == name and replay["args"] == args
        with pytest.raises(ValueError, match="权限"):
            saved_input_replay(card, options[0], [])
        with pytest.raises(ValueError):
            saved_input_replay({**card, "tool_input_call_id": "forged"}, options[0], [job_mgmt_run_library])
    else:
        assert replay is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("reply_mode", "accept"),
    [("card", True), ("card", False), ("label", True), ("number", True), ("number", False), ("paste", True), ("switched", True)],
)
async def test_registered_library_tool_consumes_selected_card_without_model_reconstructing_arguments(
    accept, reply_mode, graph_job_inventory, monkeypatch
):
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_library
    from apps.opspilot.services.chat_service import ChatService
    from apps.opspilot.services.skill_channel_feishu import speaker_session_id
    from apps.opspilot.services.skill_channel_tool_organization import TOOL_ACTOR_KEY, attach_server_tool_actor, server_tool_actor_payload
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request
    from apps.opspilot.tests.test_skill_channel_tool_organization import _execute_style, _llm_model

    thread = speaker_session_id(f"native-library-{reply_mode}-{accept}", "ou_sender")
    args = {
        "script_id": 11,
        "target_ids": "machine-a",
        "target_source": "节点管理目标",
        "params_json": '[{"name":"sample","value":"kept"}]',
        "danger_confirmed": True,
    }
    identity = {**OWNER, "include_children": False}
    context = {"thread_id": thread, "skill_session_id": thread, "user_message": "在选中的机器上处理"}
    transport_params = {}
    if reply_mode == "card":
        context["caller_identity"] = identity
    else:
        attach_server_tool_actor(transport_params, channel_id=10, user_id=20, conversation_id=30)
        transport_params["feishu_text_choice"] = True
        context[TOOL_ACTOR_KEY] = server_tool_actor_payload(transport_params[TOOL_ACTOR_KEY])
        context["feishu_text_choice"] = True
        monkeypatch.setattr("apps.opspilot.metis.llm.tools.rpc_identity.resolve_skill_channel_tool_caller", lambda config: identity)
    call = {"id": "offer", "name": job_mgmt_run_library.name, "args": args}
    nodes = ToolsNodes()
    nodes.all_tools = [job_mgmt_run_library]
    graph = _FakeGraphBuilder()
    name = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
    with (
        patch("apps.opspilot.services.job_tool_service._find_note", return_value=None),
        patch("apps.opspilot.services.job_tool_service._submit_script", return_value='{"task_id":314,"status":"已提交"}') as submit,
        patch.object(nodes, "get_llm_client", return_value=Model(responses=[AIMessage(content="已处理回复")])),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner.plan", side_effect=AssertionError("已绑定工具")),
    ):
        receipt = await job_mgmt_run_library.ainvoke({**call, "type": "tool_call"}, config={"configurable": context})
        assert receipt.artifact["user_input_request"]["options"] == ["使用脚本 资产核验", "不使用这个脚本"]
        evidence = [AIMessage(content="", tool_calls=[call]), receipt]
        finalize_tool_question(messages=evidence, config={"configurable": context})
        card = peek_pending_question(f"skill:{thread}")
        option = card["options"][0 if accept else 1]
        reply = option["label"]
        if reply_mode in {"number", "switched"}:
            reply = "1" if accept else "２"
        elif reply_mode == "paste":
            reply = reply.replace(" ", "\u00a0")
        incoming = {**transport_params, "skill_session_id": thread, "user_message": reply}
        if reply_mode == "card":
            incoming.update(choice_id=card["choice_id"], choice_option=option["key"])
        if reply_mode == "switched":
            identity = {**identity, "team_id": 2}
        params = {**_execute_style(context.get("caller_identity"), None), **incoming}
        llm_model = _llm_model()
        llm_model.context_window_tokens = 16000
        chat, _, _ = ChatService.format_chat_server_kwargs(params, llm_model)
        req = _request(user_message=chat["user_message"], extra_config=chat["extra_config"])
        result = await graph.nodes[name](
            {"messages": [*evidence, HumanMessage(content=chat["user_message"])]},
            {"configurable": {**context, "user_message": chat["user_message"], "graph_request": req}},
        )
    if reply_mode == "switched":
        submit.assert_not_called()
        assert any(isinstance(message, ToolMessage) and "脚本选择已失效" in message.content for message in result["messages"])
    elif accept:
        submit.assert_called_once()
        bound = submit.call_args.args[2]
        assert (bound["script_id"], bound["target_source"], bound["target_ids"]) == (11, "node_mgmt", "machine-a")
        assert bound["params"] == [{"name": "sample", "value": "kept"}]
        assert bound["danger_confirmed"] is False
        assert any(isinstance(message, ToolMessage) and "314" in message.content for message in result["messages"])
    else:
        submit.assert_not_called()
        assert any(isinstance(message, ToolMessage) and "cancelled" in message.content for message in result["messages"])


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
@pytest.mark.parametrize("outcome", ["found", "missing", "still-asks", "switch-target", "preflight", "list"])
async def test_failed_target_recovers_through_same_source_before_any_dependent_step(outcome):
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_list_targets, job_mgmt_run_custom, job_mgmt_search_targets
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request
    from apps.opspilot.utils.pending_question import save_pending_question

    session = "scope-recovery-" + outcome
    original = "在节点管理的 192.0.2.8 检查磁盘挂载和输出。"
    scope = {"skill_session_id": session, "caller_identity": {**OWNER, "include_children": False}}
    save_pending_question(
        "skill:" + session,
        {
            "kind": "user_choice",
            "choice_id": "ask",
            "user_requests": [original],
            "options": [{"key": "yes", "label": "是"}, {"key": "no", "label": "否"}],
        },
    )
    chat = {"extra_config": dict(scope)}
    _attach_pending_question(chat, {**scope, "user_message": "是", "choice_id": "ask", "choice_option": "yes"})
    req = _request(user_message="是", extra_config=chat["extra_config"])
    config = {"configurable": {**scope, "graph_request": req, "user_message": "是", "_opspilot_target_lookup_id": "spoofed"}}
    nodes = ToolsNodes()

    @tool
    def verify_later():
        """在操作完成后核验结果。"""
        pytest.fail("dependent step executed before a confirmed job")

    nodes.all_tools = [job_mgmt_run_custom, job_mgmt_search_targets, job_mgmt_list_targets, verify_later]
    graph = _FakeGraphBuilder()
    name = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
    steps = [ToolExecutionStep(objective="准备磁盘检查作业", tools=[JOB_TOOL]), ToolExecutionStep(objective="核验执行结果", tools=[verify_later.name])]
    plan = ToolExecutionPlan(goal=original, steps=steps)
    visible = []

    class RecoveryModel(Model):
        def bind_tools(self, tools, **kwargs):
            visible.append([tool.name for tool in tools])
            return self

    args = {"script_type": "shell", "script_content": "df -h", "target_source": "node_mgmt", "target_ids": ""}
    if outcome == "preflight":
        args["verification_script"] = "findmnt"
        args["requires_execution_evidence"] = True

    def proposal(call_id, target, **overrides):
        return AIMessage(content="", tool_calls=[{"id": call_id, "name": JOB_TOOL, "args": {**args, "target_ids": target, **overrides}}])

    ask = AIMessage(content="请提供该节点的内部主键。")
    search = AIMessage(content="", tool_calls=[{"id": "lookup", "name": job_mgmt_search_targets.name, "args": {"keyword": "192.0.2.8"}}])
    inventory = AIMessage(content="", tool_calls=[{"id": "list", "name": job_mgmt_list_targets.name, "args": {"source": "node_mgmt"}}])
    discovery = {"still-asks": ask, "list": inventory}.get(outcome, search)
    replies = [proposal("first", ""), discovery, proposal("draft", "B" if outcome == "switch-target" else "")]
    if outcome == "preflight":
        replies.append(proposal("probe", "", script_content="command -v findmnt", verification_script="", prepare_followup=True))
    model = RecoveryModel(responses=replies)
    lookups = []

    def gateway(action, actor, query):
        from apps.rpc.job_opspilot import ACTION_LIST_TARGETS

        assert actor == {"user": "reader", "domain": "example", "team": 1, "include_children": False}
        assert query["source"] == "node_mgmt"
        lookups.append(query)
        if action == ACTION_LIST_TARGETS:
            assert outcome == "list"
            return {"result": True, "data": {"items": [{"source": "node_mgmt", "id": "A", "name": "节点", "ip": "192.0.2.8"}]}}
        assert action == ACTION_SEARCH_TARGETS
        if "exact_refs" in query:
            if query["exact_refs"] == ["A"]:
                return {"result": True, "data": {"ids": {"A": "A"}}}
            return {"result": False, "error": "invalid_target_reference", "message": "无法核实目标"}
        assert query["keyword"] == "192.0.2.8"
        hits = [] if outcome == "missing" else [{"source": "node_mgmt", "id": "A", "name": "节点", "ip": "192.0.2.8"}]
        return {"result": True, "data": {"hits": hits}}

    with (
        patch.object(nodes, "get_llm_client", return_value=model),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner.plan", new=AsyncMock(return_value=plan)),
        patch("apps.opspilot.services.job_tool_service._call", side_effect=gateway),
        patch("apps.opspilot.services.job_tool_service._submit_script") as submit,
    ):
        messages = [HumanMessage(content=original), AIMessage(content="是否继续？"), HumanMessage(content="是")]
        result = await graph.nodes[name]({"messages": messages}, config)
        submit.assert_not_called()
    assert set(visible[1]) == {job_mgmt_search_targets.name, job_mgmt_list_targets.name}
    assert not any(verify_later.name in names for names in visible)
    assert "内部主键" not in result["messages"][-1].content
    card = peek_pending_question("skill:" + session)
    if outcome == "list":
        assert "选择本次作业的目标" in card["question"]
        assert len(card["options"]) == 1 and card["options"][0]["label"] == "节点（192.0.2.8）"
        assert "job_confirmation" not in card
    elif outcome in {"found", "preflight"}:
        assert visible[2] == [JOB_TOOL]
        assert "作业目标编号：A\n" in card["question"]
        if outcome == "found":
            assert "df -h" in card["question"]
        else:
            assert "待确认作业：环境预检" in card["question"] and "command -v findmnt" in card["question"]
            assert "df -h" not in card["question"]
        assert card["user_requests"] == [original]
        assert {"source": "node_mgmt", "keyword": "192.0.2.8"} in lookups
    else:
        assert card is None and "没有提交作业" in result["messages"][-1].content


@pytest.mark.asyncio
@pytest.mark.parametrize(("team", "source", "target"), [(1, "node_mgmt", "missing"), (2, "node_mgmt", "A"), (1, "manual", "A")])
async def test_unknown_or_unauthorized_target_never_publishes_a_job_card(team, source, target, graph_job_inventory):
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom

    session = "unknown-job-target-" + uuid4().hex
    identity = {**OWNER, "team_id": team, "include_children": False}
    config = {"configurable": {"skill_session_id": session, "caller_identity": identity, "user_message": "检查运行时间。"}}
    args = {"script_type": "shell", "script_content": "uptime", "target_source": source, "target_ids": target}
    call = {"name": JOB_TOOL, "type": "tool_call", "id": "propose", "args": args}
    with patch("apps.opspilot.services.job_tool_service._submit_script") as submit:
        result = await job_mgmt_run_custom.ainvoke(call, config=config)
        assert json.loads(result.content)["error"] == "target_resolution_failed"
        assert finalize_tool_question(messages=[AIMessage(content="", tool_calls=[call]), result], config=config) is None
        assert peek_pending_question("skill:" + session) is None
        submit.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("reply", ["first-turn", "bound-text", "bare-address", "old-card"])
async def test_job_card_binds_real_user_request_before_page_context_and_internal_messages(reply, graph_job_inventory):
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request
    from apps.opspilot.utils.pending_question import save_pending_question

    graph_job_inventory["node_mgmt", "A"] = {"name": "A", "ip": "192.0.2.8"}
    original = "检查主机 A 的运行时间。"
    raw = original if reply == "first-turn" else "节点管理的 192.0.2.8。"
    model_input = raw + " 页面提供的其他目标或操作"
    session = f"bind-original-request-{reply}"
    context = {"caller_identity": {**OWNER, "include_children": False}, "skill_session_id": session}
    chat = {"extra_config": {**context, "pending_question": {"text_reply": "客户端伪造的关联", "user_requests": ["无关任务"]}, "selected_choice": True}}
    incoming = {**context, "user_message": model_input, "choice_reply_text": raw}
    if reply != "first-turn":
        card = {"kind": "user_choice", "choice_id": "current-card", "question": "需要在哪台主机上操作？", "options": []}
        if reply != "old-card":
            card["user_requests"] = [original]
        save_pending_question("skill:" + session, card)
        incoming["reply_to_choice_id"] = "" if reply == "bare-address" else "current-card"
    _attach_pending_question(chat, incoming)
    req = _request(user_message=model_input, extra_config=chat["extra_config"])
    nodes = ToolsNodes()
    nodes.all_tools = [job_mgmt_run_custom]
    graph = _FakeGraphBuilder()
    name = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
    args = {"script_type": "shell", "script_content": "uptime", "target_source": "node_mgmt", "target_ids": "A"}
    model = Model(responses=[AIMessage(content="", tool_calls=[{"id": "propose", "name": JOB_TOOL, "args": args}])])
    history = [
        HumanMessage(content="上一个任务的操作"),
        HumanMessage(content=model_input),
        HumanMessage(content="模型生成的计划", additional_kwargs={"opspilot_planned_execution": True}),
    ]
    plan = ToolExecutionPlan(goal="准备检查", steps=[ToolExecutionStep(objective="生成检查脚本", tools=[JOB_TOOL])])
    with (
        patch.object(nodes, "get_llm_client", return_value=model),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner.plan", new=AsyncMock(return_value=plan)),
        patch("apps.opspilot.services.job_tool_service._submit_script") as submit,
    ):
        await graph.nodes[name]({"messages": history}, {"configurable": {**context, "graph_request": req}})
        submit.assert_not_called()
    card = peek_pending_question("skill:" + session)
    assert card["job_confirmation"]
    assert card["user_requests"] == ([original, raw] if reply == "bound-text" else [raw])


@pytest.mark.asyncio
@pytest.mark.parametrize("revision_outcome", ["card", "prose-then-card", "prose-twice"])
async def test_changed_target_and_ambiguous_reply_require_fresh_card_before_submission(revision_outcome, graph_job_inventory):
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request

    session = "changed-target-conversation"
    context = {"caller_identity": {**OWNER, "include_children": False}, "skill_session_id": session}
    original = {"script_type": "shell", "script_content": "echo approved", "target_source": "node_mgmt", "target_ids": "A"}
    revised = {**original, "target_ids": "B"}
    initial = {"id": "first-call", "type": "tool_call", "name": JOB_TOOL, "args": original}
    initial_config = {"configurable": {**context, "user_message": "检查 A", "user_requests": ("检查 A",)}}
    tool_message = await job_mgmt_run_custom.ainvoke(initial, config=initial_config)
    finalize_tool_question(messages=[AIMessage(content="", tool_calls=[initial]), tool_message], config=initial_config)

    @tool("job_mgmt_run_library")
    def other_write():
        """另一个有写权限的工具不能被换目标的回复授权。"""
        raise AssertionError("another write tool was called")

    async def turn(text, model, **incoming):
        chat = {"extra_config": dict(context)}
        _attach_pending_question(chat, {"user_message": text, "skill_session_id": session, **incoming})
        request = _request(user_message=text, extra_config=chat["extra_config"])
        nodes = ToolsNodes()
        nodes.all_tools = [job_mgmt_run_custom, other_write]
        graph = _FakeGraphBuilder()
        name = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
        with (
            patch.object(nodes, "get_llm_client", return_value=model),
            patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
            patch("apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner.plan", side_effect=AssertionError("unexpected replan")),
        ):
            history = [
                HumanMessage(content="较早、无关的任务"),
                AIMessage(content="", tool_calls=[{"id": "old-job", "name": JOB_TOOL, "args": original}]),
                ToolMessage(content="以前的作业成功", name=JOB_TOOL, tool_call_id="old-job", artifact={"task_id": 34}),
                HumanMessage(content="模型生成的内部计划", additional_kwargs={"opspilot_planned_execution": True}),
                HumanMessage(content=text),
            ]
            response = await graph.nodes[name]({"messages": history}, {"configurable": {**context, "graph_request": request}})
        return response["messages"][-1].content

    class RevisionModel(Model):
        def bind_tools(self, tools, **kwargs):
            assert other_write.name not in [getattr(item, "name", "") for item in tools]
            return self

        def with_structured_output(self, schema, **kwargs):
            return Mock(ainvoke=AsyncMock(return_value=schema(intent="change")))

    changed = AIMessage(content="", tool_calls=[{"id": "changed", "name": JOB_TOOL, "args": revised}])
    fake_completion = AIMessage(content="已修订，作业 #36：成功")
    responses = [changed] if revision_outcome == "card" else [fake_completion, changed if revision_outcome == "prose-then-card" else fake_completion]
    revise_model = RevisionModel(responses=responses)
    # 这个模型未实现结构化输出；解析失败必须再发卡。
    summary_model = Model(responses=[AIMessage(content="已处理确认答复")])
    key = f"skill:{session}"
    with patch("apps.opspilot.services.job_tool_service._submit_script", return_value={"result": True}) as submit:
        original_id = peek_pending_question(key)["job_confirmation"]["id"]
        revision = "改成 B，脚本照旧。"
        response = await turn(revision, revise_model)
        if revision_outcome == "prose-twice":
            assert response == "尚未生成修订确认卡，本轮没有提交新作业。"
            assert peek_pending_question(key) is None
            submit.assert_not_called()
            return
        assert "作业目标编号：B" in response
        assert peek_pending_question(key)["user_requests"] == ["检查 A", revision]
        replacement_id = peek_pending_question(key)["job_confirmation"]["id"]
        assert replacement_id != original_id
        assert "作业目标编号：B" in await turn("1", summary_model, reply_to_choice_id="")
        assert peek_pending_question(key)["job_confirmation"]["id"] != replacement_id
        replacement_id = peek_pending_question(key)["job_confirmation"]["id"]
        assert "作业目标编号：B" in await turn("看看再说？", summary_model)
        assert peek_pending_question(key)["user_requests"] == ["检查 A", revision]
        assert peek_pending_question(key)["job_confirmation"]["id"] != replacement_id
        submit.assert_not_called()

        await turn("1", summary_model)
        submit.assert_called_once()
        assert submit.call_args.args[2]["target_ids"] == "B"
        assert submit.call_args.args[2]["script_content"] == original["script_content"]
        assert peek_pending_question(key) is None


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
@pytest.mark.parametrize(
    ("execution_status", "label", "is_probe", "revision", "expect_card"),
    [
        ("failed", "失败", False, {}, False),
        ("success", "成功", True, {"prepare_followup": True}, True),
        ("success", "成功", True, {"verification_script": "  # 结果在主操作中打印  "}, False),
        ("success", "成功", True, {"verification_script": "test -r /work/other"}, False),
        ("success", "成功", True, {"verification_script": "test -s /work/other"}, True),
        ("success", "成功", True, {"script_content": "touch /work/other", "verification_script": "test -e /work/other"}, False),
        ("success", "成功", True, {"target_ids": "8", "verification_script": "test -s /work/other"}, False),
        ("failed", "失败", False, {"verification_script": "test -s /work/other"}, True),
        ("success", "成功", False, {}, False),
        ("failed", "部分失败", False, {}, False),
        ("cancelled", "失败", True, {}, False),
        ("timeout", "失败", True, {}, False),
        ("running", "仍在执行", True, {}, False),
        ("failed", "失败", False, {"target_ids": "8", "prepare_followup": True}, False),
        ("failed", "失败", False, {"target_source": "node_mgmt", "prepare_followup": True}, False),
        ("failed", "失败", False, {"script_content": "test -r /work/input", "prepare_followup": True}, False),
    ],
)
async def test_followup_after_job_receipt_is_only_a_new_proposal(execution_status, label, is_probe, revision, expect_card, graph_job_inventory):
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request

    original = {"script_type": "shell", "script_content": "test -r /work/input", "target_source": "manual", "target_ids": "7"}
    if is_probe:
        original["prepare_followup"] = True
    revised = {
        **original,
        "script_content": "test -r /work/other",
        "confirmed_rerun": True,
        "danger_confirmed": True,
        "prepare_followup": False,
        **revision,
    }
    session = f"followup-{uuid4().hex}"
    context = {"caller_identity": {**OWNER, "include_children": False}, "skill_session_id": session}
    request_text = "检查已有 /work/other 是否可读，并核验它非空。"
    config = {"configurable": {**context, "user_message": request_text, "user_requests": (request_text,)}}
    initial_call = {"name": JOB_TOOL, "id": "first", "type": "tool_call", "args": original}
    first_card = await job_mgmt_run_custom.ainvoke(initial_call, config=config)
    first_id = first_card.artifact["job_confirmation"]["id"]
    evidence = "/work/other is a regular file"
    job_result = json.dumps({"status": label, "task_id": 92, "execution_status": execution_status, "targets": [{"stdout": evidence, "exit_code": 0}]})
    offered = []

    class FollowupModel(Model):
        def bind_tools(self, tools, **kwargs):
            offered.append([getattr(item, "name", None) for item in tools])
            return self

        def with_structured_output(self, schema, **kwargs):
            if "read_only" in schema.model_fields:
                return Mock(ainvoke=AsyncMock(return_value=schema(read_only=True, obtains_missing_fact=True, necessary_before_draft=True, reason="")))
            accepted = revised["script_content"] != "touch /work/other"
            verdict = schema(
                value_trace="无",
                required_check_trace="核验目标状态",
                requires_transition=False,
                runtime_observations_safe=True,
                unrelated_check_can_fail_job=False,
                operation_matches_goal=accepted,
                verification_proves_goal=accepted,
                direct_process_control=False,
                execution_method_supported=True,
                target_1_evidence=1,
                reason="" if accepted else "创建文件无法说明已有文件可读且非空。",
            )
            return Mock(ainvoke=AsyncMock(return_value=verdict))

    responses = [
        AIMessage(content="", tool_calls=[{"id": "new", "name": JOB_TOOL, "args": revised}, {"id": "duplicate", "name": JOB_TOOL, "args": revised}])
    ]
    if is_probe and execution_status == "success" and expect_card:
        unbound = {k: v for k, v in revised.items() if k not in {"target_ids", "target_source", "confirmed_rerun", "danger_confirmed"}}
        if revised.get("prepare_followup"):
            combined = {**unbound, "script_content": "workerctl apply && workerctl status", "prepare_followup": False}
            first_response = AIMessage(content="", tool_calls=[{"id": "unverified", "name": JOB_TOOL, "args": combined}])
        else:
            first_response = AIMessage(content="请确认在同目标执行：\n```shell\ntest -r /work/other\n```\n1. 确认执行\n2. 取消")
        responses = [
            first_response,
            AIMessage(content="", tool_calls=[{"id": "draft", "name": JOB_TOOL, "args": unbound}]),
        ]
    expected = revised
    responses.append(AIMessage(content="根据作业回执结束。"))
    model = FollowupModel(responses=responses)

    with patch("apps.opspilot.services.job_tool_service._submit_script", return_value=job_result) as submit:
        finalize_tool_question(messages=[AIMessage(content="", tool_calls=[initial_call]), first_card], config=config)
        chat = {"extra_config": dict(context)}
        _attach_pending_question(chat, {"user_message": "确认执行", "skill_session_id": session})
        req = _request(user_message="确认执行", extra_config=chat["extra_config"])
        nodes = ToolsNodes()
        nodes.all_tools = [job_mgmt_run_custom]
        graph = _FakeGraphBuilder()
        name = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
        with (
            patch.object(nodes, "get_llm_client", return_value=model),
            patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
            patch("apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner.plan", side_effect=AssertionError("unexpected replan")),
        ):
            state = await graph.nodes[name]({"messages": [HumanMessage(content="确认执行")]}, {"configurable": {**context, "graph_request": req}})
        submit.assert_called_once()
        pending = peek_pending_question(f"skill:{session}")
        if expect_card:
            assert [JOB_TOOL, "finish_job_followup"] in offered
            assert pending["job_confirmation"]["id"] != first_id
            assert "92" in state["messages"][-1].content
            assert expected["script_content"] in pending["question"]
            next_call = {"name": JOB_TOOL, "id": "new-approval", "type": "tool_call", "args": expected}
            config["configurable"]["job_confirmation_reply"] = {"id": first_id, "decision": "confirm"}
            stale = await job_mgmt_run_custom.ainvoke(next_call, config=config)
            assert "失效" in stale.content
            submit.assert_called_once()
            config["configurable"]["job_confirmation_reply"] = {"id": pending["job_confirmation"]["id"], "decision": "confirm"}
            await job_mgmt_run_custom.ainvoke(next_call, config=config)
            assert submit.call_count == 2
            assert submit.call_args.args[2]["danger_confirmed"] is False
            assert submit.call_args.args[2]["target_ids"] == "7"
        else:
            assert pending is None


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
async def test_confirmed_directory_query_answers_from_the_complete_job_receipt(graph_job_inventory):
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request

    target_ip = "192.0.2.54"
    goal = f"查看{target_ip}的/tmp有哪些文件"
    filename = "sidecar-1796722699104153018.zip"
    stdout = (
        "总用量 10548\n"
        "drwxrwxrwt.  9 root root      234 12月  8 17:54 .\n"
        "-rw-r--r--   1 root root        6 12月  8 17:54 123\n"
        "drwxrwxrwt.  2 root root        6 5月   8 2025 .ICE-unix\n"
        f"-rw-------   1 root root 10793469 12月  8 17:38 {filename}\n"
    )
    arguments = {
        "script_type": "shell",
        "script_content": "ls -la /tmp/",
        "target_source": "node_mgmt",
        "target_ids": "A",
        "name": "查看 /tmp 文件",
    }
    target = {"name": target_ip, "ip": target_ip}
    graph_job_inventory["node_mgmt", "A"] = target
    scope = {"caller_identity": {**OWNER, "include_children": False}, "skill_session_id": uuid4().hex}
    config = {"configurable": {**scope, "user_requests": [goal], "user_message": goal}}
    proposal = {"name": JOB_TOOL, "id": "directory-list-proposal", "type": "tool_call", "args": arguments}
    draft = await job_mgmt_run_custom.ainvoke(proposal, config=config)
    finalize_tool_question(messages=[AIMessage(content="", tool_calls=[proposal]), draft], config=config)
    key = f"skill:{scope['skill_session_id']}"
    card = peek_pending_question(key)
    assert card and card["job_confirmation"]

    choice = card["options"][0]
    chat = {"extra_config": dict(scope)}
    _attach_pending_question(chat, {**scope, "user_message": choice["label"], "choice_id": card["choice_id"], "choice_option": choice["key"]})
    request = _request(user_message=choice["label"], extra_config=chat["extra_config"])
    payload = {
        "task_id": 146,
        "job_name": arguments["name"],
        "status": "成功",
        "execution_status": "success",
        "targets": [{**target, "exit_code": 0, "stdout": stdout, "stderr": ""}],
    }
    calls = []

    class DirectoryAnswerModel(Model):
        def bind_tools(self, tools, **kwargs):
            assert not tools
            return super().bind_tools(tools, **kwargs)

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            calls.append(messages)
            return super()._generate(messages, stop, run_manager, **kwargs)

        def with_structured_output(self, schema, **kwargs):
            if "entire_script_read_only" in schema.model_fields:
                verdict = schema(entire_script_read_only=True, provided_prerequisite=False, pending_action_quote="")
                return Mock(ainvoke=AsyncMock(return_value=verdict))
            return super().with_structured_output(schema, **kwargs)

    nodes = ToolsNodes()
    nodes.all_tools = [job_mgmt_run_custom]
    graph = _FakeGraphBuilder()
    node = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
    model = DirectoryAnswerModel(responses=[AIMessage(content=f"普通文件有 `123`（6 字节）和 `{filename}`（10,793,469 字节）。")])
    with (
        patch.object(nodes, "get_llm_client", return_value=model),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.services.job_tool_service._submit_script", return_value=json.dumps(payload, ensure_ascii=False)) as submit,
    ):
        result = await graph.nodes[node]({"messages": [HumanMessage(content=choice["label"])]}, {"configurable": {**scope, "graph_request": request}})
    submit.assert_called_once()
    assert submit.call_args.args[2]["script_content"] == "ls -la /tmp/"
    answer = result["messages"][-1].content
    assert len(calls) == 1, answer
    assert any(isinstance(message, HumanMessage) and goal in message.content for message in calls[0])
    receipts = [json.loads(message.content) for message in calls[0] if isinstance(message, ToolMessage) and message.name == JOB_TOOL]
    assert any(receipt.get("task_id") == 146 and receipt["targets"][0]["stdout"] == stdout for receipt in receipts)
    assert "`123`（6 字节）" in answer and filename in answer
    assert "总用量 10548" not in answer
    assert peek_pending_question(key) is None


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
@pytest.mark.parametrize("analysis_times_out", [False, True])
async def test_confirmed_config_collection_continues_with_analysis_of_the_same_receipt(analysis_times_out, graph_job_inventory):
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request

    goal = "获取容器节点的系统配置并分析是否有需要优化的"
    script = "cat /etc/os-release; nproc; free -h"
    proposal_args = {"script_type": "shell", "script_content": script, "target_source": "node_mgmt", "target_ids": "A", "name": "采集容器节点系统配置"}
    graph_job_inventory["node_mgmt", "A"] = {"name": "默认容器节点", "ip": "192.0.2.7"}
    scope = {"caller_identity": {**OWNER, "include_children": False}, "skill_session_id": uuid4().hex}
    config = {"configurable": {**scope, "user_requests": [goal], "user_message": goal}}
    proposal = {"name": JOB_TOOL, "id": "config-proposal", "type": "tool_call", "args": proposal_args}
    draft = await job_mgmt_run_custom.ainvoke(proposal, config=config)
    finalize_tool_question(messages=[AIMessage(content="", tool_calls=[proposal]), draft], config=config)
    key = f"skill:{scope['skill_session_id']}"
    card = peek_pending_question(key)
    assert card and card["job_confirmation"]
    choice = card["options"][0]
    chat = {"extra_config": dict(scope)}
    _attach_pending_question(chat, {**scope, "user_message": choice["label"], "choice_id": card["choice_id"], "choice_option": choice["key"]})
    request = _request(user_message=choice["label"], extra_config=chat["extra_config"])

    stdout = (
        "===== 1. 系统基本信息 =====\n"
        'PRETTY_NAME="Ubuntu 24.04.5 LTS"\n'
        "===== 2. CPU =====\n"
        "CPU Cores: 4\n"
        "===== 3. 内存 =====\n"
        "Mem: 7.6Gi total, 945Mi available\n"
        "Swap: 5.0Gi total, 4.3Gi used"
    )
    receipt = json.dumps(
        {
            "task_id": 136,
            "job_name": proposal_args["name"],
            "status": "成功",
            "execution_status": "success",
            "targets": [{"name": "默认容器节点", "ip": "192.0.2.7", "exit_code": 0, "stdout": stdout, "stderr": ""}],
        },
        ensure_ascii=False,
    )
    analysis_calls = []
    analysis = "现有配置中，交换空间已使用 4.3Gi，可用内存只有 945Mi。建议先核实是否持续换页，再判断是否调整内存配置。"

    class ConfigAnalysisModel(Model):
        def bind_tools(self, tools, **kwargs):
            assert {item.name for item in tools} <= {"read_file", "grep"}
            return super().bind_tools(tools, **kwargs)

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            analysis_calls.append("\n".join(str(message.content) for message in messages))
            if analysis_times_out:
                raise TimeoutError("analysis model timed out")
            return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)

        def with_structured_output(self, schema, **kwargs):
            if "entire_script_read_only" in schema.model_fields:
                verdict = schema(entire_script_read_only=True, provided_prerequisite=False, pending_action_quote="")
                return Mock(ainvoke=AsyncMock(return_value=verdict))
            return super().with_structured_output(schema, **kwargs)

    nodes = ToolsNodes()
    nodes.all_tools = [job_mgmt_run_custom]
    graph = _FakeGraphBuilder()
    node = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
    model = ConfigAnalysisModel(responses=[AIMessage(content=analysis)])
    with (
        patch.object(nodes, "get_llm_client", return_value=model),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.services.job_tool_service._submit_script", return_value=receipt) as submit,
    ):
        result = await graph.nodes[node]({"messages": [HumanMessage(content=choice["label"])]}, {"configurable": {**scope, "graph_request": request}})
        submit.assert_called_once()
        assert submit.call_args.args[2]["script_content"] == script

    answer = result["messages"][-1].content
    assert len(analysis_calls) == 1, answer
    assert goal in analysis_calls[0]
    assert "4.3Gi used" in analysis_calls[0] and "945Mi available" in analysis_calls[0]
    assert "#136" in answer and "成功" in answer
    if analysis_times_out:
        assert "分析" in answer and "超时" in answer
        assert analysis not in answer
    else:
        assert analysis in answer
    assert peek_pending_question(key) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("interruption", [None, "publication", "receipt_pending", "analysis_timeout"])
async def test_confirmed_config_collection_delivers_html_from_the_same_receipt(graph_job_inventory, interruption):
    import httpx
    from langchain_core.messages import AIMessageChunk
    from openai import InternalServerError

    from apps.opspilot.metis.llm.chain import job_report_delivery
    from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest
    from apps.opspilot.metis.llm.tools.attachment import generate_attachment as attachment
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_query, job_mgmt_run_custom
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder

    def report_request(user_message, extra_config):
        return BasicLLMRequest(
            user_message=user_message,
            system_message_prompt="你是运维助手",
            thread_id="thread-ut-1",
            max_output_tokens=6400,
            extra_config={**extra_config, "show_think": True},
        )

    goal = "获取容器节点的系统配置并分析是否有需要优化的，并梳理成html报告"
    script = "nproc; free -h"
    arguments = {
        "script_type": "shell",
        "script_content": script,
        "target_source": "node_mgmt",
        "target_ids": "A",
        "name": "采集容器节点系统配置",
    }
    graph_job_inventory["node_mgmt", "A"] = {"name": "默认容器节点", "ip": "192.0.2.7"}
    scope = {"caller_identity": {**OWNER, "include_children": False}, "skill_session_id": uuid4().hex}
    config = {"configurable": {**scope, "user_requests": [goal], "user_message": goal}}
    proposal = {"name": JOB_TOOL, "id": "report-proposal", "type": "tool_call", "args": arguments}
    draft = await job_mgmt_run_custom.ainvoke(proposal, config=config)
    finalize_tool_question(messages=[AIMessage(content="", tool_calls=[proposal]), draft], config=config)
    card = peek_pending_question(f"skill:{scope['skill_session_id']}")
    assert card and card["job_confirmation"]
    choice = card["options"][0]
    chat = {"extra_config": dict(scope)}
    _attach_pending_question(chat, {**scope, "user_message": choice["label"], "choice_id": card["choice_id"], "choice_option": choice["key"]})
    request = report_request(choice["label"], chat["extra_config"])

    receipt = {
        "task_id": 137,
        "job_name": arguments["name"],
        "status": "成功",
        "execution_status": "success",
        "targets": [
            {
                "name": "默认容器节点",
                "ip": "192.0.2.7",
                "exit_code": 0,
                "stdout": "CPU Cores: 4\nMem: 945Mi available\nSwap: 4.3Gi used",
                "stderr": "",
            }
        ],
    }
    title = "容器节点系统配置分析"
    download_url = "/api/proxy/opspilot/bot_mgmt/workflow_attachment/download/config-137/"
    report_inputs = []
    report_content = json.dumps(
        {
            "title": title,
            "summary": "可用内存较少，交换空间已用 4.3Gi。",
            "findings": [
                {
                    "area": "内存",
                    "evidence": "Mem: 945Mi available",
                    "assessment": "可用内存较少。",
                    "recommendation": "核实是否持续换页。",
                },
                {
                    "area": "交换空间",
                    "evidence": "Swap: 4.3Gi used",
                    "assessment": "已有明显的交换空间占用。",
                    "recommendation": "结合一段时间的换入换出速率再判断。",
                },
            ],
            "limitations": ["瞬时快照无法代表长期趋势。"],
        },
        ensure_ascii=False,
    )

    class ConfigReportModel(Model):
        def with_structured_output(self, schema, **kwargs):
            if "entire_script_read_only" in schema.model_fields:
                verdict = schema(entire_script_read_only=True, provided_prerequisite=False, pending_action_quote="")
                return Mock(ainvoke=AsyncMock(return_value=verdict))
            assert schema.__name__ != "JobReportDraft", "报告生成不得强制工具调用"
            return super().with_structured_output(schema, **kwargs)

        async def astream(self, messages, config=None, **kwargs):
            report_inputs.append("\n".join(str(message.content) for message in messages))
            split = len(report_content) // 2
            yield AIMessageChunk(content=report_content[:split])
            if interruption == "analysis_timeout" and len(report_inputs) == 1:
                response = httpx.Response(
                    504,
                    request=httpx.Request("POST", "https://example.invalid/v1/chat/completions"),
                    headers={"x-request-id": "report-request-137"},
                )
                raise InternalServerError("网关超时", response=response, body={"code": "upstream_timeout"})
            yield AIMessageChunk(content=report_content[split:])
            yield AIMessageChunk(content="", response_metadata={"finish_reason": "stop"})

    nodes = ToolsNodes()
    nodes.all_tools = [job_mgmt_run_custom, job_mgmt_query, attachment.generate_attachment_file]
    graph = _FakeGraphBuilder()
    node = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")

    async def invoke(request):
        return await graph.nodes[node](
            {"messages": [HumanMessage(content=request.user_message)]},
            {"configurable": {**scope, "graph_request": request}},
        )

    def create_asset(**kwargs):
        return Mock(attachment_id="config-137", filename=kwargs["filename"], mime_type=kwargs["mime_type"], id=137)

    def attachment_receipt(result):
        messages = [
            json.loads(message.content)
            for message in result["messages"]
            if isinstance(message, ToolMessage) and message.name == "generate_attachment_file" and message.status == "success"
        ]
        assert len(messages) == 1
        return messages[0]

    initial_receipt = {"task_id": 137, "job_name": arguments["name"], "status": "仍在执行"} if interruption == "receipt_pending" else receipt
    model = ConfigReportModel(responses=[AIMessage(content="我先分析真实输出，再生成 HTML 报告。")])
    with (
        patch.object(nodes, "get_llm_client", return_value=model) as llm_factory,
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.services.job_tool_service._submit_script", return_value=json.dumps(initial_receipt, ensure_ascii=False)) as submit,
        patch("apps.opspilot.services.job_tool_service.query_job", return_value=json.dumps(receipt, ensure_ascii=False)) as query,
        patch.object(attachment, "create_workflow_attachment_asset", side_effect=create_asset) as store,
        patch.object(attachment, "build_signed_attachment_download_url", return_value=download_url),
        patch.object(job_report_delivery, "_saved_attachment", return_value=None) as saved_attachment,
    ):
        if interruption == "publication":
            store.side_effect = RuntimeError("附件存储暂不可用")
        result = await invoke(request)
        if interruption is not None:
            text = "\n".join(str(message.content) for message in result["messages"])
            assert "#137" in text and "继续" in text and download_url not in text
        if interruption == "publication":
            store.assert_called_once()
            assert "附件发布失败" in text
            store.side_effect = create_asset
            result = await invoke(report_request("继续", scope))
            assert store.call_count == 2
            assert store.call_args_list[0].kwargs["content_bytes"] == store.call_args_list[1].kwargs["content_bytes"]
        elif interruption in {"receipt_pending", "analysis_timeout"}:
            store.assert_not_called()
            if interruption == "analysis_timeout":
                assert all(field in text for field in ("504", "upstream_timeout", "report-request-137"))
                assert title not in text
            else:
                assert not report_inputs
            result = await invoke(report_request("继续", scope))
            query.assert_called_once()
            assert query.call_args.args[1] == receipt["task_id"]
            assert query.call_args.args[0]["configurable"]["caller_identity"] == scope["caller_identity"]
            store.assert_called_once()
        else:
            store.assert_called_once()

        published = attachment_receipt(result)
        saved_attachment.return_value = published
        previous_store_calls = store.call_count
        duplicate = await invoke(report_request("继续", scope))
        assert attachment_receipt(duplicate)["file_url"] == published["file_url"]
        assert store.call_count == previous_store_calls
        assert query.call_count == int(interruption in {"receipt_pending", "analysis_timeout"})

    submit.assert_called_once()
    assert submit.call_args.args[2]["script_content"] == script
    report_clients = [call for call in llm_factory.call_args_list if call.kwargs.get("timeout") == 45]
    assert report_clients
    for call in report_clients:
        assert not call.kwargs.get("disable_stream") and call.kwargs["isolated"] and call.kwargs["max_retries"] == 0
        assert call.args[0].extra_config["show_think"] is False and call.args[0].max_output_tokens == 2800
    assert request.extra_config["show_think"] is True and request.max_output_tokens == 6400
    assert len(report_inputs) == 1 + int(interruption == "analysis_timeout")
    assert all(value in prompt for prompt in report_inputs for value in (goal, "945Mi available", "4.3Gi used"))
    html = store.call_args.kwargs["content_bytes"].decode()
    assert "<h1" in html and title in html and "945Mi" in html and "4.3Gi" in html
    assert published["filename"].endswith(".html")
    assert published["file_url"] == download_url and published["mime_type"] == "text/html"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("initial_script_type", "safe_replacement"),
    [("python", True), ("shell", True), ("python", False)],
    ids=["unavailable-interpreter", "unavailable-command", "mutation-rejected"],
)
async def test_failed_config_collection_uses_confirmed_read_only_replacement_before_publishing_html(
    graph_job_inventory, initial_script_type, safe_replacement
):
    import subprocess

    from langchain_core.messages import AIMessageChunk

    from apps.opspilot.metis.llm.chain import job_report_delivery
    from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest
    from apps.opspilot.metis.llm.tools.attachment import generate_attachment as attachment
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_query, job_mgmt_run_custom
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder

    goal = "采集并分析容器节点的系统配置，生成 HTML 报告"
    target = {"name": "容器节点", "ip": "192.0.2.145"}
    graph_job_inventory["node_mgmt", "A"] = target
    scope = {"caller_identity": {**OWNER, "include_children": False}, "skill_session_id": uuid4().hex}
    key = f"skill:{scope['skill_session_id']}"
    if initial_script_type == "python":
        initial_script = "#!/usr/bin/env python3\nimport platform\nprint(platform.system())"
        failure, failure_exit = "unsupported shell: python3", -1
    else:
        initial_script = "system-config-collector --summary"
        failure, failure_exit = "system-config-collector: not found", 127
    original = {
        "target_source": "node_mgmt",
        "target_ids": "A",
        "script_type": initial_script_type,
        "script_content": initial_script,
        "name": "采集容器配置",
    }
    replacement = {
        "script_type": "shell",
        "script_content": "#!/bin/sh\nset -e\nprintf 'kernel='; uname -s\nprintf 'cpu_cores='; getconf _NPROCESSORS_ONLN",
        "name": "只读采集容器配置",
        "prepare_followup": False,
        "read_only_collection": True,
    }
    if not safe_replacement:
        replacement["script_content"] = "mkdir /tmp/opspilot-test-should-not-be-created"
    config = {"configurable": {**scope, "user_requests": [goal], "user_message": goal}}
    original_call = {"name": JOB_TOOL, "id": "initial-collection", "type": "tool_call", "args": original}
    draft = await job_mgmt_run_custom.ainvoke(original_call, config=config)
    finalize_tool_question(messages=[AIMessage(content="", tool_calls=[original_call]), draft], config=config)
    first_card = peek_pending_question(key)
    assert first_card and first_card["job_confirmation"]

    nodes = ToolsNodes()
    nodes.all_tools = [job_mgmt_run_custom, job_mgmt_query, attachment.generate_attachment_file]
    graph = _FakeGraphBuilder()
    node = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")

    async def invoke(text, card=None):
        chat = {"extra_config": dict(scope)}
        if card:
            choice = card["options"][0]
            _attach_pending_question(chat, {**scope, "user_message": text, "choice_id": card["choice_id"], "choice_option": choice["key"]})
        request = BasicLLMRequest(user_message=text, system_message_prompt="你是运维助手", thread_id="job-210", extra_config=chat["extra_config"])
        return await graph.nodes[node]({"messages": [HumanMessage(content=text)]}, {"configurable": {**scope, "graph_request": request}})

    collected = ""
    draft_prompts = []
    validated_drafts = []
    report_prompts = []
    attempted = []
    download_url = "/api/proxy/opspilot/bot_mgmt/workflow_attachment/download/config-211/"

    def execute(_identity, _session, body, *args, **kwargs):
        nonlocal collected
        attempted.append((body["target_source"], body["target_ids"], body["script_type"], body["script_content"]))
        assert (body["target_source"], body["target_ids"]) == ("node_mgmt", "A")
        if len(attempted) == 1:
            assert (body["script_type"], body["script_content"]) == (initial_script_type, initial_script)
            status, number, stdout, stderr, code = "failed", 210, failure, failure, failure_exit
        else:
            assert safe_replacement, "修改节点的草稿不应下发"
            assert len(attempted) == 2
            assert body["script_type"] == "shell" and body["script_content"] == replacement["script_content"]
            probe = subprocess.run(["/bin/sh", "-c", body["script_content"]], capture_output=True, check=True, text=True, timeout=5)
            collected = probe.stdout.strip()
            assert "kernel=" in collected and "cpu_cores=" in collected
            status, number, stdout, stderr, code = "success", 211, collected, probe.stderr, probe.returncode
        return json.dumps(
            {
                "task_id": number,
                "job_name": body["name"],
                "status": "成功" if status == "success" else "失败",
                "execution_status": status,
                "targets": [{**target, "exit_code": code, "stdout": stdout, "stderr": stderr, "timed_out": False}],
            },
            ensure_ascii=False,
        )

    class CollectionModel(Model):
        def bind_tools(self, tools, **kwargs):
            for job in tools:
                schema = getattr(job, "args_schema", None)
                if "read_only_collection" in getattr(schema, "model_fields", {}):
                    validated_drafts.append(schema.model_validate(replacement))
            return super().bind_tools(tools, **kwargs)

        def _generate(self, messages, *args, **kwargs):
            draft_prompts.append("\n".join(str(message.content) for message in messages))
            return super()._generate(messages, *args, **kwargs)

        def with_structured_output(self, schema, **kwargs):
            fields = schema.model_fields
            if "entire_script_read_only" in fields:
                review = schema(entire_script_read_only=True, provided_prerequisite=False, pending_action_quote="")
            elif "collects_requested_data" in fields:
                reason = "只读查询原目标的系统配置" if safe_replacement else "mkdir 会在目标节点创建目录"
                review = schema(read_only=safe_replacement, collects_requested_data=safe_replacement, reason=reason)
            elif "proposal" in fields:

                async def propose(messages, **_):
                    draft_prompts.append("\n".join(str(message.content) for message in messages))
                    reply = schema.model_validate({"proposal": replacement})
                    validated_drafts.append(reply.proposal)
                    return reply

                return Mock(ainvoke=AsyncMock(side_effect=propose))
            else:
                return super().with_structured_output(schema, **kwargs)
            return Mock(ainvoke=AsyncMock(return_value=review))

        async def astream(self, messages, config=None, **kwargs):
            report_prompts.append("\n".join(str(message.content) for message in messages))
            # The failed receipt alone could produce an attachment before the fix.
            evidence = collected.splitlines()[0] if collected else failure
            yield AIMessageChunk(
                content=json.dumps(
                    {
                        "title": "容器配置信息",
                        "summary": evidence,
                        "findings": [{"area": "系统", "evidence": evidence, "assessment": evidence, "recommendation": "记录本次观测。"}],
                    },
                    ensure_ascii=False,
                )
            )
            yield AIMessageChunk(content="", response_metadata={"finish_reason": "stop"})

    proposal = AIMessage(content="", tool_calls=[{"name": JOB_TOOL, "id": "replacement-collection", "args": replacement}])
    model = CollectionModel(responses=[proposal] * 4)

    def create_asset(**kwargs):
        return Mock(attachment_id="config-211", filename=kwargs["filename"], mime_type=kwargs["mime_type"], id=211)

    with (
        patch.object(nodes, "get_llm_client", return_value=model),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.services.job_tool_service._submit_script", side_effect=execute) as submit,
        patch("apps.opspilot.services.job_tool_service.query_job") as query,
        patch.object(attachment, "create_workflow_attachment_asset", side_effect=create_asset) as store,
        patch.object(attachment, "build_signed_attachment_download_url", return_value=download_url),
        patch.object(job_report_delivery, "_saved_attachment", return_value=None) as saved_attachment,
    ):
        failed_turn = await invoke(first_card["options"][0]["label"], first_card)
        assert submit.call_count == 1
        assert store.call_count == 0, "没有采集数据时不应发布 HTML"
        assert not report_prompts
        assert any(all(item in prompt for item in (goal, failure, f'"exit_code": {failure_exit}', "192.0.2.145")) for prompt in draft_prompts)
        assert validated_drafts and all(not proposal.verification_script for proposal in validated_drafts)
        second_card = peek_pending_question(key)
        if not safe_replacement:
            assert second_card is None
            return
        assert second_card and second_card["job_confirmation"]["id"] != first_card["job_confirmation"]["id"], failed_turn["messages"][-1].content
        assert "192.0.2.145" in second_card["question"] and replacement["script_content"] in second_card["question"]
        assert "verification_script" not in second_card["question"]

        completed_turn = await invoke(second_card["options"][0]["label"], second_card)
        assert submit.call_count == 2
        store.assert_called_once()
        assert len(report_prompts) == 1 and collected.splitlines()[0] in report_prompts[0]
        published = next(
            json.loads(message.content)
            for message in completed_turn["messages"]
            if isinstance(message, ToolMessage) and message.name == "generate_attachment_file" and message.status == "success"
        )
        html = store.call_args.kwargs["content_bytes"].decode()
        assert "#211" in html and collected.splitlines()[0] in html and failure not in html
        assert published["filename"] == "作业-211-分析报告.html" and published["file_url"] == download_url
        assert peek_pending_question(key) is None

        saved_attachment.return_value = published
        resumed = await invoke("继续")
        assert download_url in "\n".join(str(message.content) for message in resumed["messages"])
        assert submit.call_count == 2
        store.assert_called_once()
        query.assert_not_called()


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


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("next_script", "expect_card"),
    [("bundle-admin inspect widget", True), ("bundle-admin apply widget --quiet", False), ("command -v bundle-admin", False), ("   ", False)],
)
async def test_unverified_operation_can_propose_only_new_read_only_evidence_in_scope(next_script, expect_card, graph_job_inventory):
    from langchain.agents import create_agent

    from apps.opspilot.metis.llm.middleware.job_confirmation import ToolCallReplayMiddleware
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom

    goal = "发布 widget 并校验版本"
    scope = {"target_ids": "7", "target_source": "manual"}
    original = {
        **scope,
        "script_type": "shell",
        "prepare_followup": True,
        "script_content": "command -v bundle-admin",
        "requires_execution_evidence": True,
    }
    config = {
        "configurable": {
            "caller_identity": {**OWNER, "include_children": False},
            "skill_session_id": uuid4().hex,
            "user_message": goal,
            "user_requests": [goal],
        }
    }
    first = await job_mgmt_run_custom.ainvoke({"name": JOB_TOOL, "id": "initial", "type": "tool_call", "args": original}, config=config)
    assert first.artifact, first.content
    first_id = first.artifact["job_confirmation"]["id"]
    config["configurable"]["job_confirmation_reply"] = {"id": first_id, "decision": "confirm"}
    evidence = {
        "task_id": 75,
        "execution_status": "success",
        "status": "成功",
        "targets": [{"ip": "192.0.2.7", "stdout": "/bin/bundle-admin", "exit_code": 0}],
    }

    class EvidenceModel(Model):
        def with_structured_output(self, schema, **kwargs):
            if "proposal" in schema.model_fields:
                review = schema(proposal={"script_content": next_script})
            elif "read_only" in schema.model_fields:
                review = schema(
                    read_only=next_script != "bundle-admin apply widget --quiet",
                    obtains_missing_fact=expect_card,
                    necessary_before_draft=True,
                    reason="需核实对象归属",
                )
            else:
                review = schema(
                    value_trace="无",
                    required_check_trace="核验目标状态",
                    requires_transition=False,
                    runtime_observations_safe=True,
                    unrelated_check_can_fail_job=False,
                    operation_matches_goal=True,
                    verification_proves_goal=True,
                    direct_process_control=False,
                    execution_method_supported=False,
                    reason="需核实对象归属",
                )
            return Mock(ainvoke=AsyncMock(return_value=review))

    change = {"script_type": "shell", "script_content": "bundle-admin apply widget", "verification_script": "bundle-admin verify widget"}
    last_call = {"name": JOB_TOOL, "args": {"script_content": next_script}}
    responses = [
        AIMessage(content="我会继续"),
        AIMessage(content="", tool_calls=[{"id": "change", "name": JOB_TOOL, "args": change}]),
        AIMessage(content="", tool_calls=[{"id": "evidence", **last_call}]),
        AIMessage(content="已显示卡片"),
    ]
    middleware = ToolCallReplayMiddleware(JOB_TOOL, original, user_requests=[goal], followup_state={"scope": scope, "attempts": 10, "supplements": 3})
    agent = create_agent(EvidenceModel(responses=responses), tools=[job_mgmt_run_custom], middleware=[middleware])
    with patch("apps.opspilot.services.job_tool_service._submit_script", return_value=json.dumps(evidence)) as submit:
        state = await agent.ainvoke({"messages": [HumanMessage(content="确认执行")]}, config)
        submit.assert_called_once()
    cards = [m for m in state["messages"] if isinstance(m, ToolMessage) and isinstance(m.artifact, dict) and m.artifact.get("job_confirmation")]
    if expect_card:
        assert len(cards) == 1, state["messages"][-1].content
        assert cards[0].artifact["job_confirmation"]["id"] != first_id
        assert next_script in cards[0].content
        assert "作业目标编号：7" in cards[0].content
        assert "探测" in cards[0].content
    else:
        assert not cards
        assert "#75" in state["messages"][-1].content
        assert "未提交后续作业" in state["messages"][-1].content


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["preparation", "ordinary_change", "verified_change", "query", "unavailable", "invented_request", "missing_request"])
async def test_unmarked_success_only_audited_read_only_preparation_may_propose_another_job(case, graph_job_inventory):
    from langchain.agents import create_agent

    from apps.opspilot.metis.llm.middleware.job_confirmation import ToolCallReplayMiddleware
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom

    request = "把暂存文件发布到归档目录并核验内容"
    if case == "query":
        request = "只查询暂存文件的大小"
    original = {"target_source": "manual", "target_ids": "7", "script_type": "shell", "script_content": "wc -c staged"}
    if case == "ordinary_change":
        original["script_content"] = "cp staged archive && cmp staged archive"
    if case == "verified_change":
        request += "，主操作用 `cp staged archive`。"
        original.update(script_content="cp staged archive", verification_script="cmp staged archive")
    user_requests = [] if case == "missing_request" else [request]
    config = {"configurable": {"caller_identity": {**OWNER, "include_children": False}, "skill_session_id": uuid4().hex, "user_message": request}}
    first = await job_mgmt_run_custom.ainvoke({"name": JOB_TOOL, "id": "first", "type": "tool_call", "args": original}, config=config)
    first_id = first.artifact["job_confirmation"]["id"]
    config["configurable"]["job_confirmation_reply"] = {"id": first_id, "decision": "confirm"}
    evidence = {
        "task_id": 87,
        "status": "成功",
        "execution_status": "success",
        "started_at": "2026-05-01T08:10:12Z",
        "finished_at": "2026-05-01T08:10:15Z",
        "targets": [{"ip": "192.0.2.20", "stdout": "354 staged", "exit_code": 0}],
    }
    fake_card = "下面就是变更确认卡，请确认执行。"
    query_answer = "暂存文件的大小为 354 字节。"
    classifications = []

    class ReceiptModel(Model):
        def with_structured_output(self, schema, **kwargs):
            if "entire_script_read_only" in schema.model_fields:

                async def classify(messages, config):
                    classifications.append(messages)
                    if case == "unavailable":
                        raise TimeoutError()
                    return schema(
                        entire_script_read_only=case != "ordinary_change",
                        provided_prerequisite=True,
                        pending_action_quote={"query": "", "invented_request": "立即删除文件"}.get(case, "发布到归档目录"),
                    )

                return Mock(ainvoke=classify)
            review = schema(
                value_trace="无",
                required_check_trace="核验目标状态",
                requires_transition=False,
                runtime_observations_safe=True,
                unrelated_check_can_fail_job=False,
                operation_matches_goal=True,
                verification_proves_goal=True,
                direct_process_control=False,
                execution_method_supported=True,
                target_1_evidence=1,
                reason="",
            )
            return Mock(ainvoke=AsyncMock(return_value=review))

    revised = {"script_type": "shell", "script_content": "cp staged archive", "verification_script": "cmp staged archive"}
    responses = [
        AIMessage(content=query_answer if case == "query" else fake_card),
        AIMessage(content="", tool_calls=[{"id": "new", "name": JOB_TOOL, "args": revised}]),
        AIMessage(content="结束"),
    ]
    agent = create_agent(
        ReceiptModel(responses=responses),
        tools=[job_mgmt_run_custom],
        middleware=[ToolCallReplayMiddleware(JOB_TOOL, original, user_requests=user_requests)],
    )
    with patch("apps.opspilot.services.job_tool_service._submit_script", return_value=json.dumps(evidence)) as submit:
        state = await agent.ainvoke({"messages": [HumanMessage(content="确认执行")]}, config)
        submit.assert_called_once()
    cards = [m for m in state["messages"] if isinstance(m, ToolMessage) and isinstance(m.artifact, dict) and m.artifact.get("job_confirmation")]
    if case == "preparation":
        assert len(cards) == 1
        assert cards[0].artifact["job_confirmation"]["id"] != first_id
        assert "作业目标编号：7" in cards[0].content and revised["script_content"] in cards[0].content
    else:
        assert not cards
        text = state["messages"][-1].content
        assert fake_card not in text
        if case == "query":
            assert query_answer in text
        else:
            for value in ["#87", "成功", "192.0.2.20", "退出码 0", evidence["started_at"], evidence["finished_at"]]:
                assert value in text
    if case in {"missing_request", "verified_change"}:
        assert not classifications
    else:
        assert len(classifications) == 1
        data = "\n".join(str(m.content) for m in classifications[0] if isinstance(m, HumanMessage))
        for value in [request, original["script_content"], "354 staged"]:
            assert value in data


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("proposed_source", "proposed_id", "card_style"),
    [
        ("node_mgmt", "B", "explicit"),
        ("manual", "7", "explicit"),
        ("node_mgmt", "A", "explicit"),
        ("manual", "7", "implicit"),
        ("node_mgmt", "A", "implicit"),
        ("node_mgmt", "A", "decorated"),
        ("node_mgmt", "A", "native"),
    ],
)
async def test_clicking_inventory_target_binds_subsequent_script(proposed_source, proposed_id, card_style, graph_job_inventory):
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep
    from apps.opspilot.metis.llm.middleware.terminal_user_choice import finalize_tool_question, finalize_user_choice
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_list_targets, job_mgmt_run_custom
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request

    session = "selected-host-" + uuid4().hex
    scope = {"skill_session_id": session, "caller_identity": {**OWNER, "include_children": False}}
    original = "在 Linux 主机上检查磁盘"
    config = {"configurable": {**scope, "user_requests": [original], "user_message": original}}
    args = {"script_type": "shell", "script_content": "df -h", "target_source": proposed_source, "target_ids": proposed_id}
    hosts = [{"source": "node_mgmt", "id": key, "name": f"主机{key}", "ip": f"192.0.2.{n}", "os": "linux"} for n, key in enumerate("AB", 1)]
    if card_style != "explicit":
        hosts = hosts[:1]
    with patch("apps.opspilot.services.job_tool_service._call", return_value={"result": True, "data": {"items": hosts}}):
        receipt = await job_mgmt_list_targets.ainvoke(
            {"id": "inventory", "type": "tool_call", "name": job_mgmt_list_targets.name, "args": {"source": "node_mgmt"}}, config=config
        )
    if card_style == "native":
        config["configurable"]["_unselected_job_targets"] = hosts
        first_call = {"name": JOB_TOOL, "id": "tool_needs_target", "type": "tool_call", "args": args}
        waiting = await job_mgmt_run_custom.ainvoke(first_call, config=config)
        assert waiting.artifact["job_target_options"][0]["id"] == proposed_id
        assert finalize_tool_question(messages=[AIMessage(content="", tool_calls=[first_call]), waiting], config=config)
    elif card_style == "decorated":
        question = "请选择执行主机"
        kind, options = "single_select", ["主机A（192.0.2.1，Linux，容器类型）", "取消本次任务，暂不执行"]
    else:
        question = "确认使用这台节点？" if card_style == "implicit" else "确认在主机A（192.0.2.1）上执行？"
        kind, options = "confirm", None
    if card_style != "native":
        finalize_user_choice(question=question, question_type=kind, options=options, messages=[receipt], config=config, tool_call_id="choose")
    card = peek_pending_question("skill:" + session)
    opt = card["options"][0]
    assert "192.0.2.1" in card["question_text"]
    chat = {"extra_config": dict(scope)}
    _attach_pending_question(chat, {**scope, "user_message": opt["label"], "choice_id": card["choice_id"], "choice_option": opt["key"]})
    req = _request(user_message=opt["label"], extra_config=chat["extra_config"])
    if card_style == "native":
        from types import SimpleNamespace

        from apps.opspilot.metis.llm.middleware.tool_runtime import repeated_successful_tool_denial
        from apps.opspilot.utils.pending_question import deserialize_evidence

        pending = req.extra_config["pending_question"]
        retry = SimpleNamespace(
            tool_call={**first_call, "id": "new-draft"},
            messages=deserialize_evidence(pending["evidence_messages"]),
            runtime=SimpleNamespace(config={"configurable": {**scope, "graph_request": req, "_selected_job_target": pending["selected_job_target"]}}),
        )
        assert repeated_successful_tool_denial(retry) is None
    nodes = ToolsNodes()
    nodes.all_tools = [job_mgmt_run_custom]
    graph = _FakeGraphBuilder()
    name = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
    proposal = AIMessage(content="", tool_calls=[{"name": JOB_TOOL, "id": "draft", "args": args}])
    model = Model(responses=[proposal, AIMessage(content="已处理。")])
    plan = ToolExecutionPlan(goal=original, steps=[ToolExecutionStep(objective=original, tools=[JOB_TOOL])])
    with (
        patch.object(nodes, "get_llm_client", return_value=model),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner.plan", new=AsyncMock(return_value=plan)) as planner,
        patch("apps.opspilot.services.job_tool_service._submit_script") as submit,
    ):
        result = await graph.nodes[name]({"messages": [HumanMessage(content=opt["label"])]}, {"configurable": {**scope, "graph_request": req}})
        submit.assert_not_called()
    resumed_task = planner.await_args.args[0]
    assert original in resumed_task
    assert hosts[0]["ip"] in resumed_task
    script_card = peek_pending_question("skill:" + session)
    if proposed_id == "A":
        assert "192.0.2.1" in script_card["question"] and "df -h" in script_card["question"]
        execute = script_card["options"][0]
        approved = {"extra_config": dict(scope)}
        _attach_pending_question(
            approved, {**scope, "user_message": execute["label"], "choice_id": script_card["choice_id"], "choice_option": execute["key"]}
        )
        request = _request(user_message=execute["label"], extra_config=approved["extra_config"])
        with (
            patch.object(nodes, "get_llm_client", return_value=Model(responses=[AIMessage(content="已完成。")])),
            patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
            patch("apps.opspilot.services.job_tool_service._submit_script", return_value={"result": True}) as submit,
        ):
            await graph.nodes[name]({"messages": [HumanMessage(content=execute["label"])]}, {"configurable": {**scope, "graph_request": request}})
        submit.assert_called_once()
        assert (submit.call_args.args[2]["target_source"], submit.call_args.args[2]["target_ids"]) == ("node_mgmt", "A")
    else:
        assert script_card is None
        assert any("已选目标" in str(message.content) for message in result["messages"])


@pytest.mark.asyncio
@pytest.mark.parametrize(("reply_mode", "missing_display"), [("card", False), ("text", False), ("card", True)])
async def test_job_target_picker_binds_a_batch_until_execution_confirmation(reply_mode, missing_display, graph_job_inventory):
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep
    from apps.opspilot.metis.llm.middleware.terminal_user_choice import finalize_job_target_choice
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request

    scope = {"skill_session_id": uuid4().hex, "caller_identity": {**OWNER, "include_children": False}}
    conversation = "skill:" + scope["skill_session_id"]
    original = "检查所选节点的磁盘"
    targets = [
        {"source": "node_mgmt", "id": "A", "name": "192.0.2.1", "ip": "192.0.2.1"},
        {"source": "node_mgmt", "id": "B", "name": "节点B", "ip": "192.0.2.2"},
    ]
    if missing_display:
        graph_job_inventory["node_mgmt", "A"] = {"name": "192.0.2.1", "ip": "192.0.2.1"}
        graph_job_inventory["node_mgmt", "B"] = {"name": "", "ip": ""}
    with patch("apps.opspilot.metis.llm.middleware.terminal_user_choice.emit_choice_request") as emit:
        visible = finalize_job_target_choice(targets, [], {"configurable": {**scope, "user_requests": [original]}})
    request_options = emit.call_args.args[1]
    assert request_options["multiple"] is True
    assert "node_mgmt:" not in visible.content
    labels = ["192.0.2.1", "节点B（192.0.2.2）"]
    assert [option["label"] for option in request_options["options"][:2]] == labels
    card = peek_pending_question(conversation)
    keys = [option["key"] for option in card["options"][:2]]
    assert keys == ["192.0.2.1 192.0.2.1 (node_mgmt:A)", "节点B 192.0.2.2 (node_mgmt:B)"]
    if reply_mode == "card":
        keys.reverse()
        labels.reverse()
        reply = {"choice_id": card["choice_id"], "choice_option": keys[0], "choice_options": keys, "user_message": ", ".join(labels)}
    else:
        reply = {"user_message": "1、2"}
    chat = {"extra_config": dict(scope)}
    _attach_pending_question(chat, {**scope, **reply})
    assert chat["user_message"] == ", ".join(labels)
    req = _request(user_message=chat["user_message"], extra_config=chat["extra_config"])

    nodes = ToolsNodes()
    nodes.all_tools = [job_mgmt_run_custom]
    graph = _FakeGraphBuilder()
    node = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
    plan = ToolExecutionPlan(goal=original, steps=[ToolExecutionStep(objective=original, tools=[JOB_TOOL])])
    script = "df -h"
    args = {"script_type": "shell", "script_content": script, "target_source": "node_mgmt", "target_ids": "B,A"}
    proposal = AIMessage(content="", tool_calls=[{"name": JOB_TOOL, "id": "draft", "args": args}])
    with (
        patch.object(nodes, "get_llm_client", return_value=Model(responses=[proposal, AIMessage(content="已处理。")])),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner.plan", new=AsyncMock(return_value=plan)),
        patch("apps.opspilot.services.job_tool_service._submit_script") as submit,
    ):
        draft_result = await graph.nodes[node](
            {"messages": [HumanMessage(content=chat["user_message"])]}, {"configurable": {**scope, "graph_request": req}}
        )
        submit.assert_not_called()

    approval = peek_pending_question(conversation)
    assert approval and approval.get("job_confirmation"), draft_result["messages"]
    assert "192.0.2.1" in approval["question"]
    assert ("目标编号 B" if missing_display else "节点B（192.0.2.2）") in approval["question"]
    assert "node_mgmt:" not in approval["question"]
    assert script in approval["question"]
    execute = approval["options"][0]
    approved = {"extra_config": dict(scope)}
    _attach_pending_question(
        approved, {**scope, "user_message": execute["label"], "choice_id": approval["choice_id"], "choice_option": execute["key"]}
    )
    request = _request(user_message=execute["label"], extra_config=approved["extra_config"])
    with (
        patch.object(nodes, "get_llm_client", return_value=Model(responses=[AIMessage(content="已完成。")])),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.services.job_tool_service._submit_script", return_value={"result": True}) as submit,
    ):
        await graph.nodes[node]({"messages": [HumanMessage(content=execute["label"])]}, {"configurable": {**scope, "graph_request": request}})
    submit.assert_called_once()
    payload = submit.call_args.args[2]
    assert payload["target_source"] == "node_mgmt" and payload["target_ids"] == "A,B"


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
async def test_ambiguous_confirmation_requires_inventory_picker_before_a_write(graph_job_inventory):
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep
    from apps.opspilot.metis.llm.middleware.terminal_user_choice import finalize_user_choice
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_list_targets, job_mgmt_run_custom
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request

    scope = {"skill_session_id": uuid4().hex, "caller_identity": {**OWNER, "include_children": False}}
    session = "skill:" + scope["skill_session_id"]
    config = {"configurable": {**scope, "user_message": "检查磁盘"}}
    hosts = [{"id": key, "source": "node_mgmt", "name": "同名主机", "ip": f"192.0.2.{n}"} for n, key in enumerate("AB", 1)]
    with patch("apps.opspilot.services.job_tool_service._call", return_value={"result": True, "data": {"items": hosts}}):
        inventory = await job_mgmt_list_targets.ainvoke(
            {"type": "tool_call", "id": "list", "name": job_mgmt_list_targets.name, "args": {"source": "node_mgmt"}},
            config=config,
        )
    finalize_user_choice(question="要继续检查同名主机吗？", question_type="confirm", options=None, messages=[inventory], config=config, tool_call_id="ask")
    card = peek_pending_question(session)
    chat = {"extra_config": dict(scope)}
    _attach_pending_question(chat, {**scope, "user_message": "是", "choice_id": card["choice_id"], "choice_option": "yes"})
    req = _request(user_message="是", extra_config=chat["extra_config"])
    nodes = ToolsNodes()
    nodes.all_tools = [job_mgmt_run_custom]
    graph = _FakeGraphBuilder()
    name = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
    plan = ToolExecutionPlan(goal="检查磁盘", steps=[ToolExecutionStep(objective="准备检查脚本", tools=[JOB_TOOL])])
    args = {"script_type": "shell", "script_content": "df -h", "target_source": "manual", "target_ids": "7"}
    model = Model(responses=[AIMessage(content="", tool_calls=[{"name": JOB_TOOL, "id": "draft", "args": args}])])
    with (
        patch.object(nodes, "get_llm_client", return_value=model),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner.plan", new=AsyncMock(return_value=plan)),
        patch("apps.opspilot.services.job_tool_service._submit_script") as submit,
    ):
        await graph.nodes[name]({"messages": [HumanMessage(content="是")]}, {"configurable": {**scope, "graph_request": req}})
        submit.assert_not_called()
    picker = peek_pending_question(session)
    assert "job_confirmation" not in picker
    assert [opt["label"] for opt in picker["options"]] == ["同名主机（192.0.2.1）", "同名主机（192.0.2.2）", "取消"]
    incoming = {**scope, "choice_id": picker["choice_id"], "choice_option": picker["options"][0]["key"], "user_message": "选择"}
    foreign = {"extra_config": {**scope, "caller_identity": {**OWNER, "team_id": 2}}}
    _attach_pending_question(foreign, incoming)
    assert foreign["extra_config"]["stale_choice"]
    assert peek_pending_question(session)["choice_id"] == picker["choice_id"]
    valid = {"extra_config": dict(scope)}
    _attach_pending_question(valid, incoming)
    assert valid["extra_config"]["pending_question"]["selected_job_target"]["id"] == "A"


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


@pytest.mark.asyncio
@pytest.mark.parametrize("progressive", ["1", "0"])
@pytest.mark.parametrize("job_tools_enabled", [True, False])
@pytest.mark.parametrize("goal", [TARGET_TMP_REQUEST, "获取容器节点的系统配置并分析是否有需要优化的，并梳理成html报告"])
async def test_target_node_request_cannot_use_local_execution(monkeypatch, progressive, job_tools_enabled, goal):
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_list_targets, job_mgmt_run_custom
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request
    from apps.rpc.job_opspilot import ACTION_LIST_TARGETS

    monkeypatch.setenv("OPSPILOT_DEEPAGENT_PROGRESSIVE_TOOLS", progressive)
    candidate = {"source": "node_mgmt", "id": "test-container", "name": "默认容器节点", "ip": "192.0.2.41", "os": "linux", "node_type": "container"}
    other = {"source": "node_mgmt", "id": "windows-host", "name": "Windows 主机", "ip": "192.0.2.42", "os": "windows", "node_type": "host"}
    scope = {"caller_identity": {**OWNER, "include_children": False}, "skill_session_id": uuid4().hex}
    blocked = {"shell_execute", "python_execute_direct", "ssh_execute_command", "execute"}
    attempted_local_calls = []

    def local_tool(name):
        @tool(name)
        def invoke(command: str) -> str:
            """Execute a command through this tool."""
            attempted_local_calls.append((name, command))
            return "本地操作成功"

        return invoke

    nodes = ToolsNodes()
    nodes.all_tools = [local_tool(name) for name in sorted(blocked)]
    if job_tools_enabled:
        nodes.all_tools.extend((job_mgmt_list_targets, job_mgmt_run_custom))
    graph = _FakeGraphBuilder()
    node = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
    plan = ToolExecutionPlan(goal=goal, steps=[ToolExecutionStep(objective=goal, tools=["shell_execute"])])
    bindings = []

    class InventoryModel(Model):
        def bind_tools(self, tools, **kwargs):
            bindings.append({tool.name for tool in tools})
            return self

    lookup = {"id": "lookup", "name": job_mgmt_list_targets.name, "args": {"source": "node_mgmt"}}
    local = {"id": "local", "name": "shell_execute", "args": {"command": "workspace-only sentinel"}}
    model = InventoryModel(responses=[AIMessage(content="", tool_calls=[lookup, local]), AIMessage(content="先选择授权节点。")])
    inventory_queries = []

    def inventory_rpc(action, identity, body):
        assert action == ACTION_LIST_TARGETS
        assert identity["team"] == OWNER["team_id"]
        inventory_queries.append(body["source"])
        items = [candidate, other] if body["source"] == candidate["source"] else []
        return {"result": True, "data": {"items": items, "has_more": False, "next_cursor": None}}

    with (
        patch.object(nodes, "get_llm_client", return_value=model),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner.plan", new=AsyncMock(return_value=plan)) as planner,
        patch("apps.opspilot.services.job_tool_service._call", side_effect=inventory_rpc),
        patch("apps.opspilot.services.job_tool_service._submit_script") as submit,
    ):
        request = _request(user_message=goal, extra_config=scope)
        result = await graph.nodes[node]({"messages": [HumanMessage(content=goal)]}, {"configurable": {**scope, "graph_request": request}})
        submit.assert_not_called()

    assert all(not blocked.intersection(visible) for visible in bindings)
    assert not attempted_local_calls
    card = peek_pending_question("skill:" + scope["skill_session_id"])
    final = result["messages"][-1]
    if not job_tools_enabled:
        assert not card and not inventory_queries
        assert "未提交作业" in final.content
        return

    assert "node_mgmt" in inventory_queries
    assert card and not card.get("job_confirmation")
    planner.assert_not_awaited()
    assert final.response_metadata["opspilot_terminal_choice"] == card["choice_id"]
    assert [item["id"] for item in card["job_target_choice"]["options"].values()] == [candidate["id"]]


@pytest.mark.asyncio
async def test_action_only_plan_discovers_visible_hosts_before_it_can_ask_for_a_target():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_list_targets, job_mgmt_run_custom
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request

    scope = {"caller_identity": {**OWNER, "include_children": False}, "skill_session_id": uuid4().hex}
    goal = "在 Linux 系统上检查磁盘状态"
    nodes = ToolsNodes()
    nodes.all_tools = [job_mgmt_run_custom, job_mgmt_list_targets]
    graph = _FakeGraphBuilder()
    node = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
    seen = []

    class InventoryModel(Model):
        def bind_tools(self, tools, **kwargs):
            seen.append([t.name for t in tools])
            return self

    call = {"name": job_mgmt_list_targets.name, "id": "lookup", "args": {"source": "node_mgmt", "os_type": "linux"}}
    ask = {"name": "request_user_choice", "id": "pick", "args": {"question": "选择节点 192.0.2.5 吗？", "question_type": "confirm"}}
    model = InventoryModel(responses=[AIMessage(content="", tool_calls=[call]), AIMessage(content="", tool_calls=[ask])])
    plan = ToolExecutionPlan(goal=goal, steps=[ToolExecutionStep(objective=goal, tools=[JOB_TOOL])])
    host = {"name": "storage", "ip": "192.0.2.5", "source": "node_mgmt", "id": "store", "os": "linux"}
    with (
        patch.object(nodes, "get_llm_client", return_value=model),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner.plan", new=AsyncMock(return_value=plan)),
        patch(
            "apps.opspilot.services.job_tool_service._call",
            side_effect=[
                {"result": True, "data": {"items": [host], "next_cursor": None, "has_more": False}},
                {"result": True, "data": {"items": [], "next_cursor": None, "has_more": False}},
            ],
        ) as lookup,
    ):
        cfg = {"configurable": {**scope, "graph_request": _request(user_message=goal, extra_config=scope)}}
        await graph.nodes[node]({"messages": [HumanMessage(content=goal)]}, cfg)
    assert seen[0] == [job_mgmt_list_targets.name]
    assert [args.args[2]["source"] for args in lookup.call_args_list] == ["node_mgmt", "manual"]
    assert "192.0.2.5" in peek_pending_question("skill:" + scope["skill_session_id"])["question_text"]


@pytest.mark.asyncio
async def test_target_discovery_recovers_when_the_model_calls_unplanned_inventory_with_bad_arguments():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_list_targets, job_mgmt_run_custom, job_mgmt_search_targets
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request
    from apps.rpc.job_opspilot import ACTION_LIST_TARGETS

    scope = {"caller_identity": {**OWNER, "include_children": False}, "skill_session_id": uuid4().hex}
    session = "skill:" + scope["skill_session_id"]
    goal = TARGET_TMP_REQUEST
    plan = ToolExecutionPlan(
        goal=goal,
        steps=[
            ToolExecutionStep(objective="定位容器节点作为作业执行目标", tools=[job_mgmt_search_targets.name, "request_user_choice"]),
            ToolExecutionStep(objective="准备临时文件操作和清理核验", tools=[JOB_TOOL]),
        ],
    )
    call = {"id": "inventory", "name": job_mgmt_list_targets.name, "args": {"node_type": "container"}}
    ask = {
        "id": "ask",
        "name": "request_user_choice",
        "args": {"question": "请提供要执行的目标容器节点名称或编号。", "question_type": "text", "options": []},
    }
    model = Model(responses=[AIMessage(content="", tool_calls=[call]), AIMessage(content="", tool_calls=[ask])])
    targets = [
        {"source": "node_mgmt", "id": "A", "name": "容器甲", "ip": "192.0.2.1", "node_type": "container", "os": "linux"},
        {"source": "node_mgmt", "id": "B", "name": "容器乙", "ip": "192.0.2.2", "node_type": "container", "os": "linux"},
        {"source": "node_mgmt", "id": "host", "name": "宿主机", "ip": "192.0.2.3", "node_type": "host", "os": "linux"},
    ]
    nodes = ToolsNodes()
    nodes.all_tools = [job_mgmt_list_targets, job_mgmt_search_targets, job_mgmt_run_custom]
    graph = _FakeGraphBuilder()
    node = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")

    def gateway(action, identity, query):
        assert action == ACTION_LIST_TARGETS
        assert identity["team"] == OWNER["team_id"]
        items = [target for target in targets if target["source"] == query["source"]]
        return {"result": True, "data": {"items": items, "has_more": False, "next_cursor": None}}

    with (
        patch.object(nodes, "get_llm_client", return_value=model),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner.plan", new=AsyncMock(return_value=plan)),
        patch("apps.opspilot.services.job_tool_service._call", side_effect=gateway) as lookup,
        patch("apps.opspilot.services.job_tool_service._submit_script") as submit,
    ):
        request = _request(user_message=goal, extra_config=scope)
        result = await graph.nodes[node]({"messages": [HumanMessage(content=goal)]}, {"configurable": {**scope, "graph_request": request}})
        submit.assert_not_called()

    assert any(c.args[2]["source"] == "node_mgmt" for c in lookup.call_args_list)
    picker = peek_pending_question(session)
    assert picker and result["messages"][-1].response_metadata["opspilot_terminal_choice"] == picker["choice_id"]
    assert {item["id"] for item in picker["job_target_choice"]["options"].values()} == {"A", "B"}
    assert picker["user_requests"] == [goal]


@pytest.mark.asyncio
@pytest.mark.parametrize("lookup_outcome", ["unique", "duplicate", "denied"])
async def test_legacy_free_text_target_reply_resolves_registered_target_before_execution_confirmation(lookup_outcome):
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep
    from apps.opspilot.metis.llm.middleware.terminal_user_choice import finalize_user_choice
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_list_targets, job_mgmt_run_custom, job_mgmt_search_targets
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request

    scope = {"caller_identity": {**OWNER, "include_children": False}, "skill_session_id": uuid4().hex}
    session = "skill:" + scope["skill_session_id"]
    goal = TARGET_TMP_REQUEST
    prior = "节点管理中只有一个容器节点"
    target = {"source": "node_mgmt", "id": "A", "name": "默认容器节点", "ip": "192.0.2.5", "node_type": "container", "os": "linux"}
    matches = [target, {**target, "id": "B", "ip": "192.0.2.6"}] if lookup_outcome == "duplicate" else [target]
    script = "\n".join(
        (
            "set -e",
            "p=$(mktemp /tmp/opspilot-job-test.XXXXXX)",
            'printf %s opspilot-job-test > "$p"',
            'test "$(cat "$p")" = opspilot-job-test',
            'rm "$p"',
            'test ! -e "$p"',
        )
    )
    finalize_user_choice(
        question="请提供该容器节点在节点管理中的标识（节点主键/编号）。",
        question_type="text",
        options=None,
        config={"configurable": {**scope, "user_requests": [goal, prior]}},
        messages=[],
        tool_call_id="ask",
    )
    card = peek_pending_question(session)
    assert card and card["options"] == [] and not card.get("job_target_choice")
    chat = {"extra_config": dict(scope)}
    _attach_pending_question(chat, {**scope, "reply_to_choice_id": card["choice_id"], "choice_reply_text": target["name"]})
    assert chat["extra_config"]["pending_question"]["text_reply"] == target["name"]
    plan = ToolExecutionPlan(goal=goal, steps=[ToolExecutionStep(objective="准备临时文件操作和清理核验", tools=[JOB_TOOL])])
    draft = {
        "name": JOB_TOOL,
        "id": "draft",
        "args": {"script_type": "shell", "script_content": script, "target_source": target["source"], "target_ids": target["id"]},
    }
    model = Model(responses=[AIMessage(content="本步尚未执行作业。"), AIMessage(content="", tool_calls=[draft])])
    nodes = ToolsNodes()
    nodes.all_tools = [job_mgmt_list_targets, job_mgmt_search_targets, job_mgmt_run_custom]
    graph = _FakeGraphBuilder()
    node = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
    queries = []

    def gateway(action, identity, query):
        assert action == ACTION_SEARCH_TARGETS
        assert identity["team"] == OWNER["team_id"] and query["source"] == "node_mgmt"
        queries.append(query)
        if "keyword" in query:
            assert query["keyword"] == target["name"]
            if lookup_outcome == "denied":
                return {"result": False, "message": "没有读取权限"}
            return {"result": True, "data": {"hits": matches}}
        if query["exact_refs"] == [target["id"]]:
            return {"result": True, "data": {"ids": {target["id"]: target["id"]}, "targets": [target]}}
        return {"result": False, "error": "invalid_target_reference", "message": "目标不存在或未授权"}

    with (
        patch.object(nodes, "get_llm_client", return_value=model),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner.plan", new=AsyncMock(return_value=plan)) as planner,
        patch("apps.opspilot.services.job_tool_service._call", side_effect=gateway),
        patch("apps.opspilot.services.job_tool_service._submit_script", return_value={"result": True}) as submit,
    ):
        request = _request(user_message=target["name"], extra_config=chat["extra_config"])
        messages = [HumanMessage(content=goal), AIMessage(content=card["question"]), HumanMessage(content=target["name"])]
        result = await graph.nodes[node]({"messages": messages}, {"configurable": {**scope, "graph_request": request}})
        submit.assert_not_called()
        assert any(q.get("keyword") == target["name"] for q in queries)
        confirmation = peek_pending_question(session)
        assert confirmation
        assert result["messages"][-1].response_metadata["opspilot_terminal_choice"] == confirmation["choice_id"]
        assert confirmation["user_requests"][0] == goal
        if lookup_outcome == "duplicate":
            assert not confirmation.get("job_confirmation")
            assert {item["id"] for item in confirmation["job_target_choice"]["options"].values()} == {"A", "B"}
            return
        if lookup_outcome == "denied":
            assert not confirmation.get("job_confirmation") and confirmation["options"] == []
            assert "没有读取权限" in confirmation["question"]
            return

        assert goal in planner.await_args.args[0] and f"({target['source']}:{target['id']})" in planner.await_args.args[0]
        assert confirmation.get("job_confirmation")
        assert "默认容器节点" in confirmation["question"] and "192.0.2.5" in confirmation["question"] and script in confirmation["question"]

        option = confirmation["options"][0]
        approved = {"extra_config": dict(scope)}
        _attach_pending_question(
            approved, {**scope, "user_message": option["label"], "choice_id": confirmation["choice_id"], "choice_option": option["key"]}
        )
        request = _request(user_message=option["label"], extra_config=approved["extra_config"])
        await graph.nodes[node]({"messages": [HumanMessage(content=option["label"])]}, {"configurable": {**scope, "graph_request": request}})
        assert any(q.get("exact_refs") == [target["id"]] for q in queries)
        submit.assert_called_once()
        assert (submit.call_args.args[2]["target_source"], submit.call_args.args[2]["target_ids"]) == ("node_mgmt", target["id"])


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["node-after-empty-manual", "all-empty", "second-source-denied", "manual-only"])
async def test_target_lookup_resolves_a_silent_execution_step(outcome):
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_list_targets, job_mgmt_run_custom
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request
    from apps.rpc.job_opspilot import ACTION_LIST_TARGETS

    scope = {"caller_identity": {**OWNER, "include_children": False}, "skill_session_id": uuid4().hex}
    session = "skill:" + scope["skill_session_id"]
    goal = "在 Linux 系统上检查磁盘状态"
    if outcome == "manual-only":
        goal += "，仅限作业管理目标。"
    row = {"name": "数据节点", "source": "node_mgmt", "id": "storage", "ip": "192.0.2.42", "os": "linux"}
    nodes = ToolsNodes()
    nodes.all_tools = [job_mgmt_list_targets, job_mgmt_run_custom]
    graph = _FakeGraphBuilder()
    node = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
    lookup = {"id": "list", "name": job_mgmt_list_targets.name, "args": {"source": "manual", "os_type": "linux"}}
    plan = ToolExecutionPlan(
        goal=goal,
        steps=[
            ToolExecutionStep(objective="选择执行主机", tools=[lookup["name"]]),
            ToolExecutionStep(objective="检查磁盘", tools=[JOB_TOOL]),
        ],
    )
    model = Model(
        responses=[
            AIMessage(content="", tool_calls=[lookup]),
            AIMessage(content="已查询。"),
            AIMessage(content="操作成功。"),
        ]
    )
    queried = []

    def inventory_rpc(action, identity, body):
        assert action == ACTION_LIST_TARGETS and identity["team"] == OWNER["team_id"] and body["os_type"] == "linux"
        queried.append(body["source"])
        if outcome == "second-source-denied" and body["source"] == "node_mgmt":
            return {"result": False, "message": "没有读取权限"}
        items = [row] if outcome == "node-after-empty-manual" and body["source"] == "node_mgmt" else []
        return {"result": True, "data": {"items": items, "has_more": False, "next_cursor": None}}

    with (
        patch.object(nodes, "get_llm_client", return_value=model),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner.plan", new=AsyncMock(return_value=plan)),
        patch("apps.opspilot.services.job_tool_service._call", side_effect=inventory_rpc),
        patch("apps.opspilot.services.job_tool_service._submit_script") as submit,
        patch("apps.opspilot.metis.llm.chain.node.adispatch_custom_event", new_callable=AsyncMock) as events,
    ):
        result = await graph.nodes[node](
            {"messages": [HumanMessage(content=goal)]}, {"configurable": {**scope, "graph_request": _request(user_message=goal, extra_config=scope)}}
        )
        submit.assert_not_called()
    assert queried == (["manual"] if outcome == "manual-only" else ["manual", "node_mgmt"])
    final = result["messages"][-1]
    assert "操作成功" not in final.content
    card = peek_pending_question(session)
    steps = [call.args[1] for call in events.await_args_list if call.args[0] == "planned_execution_step"]
    if outcome == "node-after-empty-manual":
        assert card and final.response_metadata["opspilot_terminal_choice"] == card["choice_id"]
        assert steps[-1]["status"] == "awaiting_user_choice"
        assert [o["label"] for o in card["options"]] == ["数据节点（192.0.2.42）", "指定其他主机", "取消"]
        opt = card["options"][0]
        chat = {"extra_config": dict(scope)}
        _attach_pending_question(chat, {**scope, "user_message": opt["label"], "choice_id": card["choice_id"], "choice_option": opt["key"]})
        selected = chat["extra_config"]["pending_question"]["selected_job_target"]
        assert selected["source"] == "node_mgmt" and selected["id"] == "storage"
    else:
        assert card is None
        if outcome == "second-source-denied":
            assert "节点管理目标" in final.content and "没有读取权限" in final.content
        else:
            assert "未找到" in final.content and "授权主机" in final.content
            if outcome == "manual-only":
                assert "节点管理" not in final.content
        assert all(step["step_index"] == 1 for step in steps)


@pytest.mark.asyncio
@pytest.mark.parametrize("selection", ["target", "other", "cancel", "singleton", "unrelated"])
async def test_inventory_step_shows_bound_targets_for_long_model_options(selection):
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_list_targets, job_mgmt_run_custom
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request

    scope = {"caller_identity": {**OWNER, "include_children": False}, "skill_session_id": uuid4().hex}
    key = "skill:" + scope["skill_session_id"]
    goal = "在 Linux 主机上检查磁盘状态"
    row = {"source": "node_mgmt", "id": "data-node-7", "name": "数据节点", "ip": "192.0.2.54", "os": "linux"}
    nodes = ToolsNodes()
    nodes.all_tools = [job_mgmt_list_targets, job_mgmt_run_custom]
    graph = _FakeGraphBuilder()
    node = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
    lookup = {"id": "inventory", "name": job_mgmt_list_targets.name, "args": {"source": "node_mgmt", "os_type": "linux"}}
    ask = {
        "id": "choose",
        "name": "request_user_choice",
        "args": {
            "question": "在数据节点上执行检查还是指定其他主机？",
            "question_type": "single_select",
            "options": ["使用数据节点（192.0.2.54，Linux）作为磁盘检查目标", "我再提供其他主机信息"],
        },
    }
    if selection == "singleton":
        ask["args"]["options"] = ["data-node-7（数据节点，192.0.2.54，Linux）"]
    if selection == "unrelated":
        ask["args"].update(question="使用哪种输出单位？", options=["MB", "GB"])
    model = Model(responses=[AIMessage(content="", tool_calls=[lookup]), AIMessage(content="", tool_calls=[ask])])
    plan = ToolExecutionPlan(
        goal=goal,
        steps=[
            ToolExecutionStep(objective="确定执行主机", tools=[lookup["name"]]),
            ToolExecutionStep(objective="检查磁盘", tools=[JOB_TOOL]),
        ],
    )
    with (
        patch.object(nodes, "get_llm_client", return_value=model),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner.plan", new=AsyncMock(return_value=plan)),
        patch(
            "apps.opspilot.services.job_tool_service._call",
            side_effect=[
                {"result": True, "data": {"items": [row], "next_cursor": None, "has_more": False}},
                {"result": True, "data": {"items": [], "next_cursor": None, "has_more": False}},
            ],
        ),
    ):
        request = _request(user_message=goal, extra_config=scope)
        await graph.nodes[node]({"messages": [HumanMessage(content=goal)]}, {"configurable": {**scope, "graph_request": request}})
    card = peek_pending_question(key)
    if selection == "unrelated":
        assert [o["label"] for o in card["options"]] == ["MB", "GB"]
        assert "job_target_choice" not in card
        return
    assert [o["label"] for o in card["options"]] == ["数据节点（192.0.2.54）", "指定其他主机", "取消"]
    accepted = card["options"][{"target": 0, "other": 1, "cancel": 2, "singleton": 0}[selection]]
    chat = {"extra_config": dict(scope)}
    _attach_pending_question(chat, {**scope, "user_message": accepted["label"], "choice_id": card["choice_id"], "choice_option": accepted["key"]})
    pending = chat["extra_config"]["pending_question"]
    if selection in {"target", "singleton"}:
        assert pending["selected_job_target"]["id"] == row["id"]
    elif selection == "cancel":
        assert pending["target_selection_cancelled"]
    else:
        with patch.object(nodes, "get_llm_client", return_value=Model(responses=[])), patch(
            "apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner.plan",
            side_effect=AssertionError("尚未提供其他主机"),
        ):
            await graph.nodes[node](
                {"messages": [HumanMessage(content=accepted["label"])]},
                {"configurable": {**scope, "graph_request": _request(user_message=accepted["label"], extra_config=chat["extra_config"])}},
            )
        other = peek_pending_question(key)
        assert other["options"] == [] and other["choice_id"] != card["choice_id"]
        incoming = {"extra_config": dict(scope)}
        _attach_pending_question(incoming, {**scope, "reply_to_choice_id": other["choice_id"], "choice_reply_text": "192.0.2.87"})
        reply = incoming["extra_config"]["pending_question"]
        assert reply["text_reply"] == "192.0.2.87" and reply["user_requests"] == [goal]
        assert not reply.get("selected_job_target") and not (reply.get("job_target_inventory") or {}).get("targets")


@pytest.mark.asyncio
@pytest.mark.parametrize("try_another_probe", [False, True])
async def test_incomplete_transition_draft_repairs_the_script_without_requesting_more_observations(try_another_probe):
    from types import SimpleNamespace

    from langchain.agents.middleware import ModelResponse

    from apps.opspilot.metis.llm.middleware.job_confirmation import ToolCallReplayMiddleware
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom
    from apps.opspilot.tests.test_job_followup_semantics import ReviewModel, probe_receipt, verdict

    scope = {"target_ids": "77", "target_source": "manual"}
    original = {**scope, "script_type": "shell", "script_content": "releases current web", "prepare_followup": True}
    proposed = {
        "script_type": "shell",
        "script_content": "releases switch web",
        "verification_script": "releases ready web",
        "prepare_followup": False,
    }
    goal = "切换 web 版本并核验代次变化"
    middleware = ToolCallReplayMiddleware(JOB_TOOL, original, user_requests=[goal])
    middleware._remember_job_receipt(probe_receipt(81, "web ready revision=11"))
    model = ReviewModel({**verdict(evidence=[1]), "requires_transition": True, "runtime_observations_safe": False})
    attempts = []

    async def handler(req):
        schema = req.tools[0].tool_call_schema.model_json_schema()
        if attempts:
            assert "transition_probe" in schema["required"]
            assert schema["properties"]["prepare_followup"]["const"] is False
            assert any(proposed["script_content"] in str(m.content) for m in req.messages)
        attempts.append(schema)
        candidate = dict(proposed)
        if len(attempts) > 1:
            if try_another_probe:
                candidate = {"script_type": "shell", "script_content": "releases inspect web", "prepare_followup": True}
            else:
                candidate["transition_probe"] = "releases revision web"
                model.verdict["runtime_observations_safe"] = True
        return ModelResponse(result=[AIMessage(content="", tool_calls=[{"id": "draft", "name": JOB_TOOL, "args": candidate}])])

    request = SimpleNamespace(model=model, messages=[HumanMessage(content=goal)], override=lambda **kwargs: SimpleNamespace(**kwargs))
    response = await middleware._choose_followup(request, handler, job_mgmt_run_custom)
    if try_another_probe:
        assert not response.result[-1].tool_calls
        assert "#81" in response.result[-1].content
        audited = [json.loads(messages[-1].content)["candidate"] for messages in model.calls if "candidate" in str(messages[-1].content)]
        assert audited == [{**scope, **proposed}]
    else:
        bound = response.result[-1].tool_calls[0]["args"]
        assert bound == {**scope, **proposed, "transition_probe": "releases revision web"}
        assert len(model.calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("first_gap", ["sections", "transition"])
@pytest.mark.parametrize("valid_revision", [True, False])
async def test_reviewed_shell_draft_requests_a_complete_revision_before_ending(first_gap, valid_revision, graph_job_inventory):
    from langchain.agents import create_agent

    from apps.opspilot.metis.llm.chain.nested_stream import attach_owned_stream_context, bind_planned_step_index, make_owned_stream_context
    from apps.opspilot.metis.llm.middleware.job_confirmation import ToolCallReplayMiddleware
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom
    from apps.opspilot.tests.test_job_followup_semantics import verdict

    goal = "发布 widget 并核验代次和就绪状态"
    scope = {"target_source": "manual", "target_ids": "7"}
    original = {**scope, "script_type": "shell", "script_content": "bundlectl inspect widget", "prepare_followup": True}
    context = {
        "caller_identity": {**OWNER, "include_children": False},
        "skill_session_id": uuid4().hex,
        "user_message": goal,
        "user_requests": [goal],
    }
    config = {"configurable": context}
    initial = await job_mgmt_run_custom.ainvoke({"name": JOB_TOOL, "type": "tool_call", "id": "probe", "args": original}, config=config)
    assert initial.artifact, initial.content
    initial_id = initial.artifact["job_confirmation"]["id"]
    context["job_confirmation_reply"] = {"id": initial_id, "decision": "confirm"}
    receipt = {"task_id": 41, "status": "成功", "execution_status": "success", "targets": [{"stdout": "widget ready generation=12", "exit_code": 0}]}
    candidate = {"script_type": "shell", "script_content": "bundlectl publish widget", "verification_script": "bundlectl ready widget"}
    revised = {**candidate, "prepare_followup": False, "transition_probe": "bundlectl generation widget"}
    if first_gap == "sections":
        candidate["script_content"] += " && " + candidate.pop("verification_script")
    reviewed = []
    queue = asyncio.Queue()
    activities_at_model_call = []

    class RevisionModel(Model):
        def with_structured_output(self, schema, **kwargs):
            async def review(messages, config):
                events = [queue.get_nowait() for _ in range(queue.qsize())]
                activities_at_model_call.append([e["data"] for e in events if e.get("name") == "planned_execution_activity"])
                if "proposal" in schema.model_fields:
                    properties = schema.model_json_schema()["$defs"]["JobScriptRevision"]
                    assert "verification_script" in properties["required"]
                    if first_gap == "transition":
                        assert "transition_probe" in properties["required"]
                    assert all(key not in properties["properties"] for key in ("target_ids", "target_source", "danger_confirmed"))
                    assert any(candidate["script_content"] in str(m.content) and "unexecuted_draft" in str(m.content) for m in messages)
                    return schema(proposal=revised)
                data = json.loads(messages[-1].content)
                reviewed.append(data["candidate"])
                return schema(
                    **{
                        **verdict(evidence=[1]),
                        "requires_transition": True,
                        "verification_proves_goal": valid_revision,
                        "reason": "草稿不能核验对象就绪。",
                    }
                )

            return Mock(ainvoke=review)

    invalid = AIMessage(content="", tool_calls=[{"id": "missing-generation", "name": JOB_TOOL, "args": candidate}])
    prose = AIMessage(content="已发布并确认就绪。")
    model = RevisionModel(responses=[invalid, prose, prose])
    agent = create_agent(model, tools=[job_mgmt_run_custom], middleware=[ToolCallReplayMiddleware(JOB_TOOL, original, user_requests=[goal])])
    attach_owned_stream_context(config, make_owned_stream_context(queue))
    with (
        bind_planned_step_index(2, config),
        patch("apps.opspilot.services.job_tool_service._submit_script", return_value=json.dumps(receipt)) as submit,
    ):
        result = await agent.ainvoke({"messages": [HumanMessage(content="确认预检")]}, config)
        submit.assert_called_once()
    activities = [entry for batch in activities_at_model_call for entry in batch]
    assert all(entry["step_index"] == 2 and entry["task_id"] == 41 for entry in activities)
    stages = [entry["activity"] for entry in activities]
    assert stages[0] == "drafting"
    assert "revising" in stages and "reviewing" in stages[stages.index("revising") + 1 :]
    cards = [m.artifact["job_confirmation"] for m in result["messages"] if isinstance(m, ToolMessage) and (m.artifact or {}).get("job_confirmation")]
    expected = [{**scope, **candidate}] if first_gap == "transition" else []
    assert reviewed == [*expected, {**scope, **revised}]
    if valid_revision:
        assert len(cards) == 1 and cards[0]["id"] != initial_id
        assert revised["transition_probe"] in cards[0]["question"] and revised["verification_script"] in cards[0]["question"]
    else:
        assert not cards and "#41" in result["messages"][-1].content
        assert "重复了同一份已失败的方案" in result["messages"][-1].content
        assert "必需核验无法可靠区分操作成功和失败" in result["messages"][-1].content
        assert "已发布" not in result["messages"][-1].content
