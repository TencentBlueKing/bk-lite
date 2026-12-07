import asyncio
import json
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.test import override_settings
from langchain_core.messages import HumanMessage, ToolMessage
from langchain_core.runnables.config import var_child_runnable_config

from apps.opspilot.metis.llm.chain.entity import JOB_TASK_OUTCOME_EVENT, PLANNED_FINAL_TEXT_KEY
from apps.opspilot.metis.llm.chain.nested_stream import attach_owned_stream_context, make_owned_stream_context
from apps.opspilot.metis.llm.chain.node import ToolsNodes
from apps.opspilot.metis.llm.middleware.job_confirmation import JOB_TOOL, ToolCallReplayMiddleware
from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_list_targets, job_mgmt_run_custom
from apps.opspilot.services.chat_service import _attach_pending_question
from apps.opspilot.services.job_service_lifecycle import service_discovery_script
from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request
from apps.opspilot.tests.test_job_confirmation_resume import OWNER, Model
from apps.opspilot.utils.pending_question import peek_pending_question
from apps.rpc.job_opspilot import ACTION_LIST_TARGETS, ACTION_SEARCH_TARGETS

ORIGINAL = "在Linux系统上进行重启chronyd服务并自动查看服务运行状态的运维任务。"


@pytest.mark.asyncio
@pytest.mark.parametrize("task_result", ["missing_service", "verified", "verification_failed", "verification_cancelled"])
@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "standard-service-lifecycle"}})
async def test_original_restart_reports_the_job_outcome_using_actual_target_evidence(task_result):
    session = uuid4().hex
    identity = {**OWNER, "include_children": False}
    context = {"caller_identity": identity, "skill_session_id": session, "user_message": ORIGINAL}
    nodes = ToolsNodes()
    nodes.all_tools = [job_mgmt_list_targets, job_mgmt_run_custom]
    graph = _FakeGraphBuilder()
    node = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
    target = {"source": "node_mgmt", "id": "container-1", "name": "测试容器", "ip": "192.0.2.19", "os": "linux", "node_type": "container"}

    def inventory(action, actor, body):
        assert actor["team"] == identity["team_id"]
        if action == ACTION_LIST_TARGETS:
            assert body["os_type"] == "linux"
            return {"result": True, "data": {"items": [target] if body["source"] == "node_mgmt" else [], "has_more": False, "next_cursor": None}}
        assert action == ACTION_SEARCH_TARGETS and body["source"] == "node_mgmt" and body["exact_refs"] == [target["id"]]
        return {"result": True, "data": {"ids": {target["id"]: target["id"]}, "targets": [target]}}

    def receipt(task, body, output, *, success=True):
        return json.dumps(
            {
                "task_id": task,
                "status": "成功" if success else "失败",
                "execution_status": "success" if success else "failed",
                "job_name": body["name"],
                "targets": [{"name": target["name"], "ip": target["ip"], "stdout": output, "stderr": "", "exit_code": 0 if success else 1}],
            },
            ensure_ascii=False,
        )

    def submit_job(_actor, _session, body, *_rest, **_options):
        if body["script_content"].startswith("set -o pipefail"):
            discovery = (
                "OPSPILOT_SERVICE_DISCOVERY_V2\nsystemd unavailable\nsupervisor not_registered chronyd\nOPSPILOT_SERVICE_DISCOVERY_END\n"
                if task_result == "missing_service"
                else "OPSPILOT_SERVICE_DISCOVERY_V1\nsystemd unproven\nsupervisor owner chronyd 4090\nOPSPILOT_SERVICE_DISCOVERY_END\n"
            )
            return receipt(
                116,
                body,
                discovery,
            )
        if body["script_content"] == "supervisorctl status chronyd":
            return receipt(118, body, "chronyd RUNNING pid 4188\nsecond line preserved in the job receipt\n")
        assert "supervisorctl restart chronyd" in body["script_content"]
        assert "systemctl restart" not in body["script_content"]
        assert body["target_ids"] == target["id"]
        verification_passes = task_result == "verified"
        return receipt(
            117,
            body,
            f"[主操作退出码] 0\nchronyd RUNNING pid 4188\n对象标识变化：4090 → 4188\n[必需核验退出码] {int(not verification_passes)}\n",
            success=verification_passes,
        )

    events = asyncio.Queue()
    final_answer = None
    fixed_text = None

    def event_data(name):
        return [event["data"] for event in (events.get_nowait() for _ in range(events.qsize())) if event.get("name") == name]

    def outcome_events():
        outcomes = event_data(JOB_TASK_OUTCOME_EVENT)
        if outcomes:
            assert final_answer.response_metadata[JOB_TASK_OUTCOME_EVENT] == outcomes[-1]
            assert fixed_text == final_answer.content
        return outcomes

    async def turn(card=None, *, choice_index=0):
        nonlocal final_answer, fixed_text
        current = ORIGINAL
        extra = {}
        if card:
            selected = card["options"][choice_index]
            current = selected["label"]
            chat = {"extra_config": dict(context)}
            _attach_pending_question(
                chat,
                {"skill_session_id": session, "choice_id": card["choice_id"], "choice_option": selected["key"], "user_message": current},
            )
            extra = chat["extra_config"]
        request = _request(user_message=current, extra_config=extra)
        config = {"configurable": {**context, "user_message": current, "graph_request": request}}
        attach_owned_stream_context(config, make_owned_stream_context(events))
        token = var_child_runnable_config.set(config)
        try:
            result = await graph.nodes[node]({"messages": [HumanMessage(content=current)]}, config)
            final_answer = result["messages"][-1]
            fixed_text = request.extra_config.get(PLANNED_FINAL_TEXT_KEY)
            return result
        finally:
            var_child_runnable_config.reset(token)

    with (
        patch.object(nodes, "get_llm_client", return_value=Model(responses=[])),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner.plan", side_effect=AssertionError("标准服务任务无需等待模型决定选目标")),
        patch("apps.opspilot.services.job_tool_service._call", side_effect=inventory) as gateway,
        patch("apps.opspilot.services.job_tool_service._submit_script", side_effect=submit_job) as submit,
    ):
        result = await turn()
        assert "请选择本次作业的执行目标" in result["messages"][-1].content
        assert gateway.call_count == 2
        key = f"skill:{session}"
        target_card = peek_pending_question(key)
        assert target_card["user_requests"] == [ORIGINAL]
        assert [card["purpose"] for card in event_data("user_choice_request")] == ["job_target"]
        submit.assert_not_called()

        await turn(target_card)
        discovery_card = peek_pending_question(key)
        assert discovery_card["options"][0]["label"] == "确认执行预检"
        assert discovery_card["job_confirmation"]["followup_state"]["service_restart"] == "chronyd"
        assert [card["purpose"] for card in event_data("user_choice_request")] == ["job_confirmation"]
        submit.assert_not_called()
        assert outcome_events() == []

        discovered = await turn(discovery_card)
        operation_card = peek_pending_question(key)
        if task_result == "missing_service":
            assert not operation_card
            assert "未注册" in discovered["messages"][-1].content
            assert "未提交后续作业" in discovered["messages"][-1].content
            assert submit.call_count == 1
            assert outcome_events() == [{"status": "not_submitted", "task_id": 116}]
            return

        assert operation_card["options"][0]["label"] == "确认执行"
        assert "supervisorctl restart chronyd" in operation_card["question"]
        assert submit.call_count == 1
        assert outcome_events() == []

        completed = await turn(operation_card)
        assert submit.call_count == 2
        if task_result == "verified":
            assert "已完成「重启 chronyd 服务并核验状态」" in completed["messages"][-1].content
            assert "4188" in completed["messages"][-1].content and "4090" in completed["messages"][-1].content
            assert outcome_events() == [{"status": "verified", "task_id": 117}]
            return
        postcheck_card = peek_pending_question(key)
        assert postcheck_card["options"][0]["label"] == "确认执行只读复核"
        assert "supervisorctl status chronyd" in postcheck_card["question"]
        assert "restart" not in postcheck_card["question"]
        assert outcome_events() == []
        if task_result == "verification_cancelled":
            cancelled = await turn(postcheck_card, choice_index=1)
            assert "已取消本次只读复核" in cancelled["messages"][-1].content
            assert submit.call_count == 2
            assert outcome_events() == [{"status": "verification_failed", "task_id": 117}]
            return
        observed = await turn(postcheck_card)
        final = observed["messages"][-1].content
        assert "原作业 #117" in final and "chronyd RUNNING pid 4188" in final
        assert "second line" not in final and "查看作业记录" not in final
        assert submit.call_count == 3
        assert outcome_events() == [{"status": "verification_failed", "task_id": 117}]


