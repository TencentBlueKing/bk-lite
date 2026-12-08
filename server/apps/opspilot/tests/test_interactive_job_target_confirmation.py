from unittest.mock import AsyncMock, patch

import pytest
from django.test import override_settings
from langchain_core.messages import AIMessage

from apps.opspilot.metis.llm.middleware.terminal_user_choice import finalize_tool_question
from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_run_custom
from apps.opspilot.services.chat_service import _attach_pending_question
from apps.opspilot.utils.pending_question import peek_pending_question
from apps.rpc.job_opspilot import ACTION_LIST_TARGETS, ACTION_SEARCH_TARGETS

OWNER = {"username": "reader", "domain": "example", "team_id": 1, "include_children": False}
TARGET = {"source": "node_mgmt", "id": "default-container", "name": "chronyd", "ip": "192.0.2.13"}
ORIGINAL = "在Linux系统上进行重启chronyd服务并自动查看服务运行状态的运维任务。"


@pytest.fixture(autouse=True)
def local_cache():
    caches = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "interactive-job-target"}}
    # 工具包装器会清理其他测试可能打开的数据库连接。本文件的工具依赖只有缓存和已替换的网关。
    with override_settings(CACHES=caches), patch("apps.opspilot.utils.db_cleanup.close_old_connections"):
        from django.core.cache import cache

        cache.clear()
        yield


@pytest.mark.parametrize("case", ["inventory", "gateway", "id_only", "negated_ip", "explicit_ip", "explicit_name", "explicit_primary_id", "direct"])
def test_only_an_inferred_interactive_host_requires_a_target_choice(case):
    originals = {
        "negated_ip": f"不要在 {TARGET['ip']} 上执行。请在合适的 Linux 节点做只读检查。",
        "explicit_ip": f"在 {TARGET['ip']} 上做只读检查。",
        "explicit_name": f"请在主机{TARGET['name']}上做只读检查。",
        "explicit_primary_id": f"对 ({TARGET['source']}:{TARGET['id']}) 做只读检查。",
    }
    task = originals.get(case, ORIGINAL)
    configurable = {
        "caller_identity": OWNER,
        "skill_session_id": case,
        "user_message": task,
        "user_requests": [task],
        "_opspilot_require_job_target_choice": case != "direct",
        "_job_target_candidates": [TARGET] if case == "inventory" else [],
    }
    config = {"configurable": configurable}
    args = {
        "script_type": "shell",
        "script_content": "command -v componentctl",
        "target_source": TARGET["source"],
        "target_ids": TARGET["id"],
        "prepare_followup": True,
    }
    call = {"id": "draft", "name": job_mgmt_run_custom.name, "args": args, "type": "tool_call"}

    def exact_lookup(action, actor, query):
        assert action == ACTION_SEARCH_TARGETS and actor["team"] == OWNER["team_id"]
        assert query["source"] == TARGET["source"] and query["exact_refs"] == [TARGET["id"]]
        data = {"ids": {TARGET["id"]: TARGET["id"]}}
        if case != "id_only":
            data["targets"] = [{"name": TARGET["name"], "ip": TARGET["ip"]}]
        return {"result": True, "data": data}

    with (
        patch("apps.opspilot.services.job_tool_service._call", side_effect=exact_lookup),
        patch("apps.opspilot.services.job_tool_service._submit_script") as submit,
    ):
        result = job_mgmt_run_custom.invoke(call, config=config)
        if case not in {"inventory", "gateway", "id_only", "negated_ip"}:
            assert result.artifact["job_confirmation"]["target_ids"] == TARGET["id"]
            submit.assert_not_called()
            return

        assert result.artifact["job_target_options"] == ([{**TARGET, "name": "", "ip": ""}] if case == "id_only" else [TARGET])
        assert "job_confirmation" not in result.artifact
        finalize_tool_question(messages=[AIMessage(content="", tool_calls=[call]), result], config=config)
        pending = peek_pending_question(f"skill:{case}")
        option = pending["options"][0]
        if case == "id_only":
            assert option["label"] == f"({TARGET['source']}:{TARGET['id']})"
            blank = {"extra_config": {"caller_identity": OWNER}}
            _attach_pending_question(blank, {"skill_session_id": case, "user_message": ""})
            assert "pending_question" not in blank["extra_config"]
            assert peek_pending_question(f"skill:{case}")["choice_id"] == pending["choice_id"]
        chat = {"extra_config": {"caller_identity": OWNER}}
        _attach_pending_question(chat, {"skill_session_id": case, "choice_id": pending["choice_id"], "choice_option": option["key"]})
        selected = chat["extra_config"]["pending_question"]["selected_job_target"]
        assert selected["id"] == TARGET["id"] and "job_confirmation" not in pending

        bound = {"configurable": {**configurable, "_selected_job_target": selected}}
        proposed = job_mgmt_run_custom.invoke({**call, "id": "continue"}, config=bound)
        assert proposed.artifact["job_confirmation"]["target_ids"] == TARGET["id"]
        if case == "id_only":
            assert f"已选目标：({TARGET['source']}:{TARGET['id']})" in proposed.artifact["job_confirmation"]["question"]
        submit.assert_not_called()


