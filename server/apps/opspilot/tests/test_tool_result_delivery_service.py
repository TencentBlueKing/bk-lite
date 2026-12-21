"""工具结果落盘后仍可分析，且作业展示事件不丢失。"""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from ag_ui.encoder import EventEncoder
from deepagents.middleware.filesystem import FilesystemMiddleware
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool

from apps.opspilot.metis.llm.chain.deepagent_assembly import DeepAgentAssemblyMixin
from apps.opspilot.metis.llm.chain.graph import encode_job_script_output
from apps.opspilot.metis.llm.chain.planned_agent import create_planned_agent
from apps.opspilot.metis.llm.middleware.job_confirmation import JOB_TOOL, ToolCallReplayMiddleware
from apps.opspilot.metis.llm.middleware.tool_runtime import ToolResultCompactionMiddleware, ToolVisibilityMiddleware
from apps.opspilot.metis.llm.tools.job_mgmt.tools import job_mgmt_query
from apps.opspilot.services.job_tool_service import _model_script_json
from apps.opspilot.services.python_sandbox.result_backend import build_result_backend
from apps.opspilot.services.python_sandbox.runtime import PythonSandbox


@pytest.fixture
def workspace():
    sandbox = PythonSandbox()
    yield sandbox
    sandbox.close()