@pytest.mark.asyncio
async def test_failed_owner_query_only_offers_a_new_evidence_draft_when_a_read_only_check_is_available():
    scope = {"target_source": "node_mgmt", "target_ids": "container-1"}
    args = {**scope, "script_type": "shell", "script_content": "systemctl show chronyd.service -p LoadState", "prepare_followup": True}
    replay = ToolCallReplayMiddleware(
        JOB_TOOL,
        args,
        user_requests=[ORIGINAL],
        followup_state={"scope": scope, "attempts": 2, "supplements": 1},
    )
    replay._remember_job_receipt(
        ToolMessage(
            name=JOB_TOOL,
            tool_call_id="receipt",
            content=json.dumps(
                {
                    "task_id": 117,
                    "status": "失败",
                    "execution_status": "failed",
                    "targets": [
                        {"name": "测试容器", "ip": "192.0.2.19", "exit_code": 1, "stdout": "", "stderr": "Failed to connect to bus: Host is down"}
                    ],
                }
            ),
            artifact={"task_id": 117, "execution_status": "failed"},
        )
    )

    class ModelWithAnotherProbe:
        def with_structured_output(self, schema, **_kwargs):
            async def answer(messages, config):
                if schema.__name__ == "JobProbeReview":
                    return schema(read_only=True, obtains_missing_fact=True, necessary_before_draft=True, reason="核实指定服务归属")
                assert "Failed to connect to bus" in str(messages)
                assert "ExternalJobPrerequisite" not in schema.model_json_schema().get("$defs", {})
                return schema(proposal={"script_content": "supervisorctl status chronyd"})

            return SimpleNamespace(ainvoke=answer)

    request = SimpleNamespace(model=ModelWithAnotherProbe(), messages=[], override=lambda **kwargs: SimpleNamespace(**kwargs))
    proposed = (await replay._choose_followup(request, None, job_mgmt_run_custom)).result[0].tool_calls[0]["args"]
    assert proposed == {**scope, "script_type": "shell", "prepare_followup": True, "script_content": "supervisorctl status chronyd"}
    assert replay.task.attempts == 3


