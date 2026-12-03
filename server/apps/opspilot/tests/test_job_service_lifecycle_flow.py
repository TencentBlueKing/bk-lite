import json
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.test import override_settings
from langchain_core.messages import HumanMessage, ToolMessage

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
@pytest.mark.parametrize("verification_passes", [True, False])
@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "standard-service-lifecycle"}})
async def test_original_restart_request_reaches_verified_execution_with_normal_approval_cards(verification_passes):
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
            return receipt(
                116,
                body,
                "OPSPILOT_SERVICE_DISCOVERY_V1\nsystemd unproven\nsupervisor owner chronyd 4090\nOPSPILOT_SERVICE_DISCOVERY_END\n",
            )
        if body["script_content"] == "supervisorctl status chronyd":
            return receipt(118, body, "chronyd RUNNING pid 4188\nsecond line preserved in the job receipt\n")
        assert "supervisorctl restart chronyd" in body["script_content"]
        assert "systemctl restart" not in body["script_content"]
        assert body["target_ids"] == target["id"]
        return receipt(
            117,
            body,
            f"[主操作退出码] 0\nchronyd RUNNING pid 4188\n对象标识变化：4090 → 4188\n[必需核验退出码] {int(not verification_passes)}\n",
            success=verification_passes,
        )

    async def turn(card=None):
        current = ORIGINAL
        extra = {}
        if card:
            selected = card["options"][0]
            current = selected["label"]
            chat = {"extra_config": dict(context)}
            _attach_pending_question(
                chat,
                {"skill_session_id": session, "choice_id": card["choice_id"], "choice_option": selected["key"], "user_message": current},
            )
            extra = chat["extra_config"]
        request = _request(user_message=current, extra_config=extra)
        return await graph.nodes[node](
            {"messages": [HumanMessage(content=current)]},
            {"configurable": {**context, "user_message": current, "graph_request": request}},
        )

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
        submit.assert_not_called()

        await turn(target_card)
        discovery_card = peek_pending_question(key)
        assert discovery_card["options"][0]["label"] == "确认执行预检"
        assert discovery_card["job_confirmation"]["followup_state"]["service_restart"] == "chronyd"
        submit.assert_not_called()

        await turn(discovery_card)
        operation_card = peek_pending_question(key)
        assert operation_card["options"][0]["label"] == "确认执行"
        assert "supervisorctl restart chronyd" in operation_card["question"]
        assert submit.call_count == 1

        completed = await turn(operation_card)
        assert submit.call_count == 2
        if verification_passes:
            assert "已完成「重启 chronyd 服务并核验状态」" in completed["messages"][-1].content
            assert "4188" in completed["messages"][-1].content and "4090" in completed["messages"][-1].content
            return
        postcheck_card = peek_pending_question(key)
        assert postcheck_card["options"][0]["label"] == "确认执行只读复核"
        assert "supervisorctl status chronyd" in postcheck_card["question"]
        assert "restart" not in postcheck_card["question"]
        observed = await turn(postcheck_card)
        final = observed["messages"][-1].content
        assert "原作业 #117" in final and "chronyd RUNNING pid 4188" in final
        assert "second line" not in final and "查看作业记录" not in final
        assert submit.call_count == 3


@pytest.mark.asyncio
async def test_failed_owner_query_cannot_end_from_repeated_unproven_blocked_decisions():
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
    candidates = iter([{"required_fact": "执行参数"}, {"required_fact": "执行参数"}, {"script_content": "supervisorctl status chronyd"}])

    class ModelWithRepeatedBlocker:
        def with_structured_output(self, schema, **_kwargs):
            async def answer(messages, config):
                if schema.__name__ == "JobProbeReview":
                    return schema(read_only=True, obtains_missing_fact=True, necessary_before_draft=True, reason="核实指定服务归属")
                assert "Failed to connect to bus" in str(messages)
                return schema(proposal=next(candidates))

            return SimpleNamespace(ainvoke=answer)

    request = SimpleNamespace(model=ModelWithRepeatedBlocker(), messages=[], override=lambda **kwargs: SimpleNamespace(**kwargs))
    proposed = (await replay._choose_followup(request, None, job_mgmt_run_custom)).result[0].tool_calls[0]["args"]
    assert proposed == {**scope, "script_type": "shell", "prepare_followup": True, "script_content": "supervisorctl status chronyd"}
    assert replay.task.attempts == 5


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