@pytest.mark.parametrize("size", [3500, 6000])
def test_job_result_file_can_be_read_without_python_tool_after_compaction(workspace, monkeypatch, size):
    payload = {
        "task_id": 73,
        "status": "失败",
        "targets": [{"name": "web-1", "stdout": "x" * size, "stderr": "ROOT_CAUSE_AT_END", "exit_code": 1}],
    }
    raw = _model_script_json(payload)
    monkeypatch.setattr("apps.opspilot.metis.llm.tools.job_mgmt.tools.query_job", lambda *args: raw)
    visible, hidden = DeepAgentAssemblyMixin._build_planned_execution_tool_visibility(
        skill_sources=[], skills_only_plan=False, registered_tools=[job_mgmt_query]
    )

    class Model(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            names = {getattr(tool, "name", "") for tool in tools}
            assert {"read_file", "grep"} <= names
            assert "python_execute_direct" not in names
            return self

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            results = [message for message in messages if isinstance(message, ToolMessage)]
            if not results:
                msg = AIMessage(content="", tool_calls=[{"name": "job_mgmt_query", "args": {"task_id": 73}, "id": "job"}])
            elif len(results) == 1:
                assert "ROOT_CAUSE_AT_END" not in results[0].content
                path = "/large_tool_results/job"
                assert path in results[0].content
                msg = AIMessage(
                    content="",
                    tool_calls=[{"name": "grep", "args": {"path": path, "pattern": "ROOT_CAUSE_AT_END", "output_mode": "content"}, "id": "read"}],
                )
            else:
                assert "ROOT_CAUSE_AT_END" in results[-1].content
                msg = AIMessage(content="已从脚本 stderr 定位 ROOT_CAUSE_AT_END")
            return ChatResult(generations=[ChatGeneration(message=msg)])

    agent = create_planned_agent(
        backend=build_result_backend(workspace),
        result_token_limit=750,
        model=Model(responses=[]),
        tools=[job_mgmt_query],
        middleware=[
            ToolVisibilityMiddleware(
                business_tools=[job_mgmt_query],
                active_tools=[job_mgmt_query],
                always_visible_tools=visible,
                hidden_tools=hidden,
                allow_unregistered_tools=False,
            ),
            ToolResultCompactionMiddleware(max_tool_chars=1500, preserve_tool_results=True),
        ],
    )
    result = agent.invoke({"messages": [HumanMessage(content="分析作业失败原因")]})
    assert result["messages"][-1].content == "已从脚本 stderr 定位 ROOT_CAUSE_AT_END"
    assert Path(workspace.files()[0]).read_text() == raw


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit_analysis", [True, False], ids=["analysis", "query"])
async def test_confirmed_job_answer_reads_only_its_own_large_result(workspace, explicit_analysis):
    goal = "获取容器节点的系统配置并分析是否有需要优化的" if explicit_analysis else "查看容器节点还有多少可用内存"
    arguments = {"target_ids": "7", "target_source": "manual", "script_type": "shell", "script_content": "free -m"}
    backend = build_result_backend(workspace)
    other_path = "/large_tool_results/unrelated-report"
    backend.write(other_path, "UNRELATED_REPORT_SENTINEL")
    stdout = "系统基本信息\n" + "x" * 6000 + "\n可用内存 945Mi"
    raw = _model_script_json(
        {"task_id": 136, "status": "成功", "targets": [{"name": "目标节点", "ip": "192.0.2.7", "stdout": stdout, "exit_code": 0}]},
        execution_status="success",
        job_name="采集容器节点系统配置",
    )
    executions = []

    @tool(JOB_TOOL, response_format="content_and_artifact")
    def run(target_ids: str, target_source: str, script_type: str, script_content: str):
        """按已确认的参数执行。"""
        executions.append((target_ids, target_source, script_type, script_content))
        return raw, {"task_id": 136, "execution_status": "success"}

    class AnalysisModel(FakeMessagesListChatModel):
        def with_structured_output(self, schema, **kwargs):
            if not explicit_analysis and "entire_script_read_only" in schema.model_fields:
                verdict = schema(entire_script_read_only=True, provided_prerequisite=False, pending_action_quote="")
                return SimpleNamespace(ainvoke=AsyncMock(return_value=verdict))
            raise NotImplementedError

        def bind_tools(self, tools, **kwargs):
            names = {item.name for item in tools}
            assert names == {"read_file", "grep"}
            return self

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            assert any(goal in message.content for message in messages if isinstance(message.content, str))
            results = {message.tool_call_id: message for message in messages if isinstance(message, ToolMessage)}
            own = next(item for item in results.values() if item.name == JOB_TOOL and (item.artifact or {}).get("task_id") == 136)
            own_path = f"/large_tool_results/{own.tool_call_id}"
            assert own_path in own.content
            assert "945Mi" not in own.content
            if "own-read" not in results:
                msg = AIMessage(
                    content="",
                    tool_calls=[
                        {"name": "read_file", "args": {"file_path": other_path}, "id": "unrelated-read"},
                        {"name": JOB_TOOL, "args": arguments, "id": "unapproved-job"},
                        {"name": "grep", "args": {"path": own_path, "pattern": "945Mi", "output_mode": "content"}, "id": "own-read"},
                    ],
                )
            else:
                assert "945Mi" in results["own-read"].content
                assert results["unrelated-read"].status == "error"
                assert "UNRELATED_REPORT_SENTINEL" not in results["unrelated-read"].content
                assert results["unapproved-job"].status == "error"
                answer = "可用内存实测为 945Mi。"
                if explicit_analysis:
                    answer += "建议先跟踪持续压力，再决定是否调整。"
                msg = AIMessage(content=answer)
            return ChatResult(generations=[ChatGeneration(message=msg)])

    visible, hidden = DeepAgentAssemblyMixin._build_planned_execution_tool_visibility(
        skill_sources=[], skills_only_plan=False, registered_tools=[run]
    )
    agent = create_planned_agent(
        backend=backend,
        result_token_limit=750,
        model=AnalysisModel(responses=[]),
        tools=[run],
        middleware=[
            ToolVisibilityMiddleware(
                business_tools=[run],
                active_tools=[run],
                always_visible_tools=visible,
                hidden_tools=hidden,
                allow_unregistered_tools=False,
            ),
            ToolResultCompactionMiddleware(max_tool_chars=1500, preserve_tool_results=True),
            ToolCallReplayMiddleware(JOB_TOOL, arguments, user_requests=(goal,)),
        ],
    )
    result = await agent.ainvoke({"messages": [HumanMessage(content="确认执行")]})
    assert executions == [("7", "manual", "shell", "free -m")]
    answer = result["messages"][-1].content
    assert "945Mi" in answer
    assert ("跟踪持续压力" in answer) is explicit_analysis
    assert "UNRELATED_REPORT_SENTINEL" not in answer


@pytest.mark.django_db
def test_offloaded_job_message_still_produces_display_event(workspace, monkeypatch):
    payload = {"task_id": 73, "status": "成功", "targets": [{"stdout": "x" * 6000}]}
    monkeypatch.setattr("apps.opspilot.metis.llm.tools.job_mgmt.tools.query_job", lambda *args: _model_script_json(payload))
    monkeypatch.setattr("apps.opspilot.services.job_tool_service.latest_display_payload", lambda task_id: payload if task_id == 73 else None)
    message = job_mgmt_query.invoke({"name": "job_mgmt_query", "args": {"task_id": 73}, "id": "job", "type": "tool_call"})
    result = FilesystemMiddleware(backend=build_result_backend(workspace), tool_token_limit_before_evict=1000).wrap_tool_call(
        SimpleNamespace(tool_call={"name": "job_mgmt_query"}, runtime=None), lambda _: message
    )
    event = encode_job_script_output(EventEncoder(), "job_mgmt_query", result, tool_call_id="display-job")
    assert event is not None
    assert json.loads(event.removeprefix("data: ").strip())["value"] == {**payload, "tool_call_id": "display-job"}
    assert "tool_call_id" not in payload


@pytest.mark.parametrize("async_call", [False, True])
@pytest.mark.asyncio
async def test_default_offload_boundary_and_metadata(workspace, async_call):
    middleware = FilesystemMiddleware(backend=build_result_backend(workspace), tool_token_limit_before_evict=1000)
    request = SimpleNamespace(tool_call={"name": "job_mgmt_query"}, runtime=None)
    for size in (4000, 4001):
        message = ToolMessage(content="文" * size, tool_call_id="job", name="job_mgmt_query", artifact={"task_id": 73})

        async def handler(_):
            return message

        result = await middleware.awrap_tool_call(request, handler) if async_call else middleware.wrap_tool_call(request, lambda _: message)
        if size == 4000:
            assert result is message
            assert workspace.files() == []
        else:
            assert "read_file" in result.content
            assert result.artifact == {"task_id": 73}
            assert result.tool_call_id == "job"
            assert Path(workspace.files()[0]).read_text() == message.content


def test_result_reader_is_hidden_in_summary_stage(workspace):
    from langchain.agents.middleware import ModelRequest

    visible, hidden = DeepAgentAssemblyMixin._build_planned_execution_tool_visibility(skill_sources=[], skills_only_plan=False, registered_tools=[])
    policy = ToolVisibilityMiddleware(
        business_tools=[],
        active_tools=[],
        always_visible_tools=visible,
        hidden_tools=hidden,
        allow_unregistered_tools=False,
        include_always_visible=False,
    )
    request = ModelRequest(
        model=SimpleNamespace(),
        tools=FilesystemMiddleware(backend=build_result_backend(workspace)).tools,
        messages=[],
        state={},
        runtime=SimpleNamespace(),
    )
    policy.wrap_model_call(request, lambda prepared: pytest.fail("summary exposed a tool") if prepared.tools else None)


def test_complete_alert_file_is_aggregated_beyond_preview(workspace, mocker):
    from apps.opspilot.metis.llm.tools.alerts.queries import alerts_list_alerts
    from apps.opspilot.metis.llm.tools.python.executor import python_execute_direct

    mocker.patch("apps.opspilot.utils.db_cleanup.close_old_connections")
    rows = [{"alert_id": str(index), "item": "cpu" if index < 100 else "memory", "content": "x" * 100} for index in range(203)]
    mocker.patch(
        "apps.opspilot.metis.llm.tools.alerts.queries.call_alerts_rpc",
        side_effect=[
            {"success": True, "data": {"count": 203, "page": page, "page_size": 100, "items": rows[(page - 1) * 100 : page * 100]}}
            for page in (1, 2, 3)
        ],
    )
    config = {"configurable": {"python_sandbox": workspace}}
    message = alerts_list_alerts.invoke(
        {"name": "alerts_list_alerts", "args": {"status": "active"}, "id": "alerts", "type": "tool_call"}, config=config
    )
    middleware = FilesystemMiddleware(backend=build_result_backend(workspace), tool_token_limit_before_evict=1000)
    result = middleware.wrap_tool_call(SimpleNamespace(tool_call={"name": "alerts_list_alerts"}, runtime=None), lambda _: message)
    assert "/large_tool_results/alerts" in result.content
    code = (
        "import json\nfrom collections import Counter\n"
        "with open('large_tool_results/alerts') as stream:\n    data = json.load(stream)['data']\n"
        "assert data['complete'] and len(data['items']) == data['count']\n"
        "print(json.dumps({'count': data['count'], 'metrics': dict(Counter(row['item'] for row in data['items'])), "
        "'last_id': data['items'][-1]['alert_id']}))"
    )
    aggregate = json.loads(python_execute_direct.invoke({"code": code}, config=config))
    assert aggregate == {"count": 203, "metrics": {"cpu": 100, "memory": 103}, "last_id": "202"}


def test_selected_python_is_available_for_result_analysis_but_hidden_in_summary(workspace):
    from langchain.agents.middleware import ModelRequest

    from apps.opspilot.metis.llm.tools.python.executor import python_execute_direct

    registered = [job_mgmt_query, python_execute_direct]
    visible, hidden = DeepAgentAssemblyMixin._build_planned_execution_tool_visibility(
        skill_sources=[], skills_only_plan=False, registered_tools=registered
    )
    active = [job_mgmt_query]
    policy = ToolVisibilityMiddleware(
        business_tools=registered,
        active_tools=active,
        always_visible_tools=visible,
        hidden_tools=hidden,
        allow_unregistered_tools=False,
    )
    request = ModelRequest(model=SimpleNamespace(), tools=registered, messages=[], state={}, runtime=SimpleNamespace())
    exposed = policy.wrap_model_call(request, lambda prepared: {tool.name for tool in prepared.tools})
    assert "python_execute_direct" in exposed
    policy.include_always_visible = False
    active.clear()
    exposed = policy.wrap_model_call(request, lambda prepared: {tool.name for tool in prepared.tools})
    assert not exposed
    denied = policy.wrap_tool_call(
        SimpleNamespace(tool_call={"name": "python_execute_direct", "args": {"code": "print(1)"}, "id": "python"}),
        lambda _: pytest.fail("summary executed Python"),
    )
    assert denied.status == "error"