@pytest.mark.asyncio
async def test_discovery_then_custom_job_cannot_skip_selection_of_a_single_inferred_target():
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import HumanMessage

    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep
    from apps.opspilot.metis.llm.chain.node import ToolsNodes
    from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_list_targets
    from apps.opspilot.tests.test_deepagent_engine_service import _FakeGraphBuilder, _request

    class Model(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    nodes = ToolsNodes()
    nodes.all_tools = [job_mgmt_list_targets, job_mgmt_run_custom]
    graph = _FakeGraphBuilder()
    node = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
    scope = {"caller_identity": OWNER, "skill_session_id": "discover-inferred-host"}
    key = f"skill:{scope['skill_session_id']}"
    goal = "在 Linux 系统上发布组件并核验版本。"
    listing = {"id": "list", "name": job_mgmt_list_targets.name, "args": {"source": "node_mgmt", "os_type": "linux"}}
    proposal = {
        "id": "first-draft",
        "name": job_mgmt_run_custom.name,
        "args": {
            "script_type": "shell",
            "script_content": "command -v componentctl",
            "target_source": TARGET["source"],
            "target_ids": TARGET["id"],
            "prepare_followup": True,
        },
    }
    plan = ToolExecutionPlan(
        goal=goal,
        steps=[
            ToolExecutionStep(objective="查询可用节点", tools=[listing["name"]]),
            ToolExecutionStep(objective="准备只读预检", tools=[proposal["name"]]),
        ],
    )
    model = Model(responses=[AIMessage(content="", tool_calls=[listing]), AIMessage(content="查到一个候选。"), AIMessage(content="", tool_calls=[proposal])])
    calls = []

    def gateway(action, actor, body):
        calls.append((action, body))
        if action == ACTION_LIST_TARGETS:
            items = [{**TARGET, "os": "linux"}] if body["source"] == TARGET["source"] else []
            return {"result": True, "data": {"items": items, "has_more": False, "next_cursor": None}}
        assert action == ACTION_SEARCH_TARGETS and body["exact_refs"] == [TARGET["id"]]
        return {"result": True, "data": {"ids": {TARGET["id"]: TARGET["id"]}}}

    with (
        patch.object(nodes, "get_llm_client", return_value=model),
        patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
        patch("apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner.plan", new=AsyncMock(return_value=plan)),
        patch("apps.opspilot.services.job_tool_service._call", side_effect=gateway),
        patch("apps.opspilot.services.job_tool_service._submit_script") as submit,
    ):
        request = _request(user_message=goal, extra_config=scope)
        await graph.nodes[node]({"messages": [HumanMessage(content=goal)]}, {"configurable": {**scope, "graph_request": request}})
        submit.assert_not_called()

    assert [action for action, _ in calls] == [ACTION_LIST_TARGETS, ACTION_LIST_TARGETS, ACTION_SEARCH_TARGETS]
    picker = peek_pending_question(key)
    assert picker and "job_confirmation" not in picker
    assert list(picker["job_target_choice"]["options"].values()) == [TARGET]