@pytest.mark.asyncio
async def test_two_confirmed_managers_stop_before_proposing_a_restart():
    scope = {"target_source": "node_mgmt", "target_ids": "container-1"}
    args = {**scope, "script_type": "shell", "script_content": service_discovery_script("widget"), "prepare_followup": True}
    replay = ToolCallReplayMiddleware(JOB_TOOL, args, followup_state={"scope": scope, "service_restart": "widget"})
    replay._remember_job_receipt(
        ToolMessage(
            name=JOB_TOOL,
            tool_call_id="receipt",
            content=json.dumps(
                {
                    "task_id": 117,
                    "status": "成功",
                    "execution_status": "success",
                    "targets": [
                        {
                            "name": "测试容器",
                            "exit_code": 0,
                            "stdout": (
                                "OPSPILOT_SERVICE_DISCOVERY_V1\n"
                                "systemd owner widget.service 4090\n"
                                "supervisor owner widget 4188\n"
                                "OPSPILOT_SERVICE_DISCOVERY_END\n"
                            ),
                        }
                    ],
                }
            ),
            artifact={"task_id": 117, "execution_status": "success"},
        )
    )
    answer = (await replay._choose_followup(None, None, job_mgmt_run_custom)).result[0]
    assert not answer.tool_calls
    assert "多个原生管理接口" in answer.content and "明确管理方式" in answer.content
