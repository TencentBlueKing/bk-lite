"""对话原话、整批目标及作业确认之间的契约。"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep
from apps.opspilot.metis.llm.chain.node import ToolsNodes
from apps.opspilot.metis.llm.middleware.job_draft_review import JobDraftReview
from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom, job_mgmt_run_library, job_mgmt_search_targets
from apps.opspilot.services.chat_service import _attach_pending_question
from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request
from apps.opspilot.tests.test_job_confirmation_resume import JOB_TOOL, OWNER, Model
from apps.opspilot.utils.pending_question import peek_pending_question
from apps.rpc.job_opspilot import ACTION_SEARCH_TARGETS


@pytest.fixture(autouse=True)
def cache_batch_approvals(settings):
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "explicit-job-batch"}}


@pytest.mark.asyncio
@pytest.mark.parametrize("revision", [None, "script", "targets", "incomplete_targets"])
async def test_explicit_batch_uses_complete_targets_and_requires_confirmation_of_revisions(revision):
    refs = [f"192.0.2.{i}" for i in range(1, 101)]
    ids = [f"node-{i}" for i in range(1, 101)]
    hosts = [{"name": f"主机 {i}", "ip": ref} for i, ref in enumerate(refs, 1)]
    original = "在 " + "、".join(refs) + " 上执行磁盘检查"
    requested_refs = refs
    requested_ids = ids
    target_display = dict(zip(refs, hosts))
    scope = {"skill_session_id": uuid4().hex, "caller_identity": {**OWNER, "include_children": False}}
    conversation = f"skill:{scope['skill_session_id']}"

    def lookup(action, identity, body):
        assert action == ACTION_SEARCH_TARGETS
        assert identity["team"] == OWNER["team_id"]
        if body.get("report_issues"):
            assert body["exact_refs"] == requested_refs
            if body["source"] == "manual":
                assert requested_refs == refs, "修改目标时没有要求换来源"
                issues = [{"reference": ref, "reason": "missing_or_unauthorized"} for ref in requested_refs]
                return {"result": True, "data": {"ids": {}, "targets": [], "issues": issues}}
            data = {
                "ids": dict(zip(requested_refs, requested_ids)),
                "targets": [target_display[ref] for ref in requested_refs],
                "issues": [],
            }
            return {"result": True, "data": data}
        assert body == {"source": "node_mgmt", "exact_refs": requested_ids, "primary_only": True}
        return {
            "result": True,
            "data": {"ids": {target_id: target_id for target_id in requested_ids}, "targets": [target_display[ref] for ref in requested_refs]},
        }

    nodes = ToolsNodes()
    nodes.all_tools = [job_mgmt_run_custom, job_mgmt_search_targets, job_mgmt_run_library]
    graph = _FakeGraphBuilder()
    node = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
    plan = ToolExecutionPlan(
        goal=original,
        steps=[ToolExecutionStep(objective=original, tools=[job_mgmt_search_targets.name, job_mgmt_run_library.name])],
    )
    script = "df -h"

    async def review(messages, **kwargs):
        draft = json.loads(messages[-1].content)["draft"]
        assert draft["target_source"] == "node_mgmt" and draft["target_ids"] == ",".join(requested_ids)
        return JobDraftReview(approved=True)

    class DraftModel(Model):
        def bind_tools(self, tools, **kwargs):
            assert all(tool.name != job_mgmt_run_library.name for tool in tools)
            return super().bind_tools(tools, **kwargs)

        def with_structured_output(self, schema, **kwargs):
            assert schema is JobDraftReview
            return SimpleNamespace(ainvoke=review)

    def proposal():
        return AIMessage(
            content="",
            tool_calls=[
                {
                    "id": uuid4().hex,
                    "name": JOB_TOOL,
                    "args": {"script_type": "shell", "script_content": script, "target_source": "manual", "target_ids": "1"},
                }
            ],
        )

    request = _request(user_message=original, extra_config={})
    with (
        patch.object(nodes, "get_llm_client", return_value=DraftModel(responses=[proposal(), AIMessage(content="已处理。")])),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner.plan", new=AsyncMock(return_value=plan)),
        patch("apps.opspilot.services.job_tool_service._call", side_effect=lookup),
        patch("apps.opspilot.services.job_tool_service._submit_script") as submit,
        patch("apps.opspilot.metis.llm.middleware.terminal_user_choice.emit_choice_request") as emit,
    ):
        draft = await graph.nodes[node]({"messages": [HumanMessage(content=original)]}, {"configurable": {**scope, "graph_request": request}})
        submit.assert_not_called()

    card = peek_pending_question(conversation)
    assert card and card.get("job_confirmation"), draft["messages"]
    visible = emit.call_args.args[1]
    assert visible["purpose"] == "job_confirmation"
    assert visible["job_targets"] == [f"主机 {i}（{ref}）" for i, ref in enumerate(refs, 1)]
    assert [option["label"] for option in visible["options"]] == ["确认执行", "取消"]
    assert script in visible["title"]

    if revision:
        first_card = card
        if revision == "script":
            script = "df -ih"
            change = "把脚本改成 df -ih"
        elif revision == "targets":
            requested_refs = [refs[-1]]
            requested_ids = [ids[-1]]
            change = f"把目标改成 {refs[-1]}"
        else:
            change = "只跑第二台"
        answer = {"extra_config": dict(scope)}
        _attach_pending_question(answer, {**scope, "user_message": change})
        request = _request(user_message=change, extra_config=answer["extra_config"])
        with (
            patch.object(nodes, "get_llm_client", return_value=DraftModel(responses=[proposal(), AIMessage(content="已处理。")])),
            patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
            patch(
                "apps.opspilot.metis.llm.middleware.job_confirmation.resolve_job_reply",
                new=AsyncMock(return_value="change" if revision == "script" else "confirm"),
            ) as classify,
            patch("apps.opspilot.services.job_tool_service._call", side_effect=lookup),
            patch("apps.opspilot.services.job_tool_service._submit_script") as submit,
        ):
            updated = await graph.nodes[node]({"messages": [HumanMessage(content=change)]}, {"configurable": {**scope, "graph_request": request}})
            submit.assert_not_called()
        card = peek_pending_question(conversation)
        if revision != "script":
            classify.assert_not_called()
        if revision == "incomplete_targets":
            assert card is None and "更正后的完整目标名单" in updated["messages"][-1].content
            return
        assert card and card["choice_id"] != first_card["choice_id"], updated["messages"]
        assert script in card["question"] and requested_refs[-1] in card["question"]
        assert (f"（{refs[0]}）" in card["question"]) == (revision == "script")
        old_reply = {"extra_config": dict(scope)}
        _attach_pending_question(old_reply, {**scope, "user_message": "确认执行", "choice_id": first_card["choice_id"]})
        assert old_reply["extra_config"]["stale_choice"]

    answer = {"extra_config": dict(scope)}
    key = card["options"][0]["key"]
    message = card["options"][0]["label"]
    _attach_pending_question(answer, {**scope, "user_message": message, "choice_id": card["choice_id"], "choice_option": key})
    request = _request(user_message=message, extra_config=answer["extra_config"])
    with (
        patch.object(nodes, "get_llm_client", return_value=Model(responses=[AIMessage(content="完成")])),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.services.job_tool_service._call", side_effect=lookup),
        patch("apps.opspilot.services.job_tool_service._submit_script", return_value={"result": True}) as submit,
    ):
        await graph.nodes[node]({"messages": [HumanMessage(content=message)]}, {"configurable": {**scope, "graph_request": request}})
    submit.assert_called_once()
    payload = submit.call_args.args[2]
    assert payload["target_source"] == "node_mgmt"
    assert payload["target_ids"] == ",".join(requested_ids)
    assert payload["script_content"] == script


@pytest.mark.asyncio
@pytest.mark.parametrize("first_attempt_preflight", [False, True])
async def test_verified_batch_directory_query_confirms_once_and_answers_partial_receipt(first_attempt_preflight):
    first_ip, second_ip = "192.0.2.54", "192.0.2.14"
    refs = [first_ip, second_ip]
    ids = ["host-node", "container-node"]
    hosts = [{"name": "测试主机", "ip": first_ip}, {"name": "默认容器节点", "ip": second_ip}]
    original = f"查看{first_ip}和{second_ip}的/data有哪些文件"
    scope = {"skill_session_id": uuid4().hex, "caller_identity": {**OWNER, "include_children": False}}
    conversation = f"skill:{scope['skill_session_id']}"

    def lookup(action, identity, body):
        assert action == ACTION_SEARCH_TARGETS and identity["team"] == OWNER["team_id"]
        if body.get("report_issues") and body["source"] == "manual":
            issues = [{"reference": ref, "reason": "missing_or_unauthorized"} for ref in refs]
            return {"result": True, "data": {"ids": {}, "targets": [], "issues": issues}}
        assert body["source"] == "node_mgmt"
        expected = refs if body.get("report_issues") else ids
        assert body["exact_refs"] == expected
        return {"result": True, "data": {"ids": dict(zip(expected, ids)), "targets": hosts, "issues": []}}

    def proposal(script_content, **extra):
        args = {"script_type": "shell", "script_content": script_content, "target_source": "node_mgmt", "target_ids": ids[0], **extra}
        return AIMessage(content="", tool_calls=[{"id": uuid4().hex, "name": JOB_TOOL, "args": args}])

    plan = ToolExecutionPlan(goal=original, steps=[ToolExecutionStep(objective=original, tools=[JOB_TOOL])])
    draft_calls = []
    verification = "test -r /data && echo 目录可读"

    async def review(messages, **kwargs):
        draft = json.loads(messages[-1].content)
        assert draft["draft"]["target_ids"] == ",".join(ids)
        draft_calls.append(draft)
        return JobDraftReview(approved=True)

    class DraftModel(Model):
        def with_structured_output(self, schema, **kwargs):
            assert schema is JobDraftReview
            return SimpleNamespace(ainvoke=review)

    proposals = [proposal("ls -la /data", verification_script=verification)]
    if first_attempt_preflight:
        proposals.insert(0, proposal("hostname; hostname -I", prepare_followup=True))
    request = _request(user_message=original, extra_config={})
    nodes = ToolsNodes()
    nodes.all_tools = [job_mgmt_run_custom]
    graph = _FakeGraphBuilder()
    node = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
    with (
        patch.object(nodes, "get_llm_client", return_value=DraftModel(responses=proposals)),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner.plan", new=AsyncMock(return_value=plan)) as planner,
        patch("apps.opspilot.services.job_tool_service._call", side_effect=lookup),
        patch("apps.opspilot.services.job_tool_service._submit_script") as submit,
        patch("apps.opspilot.metis.llm.middleware.terminal_user_choice.emit_choice_request") as emit,
    ):
        drafted = await graph.nodes[node]({"messages": [HumanMessage(content=original)]}, {"configurable": {**scope, "graph_request": request}})
        submit.assert_not_called()

    card = peek_pending_question(conversation)
    assert card and card.get("job_confirmation"), drafted["messages"]
    assert "核对全部 2 台主机" in planner.call_args.kwargs["agent_system_prompt"]
    assert [option["label"] for option in card["options"]] == ["确认执行", "取消"]
    emit.assert_called_once()
    assert emit.call_args.args[1]["job_targets"] == [f"{host['name']}（{host['ip']}）" for host in hosts]
    assert "ls -la /data" in card["question"] and "hostname -I" not in card["question"]
    targets = [{key: target[key] for key in ("id", "name", "ip")} for target in draft_calls[-1]["verified_targets"]]
    assert targets == [{"id": target_id, **host} for target_id, host in zip(ids, hosts)]

    listing, file_result = ("顶层条目数: 0", "为空") if first_attempt_preflight else ("release.txt", "有 `release.txt`")
    success = f"{listing}\n[主操作退出码] 0\n目录可读\n[必需核验退出码] 0"
    failure = "异常: /data 目录不存在\n[主操作退出码] 1\n[必需核验退出码] 1"
    receipt = {
        "task_id": 149,
        "job_name": "查询 /data 文件",
        "status": "部分失败",
        "execution_status": "failed",
        "targets": [
            {**hosts[0], "exit_code": 0, "stdout": success, "stderr": ""},
            {**hosts[1], "exit_code": 1, "stdout": failure, "stderr": "Command execution failed with exit code 1"},
        ],
    }
    answer = f"{first_ip} 的 `/data` {file_result}。{second_ip} 上的 `/data` 不存在。"
    model_receipts = []

    class AnswerModel(Model):
        def bind_tools(self, tools, **kwargs):
            assert not tools
            return super().bind_tools(tools, **kwargs)

        def with_structured_output(self, schema, **kwargs):
            verdict = schema(entire_script_read_only=True, provided_prerequisite=False, pending_action_quote="")
            return SimpleNamespace(ainvoke=AsyncMock(return_value=verdict))

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            model_receipts.extend(
                json.loads(message.content) for message in messages if isinstance(message, ToolMessage) and message.name == JOB_TOOL
            )
            return super()._generate(messages, stop, run_manager, **kwargs)

    picked = card["options"][0]
    reply = {"extra_config": dict(scope)}
    _attach_pending_question(reply, {**scope, "user_message": picked["label"], "choice_id": card["choice_id"], "choice_option": picked["key"]})
    request = _request(user_message=picked["label"], extra_config=reply["extra_config"])
    with (
        patch.object(nodes, "get_llm_client", return_value=AnswerModel(responses=[AIMessage(content=answer)])),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.services.job_tool_service._call", side_effect=lookup),
        patch("apps.opspilot.services.job_tool_service._submit_script", return_value=json.dumps(receipt, ensure_ascii=False)) as submit,
        patch("apps.opspilot.metis.llm.middleware.terminal_user_choice.emit_choice_request") as emit,
    ):
        result = await graph.nodes[node]({"messages": [HumanMessage(content=picked["label"])]}, {"configurable": {**scope, "graph_request": request}})
    submit.assert_called_once()
    assert submit.call_args.args[2]["target_ids"] == ",".join(ids)
    emit.assert_not_called()
    assert peek_pending_question(conversation) is None
    assert receipt in model_receipts
    assert answer in result["messages"][-1].content


@pytest.mark.asyncio
async def test_unresolved_hosts_are_reported_individually_before_any_script_can_be_proposed():
    original = "在 host-ok、host-ambiguous、host-unavailable 上执行磁盘检查"
    scope = {"skill_session_id": uuid4().hex, "caller_identity": {**OWNER, "include_children": False}}
    refs = ["host-ok", "host-ambiguous", "host-unavailable"]
    nodes = ToolsNodes()
    nodes.all_tools = [job_mgmt_run_custom]
    graph = _FakeGraphBuilder()
    node = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
    request = _request(user_message=original, extra_config={})

    def lookup(action, identity, body):
        assert action == ACTION_SEARCH_TARGETS and body["report_issues"] and body["exact_refs"] == refs
        assert identity["team"] == OWNER["team_id"]
        if body["source"] == "manual":
            data = {"ids": {}, "targets": [], "issues": [{"reference": ref, "reason": "missing_or_unauthorized"} for ref in refs]}
        else:
            data = {
                "ids": {"host-ok": "node-ok"},
                "targets": [{"name": "host-ok", "ip": "192.0.2.1"}],
                "issues": [
                    {"reference": "host-ambiguous", "reason": "ambiguous"},
                    {"reference": "host-unavailable", "reason": "missing_or_unauthorized"},
                ],
            }
        return {"result": True, "data": data}

    with (
        patch.object(nodes, "get_llm_client", return_value=Model(responses=[])),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner.plan", new_callable=AsyncMock) as plan,
        patch("apps.opspilot.services.job_tool_service._call", side_effect=lookup),
        patch("apps.opspilot.services.job_tool_service._submit_script") as submit,
    ):
        result = await graph.nodes[node]({"messages": [HumanMessage(content=original)]}, {"configurable": {**scope, "graph_request": request}})
    plan.assert_not_called()
    submit.assert_not_called()
    message = result["messages"][-1].content
    assert "`host-ambiguous`：匹配到多个授权目标" in message
    assert "`host-unavailable`：未找到可用目标" in message
    assert "host-ok" not in message
    assert peek_pending_question(f"skill:{scope['skill_session_id']}") is None
