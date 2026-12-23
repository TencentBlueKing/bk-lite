"""DeepAgent 统一引擎接线单测（service 层，全程 mock，无 DB/网络/真实 LLM）。

覆盖 ToolsNodes.build_deepagent_nodes 及其辅助方法如何把 BK-Lite 的
tools/MCP、knowledge_retrieve 工具、SKILL.md 技能（MinIO backend）、人工审批
（interrupt_on）真实接入 deepagents.create_deep_agent，以及 AG-UI 内置工具过滤。
"""

import asyncio
import io
import json
import logging
import os
import subprocess
import sys
import traceback
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from langchain_core.messages import HumanMessage

from apps.core.logger import SafeLogException, opspilot_logger
from apps.opspilot.metis.llm.chain.node import (
    MISSING_PARAMS_ABORT_LOG,
    MISSING_PARAMS_NUDGE_LOG,
    ToolsNodes,
    _bounded_log_field,
    _missing_params_log_args,
)
from apps.opspilot.metis.llm.middleware.tool_runtime import (
    PLANNED_EXECUTION_HIDDEN_DEEPAGENT_TOOLS,
    SkillExecutionGuardMiddleware,
    ToolVisibilityMiddleware,
    is_progressive_tools_enabled,
)
from apps.opspilot.metis.llm.tools.rpc_identity import wrap_success

pytestmark = pytest.mark.unit


def _tool(name):
    t = MagicMock()
    t.name = name
    return t


_HITL_ALWAYS_ON = frozenset({"request_user_choice"})


def _assert_visible_tool_steps(actual_calls, expected_steps):
    """规划工具按集合包含关系断言，执行步只允许额外出现 HITL 选择卡。"""
    assert len(actual_calls) == len(expected_steps), (actual_calls, expected_steps)
    for actual, expected in zip(actual_calls, expected_steps):
        actual_set, expected_set = set(actual), set(expected)
        extra = actual_set - expected_set
        assert expected_set <= actual_set, (actual, expected)
        assert extra <= _HITL_ALWAYS_ON, (actual, expected)


def _assert_registered_tool_names(tools, expected_names):
    names = {getattr(tool, "name", "") for tool in tools}
    expected = set(expected_names)
    extra = names - expected
    assert expected <= names, names
    assert extra <= _HITL_ALWAYS_ON, names


def _request(**overrides):
    base = dict(
        system_message_prompt="你是运维助手",
        naive_rag_request=[],
        extra_config={},
        approval_config=None,
        user_id="u1",
        thread_id="thread-ut-1",
    )
    base.update(overrides)
    return SimpleNamespace(**base)


class TestBuildInterruptOn:
    def test_disabled_returns_none(self):
        n = ToolsNodes()
        req = _request(approval_config=SimpleNamespace(enabled=False, tools=[]))
        assert n._build_interrupt_on(req, [_tool("a")]) is None

    def test_no_approval_config_returns_none(self):
        n = ToolsNodes()
        assert n._build_interrupt_on(_request(), [_tool("a")]) is None

    def test_named_tools_only(self):
        n = ToolsNodes()
        req = _request(approval_config=SimpleNamespace(enabled=True, tools=["danger_tool"]))
        result = n._build_interrupt_on(req, [_tool("danger_tool"), _tool("safe_tool")])
        assert result == {"danger_tool": True}

    def test_metadata_approval_required_unions_named_tools(self):
        n = ToolsNodes()
        exec_tool = MagicMock()
        exec_tool.name = "exec_in_pod"
        exec_tool.metadata = {"approval": {"required": True}}
        req = _request(approval_config=SimpleNamespace(enabled=True, tools=["danger_tool"]))
        result = n._build_interrupt_on(req, [_tool("danger_tool"), exec_tool, _tool("safe_tool")])
        assert result == {"danger_tool": True, "exec_in_pod": True}

    def test_metadata_approval_required_ignored_when_approval_disabled(self):
        n = ToolsNodes()
        exec_tool = MagicMock()
        exec_tool.name = "exec_in_pod"
        exec_tool.metadata = {"approval": {"required": True}}
        req = _request(approval_config=SimpleNamespace(enabled=False, tools=[]))
        assert n._build_interrupt_on(req, [exec_tool]) is None

    def test_empty_tools_means_all_business_tools_excluding_builtins(self):
        n = ToolsNodes()
        req = _request(approval_config=SimpleNamespace(enabled=True, tools=[]))
        tools = [_tool("shell"), _tool("read_file"), _tool("write_todos"), _tool("k8s")]
        result = n._build_interrupt_on(req, tools)
        # deepagents 内置工具（read_file/write_todos）被排除
        assert result == {"shell": True, "k8s": True}


class TestCollectTools:
    def test_unattended_does_not_expose_choice_tool(self):
        n = ToolsNodes()
        n.all_tools = [_tool("monitor_list_objects")]
        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            tools = n._collect_deepagent_tools(_request(extra_config={"unattended": True}))
        assert [tool.name for tool in tools] == ["monitor_list_objects"]

    def test_unattended_k8s_report_uses_default_without_question(self):
        node = ToolsNodes()
        node._enable_config_analysis_report = lambda: True
        node._enable_repair_diff_report = lambda: True
        node._emit_k8s_repair_report = AsyncMock()
        config = {"configurable": {"graph_request": _request(extra_config={"unattended": True})}}
        with patch(
            "apps.opspilot.metis.llm.chain.node.find_pending_k8s_analysis_choice",
            return_value={
                "_deployments_full": [{"name": "api"}],
                "problematic": 1,
            },
        ), patch("apps.opspilot.metis.llm.chain.node.finalize_user_choice") as choice:
            assert asyncio.run(node._run_pending_k8s_repair_workflow([], config)) is True
        assert node._emit_k8s_repair_report.await_args.args[1] == "all"
        choice.assert_not_called()

    def test_uses_all_tools_and_appends_kb_tool(self):
        n = ToolsNodes()
        n.all_tools = [_tool("shell"), _tool("k8s")]
        kb = _tool("knowledge_retrieve")
        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=kb):
            tools = n._collect_deepagent_tools(_request())
        names = [t.name for t in tools]
        assert names[:3] == ["shell", "k8s", "knowledge_retrieve"]
        assert "request_user_choice" in names

    def test_no_kb_tool_when_none(self):
        n = ToolsNodes()
        n.all_tools = [_tool("shell")]
        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            tools = n._collect_deepagent_tools(_request())
        names = [t.name for t in tools]
        assert names[0] == "shell"
        assert "request_user_choice" in names

    def test_empty_catalog_does_not_inject_choice_tool(self):
        n = ToolsNodes()
        n.all_tools = []
        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            tools = n._collect_deepagent_tools(_request())
        assert tools == []
        assert ToolsNodes._should_use_lightweight_direct_reply(tools, []) is True

    def test_choice_tool_is_always_visible_for_planned_steps(self):
        n = ToolsNodes()
        n.all_tools = [_tool("monitor_list_object_instances")]
        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            tools = n._collect_deepagent_tools(_request())
        always_visible, _hidden = n._build_planned_execution_tool_visibility(
            skill_sources=[],
            skills_only_plan=False,
            registered_tools=tools,
        )
        assert "request_user_choice" in always_visible


class TestSkillBackendSources:
    def test_no_packages_returns_none_empty(self):
        n = ToolsNodes()
        with patch.object(ToolsNodes, "_resolve_skill_packages", return_value=[]):
            backend, sources, sandbox_dir = n._build_skill_backend_and_sources(_request())
        assert backend is None and sources == [] and sandbox_dir is None

    def test_materializes_packages_into_local_workspace(self):
        from apps.opspilot.services.python_sandbox.skill_backend import LocalSkillBackend

        node = ToolsNodes()
        packages = [{"name": "k8s-triage"}, {"name": "log-analysis"}]
        sandbox = MagicMock(workspace="/tmp/opspilot-test")
        with (
            patch("deepagents.backends.LocalShellBackend") as host_backend,
            patch("apps.opspilot.services.python_sandbox.provisioning.materialize_local_skill") as materialize,
        ):
            backend, sources, directory = node._build_skill_backend_and_sources(_request(), packages=packages, sandbox=sandbox)
        assert isinstance(backend, LocalSkillBackend)
        assert backend.sandbox is sandbox
        assert sources == ["/skills/"] and directory is None
        assert materialize.call_count == 2
        host_backend.assert_not_called()
        sandbox.execute_command.assert_not_called()

    def test_skill_deps_install_in_workspace_only_once_per_package(self):
        from deepagents.backends.protocol import ExecuteResponse

        from apps.opspilot.services.python_sandbox.skill_backend import LocalSkillBackend

        sandbox = MagicMock(workspace="/tmp/opspilot-test")
        sandbox.execute_command.side_effect = lambda *args, **kwargs: ExecuteResponse(output="ok", exit_code=0)
        backend = LocalSkillBackend(sandbox)
        backend.set_packages([{"name": "demo", "required_python_packages": ["pandas"]}])
        backend.execute("python /skills/demo/script.py")
        backend.execute("python /skills/demo/script.py")
        commands = [call.args[0] for call in sandbox.execute_command.call_args_list]
        assert len([command for command in commands if "pip install" in command]) == 1
        assert "npm install" in commands[0]
        assert "pandas" in commands[0]

    def test_ppt_master_execute_does_not_pip_install(self):
        from deepagents.backends.protocol import ExecuteResponse

        from apps.opspilot.services.python_sandbox.skill_backend import LocalSkillBackend

        sandbox = MagicMock(workspace="/tmp/opspilot-test")
        sandbox.execute_command.side_effect = lambda *args, **kwargs: ExecuteResponse(output="ok", exit_code=0)
        backend = LocalSkillBackend(sandbox)
        backend.set_packages(
            [
                {
                    "package_id": "ppt-master",
                    "name": "ppt-master",
                    "required_python_packages": ["PyMuPDF", "edge-tts"],
                }
            ]
        )
        result = backend.execute("python /skills/ppt-master/scripts/svg_to_pptx.py projects/a")
        commands = [call.args[0] for call in sandbox.execute_command.call_args_list]
        assert result.exit_code == 0
        assert not any("pip install" in command or "npm install" in command for command in commands)
        assert any("svg_to_pptx.py" in command for command in commands)

    def test_materialize_failure_is_explicit_without_host_fallback(self):
        node = ToolsNodes()
        error = RuntimeError("boom")
        with (
            patch("deepagents.backends.LocalShellBackend") as host_backend,
            patch("apps.opspilot.services.python_sandbox.provisioning.materialize_local_skill", side_effect=error),
        ):
            with pytest.raises(RuntimeError) as caught:
                node._build_skill_backend_and_sources(_request(), packages=[{"name": "a"}], sandbox=MagicMock())
        assert caught.value is error
        host_backend.assert_not_called()

    def test_sandbox_env_excludes_host_secrets(self):
        n = ToolsNodes()
        os.environ["DB_PASSWORD"] = "should-not-leak"
        try:
            env = n._sandbox_env("/tmp/run-xyz")
        finally:
            os.environ.pop("DB_PASSWORD", None)
        assert "DB_PASSWORD" not in env
        allowed = {"PATH", "LANG", "LC_ALL", "TMPDIR", "HOME", "KUBECONFIG", "PYTHONIOENCODING", "PYTHONUTF8"}
        allowed.update(n._WINDOWS_SOCKET_ENV_KEYS)
        assert set(env).issubset(allowed)
        assert env["TMPDIR"] == "/tmp/run-xyz"
        if os.name == "nt":
            assert env.get("SystemRoot")
            assert "SYSTEMROOT" not in env
            assert env.get("TEMP") == "/tmp/run-xyz"
            assert env.get("TMP") == "/tmp/run-xyz"
            path_entries = env["PATH"].split(os.pathsep)
            assert any(p.lower().endswith("\\system32") or p.lower().endswith("/system32") for p in path_entries)

    def test_sandbox_env_can_create_socket(self):
        """精简沙箱 env 必须能初始化套接字。Windows 缺 SystemRoot 会 WinError 10106。"""
        n = ToolsNodes()
        env = n._sandbox_env(os.path.abspath("/tmp/run-socket"))
        completed = subprocess.run(
            [sys.executable, "-c", "import socket; socket.socket().close()"],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert completed.returncode == 0, completed.stderr

    def test_cleanup_sandbox_removes_dir(self):
        import tempfile

        n = ToolsNodes()
        d = tempfile.mkdtemp(prefix="run-")
        assert os.path.isdir(d)
        n._cleanup_sandbox(d)
        assert not os.path.exists(d)
        n._cleanup_sandbox(None)  # None 安全

    def test_sandbox_prefers_runtime_python_when_parent_path_only_has_system_python(self):
        n = ToolsNodes()

        with patch.dict(os.environ, {"PATH": os.pathsep.join(["/usr/bin", "/bin"])}):
            env = n._sandbox_env("/tmp/run-python-path")

        path_entries = env["PATH"].split(os.pathsep)
        assert path_entries[0] == os.path.dirname(sys.executable)
        python_cmd = "python" if os.name == "nt" else "python3"
        completed = subprocess.run(
            [python_cmd, "-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        assert completed.stdout.strip() == f"{sys.version_info.major}.{sys.version_info.minor}"


class _FakeGraphBuilder:
    def __init__(self):
        self.nodes = {}

    def add_node(self, name, fn):
        self.nodes[name] = fn


def test_should_use_lightweight_direct_reply():
    from apps.opspilot.metis.llm.chain.node import ToolsNodes
    from apps.opspilot.metis.llm.tools.resident_builtins import forced_resident_steps

    assert ToolsNodes._should_use_lightweight_direct_reply([], []) is True
    assert ToolsNodes._should_use_lightweight_direct_reply([], None) is True
    assert ToolsNodes._should_use_lightweight_direct_reply([_tool("request_user_choice")], []) is True
    assert ToolsNodes._should_use_lightweight_direct_reply([_tool("shell")], []) is False
    assert ToolsNodes._should_use_lightweight_direct_reply([_tool("shell"), _tool("request_user_choice")], []) is False
    assert ToolsNodes._should_use_lightweight_direct_reply([], ["/skills/"]) is False
    assert bool(forced_resident_steps("生成一个excel文件", {"generate_attachment_file"})) is True
    assert bool(forced_resident_steps("你好", {"generate_attachment_file"})) is False
    assert ToolsNodes._should_use_lightweight_direct_reply([_tool("generate_attachment_file")], []) is True
    assert ToolsNodes._should_use_lightweight_direct_reply([_tool("get_current_time")], []) is True


def test_should_use_lightweight_after_empty_plan():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep
    from apps.opspilot.metis.llm.chain.node import ToolsNodes

    assert ToolsNodes._should_use_lightweight_after_empty_plan(ToolExecutionPlan(goal="hi", steps=[])) is True
    assert (
        ToolsNodes._should_use_lightweight_after_empty_plan(
            ToolExecutionPlan(goal="use skill", steps=[ToolExecutionStep(objective="读技能", tools=["__use_skills__"])])
        )
        is False
    )


def test_build_lightweight_system_prompt_is_short():
    from apps.opspilot.metis.llm.chain.node import ToolsNodes

    prompt = ToolsNodes._build_lightweight_system_prompt("你是运维助手")
    assert "你是运维助手" in prompt
    assert "直接用中文简洁回答用户" not in prompt
    english = ToolsNodes._build_lightweight_system_prompt("Reply in English")
    assert "Reply in English" in english
    assert "直接用中文简洁回答用户" not in english
    assert "DeepAgent" not in prompt
    assert "write_todos" not in prompt
    assert "read_file" not in prompt
    assert len(prompt) < 500
    with_skills = ToolsNodes._build_lightweight_system_prompt("你是运维助手", skills_available=True)
    assert "不需要调用工具或读取技能文件" in with_skills
    assert "当前没有可用工具与技能" not in with_skills


class TestBuildDeepagentNodes:
    def _run_wrapper(
        self,
        node,
        req,
        captured,
        *,
        plan_payload=None,
        plan_payloads=None,
        failing_agent_calls=(),
        raising_agent_calls=None,
        direct_reply_content=None,
        agent_reply=None,
        agent_replies=None,
        agent_step_tool_results=None,
        input_messages=None,
    ):
        gb = _FakeGraphBuilder()

        async def _build():
            return await node.build_deepagent_nodes(gb, composite_node_name="deep_agent")

        # 主线程无 event loop 时 `asyncio.get_event_loop()` 抛 RuntimeError;
        # 用 `asyncio.run()` 自管理 loop 创建/关闭。
        name = asyncio.run(_build())
        wrapper = gb.nodes[name]

        from langchain_core.messages import AIMessage, HumanMessage

        if input_messages is None:
            input_messages = [HumanMessage(content="排查 pod 崩溃")]

        fake_agent = MagicMock()

        async def _ainvoke(payload, config=None):
            captured.setdefault("ainvoke_messages", []).append(payload["messages"])
            middleware_list = list(captured["create_kwargs"].get("middleware") or [])
            visibility = next(
                (middleware for middleware in middleware_list if isinstance(middleware, ToolVisibilityMiddleware)),
                None,
            )
            if visibility is not None:
                visible_request = visibility._filter_request(
                    SimpleNamespace(
                        tools=[
                            *captured["create_kwargs"]["tools"],
                            _tool("write_todos"),
                            _tool("task"),
                            _tool("execute"),
                        ],
                        override=lambda **changes: SimpleNamespace(**changes),
                    )
                )
                captured.setdefault("visible_tool_calls", []).append([tool.name for tool in visible_request.tools])
            else:
                captured.setdefault("visible_tool_calls", []).append([tool.name for tool in captured["create_kwargs"]["tools"]])
            extra = getattr(req, "extra_config", None) or {}
            captured.setdefault("hide_during_ainvoke", []).append(bool(extra.get("opspilot_hide_planned_step_text")))
            call_index = len(captured["visible_tool_calls"])
            if raising_agent_calls and call_index in raising_agent_calls:
                raise raising_agent_calls[call_index]
            if agent_replies and call_index in agent_replies:
                reply_text = agent_replies[call_index]
            else:
                reply_text = agent_reply or f"执行结果 {call_index}"
            appended_messages = [reply_text if isinstance(reply_text, AIMessage) else AIMessage(content=reply_text)]
            tool_result = (agent_step_tool_results or {}).get(call_index)
            if tool_result is not None:
                from langchain_core.messages import ToolMessage

                tool_name, tool_content = tool_result[:2]
                tool_call_id = f"step-tool-{call_index}"
                appended_messages = [
                    AIMessage(
                        content="",
                        tool_calls=[{"id": tool_call_id, "name": tool_name, "args": {}}],
                    ),
                    ToolMessage(
                        content=tool_content,
                        tool_call_id=tool_call_id,
                        name=tool_name,
                        artifact=tool_result[2] if len(tool_result) > 2 else None,
                    ),
                    *appended_messages,
                ]
            if call_index in failing_agent_calls:
                from langchain_core.messages import ToolMessage

                fail_spec = failing_agent_calls[call_index] if isinstance(failing_agent_calls, dict) else None
                if isinstance(fail_spec, dict):
                    tool_content = fail_spec.get("content", "connection refused")
                    tool_status = fail_spec.get("status", "error")
                    tool_name = fail_spec.get("name", "diagnose_kubernetes_pod_issues")
                else:
                    tool_content = "connection refused"
                    tool_status = "error"
                    tool_name = "diagnose_kubernetes_pod_issues"
                appended_messages.insert(
                    0,
                    ToolMessage(
                        content=tool_content,
                        name=tool_name,
                        tool_call_id=f"failed-{call_index}",
                        status=tool_status,
                    ),
                )
            return {
                **payload,
                "messages": list(payload["messages"]) + appended_messages,
            }

        fake_agent.ainvoke = _ainvoke

        def _create(**kwargs):
            captured["create_kwargs"] = kwargs
            return fake_agent

        planned_responses = iter(plan_payloads or [])

        class _FakeLLM:
            async def ainvoke(self, messages, config=None):
                captured.setdefault("llm_calls", []).append(messages)
                joined = "\n".join(str(getattr(message, "content", "") or "") for message in messages)
                is_planner = "工具执行规划器" in joined or "紧凑工具目录" in joined
                if is_planner:
                    captured.setdefault("planner_calls", []).append(messages)
                    payload = next(planned_responses) if plan_payloads is not None else plan_payload or {"goal": "直接回答", "steps": []}
                    return AIMessage(
                        content=json.dumps(
                            payload,
                            ensure_ascii=False,
                        ),
                        usage_metadata={
                            "input_tokens": 100,
                            "output_tokens": 20,
                            "total_tokens": 120,
                        },
                    )
                captured.setdefault("direct_reply_calls", []).append(messages)
                return AIMessage(
                    content=direct_reply_content or "轻量直答",
                    usage_metadata={
                        "input_tokens": 80,
                        "output_tokens": 10,
                        "total_tokens": 90,
                    },
                )

        with (
            patch("apps.opspilot.metis.llm.chain.node.create_planned_agent", side_effect=_create),
            patch("apps.opspilot.metis.llm.chain.node.create_deep_agent", side_effect=_create),
            patch.object(ToolsNodes, "get_llm_client", return_value=_FakeLLM()),
        ):
            config = {"configurable": {"graph_request": req}}
            # 主线程无 event loop 时 `asyncio.get_event_loop()` 抛 RuntimeError;
            # 用 `asyncio.run()` 自管理 loop 创建/关闭。
            result = asyncio.run(wrapper({"messages": input_messages}, config))
        return result

    def test_unattended_planned_execution_exposes_no_choice_and_instructs_agent(self):
        node = ToolsNodes()
        node.all_tools = [_tool("alerts_list_alerts")]
        req = _request(user_message="查询告警", extra_config={"unattended": True})
        captured = {}
        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "查询告警",
                    "steps": [{"objective": "查询告警", "tools": ["alerts_list_alerts"]}],
                },
            )
        assert "request_user_choice" not in [tool.name for tool in captured["create_kwargs"]["tools"]]
        assert "【无人值守】" in captured["create_kwargs"]["system_prompt"]
        assert any("【无人值守】" in str(message.content) for message in captured["planner_calls"][0])

    @pytest.mark.parametrize("strategy,allowed", [("skip", False), ("deny", False), ("allow", True)])
    def test_unattended_respects_configured_approval_strategy(self, strategy, allowed):
        node = ToolsNodes()
        node.all_tools = [_tool("read_data"), _tool("danger_tool")]
        req = _request(
            user_message="查询",
            extra_config={"unattended": True},
            approval_config=SimpleNamespace(
                enabled=True,
                tools=["danger_tool"],
                unattended_strategy=strategy,
            ),
        )
        captured = {}
        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "查询",
                    "steps": [{"objective": "读取", "tools": ["read_data"]}],
                },
            )
        names = {tool.name for tool in captured["create_kwargs"]["tools"]}
        assert ("danger_tool" in names) is allowed
        assert "interrupt_on" not in captured["create_kwargs"]

    def test_lightweight_direct_reply_skips_planner_and_deepagent(self):
        node = ToolsNodes()
        node.all_tools = []
        req = _request(user_message="你好", system_message_prompt="你是助手")
        captured = {}

        with (
            patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None),
            patch.object(ToolsNodes, "_build_skill_backend_and_sources", return_value=(None, [], None)),
        ):
            result = self._run_wrapper(
                node,
                req,
                captured,
                direct_reply_content="你好！有什么可以帮你的？",
            )

        assert "create_kwargs" not in captured
        assert captured.get("planner_calls") in (None, [])
        assert len(captured["direct_reply_calls"]) == 1
        system_text = str(captured["direct_reply_calls"][0][0].content)
        assert "DeepAgent" not in system_text
        assert "read_file" not in system_text
        assert result["messages"][0].content == "你好！有什么可以帮你的？"

    def test_empty_plan_with_skill_packages_skips_deepagent(self):
        """已启用技能包但规划器返回空 steps（寒暄）时，不物化沙箱、不创建 DeepAgent。"""
        node = ToolsNodes()
        node.all_tools = []
        req = _request(user_message="你好")
        captured = {}
        pkgs = [{"name": "kubernetes-specialist", "description": "K8s 排障"}]

        with (
            patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None),
            patch.object(ToolsNodes, "_resolve_skill_packages", return_value=pkgs),
            patch.object(ToolsNodes, "_build_skill_backend_and_sources", return_value=(MagicMock(), ["/skills/"], None)) as build_skills,
        ):
            result = self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={"goal": "问候", "steps": []},
                direct_reply_content="你好！",
            )

        assert "create_kwargs" not in captured
        build_skills.assert_not_called()
        assert len(captured["planner_calls"]) == 1
        planner_text = "\n".join(str(m.content) for m in captured["planner_calls"][0])
        assert "可用技能包" in planner_text
        assert "kubernetes-specialist" in planner_text
        assert len(captured["direct_reply_calls"]) == 1
        assert "不需要调用工具或读取技能文件" in str(captured["direct_reply_calls"][0][0].content)
        assert result["messages"][0].content == "你好！"

    def test_empty_plan_named_skill_mounts_runtime(self):
        """点名技能包做事时，规划器交回的空步骤不能再走无工具直答。"""
        node = ToolsNodes()
        node.all_tools = []
        req = _request(user_message="请用 Slack GIF 技能做一张 128×128 的表情动画，保存成 gif。")
        captured = {}
        pkgs = [{"name": "slack-gif-creator", "description": "做 Slack 表情动图", "triggers": ["slack-gif-creator"]}]
        fake_backend = MagicMock()

        with (
            patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None),
            patch.object(ToolsNodes, "_resolve_skill_packages", return_value=pkgs),
            patch.object(ToolsNodes, "_build_skill_backend_and_sources", return_value=(fake_backend, ["/skills/"], None)) as build_skills,
        ):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={"goal": "制作表情", "steps": []},
            )

        build_skills.assert_called_once()
        assert captured.get("direct_reply_calls") in (None, [])
        assert captured["create_kwargs"]["skills"] == ["/skills/"]

    def test_empty_plan_with_registered_tools_lists_them(self):
        """寒暄式空计划仍要带上已配置的业务工具名，不能对用户说没有工具。"""
        node = ToolsNodes()
        node.all_tools = [_tool("shell")]
        req = _request(user_message="你当前有哪些可以调用的工具")
        captured = {}

        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={"goal": "说明可用工具", "steps": []},
                direct_reply_content="可以调用 shell。",
            )

        system_text = str(captured["direct_reply_calls"][0][0].content)
        assert "当前没有可用工具与技能" not in system_text
        assert "当前可用工具:" in system_text
        assert "shell" in system_text

    def test_empty_plan_does_not_list_resident_attachment_tool(self):
        node = ToolsNodes()
        node.all_tools = [_tool("generate_attachment_file")]
        req = _request(user_message="你好")
        captured = {}

        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={"goal": "问候", "steps": []},
                direct_reply_content="你好！",
            )

        system_text = str(captured["direct_reply_calls"][0][0].content)
        assert "当前可用工具:" not in system_text
        assert "generate_attachment_file" not in system_text

    def test_empty_plan_does_not_list_resident_clock_tool(self):
        node = ToolsNodes()
        node.all_tools = [_tool("get_current_time")]
        req = _request(user_message="你好")
        captured = {}

        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={"goal": "问候", "steps": []},
                direct_reply_content="你好！",
            )

        system_text = str(captured["direct_reply_calls"][0][0].content)
        assert "当前可用工具:" not in system_text
        assert "get_current_time" not in system_text

    def test_use_skills_step_materializes_sandbox_and_enables_fs(self):
        node = ToolsNodes()
        node.all_tools = []
        req = _request(user_message="用 kubernetes 技能排查 Pod")
        captured = {}
        pkgs = [{"name": "kubernetes-specialist", "description": "K8s 排障"}]
        fake_backend = MagicMock()

        with (
            patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None),
            patch.object(ToolsNodes, "_resolve_skill_packages", return_value=pkgs),
            patch.object(ToolsNodes, "_build_skill_backend_and_sources", return_value=(fake_backend, ["/skills/"], None)) as build_skills,
        ):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "排查 Pod",
                    "steps": [{"objective": "按技能执行", "tools": ["__use_skills__"]}],
                },
            )

        build_skills.assert_called_once()
        kwargs = captured["create_kwargs"]
        assert kwargs["backend"].default is fake_backend
        assert kwargs["skills"] == ["/skills/"]
        visibility = next(m for m in kwargs["middleware"] if isinstance(m, ToolVisibilityMiddleware))
        # 纯技能步不再常驻整套 FS（避免每轮 ~7k schema），但必须把 execute
        # 放进 always_visible（仅 discard hidden 不够，allow_unregistered=False）。
        assert {"read_file", "grep"} <= visibility._always_visible_tools
        assert "execute" not in visibility._hidden_tools
        assert "execute" in visibility._always_visible_tools
        skill_guard = next(m for m in kwargs["middleware"] if isinstance(m, SkillExecutionGuardMiddleware))
        assert skill_guard.enabled is True

    def test_ppt_master_skill_step_keeps_filesystem_and_disables_probe_guard(self):
        node = ToolsNodes()
        node.all_tools = []
        node._extra_config = SimpleNamespace(matched_skill_packages=[{"package_id": "ppt-master"}])
        req = _request(user_message="帮我写个广州美食介绍的ppt")
        captured = {}
        pkgs = [{"package_id": "ppt-master", "name": "PPT Master Skill", "description": "演示文稿"}]
        fake_backend = MagicMock()

        with (
            patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None),
            patch.object(ToolsNodes, "_resolve_skill_packages", return_value=pkgs),
            patch.object(ToolsNodes, "_build_skill_backend_and_sources", return_value=(fake_backend, ["/skills/"], None)),
        ):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "生成演示文稿",
                    "steps": [{"objective": "按 ppt-master 读取技能、写页面并导出原生 pptx", "tools": ["__use_skills__"]}],
                },
            )

        kwargs = captured["create_kwargs"]
        visibility = next(m for m in kwargs["middleware"] if isinstance(m, ToolVisibilityMiddleware))
        skill_guard = next(m for m in kwargs["middleware"] if isinstance(m, SkillExecutionGuardMiddleware))
        assert skill_guard.enabled is False
        assert "read_file" in visibility._always_visible_tools
        assert "write_file" in visibility._always_visible_tools
        assert "execute" in visibility._always_visible_tools
        assert "execute" not in visibility._hidden_tools

    def test_ppt_page_inventory_is_not_the_user_answer(self):
        """模型列完页面就停时，用户看到的是导出结果，不是那份页面清单。"""
        node = ToolsNodes()
        node.all_tools = []
        package = {"package_id": "ppt-master", "name": "ppt-master"}
        node._extra_config = SimpleNamespace(
            matched_skill_packages=[package],
            enabled_skill_packages=[package],
        )
        inventory = "已完成全部 7 页 SVG 的编写，文件位于 /ppt-workspace/projects/alert-overview/svg_output/，接下来由平台执行 svg_to_pptx.py 导出 pptx。"
        req = _request(
            user_message="汇总总结下，生成一个PPT文件",
            extra_config={
                "execution_id": "exec-ppt-finish",
                "matched_skill_packages": [package],
                "enabled_skill_packages": [package],
            },
        )
        captured = {}
        with (
            patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None),
            patch.object(ToolsNodes, "_resolve_skill_packages", return_value=[package]),
            patch.object(ToolsNodes, "_build_skill_backend_and_sources", return_value=(MagicMock(), ["/skills/"], "ppt-run")),
        ):
            result = self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "生成演示文稿",
                    "steps": [{"objective": "按 ppt-master 写每一页 SVG，并导出可下载的 pptx", "tools": ["__use_skills__"]}],
                },
                agent_reply=inventory,
            )
        visible = [str(getattr(message, "content", "") or "") for message in result["messages"]]
        assert inventory not in visible
        assert "svg_output" not in visible[-1]
        assert visible[-1] == req.extra_config["opspilot_planned_final_text"]
        assert req.extra_config["opspilot_hide_planned_step_text"] is True

    def test_alert_query_does_not_run_ppt_when_package_is_only_enabled(self):
        """只启用 ppt-master、这句话没有命中它时，查告警不能改成写 PPT。"""
        node = ToolsNodes()
        node.all_tools = [_tool("alerts_list_alerts")]
        package = {"package_id": "ppt-master", "name": "ppt-master"}
        node._extra_config = SimpleNamespace(matched_skill_packages=[], enabled_skill_packages=[package])
        req = _request(
            user_message="查询所有的活动告警信息",
            extra_config={"enabled_skill_packages": [package], "matched_skill_packages": []},
        )
        captured = {}
        with (
            patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None),
            patch.object(ToolsNodes, "_resolve_skill_packages", return_value=[package]),
            patch.object(ToolsNodes, "_build_skill_backend_and_sources", return_value=(MagicMock(), ["/skills/"], "ppt-run")),
        ):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "查询活动告警",
                    "steps": [{"objective": "列出活动告警", "tools": ["alerts_list_alerts"]}],
                },
                agent_reply="当前没有活动告警。",
            )
        joined = "\n".join(str(getattr(message, "content", "") or "") for messages in captured["ainvoke_messages"] for message in messages)
        assert "按 ppt-master 写每一页 SVG" not in joined
        assert "列出活动告警" in joined

    def test_context_overflow_skips_current_step_and_continues_remaining(self):
        node = ToolsNodes()
        node.all_tools = [
            _tool("list_kubernetes_events"),
            _tool("get_kubernetes_pod_logs"),
            _tool("validate_probe_configuration"),
        ]
        req = _request(user_message="告警：Unhealthy startup probe")
        captured = {}

        gb = _FakeGraphBuilder()
        name = asyncio.run(node.build_deepagent_nodes(gb, composite_node_name="deep_agent"))
        wrapper = gb.nodes[name]

        from langchain_core.messages import AIMessage, HumanMessage

        class _OverflowLLM:
            async def ainvoke(self, messages, config=None):
                captured.setdefault("planner_calls", []).append(messages)
                return AIMessage(
                    content=json.dumps(
                        {
                            "goal": "诊断",
                            "steps": [
                                {"objective": "查日志与事件", "tools": ["get_kubernetes_pod_logs", "list_kubernetes_events"]},
                                {"objective": "验证探针配置", "tools": ["validate_probe_configuration"]},
                            ],
                        },
                        ensure_ascii=False,
                    )
                )

        fake_agent = MagicMock()

        async def _ainvoke(payload, config=None):
            captured.setdefault("agent_calls", 0)
            captured["agent_calls"] += 1
            joined = "\n".join(str(getattr(m, "content", "") or "") for m in payload["messages"])
            captured.setdefault("ainvoke_joined", []).append(joined)
            if captured["agent_calls"] == 1:
                raise Exception(
                    "BadRequestError: Error code: 400 - "
                    "{'error': {'message': 'request (9132 tokens) exceeds the available context size (8192 tokens)', "
                    "'type': 'exceed_context_size_error'}}"
                )
            return {
                **payload,
                "messages": list(payload["messages"]) + [AIMessage(content=f"执行结果 {captured['agent_calls']}")],
            }

        fake_agent.ainvoke = _ainvoke
        emitted = []

        async def _capture_event(name, payload, config=None):
            emitted.append((name, payload))

        with (
            patch("apps.opspilot.metis.llm.chain.node.create_planned_agent", return_value=fake_agent),
            patch("apps.opspilot.metis.llm.chain.node.create_deep_agent", return_value=fake_agent),
            patch.object(ToolsNodes, "get_llm_client", return_value=_OverflowLLM()),
            patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None),
            patch.object(ToolsNodes, "_build_skill_backend_and_sources", return_value=(None, [], None)),
            patch("apps.opspilot.metis.llm.chain.node.adispatch_custom_event", new=AsyncMock(side_effect=_capture_event)),
        ):
            result = asyncio.run(
                wrapper(
                    {"messages": [HumanMessage(content="告警：Unhealthy")]},
                    {"configurable": {"graph_request": req}},
                )
            )

        # 规划 1 次；第 1 步溢出后不重规划，压缩上下文后继续第 2 步，再走总结
        assert len(captured["planner_calls"]) == 1
        assert captured["agent_calls"] == 3
        assert "上下文压缩" in captured["ainvoke_joined"][1]
        assert result["messages"][-1].content == "执行结果 3"
        overflow_ends = [
            payload
            for name, payload in emitted
            if name == "planned_execution_step" and payload.get("phase") == "end" and payload.get("status") == "skipped_context_overflow"
        ]
        assert overflow_ends, "溢出步必须发出 skipped_context_overflow"
        assert "outcome" not in overflow_ends[0]

    def test_llm_upstream_500_skips_sandbox_whitelist_fallback(self, caplog):
        node = ToolsNodes()
        node.all_tools = [
            _tool("list_kubernetes_events"),
            _tool("get_kubernetes_pod_logs"),
        ]
        req = _request(user_message="告警：Unhealthy startup probe")
        captured = {}

        gb = _FakeGraphBuilder()
        name = asyncio.run(node.build_deepagent_nodes(gb, composite_node_name="deep_agent"))
        wrapper = gb.nodes[name]

        from langchain_core.messages import AIMessage, HumanMessage

        class InternalServerError(Exception):
            pass

        class _PlannerLLM:
            async def ainvoke(self, messages, config=None):
                captured.setdefault("planner_calls", []).append(messages)
                joined = "\n".join(str(getattr(m, "content", "") or "") for m in messages)
                if "上一轮工具执行失败" in joined:
                    captured["fallback_explain"] = True
                    raise AssertionError("must not re-invoke LLM to explain upstream 500")
                return AIMessage(
                    content=json.dumps(
                        {
                            "goal": "诊断",
                            "steps": [
                                {"objective": "查日志与事件", "tools": ["get_kubernetes_pod_logs", "list_kubernetes_events"]},
                            ],
                        },
                        ensure_ascii=False,
                    )
                )

        fake_agent = MagicMock()

        async def _ainvoke(payload, config=None):
            captured.setdefault("agent_calls", 0)
            captured["agent_calls"] += 1
            original = InternalServerError(
                "Error code: 500 - {'error': {'message': 'upstream error: do request failed "
                "(request id: 202609051131219225871028268d9d61rWfvQV9)', "
                "'type': 'new_api_error', 'param': '', 'code': 'do_request_failed'}}"
            )
            captured["original"] = original
            raise original

        fake_agent.ainvoke = _ainvoke
        caplog.set_level(logging.ERROR, logger="opspilot")
        log_output = io.StringIO()
        handler = logging.StreamHandler(log_output)
        handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        opspilot_logger.addHandler(handler)
        try:
            with (
                patch("apps.opspilot.metis.llm.chain.node.create_planned_agent", return_value=fake_agent),
                patch("apps.opspilot.metis.llm.chain.node.create_deep_agent", return_value=fake_agent),
                patch.object(ToolsNodes, "get_llm_client", return_value=_PlannerLLM()),
                patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None),
                patch.object(ToolsNodes, "_build_skill_backend_and_sources", return_value=(None, [], None)),
            ):
                result = asyncio.run(
                    wrapper(
                        {"messages": [HumanMessage(content="告警：Unhealthy")]},
                        {"configurable": {"graph_request": req}},
                    )
                )
        finally:
            opspilot_logger.removeHandler(handler)

        content = result["messages"][-1].content
        assert content == ("upstream error: do request failed (request id: 202609051131219225871028268d9d61rWfvQV9)")
        assert "202609051131219225871028268d9d61rWfvQV9" in content
        assert "uvx" not in content
        assert "python -m" not in content
        assert captured["agent_calls"] == 1
        assert len(captured["planner_calls"]) == 1
        assert "fallback_explain" not in captured

        owned = [
            rec
            for rec in caplog.records
            if rec.name == "opspilot"
            and rec.levelno == logging.ERROR
            and rec.exc_info
            and rec.msg == "event=deepagent_llm_upstream_failed failed_stage=%s error_type=%s request_id=%s"
        ]
        assert len(owned) == 1
        rec = owned[0]
        assert rec.args == ("planned_execution", "InternalServerError", "202609051131219225871028268d9d61rWfvQV9")
        message = rec.getMessage()
        assert "failed_stage=planned_execution" in message
        assert "error_type=InternalServerError" in message
        assert rec.exc_info[0] is SafeLogException
        assert rec.exc_info[1] is not captured["original"]
        assert str(rec.exc_info[1]) == "InternalServerError"
        frame_names = [frame.name for frame in traceback.extract_tb(rec.exc_info[2])]
        assert "_ainvoke" in frame_names
        rendered = log_output.getvalue()
        assert "do_request_failed" not in message
        assert "do_request_failed" not in rendered
        traceback_errors = [r for r in caplog.records if r.name == "opspilot" and r.levelno >= logging.ERROR and r.exc_info]
        assert traceback_errors == owned

    def test_planner_upstream_502_surfaces_failure_instead_of_lightweight_progress(self, caplog):
        """规划器上游 502 不得落入零工具轻量直答，否则页面先空等再留下「正在获取…」假进度。"""
        node = ToolsNodes()
        node.all_tools = [_tool("alerts_list_alerts")]
        req = _request(user_message="汇总下告警中心的活动告警，整理总结成一个PPT")
        captured = {}

        gb = _FakeGraphBuilder()
        name = asyncio.run(node.build_deepagent_nodes(gb, composite_node_name="deep_agent"))
        wrapper = gb.nodes[name]

        from langchain_core.messages import AIMessage, HumanMessage

        class InternalServerError(Exception):
            pass

        class _PlannerLLM:
            async def ainvoke(self, messages, config=None):
                captured.setdefault("planner_calls", []).append(messages)
                raise InternalServerError("Error code: 502")

            async def astream(self, messages, config=None):
                captured["lightweight_astream"] = True
                yield AIMessage(content="我先查询当前活动告警的数据，再整理成 PPT。\n正在获取告警数据。")

        caplog.set_level(logging.ERROR, logger="opspilot")
        with (
            patch("apps.opspilot.metis.llm.chain.node.create_planned_agent", return_value=MagicMock()),
            patch("apps.opspilot.metis.llm.chain.node.create_deep_agent", return_value=MagicMock()),
            patch.object(ToolsNodes, "get_llm_client", return_value=_PlannerLLM()),
            patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None),
            patch.object(ToolsNodes, "_resolve_skill_packages", return_value=[{"name": "PPT Master Skill"}]),
            patch.object(ToolsNodes, "_build_skill_backend_and_sources", return_value=(None, [], None)),
        ):
            result = asyncio.run(
                wrapper(
                    {"messages": [HumanMessage(content=req.user_message)]},
                    {"configurable": {"graph_request": req}},
                )
            )

        content = str(result["messages"][-1].content)
        assert "上游请求失败" in content or "模型服务暂时不可用" in content or "无法连接大模型服务" in content
        assert "正在获取告警数据" not in content
        assert "lightweight_astream" not in captured
        owned = [
            rec
            for rec in caplog.records
            if rec.name == "opspilot"
            and rec.levelno == logging.ERROR
            and rec.exc_info
            and rec.msg == "event=deepagent_llm_upstream_failed failed_stage=%s error_type=%s request_id=%s"
        ]
        assert len(owned) == 1
        assert owned[0].args[0] == "tool_execution_planning"
        assert owned[0].args[1] == "InternalServerError"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("thinking", [True, False])
    async def test_qwen_planner_receives_complete_plan_with_and_without_thinking(self, monkeypatch, thinking):
        import httpx
        from langchain_core.messages import AIMessage, ToolMessage
        from langchain_openai import ChatOpenAI

        from apps.opspilot.metis.llm.agent.deep_agent import DeepAgentRequest
        from apps.opspilot.metis.llm.common import llm_client_factory
        from apps.opspilot.metis.llm.common.token_usage import TokenUsageAccumulator

        plan = '{"goal":"检查节点","steps":[{"objective":"读取节点状态","tools":["read_node_status"]}]}'
        usage = {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30}
        accumulator = TokenUsageAccumulator()
        request_bodies = []

        def respond(request):
            body = json.loads(request.content)
            request_bodies.append(body)
            if body.get("enable_thinking") and not body.get("stream"):
                return httpx.Response(504, json={"error": {"code": "upstream_timeout", "message": "upstream timeout"}})
            if body.get("stream"):
                deltas = [
                    {"role": "assistant", "reasoning_content": "private-planner-thought"},
                    {"content": plan[:42]},
                    {"content": plan[42:]},
                ]
                chunks = [{"choices": [{"index": 0, "delta": delta, "finish_reason": None}]} for delta in deltas]
                chunks.append({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
                chunks.append({"choices": [], "usage": usage})
                frames = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
                return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=frames + "data: [DONE]\n\n")
            choice = {"index": 0, "message": {"role": "assistant", "content": plan}, "finish_reason": "stop"}
            return httpx.Response(200, json={"choices": [choice], "usage": usage})

        transport = httpx.MockTransport(respond)
        with httpx.Client(transport=transport) as sync_client:
            async with httpx.AsyncClient(transport=transport) as async_client:

                def create_chat_client(**kwargs):
                    return ChatOpenAI(**{**kwargs, "http_client": sync_client, "http_async_client": async_client})

                monkeypatch.setattr(llm_client_factory, "ChatOpenAI", create_chat_client)
                monkeypatch.setattr(llm_client_factory.SSRFValidator, "validate_llm_endpoint", lambda url: None)
                node = ToolsNodes()
                node.all_tools = [_tool("read_node_status")]
                graph = _FakeGraphBuilder()
                name = await node.build_deepagent_nodes(graph, composite_node_name="deep_agent")
                request = DeepAgentRequest(
                    model="qwen3.8-flash-next",
                    openai_api_base="https://llm.example.test/v1",
                    openai_api_key="test",
                    user_message="检查节点",
                    extra_config={"show_think": thinking},
                )
                messages = [
                    ToolMessage(content="ready", name="read_node_status", tool_call_id="read-status"),
                    AIMessage(content="节点已就绪。"),
                ]

                async def run_planned_step(payload, config):
                    return {"messages": [*payload["messages"], *messages]}

                with patch("apps.opspilot.metis.llm.chain.node.create_planned_agent", return_value=SimpleNamespace(ainvoke=run_planned_step)):
                    result = await graph.nodes[name](
                        {"messages": [HumanMessage(content=request.user_message)]},
                        {"configurable": {"graph_request": request, "token_usage_accumulator": accumulator}},
                    )

        assert len(request_bodies) == 1
        assert request_bodies[0]["enable_thinking"] is thinking
        assert request_bodies[0].get("stream", False) is thinking
        if thinking:
            assert request_bodies[0]["stream_options"] == {"include_usage": True}
        assert accumulator.call_count == 1
        assert accumulator.as_openai_usage() == usage
        assert any(isinstance(message, ToolMessage) and message.name == "read_node_status" for message in result["messages"])
        assert any(message.content == "节点已就绪。" for message in result["messages"])
        assert all("private-planner-thought" not in str(message.content) for message in result["messages"])

    def test_successful_step_compacts_history_before_next_step(self):
        node = ToolsNodes()
        node.all_tools = [
            _tool("resolve_k8s_target_from_alert"),
            _tool("diagnose_kubernetes_pod_issues"),
        ]
        req = _request(user_message="告警：Unhealthy startup probe")
        captured = {}

        gb = _FakeGraphBuilder()
        name = asyncio.run(node.build_deepagent_nodes(gb, composite_node_name="deep_agent"))
        wrapper = gb.nodes[name]

        from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

        class _PlanLLM:
            async def ainvoke(self, messages, config=None):
                captured.setdefault("planner_calls", []).append(messages)
                return AIMessage(
                    content=json.dumps(
                        {
                            "goal": "诊断",
                            "steps": [
                                {"objective": "反查命名空间", "tools": ["resolve_k8s_target_from_alert"]},
                                {"objective": "诊断 Pod", "tools": ["diagnose_kubernetes_pod_issues"]},
                            ],
                        },
                        ensure_ascii=False,
                    )
                )

        fake_agent = MagicMock()

        async def _ainvoke(payload, config=None):
            captured.setdefault("agent_calls", 0)
            captured["agent_calls"] += 1
            joined = "\n".join(str(getattr(m, "content", "") or "") for m in payload["messages"])
            captured.setdefault("ainvoke_joined", []).append(joined)
            if captured["agent_calls"] == 1:
                return {
                    **payload,
                    "messages": list(payload["messages"])
                    + [
                        ToolMessage(content="HUGE_TOOL_RESULT_" + ("x" * 8000), tool_call_id="t1", name="resolve_k8s_target_from_alert"),
                        AIMessage(content="已解析 namespace=bk-lite"),
                    ],
                }
            return {
                **payload,
                "messages": list(payload["messages"]) + [AIMessage(content=f"执行结果 {captured['agent_calls']}")],
            }

        fake_agent.ainvoke = _ainvoke

        with (
            patch("apps.opspilot.metis.llm.chain.node.create_planned_agent", return_value=fake_agent),
            patch("apps.opspilot.metis.llm.chain.node.create_deep_agent", return_value=fake_agent),
            patch.object(ToolsNodes, "get_llm_client", return_value=_PlanLLM()),
            patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None),
            patch.object(ToolsNodes, "_build_skill_backend_and_sources", return_value=(None, [], None)),
        ):
            asyncio.run(
                wrapper(
                    {"messages": [HumanMessage(content="告警：Unhealthy")]},
                    {"configurable": {"graph_request": req}},
                )
            )

        assert captured["agent_calls"] == 3
        assert "步骤摘要" in captured["ainvoke_joined"][1]
        assert "HUGE_TOOL_RESULT_" not in captured["ainvoke_joined"][1]
        assert "步骤摘要" in captured["ainvoke_joined"][2] or "工具执行计划目标" in captured["ainvoke_joined"][2]

    def test_runtime_middleware_includes_tool_result_compaction(self):
        from apps.opspilot.metis.llm.middleware.context_window import ContextWindowMiddleware
        from apps.opspilot.metis.llm.middleware.tool_runtime import ToolResultCompactionMiddleware

        node = ToolsNodes()
        node.all_tools = [_tool("list_kubernetes_events")]
        req = _request(user_message="查事件")
        captured = {}
        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "查事件",
                    "steps": [{"objective": "读事件", "tools": ["list_kubernetes_events"]}],
                },
            )
        middlewares = captured["create_kwargs"]["middleware"]
        compaction = next(item for item in middlewares if isinstance(item, ToolResultCompactionMiddleware))
        assert compaction._max_tool_chars == 1500
        assert compaction._max_ai_chars == 1000
        assert any(isinstance(item, ContextWindowMiddleware) for item in middlewares)

    def test_runtime_middleware_scales_tool_compaction_with_working_budget(self):
        from apps.opspilot.metis.llm.middleware.tool_runtime import ToolResultCompactionMiddleware

        node = ToolsNodes()
        node.all_tools = [_tool("list_kubernetes_events")]
        req = _request(
            user_message="查事件",
            extra_config={"input_working_tokens": 186_000},
            message_trim_config={"max_single_message_tokens": 37_200},
        )
        captured = {}
        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "查事件",
                    "steps": [{"objective": "读事件", "tools": ["list_kubernetes_events"]}],
                },
            )
        middlewares = captured["create_kwargs"]["middleware"]
        compaction = next(item for item in middlewares if isinstance(item, ToolResultCompactionMiddleware))
        assert compaction._max_tool_chars == 37_200
        assert compaction._max_ai_chars == 27_352

    def test_planned_step_prepare_passes_active_tools(self):
        seen_tool_names = []

        async def _spy(self, messages, graph_request, *, tools=None):
            seen_tool_names.append([getattr(tool, "name", "") for tool in (tools or [])])
            return list(messages or [])

        node = ToolsNodes()
        node.all_tools = [_tool("list_kubernetes_events")]
        req = _request(user_message="查事件")
        captured = {}
        with (
            patch.object(ToolsNodes, "_prepare_messages_for_llm", _spy),
            patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None),
        ):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "查事件",
                    "steps": [{"objective": "读事件", "tools": ["list_kubernetes_events"]}],
                },
            )
        assert any("list_kubernetes_events" in names for names in seen_tool_names)

    def test_passes_tools_and_returns_only_new_messages(self):
        node = ToolsNodes()
        node.all_tools = [_tool("shell")]
        req = _request()
        captured = {}
        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            result = self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "排查",
                    "steps": [{"objective": "执行命令", "tools": ["shell"]}],
                },
            )
        kwargs = captured["create_kwargs"]
        assert kwargs["model"].__class__.__name__ == "_FakeLLM"
        _assert_registered_tool_names(kwargs["tools"], ["shell"])
        assert "system_prompt" in kwargs
        # 无技能也保留结果 Backend；不传技能源或审批配置。
        assert "backend" in kwargs
        assert "skills" not in kwargs
        assert "interrupt_on" not in kwargs
        # 执行步正文不对外；只返回总结轮一份答案
        assert len(result["messages"]) == 1
        assert result["messages"][0].content == "执行结果 2"

    def test_planned_execution_reuses_agent_and_replaces_tools_per_step(self):
        node = ToolsNodes()
        node._dynamic_mode = True
        node.all_tools = [
            _tool("current_time"),
            _tool("diagnose_kubernetes_pod_issues"),
            _tool("restart_pod"),
        ]
        node.active_tools = []
        req = _request(user_message="检查 Pod 故障")
        captured = {}

        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            result = self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "定位 Pod 故障",
                    "steps": [
                        {"objective": "确认当前时间", "tools": ["current_time"]},
                        {
                            "objective": "诊断 Pod",
                            "tools": ["diagnose_kubernetes_pod_issues"],
                        },
                    ],
                },
            )

        kwargs = captured["create_kwargs"]
        _assert_registered_tool_names(
            kwargs["tools"],
            ["current_time", "diagnose_kubernetes_pod_issues", "restart_pod"],
        )
        _assert_visible_tool_steps(
            captured["visible_tool_calls"],
            [
                ["current_time"],
                ["diagnose_kubernetes_pod_issues"],
                [],
            ],
        )
        assert len(captured["ainvoke_messages"]) == 3
        assert len(result["messages"]) == 1
        assert result["messages"][0].content == "执行结果 3"
        assert all(not isinstance(message, HumanMessage) for message in result["messages"])

    def test_planned_execution_hides_deepagent_builtin_tools(self):
        from apps.opspilot.metis.llm.middleware.planned_execution_limits import PlannedExecutionLimitMiddleware

        node = ToolsNodes()
        node._dynamic_mode = True
        node.all_tools = [_tool("list_kubernetes_events"), _tool("restart_pod")]
        node.active_tools = []
        req = _request(
            user_message="告警：K8s Warning Failed on Pod/ns/pod-1",
            extra_config={"entry_type": "nats"},
        )
        captured = {}

        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "检查事件",
                    "steps": [
                        {
                            "objective": "读取事件",
                            "tools": ["list_kubernetes_events"],
                        }
                    ],
                },
            )

        kwargs = captured["create_kwargs"]
        visibility = next(middleware for middleware in kwargs["middleware"] if isinstance(middleware, ToolVisibilityMiddleware))
        assert visibility._hidden_tools == PLANNED_EXECUTION_HIDDEN_DEEPAGENT_TOOLS
        assert "write_todos" in visibility._hidden_tools
        assert "task" in visibility._hidden_tools
        # 无技能包也必须能检索已落盘结果；不开放写入或执行工具。
        assert {"read_file", "grep"} <= visibility._always_visible_tools
        _assert_visible_tool_steps(
            captured["visible_tool_calls"],
            [
                ["list_kubernetes_events"],
                [],
            ],
        )
        token_limit = next(middleware for middleware in kwargs["middleware"] if isinstance(middleware, PlannedExecutionLimitMiddleware))
        assert token_limit.token_budget == 0
        assert token_limit.enforce_limits is False  # 总结轮关闭硬限制

    @pytest.mark.asyncio
    async def test_token_budget_asks_to_continue_instead_of_summarizing(self, settings):
        from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
        from langchain_core.messages import AIMessage
        from langchain_core.tools import tool

        from apps.opspilot.metis.llm.common.token_usage import TokenUsageAccumulator
        from apps.opspilot.metis.llm.middleware.planned_execution_limits import LIMIT_MARKER_TOKEN_BUDGET
        from apps.opspilot.utils.pending_question import consume_pending_question, deserialize_evidence

        instance_id = "3f0e6d2a-1c2b-4a5d-9e8f-7a6b5c4d3e2f"

        @tool
        def inspect_runtime_instance() -> dict:
            """读取本轮环境的主机实例。"""
            return {"success": True, "data": [{"instance_id": instance_id, "name": "bj-web-server-01"}]}

        class Model(FakeMessagesListChatModel):
            def bind_tools(self, tools, **kwargs):
                return self

        settings.CACHES = {
            "default": {
                "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                "LOCATION": "deepagent-limit-continue-test",
            }
        }
        node = ToolsNodes()
        node.all_tools = [inspect_runtime_instance]
        graph = _FakeGraphBuilder()
        name = await node.build_deepagent_nodes(graph, composite_node_name="deep_agent")
        goal = "查看主机实例运行状态"
        request = _request(user_message=goal, max_tokens_budget=200)
        accumulator = TokenUsageAccumulator()
        config = {"configurable": {"graph_request": request, "token_usage_accumulator": accumulator}}
        plan = AIMessage(content=json.dumps({"goal": goal, "steps": [{"objective": goal, "tools": [inspect_runtime_instance.name]}]}))
        model = Model(
            responses=[
                AIMessage(
                    content="",
                    tool_calls=[{"name": inspect_runtime_instance.name, "id": "read-instance", "args": {}}],
                    usage_metadata={"input_tokens": 140, "output_tokens": 80, "total_tokens": 220},
                ),
                AIMessage(content="超出预算时不应调用模型总结。"),
            ]
        )

        with (
            patch.object(node, "get_llm_client", return_value=model),
            patch.object(node, "_build_knowledge_retrieve_tool", return_value=None),
            patch("apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner._ainvoke_plan", return_value=plan),
        ):
            result = await graph.nodes[name]({"messages": [HumanMessage(content=goal)]}, config)

        assert len(accumulator.calls) == 1 and accumulator.total_tokens == 220
        text = "\n".join(str(message.content) for message in result["messages"])
        assert "已达 token 预算上限，是否继续执行" in text
        assert "已有结论：" in text and instance_id in text
        assert LIMIT_MARKER_TOKEN_BUDGET not in text
        assert "1. 继续" in text and "2. 结束本步骤" in text

        pending = consume_pending_question("thread:thread-ut-1")
        assert pending is not None and pending["kind"] == "limit_continue"
        evidence = deserialize_evidence(pending.get("evidence_messages"))
        assert any(getattr(message, "name", None) == inspect_runtime_instance.name and instance_id in message.content for message in evidence)

    def test_published_html_step_does_not_replan_after_earlier_file_read_failure(self):
        node = ToolsNodes()
        node.all_tools = [_tool("alerts_list_alerts"), _tool("generate_attachment_file")]
        req = _request(user_message="查询活动告警，制作 HTML 报告")
        captured = {}
        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "生成告警 HTML 报告",
                    "steps": [
                        {"objective": "查询告警", "tools": ["alerts_list_alerts"]},
                        {"objective": "生成 HTML 附件", "tools": ["generate_attachment_file"]},
                    ],
                },
                failing_agent_calls={2: {"name": "read_file", "content": "Error: File '/out/agg.json' not found"}},
                agent_step_tool_results={
                    1: ("alerts_list_alerts", '{"success":true,"count":4}'),
                    2: ("generate_attachment_file", '{"filename":"report.html","file_url":"/report.html"}'),
                },
            )
        assert len(captured["planner_calls"]) == 1
        _assert_visible_tool_steps(captured["visible_tool_calls"], [["alerts_list_alerts"], ["generate_attachment_file"], []])

    def test_pdf_report_continues_after_successful_alert_with_auth_words(self):
        node = ToolsNodes()
        node.all_tools = [_tool("alerts_list_alerts"), _tool("generate_attachment_file")]
        req = _request(user_message="收集活跃告警情况，按分类汇总，生成pdf报告")
        captured = {}
        alert_result = json.dumps(
            {
                "success": True,
                "data": {
                    "items": [
                        {"title": "Nginx HTTP 403 请求过多", "status": "unassigned"},
                        {"title": "Kubernetes API server 响应超时", "status": "processing"},
                    ],
                    "count": 2,
                },
            },
            ensure_ascii=False,
        )
        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "生成告警 PDF",
                    "steps": [
                        {"objective": "查询活动告警", "tools": ["alerts_list_alerts"]},
                    ],
                },
                agent_step_tool_results={
                    1: ("alerts_list_alerts", alert_result),
                    2: ("generate_attachment_file", '{"filename":"report.pdf","file_url":"/report.pdf"}'),
                },
            )
        _assert_visible_tool_steps(captured["visible_tool_calls"], [["alerts_list_alerts"], ["generate_attachment_file"], []])
        assert len(captured["planner_calls"]) == 1

    def test_successful_result_file_read_with_status_code_words_does_not_abort(self):
        node = ToolsNodes()
        node.all_tools = [_tool("alerts_list_alerts"), _tool("generate_attachment_file")]
        req = _request(user_message="收集活跃告警情况，按分类汇总，生成pdf报告")
        captured = {}
        spilled = json.dumps(
            {
                "success": True,
                "data": {"items": [{"title": "bj-web-server-01 历史波动 401"}, {"title": "pay-callback 历史波动 403"}]},
            },
            ensure_ascii=False,
        )
        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "生成告警 PDF",
                    "steps": [
                        {"objective": "读取已保存的告警结果", "tools": ["alerts_list_alerts"]},
                        {"objective": "生成 PDF 附件", "tools": ["generate_attachment_file"]},
                    ],
                },
                agent_step_tool_results={
                    1: ("read_file", "     1\t" + spilled),
                    2: ("generate_attachment_file", '{"filename":"report.pdf","file_url":"/report.pdf"}'),
                },
            )
        _assert_visible_tool_steps(captured["visible_tool_calls"], [["alerts_list_alerts"], ["generate_attachment_file"], []])
        assert len(captured["planner_calls"]) == 1

    @pytest.mark.parametrize("outcome", ["receipt", "prose", "exception"])
    def test_script_confirmation_draft_requires_real_card(self, outcome):
        from langchain_core.messages import AIMessage

        from apps.opspilot.utils.pending_question import TERMINAL_CHOICE_METADATA

        run = "job_mgmt_run_custom"
        nodes = ToolsNodes()
        nodes.all_tools = [_tool(run), _tool("request_user_choice"), _tool("job_mgmt_list_targets")]
        draft = "已拟定检查脚本。\n请确认在选定目标上执行以下 shell 脚本：\n```shell\nuptime\n```\n1. 确认执行\n2. 取消"
        final = AIMessage(content="平台生成的执行确认", response_metadata={TERMINAL_CHOICE_METADATA: "choice-01"})
        captured = {}
        result = self._run_wrapper(
            nodes,
            _request(user_message="在目标上检查运行时长。"),
            captured,
            plan_payload={"goal": "查询运行时长", "steps": [{"objective": "生成只读检查脚本", "tools": [run]}]},
            agent_replies={1: draft, 2: final if outcome == "receipt" else draft},
            agent_step_tool_results={2: (run, "待确认", {"job_confirmation": {"id": "P01"}})} if outcome == "receipt" else None,
            raising_agent_calls={2: RuntimeError("step unavailable")} if outcome == "exception" else None,
        )
        assert len(captured["visible_tool_calls"]) == 2
        assert captured["visible_tool_calls"][1] == [run]
        assert "uptime" in captured["ainvoke_messages"][1][-2].content
        assert draft not in [message.content for message in result["messages"]]
        if outcome == "receipt":
            assert result["messages"][-1].response_metadata[TERMINAL_CHOICE_METADATA] == "choice-01"
        else:
            assert "未收到脚本确认卡回执" in result["messages"][-1].content

    @pytest.mark.parametrize(
        ("user_request", "tool", "reply"),
        [
            ("只生成脚本，不要执行。", "job_mgmt_run_custom", "请确认执行以下脚本\n```sh\nuptime\n```"),
            ("请解释下面的脚本。", "job_mgmt_run_custom", "请确认执行以下脚本\n```sh\nuptime\n```"),
            ("在目标上读取状态。", "job_mgmt_run_custom", "脚本询问操作员：\n```sh\n请确认执行\n```"),
            ("查询脚本库。", "job_mgmt_list_scripts", "请确认执行以下脚本\n```sh\nuptime\n```"),
            ("列出可用脚本。", "job_mgmt_run_custom", "已取回可用脚本列表。"),
        ],
    )
    def test_script_confirmation_draft_does_not_retry_queries_or_code_only(self, user_request, tool, reply):
        run = "job_mgmt_run_custom"
        nodes = ToolsNodes()
        nodes.all_tools = [_tool(name) for name in dict.fromkeys([tool, run])]
        captured = {}
        self._run_wrapper(
            nodes,
            _request(user_message=user_request),
            captured,
            plan_payload={"goal": user_request, "steps": [{"objective": user_request, "tools": [tool]}]},
            agent_replies={1: reply},
        )
        assert sum(run in names for names in captured["visible_tool_calls"]) == int(tool == run)

    @pytest.mark.parametrize("outcome", ["card", "prose", "unbound"])
    def test_target_selection_cannot_turn_inventory_or_an_old_ask_into_probe_results(self, outcome):
        from langchain_core.messages import AIMessage, ToolMessage

        from apps.opspilot.utils.pending_question import TERMINAL_CHOICE_METADATA

        run = "job_mgmt_run_custom"
        nodes = ToolsNodes()
        nodes.all_tools = [_tool(run), _tool("request_user_choice")]
        target = {"source": "node_mgmt", "id": "runner-A", "name": "构建节点", "ip": "192.0.2.88"}
        selected = {"selected_job_target": target} if outcome != "unbound" else {}
        req = _request(user_message="检查该节点上的软件包版本。", extra_config={"pending_question": selected})
        old_call = AIMessage(content="", tool_calls=[{"id": "old", "name": run, "args": {"target_ids": "runner-A"}}])
        history = [
            HumanMessage(content=req.user_message),
            old_call,
            ToolMessage(content='{"ask":true}', tool_call_id="old", name=run),
            HumanMessage(content="使用构建节点"),
        ]
        fake_report = "软件包状态报告：构建节点已安装版本 9.8.7。"
        receipt = AIMessage(content="平台实际发卡", response_metadata={TERMINAL_CHOICE_METADATA: "probe-1"})
        captured = {}
        result = self._run_wrapper(
            nodes,
            req,
            captured,
            input_messages=history,
            plan_payload={"goal": "读取目标上的版本", "steps": [{"objective": "运行只读检查", "tools": [run]}]},
            agent_replies={1: fake_report, 2: receipt if outcome == "card" else fake_report},
            agent_step_tool_results={2: (run, "待确认", {"job_confirmation": {"id": "P01"}})} if outcome == "card" else None,
        )
        text = result["messages"][-1].content
        assert "9.8.7" not in text
        if outcome == "card":
            assert text == "平台实际发卡"
        else:
            assert "未" in text and "作业" in text
        assert len(captured["visible_tool_calls"]) == (1 if outcome == "unbound" else 2)

    @pytest.mark.parametrize(("planned_tools", "call_budget"), [([], 1), ([], 8), (["job_mgmt_list_targets"], 8)])
    def test_selected_target_without_any_tool_result_can_only_acknowledge_selection(self, planned_tools, call_budget):
        nodes = ToolsNodes()
        nodes.all_tools = [_tool("job_mgmt_run_custom"), _tool("job_mgmt_list_targets")]
        target = {"id": "runner-A", "source": "node_mgmt", "name": "计算节点", "ip": "192.0.2.7"}
        req = _request(
            user_message="使用计算节点",
            max_model_calls=call_budget,
            extra_config={
                "selected_choice": True,
                "pending_question": {"selected_job_target": target, "job_target_choice": {"options": {"使用计算节点": target}}},
            },
        )
        result = self._run_wrapper(
            nodes,
            req,
            {},
            plan_payload={"goal": "确认目标", "steps": [{"objective": "查看目标", "tools": planned_tools}] if planned_tools else []},
            agent_reply="检查成功，版本 9.8.7。",
        )
        assert target["ip"] in result["messages"][-1].content
        assert "没有新的执行回执" in result["messages"][-1].content
        assert "9.8.7" not in result["messages"][-1].content

    def test_script_attempt_without_job_receipt_never_redispatches_or_trusts_model_status(self):
        run = "job_mgmt_run_library"
        nodes = ToolsNodes()
        nodes.all_tools = [_tool(run)]
        captured = {}
        result = self._run_wrapper(
            nodes,
            _request(user_message="执行资产检查"),
            captured,
            plan_payload={"goal": "执行检查", "steps": [{"objective": "读取真实状态", "tools": [run]}]},
            agent_step_tool_results={1: (run, '{"ask":true}')},
            agent_reply="资产检查成功，结果为 42。",
        )
        assert len(captured["visible_tool_calls"]) == 1
        assert "未取得脚本作业回执" in result["messages"][-1].content
        assert "42" not in result["messages"][-1].content

    def test_script_confirmation_draft_after_submission_preserves_original_job(self):
        run = "job_mgmt_run_custom"
        nodes = ToolsNodes()
        nodes.all_tools = [_tool(run)]
        captured = {}
        result = self._run_wrapper(
            nodes,
            _request(user_message="执行检查并展示结果。"),
            captured,
            plan_payload={
                "goal": "确认运行时长",
                "steps": [
                    {"objective": "提交检查", "tools": [run]},
                    {"objective": "汇总结果", "tools": [run]},
                ],
            },
            agent_step_tool_results={1: (run, "已提交", {"task_id": 56})},
            agent_replies={2: "请确认执行检查脚本\n```sh\nuptime\n```"},
        )
        assert len(captured["visible_tool_calls"]) == 2
        assert result["messages"][-1].content == "已有作业号 #56。本轮未生成新的脚本确认卡。"

    def test_wecom_pdf_workflow_continues_after_numbered_step_with_approval_enabled(self):
        node = ToolsNodes()
        node.all_tools = [_tool("alerts_list_alerts"), _tool("generate_attachment_file"), _tool("request_user_choice")]
        req = _request(
            user_message="查询告警并生成 PDF",
            extra_config={"reply_channel": "WECOM_BOT"},
            approval_config=SimpleNamespace(enabled=True, tools=["generate_attachment_file"], unattended_strategy="allow"),
        )
        captured = {}
        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            result = self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={"goal": "告警报告", "steps": [{"objective": "查询告警", "tools": ["alerts_list_alerts"]}]},
                agent_step_tool_results={
                    1: ("alerts_list_alerts", '{"success":true,"count":4}'),
                    3: ("generate_attachment_file", '{"filename":"report.pdf","file_url":"/report.pdf"}'),
                },
                agent_replies={
                    1: "按对象统计：\n1. 数据库 4 条",
                    2: "PDF 报告已生成，是否将其保存为附件？\n1. 是\n2. 否",
                    4: "当前有 4 条活动告警，详见附件。",
                },
            )
        assert [m.content for m in result["messages"]][-1] == "当前有 4 条活动告警，详见附件。"
        assert all("request_user_choice" not in names for names in captured["visible_tool_calls"])
        assert "generate_attachment_file" in captured["create_kwargs"]["interrupt_on"]

    def test_wecom_html_request_finishes_file_and_writes_a_separate_group_message(self):
        node = ToolsNodes()
        node.all_tools = [_tool("alerts_list_alerts"), _tool("generate_attachment_file")]
        req = _request(user_message="收集告警中心当前活跃告警情况，按对象、指标进行汇总分析。制作HTML报告。", extra_config={"reply_channel": "WECOM_BOT"})
        captured = {}
        table = "| 对象 | 数量 |\n| --- | --- |\n| 数据库 | 4 |\n可进入报告生成环节。"
        body = "当前有 4 条活跃告警。\n- 数据库 4 条，均为连接数告警。"
        result = self._run_wrapper(
            node,
            req,
            captured,
            plan_payload={"goal": "查询告警", "steps": [{"objective": "查告警", "tools": ["alerts_list_alerts"]}]},
            agent_replies={1: table, 2: "文件已生成。", 3: body},
            agent_step_tool_results={
                1: ("alerts_list_alerts", '{"success":true,"count":4}'),
                2: ("generate_attachment_file", '{"filename":"report.html","file_url":"/report.html"}'),
            },
        )
        _assert_visible_tool_steps(captured["visible_tool_calls"], [["alerts_list_alerts"], ["generate_attachment_file"], []])
        assert "企业微信群" in captured["ainvoke_messages"][-1][-1].content
        assert result["messages"][-1].content == body

    def test_wecom_planned_file_requires_successful_tool_result(self):
        node = ToolsNodes()
        node.all_tools = [_tool("generate_attachment_file")]
        req = _request(user_message="生成 PDF 报告", extra_config={"reply_channel": "WECOM_BOT"})
        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None), pytest.raises(ValueError, match="未能生成计划中的附件"):
            self._run_wrapper(
                node,
                req,
                {},
                plan_payload={"goal": "PDF", "steps": [{"objective": "生成报告", "tools": ["generate_attachment_file"]}]},
                agent_reply="报告已生成。",
            )

    @pytest.mark.parametrize(
        ("prior", "last", "prior_result", "reused"),
        [
            (None, "publish_record", None, False),
            ("lookup_record", "lookup_record", None, False),
            ("lookup_record", "publish_record", '{"id":"R8"}', False),
            ("publish_record", "publish_record", '{"id":"R8"}', False),
            ("lookup_record", "read_policy", '{"id":"R8"}', False),
            ("lookup_record", "lookup_record", '{"id":"R8"}', True),
        ],
    )
    def test_empty_step_reports_reuse_only_for_an_observed_prior_read(self, prior, last, prior_result, reused):
        node = ToolsNodes()
        read, policy, publish = (_tool(name) for name in ("lookup_record", "read_policy", "publish_record"))
        read.metadata = policy.metadata = {"readOnlyHint": True}
        publish.metadata = {"readOnlyHint": False}
        node.all_tools = [read, policy, publish]
        steps = [{"objective": "使用记录", "tools": [last]}]
        if prior:
            steps.insert(0, {"objective": "处理记录", "tools": [prior]})
        with patch("apps.opspilot.metis.llm.chain.node.adispatch_custom_event", new_callable=AsyncMock) as events:
            self._run_wrapper(
                node,
                _request(user_message="处理指定记录。"),
                {},
                plan_payload={"goal": "处理记录", "steps": steps},
                agent_step_tool_results={1: (prior, prior_result)} if prior_result else {},
            )
        finished = [call.args[1] for call in events.await_args_list if call.args[0] == "planned_execution_step" and call.args[1]["phase"] == "end"]
        assert len(finished) == len(steps)
        assert finished[-1]["tools_invoked"] == []
        if reused:
            assert finished[-1]["outcome"] == "reused_prior_result"
        else:
            assert "outcome" not in finished[-1]

    @pytest.mark.parametrize("outcome", ["list", "still-text", "already-read", "card"])
    def test_planned_discovery_requires_a_receipt_and_only_retries_with_authorized_peers(self, outcome):
        from langchain_core.messages import AIMessage

        from apps.opspilot.utils.pending_question import TERMINAL_CHOICE_METADATA

        nodes = ToolsNodes()
        search, inventory, other_source, write = (_tool(name) for name in ("search_servers", "list_servers", "search_accounts", "replace_server"))
        search.metadata = inventory.metadata = {"readOnlyHint": True, "produces_resource": "server"}
        other_source.metadata = {"readOnlyHint": True, "produces_resource": "account"}
        write.metadata = {"readOnlyHint": False, "produces_resource": "server"}
        nodes.all_tools = [search, inventory, other_source, write]
        query = "检查 Linux 系统的软件更新状态。"
        ask = "请问在哪台主机上检查更新状态？"
        replies = {1: ask, 2: ask}
        results = {}
        if outcome == "list":
            results[2] = (inventory.name, '{"items":[{"id":"machine-A"}]}', {"produced_resource": True})
            replies[2] = "查到一台 Linux 主机 machine-A。"
        elif outcome == "already-read":
            results[1] = (search.name, '{"items":[]}')
            replies[1] = "未查到符合条件的目标。"
        elif outcome == "card":
            replies[1] = AIMessage(content=ask, response_metadata={TERMINAL_CHOICE_METADATA: "actually-persisted"})
        captured = {}
        result = self._run_wrapper(
            nodes,
            _request(user_message=query),
            captured,
            plan_payload={"goal": query, "steps": [{"objective": "发现可用主机", "tools": [search.name]}]},
            agent_replies=replies,
            agent_step_tool_results=results,
        )
        calls = captured["visible_tool_calls"]
        if outcome in ("list", "still-text"):
            assert set(calls[1]) == {search.name, inventory.name}
            assert sum(inventory.name in call for call in calls) == 1
            if outcome == "list":
                assert any(getattr(msg, "name", "") == inventory.name and "machine-A" in msg.content for msg in result["messages"])
            else:
                assert "未取得资源查询结果" in result["messages"][-1].content
                assert ask not in [msg.content for msg in result["messages"]]
        else:
            assert all(inventory.name not in names for names in calls)
            if outcome == "card":
                assert result["messages"][-1].response_metadata[TERMINAL_CHOICE_METADATA] == "actually-persisted"

    @pytest.mark.parametrize("other_kind", [None, "account", "write"])
    def test_mixed_plan_does_not_open_additional_discovery(self, other_kind):
        nodes = ToolsNodes()
        search, inventory, other = (_tool(name) for name in ("find_record", "browse_records", "additional_action"))
        search.metadata = inventory.metadata = {"readOnlyHint": True, "produces_resource": "record"}
        other.metadata = {"readOnlyHint": other_kind != "write", "produces_resource": other_kind}
        nodes.all_tools = [search, inventory, other]
        captured = {}
        self._run_wrapper(
            nodes,
            _request(user_message="检查记录。"),
            captured,
            plan_payload={"goal": "检查", "steps": [{"objective": "处理记录", "tools": [search.name, other.name]}]},
            agent_replies={1: "请提供目标。"},
        )
        assert all(inventory.name not in names for names in captured["visible_tool_calls"])

    def test_completed_lookup_plans_followup_from_result(self):
        node = ToolsNodes()
        lookup = _tool("find_record")
        lookup.metadata = {"produces_resource": "inventory.record"}
        status = _tool("read_status")
        status.metadata = {"consumes_resource": "inventory.record"}
        node.all_tools = [lookup, status, _tool("other_lookup")]
        captured = {}
        self._run_wrapper(
            node,
            _request(user_message="检查这个对象的当前状态"),
            captured,
            plan_payloads=[
                {"goal": "检查状态", "steps": [{"objective": "匹配记录", "tools": ["find_record"], "needs_lookup_result": True}]},
                {"goal": "检查状态", "steps": [{"objective": "查看匹配记录的状态", "tools": ["read_status"]}]},
            ],
            agent_step_tool_results={1: ("find_record", '{"id": "r-42"}')},
            agent_replies={1: "找到了唯一匹配项。"},
        )
        calls = captured["planner_calls"]
        assert len(calls) == 2
        assert "r-42" in calls[1][1].content
        catalog = calls[1][1].content.split("紧凑工具目录:")[-1]
        assert "- find_record" not in catalog and "- other_lookup" not in catalog
        assert "- read_status" in catalog
        assert "read_status" in captured["visible_tool_calls"][1]

    def test_lookup_replan_keeps_gateway_after_first_query(self):
        node = ToolsNodes()
        node.all_tools = [_tool("openapi_http"), _tool("read_file")]
        captured = {}
        self._run_wrapper(
            node,
            _request(user_message="顾客下不了单，帮我看看"),
            captured,
            plan_payloads=[
                {
                    "goal": "排查下单失败，定位告警、日志与指标",
                    "steps": [{"objective": "查询当前告警", "tools": ["openapi_http"], "needs_lookup_result": True}],
                },
                {"goal": "排查下单失败，定位告警、日志与指标", "steps": []},
            ],
            agent_step_tool_results={1: ("openapi_http", '{"success": true, "data": {"items": [{"resource_name": "web-1"}]}}')},
            agent_replies={1: "查到告警。"},
        )
        assert len(captured["planner_calls"]) == 2
        catalog = captured["planner_calls"][1][1].content.split("紧凑工具目录:")[-1]
        assert "- openapi_http" in catalog

    def test_lookup_replan_runs_one_gateway_followup_then_stops(self):
        node = ToolsNodes()
        node.all_tools = [_tool("openapi_http"), _tool("read_file")]
        captured = {}
        self._run_wrapper(
            node,
            _request(user_message="顾客下不了单，帮我看看"),
            captured,
            plan_payloads=[
                {
                    "goal": "排查下单失败",
                    "steps": [{"objective": "查询当前告警", "tools": ["openapi_http"], "needs_lookup_result": True}],
                },
                {
                    "goal": "排查下单失败",
                    "steps": [{"objective": "查询错误日志", "tools": ["openapi_http"], "needs_lookup_result": True}],
                },
                {
                    "goal": "排查下单失败",
                    "steps": [{"objective": "再查一遍监控", "tools": ["openapi_http"], "needs_lookup_result": True}],
                },
            ],
            agent_step_tool_results={
                1: ("openapi_http", '{"success": true, "data": {"items": [{"title": "下单失败"}]}}'),
                2: ("openapi_http", '{"success": true, "data": {"items": [{"message": "连接超时"}]}}'),
            },
            agent_replies={1: "查到告警。", 2: "查到日志。"},
        )
        assert len(captured["planner_calls"]) == 2
        assert sum("openapi_http" in names for names in captured["visible_tool_calls"]) == 2

    def test_query_choice_keeps_later_evidence_step(self):
        node = ToolsNodes()
        node.all_tools = [_tool("openapi_http"), _tool("request_user_choice")]
        captured = {}
        self._run_wrapper(
            node,
            _request(user_message="顾客下不了单，帮我看看"),
            captured,
            plan_payload={
                "goal": "排查下单失败",
                "steps": [
                    {"objective": "定位相关实例", "tools": ["openapi_http"]},
                    {"objective": "查询当前告警", "tools": ["openapi_http"]},
                ],
            },
            failing_agent_calls={
                1: {
                    "name": "openapi_http",
                    "content": '{"success": true, "data": {"items": [{"name": "web-1"}]}}',
                    "status": "success",
                }
            },
            agent_step_tool_results={
                1: (
                    "request_user_choice",
                    "请提供主机名",
                    {"opspilot_terminal_choice": "choice-1"},
                ),
                2: ("openapi_http", '{"success": true, "data": {"items": [{"title": "下单失败"}]}}'),
            },
            agent_replies={1: "先问用户。", 2: "查到告警。"},
        )
        assert sum("openapi_http" in names for names in captured["visible_tool_calls"]) == 2

    @pytest.mark.parametrize("already_processed", [False, True], ids=["empty-result", "consumed-resource"])
    def test_terminal_lookup_without_outstanding_resource_does_not_offer_actions(self, already_processed):
        node = ToolsNodes()
        find_record, store_record, remove_record = (_tool(name) for name in ("find_record", "store_record", "remove_record"))
        find_record.metadata = {"readOnlyHint": True, "produces_resource": "inventory.record"}
        for action in (store_record, remove_record):
            action.metadata = {"readOnlyHint": False, "consumes_resource": "inventory.record"}
        node.all_tools = [find_record, store_record, remove_record]
        steps = [{"objective": "检查记录", "tools": ["find_record"]}]
        results = {1: ("find_record", '{"items": []}')}
        if already_processed:
            steps.insert(0, {"objective": "保存记录", "tools": ["store_record"]})
            results = {
                1: ("store_record", '{"result": true}'),
                2: ("find_record", '{"id": "R42"}', {"produced_resource": True}),
            }
        captured = {}
        self._run_wrapper(
            node,
            _request(user_message="保存指定记录并检查。" if already_processed else "列出记录。"),
            captured,
            plan_payload={"goal": "处理记录", "steps": steps},
            agent_step_tool_results=results,
        )
        assert len(captured["planner_calls"]) == 1
        assert sum("store_record" in names for names in captured["visible_tool_calls"]) == int(already_processed)
        assert all("remove_record" not in names for names in captured["visible_tool_calls"])

    def test_implicit_resource_review_does_not_repeat_after_requested_evidence(self):
        nodes = ToolsNodes()
        find_record, read_policy, archive = (_tool(name) for name in ("find_record", "read_policy", "archive_record"))
        find_record.metadata = {"readOnlyHint": True, "produces_resource": "inventory.record"}
        read_policy.metadata = {"readOnlyHint": True}
        archive.metadata = {"readOnlyHint": False, "consumes_resource": "inventory.record"}
        nodes.all_tools = [find_record, read_policy, archive]
        captured = {}
        self._run_wrapper(
            nodes,
            _request(user_message="查找记录并展示保留规则。"),
            captured,
            plan_payloads=[
                {"goal": "查看记录和规则", "steps": [{"objective": "查记录", "tools": ["find_record"]}]},
                {"steps": [], "need_more_tools": True},
                {"steps": [{"objective": "查保留规则", "tools": ["read_policy"]}]},
            ],
            agent_step_tool_results={
                1: ("find_record", '{"id":"R42"}', {"produced_resource": True}),
                2: ("read_policy", '{"retention_days":47}'),
            },
        )
        assert len(captured["planner_calls"]) == 3
        _assert_visible_tool_steps(captured["visible_tool_calls"], [["find_record"], ["read_policy"], []])

    @pytest.mark.parametrize("terminal", ["no-tool-output", "write", "consumed-then-read"])
    def test_prior_resource_needs_outstanding_work_and_executed_terminal_read(self, terminal):
        nodes = ToolsNodes()
        find, details, save, other_action = (_tool(name) for name in ("find_record", "read_policy", "save_record", "publish_record"))
        find.metadata = {"readOnlyHint": True, "produces_resource": "inventory.record"}
        details.metadata = {"readOnlyHint": True}
        save.metadata = {"readOnlyHint": False}
        other_action.metadata = {"readOnlyHint": False, "consumes_resource": "inventory.record"}
        nodes.all_tools = [find, details, save, other_action]
        steps = [{"objective": "定位记录", "tools": [find.name]}]
        results = {1: (find.name, '{"id":"A9"}', {"produced_resource": True})}
        if terminal != "no-tool-output":
            steps.append({"objective": "保存", "tools": [save.name]})
            results[2] = (save.name, '{"result":true}')
        if terminal != "write":
            steps.append({"objective": "查询记录保留规则", "tools": [details.name]})
        if terminal == "consumed-then-read":
            save.metadata["consumes_resource"] = "inventory.record"
            results[3] = (details.name, '{"days":48}')
        captured = {}
        self._run_wrapper(
            nodes,
            _request(user_message="按步骤检查记录。"),
            captured,
            plan_payload={"goal": "检查记录", "steps": steps},
            agent_step_tool_results=results,
        )
        assert len(captured["planner_calls"]) == 1
        assert all(other_action.name not in names for names in captured["visible_tool_calls"])

    @pytest.mark.asyncio
    @pytest.mark.parametrize("archive", [False, True], ids=["list-only", "archive-after-confirmation"])
    @pytest.mark.parametrize("read_details", [False, True], ids=["terminal-record", "terminal-details"])
    async def test_numbered_inventory_report_preserves_original_task(self, archive, read_details, settings):
        from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
        from langchain_core.messages import AIMessage
        from langchain_core.tools import tool

        from apps.opspilot.metis.llm.agent.tool_execution_planner import render_planning_conversation
        from apps.opspilot.metis.llm.chain.nested_stream import OWNED_EVENT_QUEUE_KEY
        from apps.opspilot.services.chat_service import _attach_pending_question
        from apps.opspilot.utils.pending_question import messages_include_terminal_choice, peek_pending_question

        settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "inventory-card-test"}}
        thread = f"inventory-{archive}-{read_details}"
        question = "是否归档匹配的记录？"
        report = "匹配结果\n1. 可归档记录 R42。\n2. 归档后可在历史记录中查看。"
        request = _request(thread_id=thread, user_message="归档匹配的记录，归档前请确认。" if archive else "列出匹配的记录。")

        @tool(response_format="content_and_artifact")
        def find_record() -> tuple:
            """查找当前组织内匹配的记录。"""
            return {"use": {"source": "inventory", "id": "R42"}}, {"produced_resource": True}

        @tool
        def archive_record(record_id: str):
            """归档指定记录，需要用户确认。"""
            pytest.fail(f"未获得确认时归档了 {record_id}")

        @tool
        def read_retention_policy() -> dict:
            """读取归档的保留期限。"""
            return {"retention_days": 47}

        find_record.metadata = {"readOnlyHint": True, "produces_resource": "inventory.record"}
        read_retention_policy.metadata = {"readOnlyHint": True}
        archive_record.metadata = {"consumes_resource": "inventory.record"}
        nodes = ToolsNodes()
        nodes.all_tools = [find_record, read_retention_policy, archive_record]
        graph = _FakeGraphBuilder()
        name = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")

        class Model(FakeMessagesListChatModel):
            def bind_tools(self, tools, **kwargs):
                return self

        lookup_prose = "匹配结果\n1. 已找到记录。\n2. 可以查看保留规则。" if read_details else report
        responses = [AIMessage(content="", tool_calls=[{"id": "lookup", "name": "find_record", "args": {}}]), AIMessage(content=lookup_prose)]
        plans = [{"goal": request.user_message, "steps": [{"objective": "匹配记录", "tools": ["find_record"]}]}]
        if read_details:
            plans[0]["steps"].append({"objective": "查看保留期限", "tools": ["read_retention_policy"]})
            responses.extend(
                [
                    AIMessage(content="", tool_calls=[{"id": "policy", "name": "read_retention_policy", "args": {}}]),
                    AIMessage(content="已取得保留期限。"),
                ]
            )
        if archive:
            plans.append({"goal": request.user_message, "steps": [{"objective": "请用户确认归档", "tools": ["archive_record", "request_user_choice"]}]})
            responses.append(
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "request_user_choice",
                            "id": "confirm",
                            "args": {"question": question, "question_type": "single_select", "options": ["归档", "取消"]},
                        }
                    ],
                )
            )
        else:
            plans.append({"goal": request.user_message, "steps": []})
            responses.append(AIMessage(content=report))

        queue = asyncio.Queue()
        config = {"configurable": {"graph_request": request, "thread_id": thread, OWNED_EVENT_QUEUE_KEY: queue}}
        with (
            patch.object(nodes, "get_llm_client", return_value=Model(responses=responses)),
            patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
            patch(
                "apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner._ainvoke_plan",
                side_effect=[AIMessage(content=json.dumps(plan, ensure_ascii=False)) for plan in plans],
            ) as planner,
            patch("apps.opspilot.metis.llm.chain.node.adispatch_custom_event", new_callable=AsyncMock) as events,
        ):
            result = await graph.nodes[name]({"messages": [HumanMessage(content=request.user_message)]}, config)
        finished = [call.args[1] for call in events.await_args_list if call.args[0] == "planned_execution_step" and call.args[1]["phase"] == "end"]
        assert len(finished) == len(plans[0]["steps"]) + int(archive)
        assert planner.await_count == 2
        review = planner.await_args_list[1].args[0][-1].content
        assert request.user_message in review
        assert "R42" in review
        if read_details:
            assert "retention_days" in review and "47" in review
            assert finished[1]["tools_invoked"] == ["read_retention_policy"]
        assert finished[0].get("status") in (None, "completed")
        assert finished[0]["tools_invoked"] == ["find_record"]
        card = peek_pending_question(f"thread:{thread}")
        emitted = [queue.get_nowait() for _ in range(queue.qsize())]
        card_ids = [event["data"]["choice_id"] for event in emitted if event.get("name") == "user_choice_request"]
        if archive:
            assert finished[-1]["status"] == "awaiting_user_choice"
            assert card["question"] == question
            assert card_ids == [card["choice_id"]]
            assert [opt["label"] for opt in card["options"]] == ["归档", "取消"]
            assert result["messages"][-1].content == card["question_text"]
            chat = {"user_message": "归档"}
            _attach_pending_question(chat, {"thread_id": thread, "choice_id": card["choice_id"], "choice_option": "归档"})
            assert "job_confirmation" not in chat["extra_config"]["pending_question"]
            assert "job_confirmation_reply" not in chat["extra_config"]
            resumed = _request(extra_config=chat["extra_config"], chat_history=[SimpleNamespace(event="assistant", message=card["question_text"])])
            restored = nodes.add_chat_history_node({"messages": []}, {"configurable": {"graph_request": resumed}})["messages"]
            history = render_planning_conversation(restored, current_user_message="归档", pending_question=card)
            assert "inventory" in history and "R42" in history
            assert not messages_include_terminal_choice(restored)
        else:
            assert card is None
            assert not card_ids
            assert result["messages"][-1].content == report

    @pytest.mark.asyncio
    async def test_choice_resume_keeps_original_task_and_prior_step_results(self, settings):
        from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
        from langchain_core.messages import AIMessage
        from langchain_core.tools import tool

        from apps.opspilot.services.chat_service import _attach_pending_question
        from apps.opspilot.utils.pending_question import peek_pending_question

        settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "choice-resume-facts"}}
        thread = "choice-resume-facts"
        goal = "汇总未关闭告警并给出结论"
        alert_marker = "alert-total-150"

        @tool
        def list_open_alerts() -> dict:
            """读取未关闭告警。"""
            return {"success": True, "data": {"count": 150, "items": [{"alert_id": alert_marker, "resource_name": "web-1"}]}}

        @tool
        def read_disk_usage() -> dict:
            """读取磁盘使用率。"""
            return {"success": True, "data": {"instance_id": "web-1", "value": "91"}}

        class Model(FakeMessagesListChatModel):
            seen: list = []

            def bind_tools(self, tools, **kwargs):
                return self

            def _generate(self, messages, stop=None, run_manager=None, **kwargs):
                self.seen.append(list(messages))
                return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)

        nodes = ToolsNodes()
        nodes.all_tools = [list_open_alerts, read_disk_usage]
        graph = _FakeGraphBuilder()
        name = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
        first = _request(thread_id=thread, user_message=goal)
        first_plan = {
            "goal": goal,
            "steps": [
                {"objective": "汇总未关闭告警", "tools": ["list_open_alerts"]},
                {"objective": "确认磁盘口径", "tools": ["request_user_choice"]},
            ],
        }
        first_responses = [
            AIMessage(content="", tool_calls=[{"id": "alerts", "name": "list_open_alerts", "args": {}}]),
            AIMessage(content="已汇总未关闭告警。"),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "choice",
                        "name": "request_user_choice",
                        "args": {"question": "磁盘按哪种口径？", "question_type": "single_select", "options": ["只看 /data", "列出全部挂载点"]},
                    }
                ],
            ),
        ]
        config = {"configurable": {"graph_request": first, "thread_id": thread}}
        with (
            patch.object(nodes, "get_llm_client", return_value=Model(responses=first_responses)),
            patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
            patch(
                "apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner._ainvoke_plan",
                return_value=AIMessage(content=json.dumps(first_plan, ensure_ascii=False)),
            ),
        ):
            first_result = await graph.nodes[name]({"messages": [HumanMessage(content=goal)]}, config)

        card = peek_pending_question(f"thread:{thread}")
        assert card is not None
        assert first_result["messages"][-1].content == card["question_text"]
        saved = json.dumps(card.get("planned_completed_steps") or [], ensure_ascii=False)
        assert alert_marker in saved

        chat = {"user_message": "只看 /data"}
        _attach_pending_question(chat, {"thread_id": thread, "choice_id": card["choice_id"], "choice_option": "只看 /data"})
        resumed = _request(
            thread_id=thread,
            user_message=chat["user_message"],
            extra_config=chat["extra_config"],
            chat_history=[SimpleNamespace(event="assistant", message=card["question_text"])],
        )
        resume_plan = {"goal": goal, "steps": [{"objective": "读取磁盘使用率", "tools": ["read_disk_usage"]}]}
        resume_responses = [
            AIMessage(content="", tool_calls=[{"id": "disk", "name": "read_disk_usage", "args": {}}]),
            AIMessage(content="已读取磁盘使用率。"),
            AIMessage(content="已根据已有结果作答。"),
        ]
        resume_model = Model(responses=resume_responses)
        resume_config = {"configurable": {"graph_request": resumed, "thread_id": thread}}
        restored = nodes.add_chat_history_node({"messages": []}, resume_config)["messages"]
        with (
            patch.object(nodes, "get_llm_client", return_value=resume_model),
            patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
            patch(
                "apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner._ainvoke_plan",
                return_value=AIMessage(content=json.dumps(resume_plan, ensure_ascii=False)),
            ) as planner,
        ):
            await graph.nodes[name]({"messages": restored}, resume_config)

        planner_text = "\n".join(str(getattr(message, "content", "") or "") for message in planner.await_args.args[0])
        assert goal in planner_text
        summary_prompt = "\n".join(str(getattr(message, "content", "") or "") for message in resume_model.seen[-1])
        assert alert_marker in summary_prompt
        assert "读取磁盘使用率" in summary_prompt

    def test_tool_failure_replans_only_unfinished_steps(self):
        # 不用 namespace 反查类工具，避免规划硬校验改写步骤顺序。
        node = ToolsNodes()
        node.all_tools = [
            _tool("current_time"),
            _tool("diagnose_kubernetes_pod_issues"),
            _tool("validate_probe_configuration"),
        ]
        req = _request(user_message="定位 Pod 告警")
        captured = {}

        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payloads=[
                    {
                        "goal": "定位 Pod 告警",
                        "steps": [
                            {"objective": "确认时间", "tools": ["current_time"]},
                            {
                                "objective": "诊断 Pod",
                                "tools": ["diagnose_kubernetes_pod_issues"],
                            },
                        ],
                    },
                    {
                        "goal": "改验探针配置",
                        "steps": [
                            {
                                "objective": "验证探针配置",
                                "tools": ["validate_probe_configuration"],
                            }
                        ],
                    },
                ],
                failing_agent_calls={2},
            )

        _assert_visible_tool_steps(
            captured["visible_tool_calls"],
            [
                ["current_time"],
                ["diagnose_kubernetes_pod_issues"],
                ["validate_probe_configuration"],
                [],
            ],
        )
        assert len(captured["planner_calls"]) == 2
        replan_prompt = "\n".join(str(message.content) for message in captured["planner_calls"][1])
        assert "确认时间: 执行结果 1" in replan_prompt
        assert "connection refused" in replan_prompt

    @pytest.mark.asyncio
    @pytest.mark.parametrize("outcome", ["new-failures-then-success", "same-receipt-stalls", "same-failure-with-new-read", "recovery-deadline"])
    async def test_snapshot_collection_replans_on_new_tool_receipts_and_stops_on_repetition(self, tmp_path, outcome, monkeypatch):
        from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
        from langchain_core.messages import AIMessage, ToolMessage
        from langchain_core.tools import tool

        goal = "从系统快照确认 CPU 核数和运行状态，给出明确结论。"
        cpu_cores = os.cpu_count()
        (tmp_path / "legacy.json").write_text('{"schema": 1}', encoding="utf-8")
        (tmp_path / "summary.json").write_text('{"schema": 2, "state": "ready"}', encoding="utf-8")
        (tmp_path / "details.json").write_text(json.dumps({"schema": 2, "cpu_cores": cpu_cores, "state": "ready"}), encoding="utf-8")
        manifest_revision = "detail-index-v2"
        (tmp_path / "manifest.json").write_text(
            json.dumps({"schema": 2, "data_view": "details", "manifest_revision": manifest_revision}), encoding="utf-8"
        )
        stalled = outcome == "same-receipt-stalls"
        with_new_read = outcome == "same-failure-with-new-read"
        recovery_expired = outcome == "recovery-deadline"
        views = ["legacy", "index", "summary"]
        if stalled or with_new_read:
            views.append("summary")
        if not stalled:
            views.append("details")
        if recovery_expired:
            views = views[:2]
            monkeypatch.setattr("apps.opspilot.metis.llm.chain.node.elapsed_ms", lambda _started: 181_000)
        failures = {"legacy": "快照版本过旧", "index": "索引文件尚未生成", "summary": "摘要缺少 CPU 核数字段"}
        attempted, model_prompts = [], []

        @tool
        def read_system_snapshot(view: str) -> dict:
            """只读检查系统快照里的 CPU 核数和状态。"""
            assert view in {"legacy", "index", "summary", "details", "manifest"}
            attempted.append(view)
            try:
                data = json.loads((tmp_path / f"{view}.json").read_text(encoding="utf-8"))
            except FileNotFoundError:
                return {"result": False, "error": failures[view]}
            if data.get("schema") != 2 or ("cpu_cores" not in data and "data_view" not in data):
                return {"result": False, "error": failures[view]}
            return {"result": True, **data}

        class Model(FakeMessagesListChatModel):
            def bind_tools(self, tools, **kwargs):
                return self

            def _generate(self, messages, *args, **kwargs):
                model_prompts.append(messages)
                return super()._generate(messages, *args, **kwargs)

        read_system_snapshot.metadata = {"readOnlyHint": True}
        nodes = ToolsNodes()
        nodes.all_tools = [read_system_snapshot]
        graph = _FakeGraphBuilder()
        name = await nodes.build_deepagent_nodes(graph, composite_node_name="deep_agent")
        request = _request(user_message=goal, run_model_call_limit=1)
        config = {"configurable": {"graph_request": request}}
        plans, responses = [], []
        answer = f"快照记录 CPU 为 {cpu_cores} 核，运行状态为 ready。"
        for index, view in enumerate(views, start=1):
            plans.append(
                AIMessage(content=json.dumps({"goal": goal, "steps": [{"objective": f"读取快照 {view}", "tools": [read_system_snapshot.name]}]}))
            )
            calls = [{"id": f"snapshot-{index}", "name": read_system_snapshot.name, "args": {"view": view}}]
            if with_new_read and index == 4:
                calls.append({"id": "snapshot-manifest", "name": read_system_snapshot.name, "args": {"view": "manifest"}})
            responses.extend([AIMessage(content="", tool_calls=calls), AIMessage(content=failures.get(view, answer))])
        responses.append(AIMessage(content="仍无法确定 CPU 核数。" if stalled else answer))

        with (
            patch.object(nodes, "get_llm_client", return_value=Model(responses=responses)),
            patch.object(nodes, "_build_knowledge_retrieve_tool", return_value=None),
            patch("apps.opspilot.metis.llm.agent.tool_execution_planner.ToolExecutionPlanner._ainvoke_plan", side_effect=plans) as planner,
        ):
            result = await graph.nodes[name]({"messages": [HumanMessage(content=goal)]}, config)

        assert [view for view in attempted if view != "manifest"] == views, (result["messages"], planner.await_count)
        assert planner.await_count == len(views)
        assert attempted.count("manifest") == int(with_new_read)
        for attempt, (view, call) in enumerate(zip(views, planner.await_args_list[1:]), start=1):
            prompt = "\n".join(str(message.content) for message in call.args[0])
            assert goal in prompt and failures[view] in prompt
            assert any(
                any(tool_call["id"] == f"snapshot-{attempt}" and tool_call["args"] == {"view": view} for tool_call in message.tool_calls)
                and any(
                    isinstance(other, ToolMessage) and other.tool_call_id == f"snapshot-{attempt}" and failures[view] in other.content
                    for other in messages
                )
                for messages in model_prompts
                for message in messages
                if isinstance(message, AIMessage)
            )
        if with_new_read:
            replan_prompt = "\n".join(str(message.content) for message in planner.await_args_list[4].args[0])
            assert manifest_revision in replan_prompt and '"data_view": "details"' in replan_prompt
        conclusion = result["messages"][-1].content
        if stalled:
            assert "相同的失败回执" in conclusion and failures["summary"] in conclusion and "ready" not in conclusion
        elif recovery_expired:
            assert "本轮恢复时限" in conclusion and failures["index"] in conclusion and "ready" not in conclusion
        else:
            assert conclusion == answer

    def test_replan_keeps_unfinished_followup_steps(self):
        node = ToolsNodes()
        node.all_tools = [
            _tool("normalize_alert_event"),
            _tool("diagnose_node_issues"),
            _tool("list_kubernetes_nodes"),
            _tool("check_pvc_capacity"),
        ]
        req = _request(user_message="诊断节点磁盘不可调度")
        captured = {}

        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payloads=[
                    {
                        "goal": "诊断节点磁盘",
                        "steps": [
                            {"objective": "解析告警", "tools": ["normalize_alert_event"]},
                            {"objective": "检查节点", "tools": ["diagnose_node_issues"]},
                            {"objective": "检查 PVC", "tools": ["check_pvc_capacity"]},
                        ],
                    },
                    {
                        "goal": "先确认节点是否存在",
                        "steps": [
                            {"objective": "获取集群节点列表", "tools": ["list_kubernetes_nodes"]},
                        ],
                    },
                ],
                failing_agent_calls={
                    2: {
                        "content": '{"error": "Node不存在: k3s-worker02"}',
                        "status": "success",
                        "name": "diagnose_node_issues",
                    }
                },
            )

        _assert_visible_tool_steps(
            captured["visible_tool_calls"],
            [
                ["normalize_alert_event"],
                ["diagnose_node_issues"],
                ["list_kubernetes_nodes"],
                ["check_pvc_capacity"],
                [],
            ],
        )
        assert len(captured["planner_calls"]) == 2

    @pytest.mark.parametrize("failure_mode", ["exception", "repeated_receipt"])
    def test_tool_404_keeps_resource_error_without_model_outage_notice(self, failure_mode):
        from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolPlanningError

        node = ToolsNodes()
        tool_name = "validate_probe_configuration"
        node.all_tools = [_tool(tool_name)]
        req = _request(user_message="验证 nacos 探针配置")
        receipt = json.dumps({"error": "Deployment不存在: nacos-uat/nacos", "status_code": 404}, ensure_ascii=False)
        failure = {"name": tool_name, "content": receipt, "status": "success"}

        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            result = self._run_wrapper(
                node,
                req,
                {},
                plan_payload={"goal": req.user_message, "steps": [{"objective": "验证探针配置", "tools": [tool_name]}]},
                raising_agent_calls={1: ToolPlanningError(f"工具 {tool_name} 执行失败: {receipt}")} if failure_mode == "exception" else None,
                failing_agent_calls={1: failure, 2: failure} if failure_mode == "repeated_receipt" else (),
            )

        content = result["messages"][-1].content
        assert tool_name in content
        assert "Deployment不存在: nacos-uat/nacos" in content
        assert "模型服务暂时不可用" not in content
        assert "上游请求失败" not in content

    def test_json_tool_error_payload_triggers_replan(self):
        # 不用 list_kubernetes_pods：避免规划硬校验前置反查，干扰「JSON error → replan」断言。
        node = ToolsNodes()
        node.all_tools = [
            _tool("diagnose_kubernetes_pod_issues"),
            _tool("validate_probe_configuration"),
        ]
        req = _request(user_message="定位 Pod 告警")
        captured = {}

        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payloads=[
                    {
                        "goal": "定位 Pod 告警",
                        "steps": [
                            {
                                "objective": "诊断 Pod",
                                "tools": ["diagnose_kubernetes_pod_issues"],
                            },
                        ],
                    },
                    {
                        "goal": "改验探针配置",
                        "steps": [
                            {
                                "objective": "验证探针配置",
                                "tools": ["validate_probe_configuration"],
                            }
                        ],
                    },
                ],
                failing_agent_calls={
                    1: {
                        "content": '{"error": "Pod server-x 在命名空间 default 中不存在"}',
                        "status": "success",
                        "name": "diagnose_kubernetes_pod_issues",
                    }
                },
            )

        _assert_visible_tool_steps(
            captured["visible_tool_calls"],
            [
                ["diagnose_kubernetes_pod_issues"],
                ["validate_probe_configuration"],
                [],
            ],
        )
        assert len(captured["planner_calls"]) == 2
        replan_prompt = "\n".join(str(message.content) for message in captured["planner_calls"][1])
        assert "不存在" in replan_prompt

    def test_invalid_library_target_proposal_allows_rechecking_authorized_targets(self):
        node = ToolsNodes()
        run = "job_mgmt_run_library"
        lookup = "job_mgmt_list_targets"
        node.all_tools = [_tool(run), _tool(lookup)]
        req = _request(user_message="在所选目标执行脚本")
        captured = {}
        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payloads=[
                    {"goal": "提交脚本", "steps": [{"objective": "准备脚本", "tools": [run]}]},
                    {"goal": "核实原目标", "steps": [{"objective": "查询原来源的目标", "tools": [lookup]}]},
                ],
                failing_agent_calls={
                    1: {"name": run, "status": "success", "content": '{"result":false,"error":"invalid_target_reference","message":"目标不存在或不属于当前组织"}'}
                },
            )
        _assert_visible_tool_steps(captured["visible_tool_calls"], [[run], [lookup], []])
        assert len(captured["planner_calls"]) == 2
        assert any("invalid_target_reference" in str(message.content) for message in captured["planner_calls"][1])

    def test_numbered_report_in_history_allows_requesting_a_new_parameter(self):
        from langchain_core.messages import AIMessage, HumanMessage

        node = ToolsNodes()
        node.all_tools = [_tool("alerts_list_alerts"), _tool("request_user_choice")]
        req = _request(user_message="继续查询对应告警")
        captured = {}
        history = [
            HumanMessage(content="分析服务状态"),
            AIMessage(content="检查结果\n1. 实例可达\n2. 服务正常"),
            HumanMessage(content=req.user_message),
        ]
        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                input_messages=history,
                plan_payload={"goal": "查询告警", "steps": [{"objective": "确认时间范围", "tools": ["request_user_choice"]}]},
            )
        assert "request_user_choice" in captured["visible_tool_calls"][0]

    def test_unattended_missing_params_retries_without_asking(self):
        node = ToolsNodes()
        node.all_tools = [_tool("monitor_query_metric_data"), _tool("request_user_choice")]
        req = _request(user_message="查询指标", extra_config={"unattended": True})
        captured = {}
        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={"goal": "查询指标", "steps": [{"objective": "查询指标", "tools": ["monitor_query_metric_data"]}]},
                failing_agent_calls={
                    1: {"content": '{"success": false, "error": "metric is required"}', "status": "success", "name": "monitor_query_metric_data"}
                },
            )
        retry = "\n".join(str(message.content) for message in captured["ainvoke_messages"][1])
        assert "【无人值守】" in retry
        assert "必须立即调用 request_user_choice" not in retry
        assert all("request_user_choice" not in names for names in captured["visible_tool_calls"])

    def test_missing_params_nudges_user_choice_without_replan(self, caplog):
        node = ToolsNodes()
        node.all_tools = [
            _tool("monitor_query_metric_data"),
            _tool("request_user_choice"),
        ]
        req = _request(user_message="fusion-collector近30天的情况")
        captured = {}
        sentinel = "SENTINEL_MISSING_PARAMS_BODY"

        caplog.set_level(logging.DEBUG, logger="opspilot")
        log_output = io.StringIO()
        handler = logging.StreamHandler(log_output)
        handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        opspilot_logger.addHandler(handler)
        try:
            with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
                result = self._run_wrapper(
                    node,
                    req,
                    captured,
                    plan_payload={
                        "goal": "查看主机近30天情况",
                        "steps": [
                            {
                                "objective": "查询指标",
                                "tools": ["monitor_query_metric_data"],
                            }
                        ],
                    },
                    failing_agent_calls={
                        1: {
                            "content": f'{{"success": false, "error": "metric is required {sentinel}"}}',
                            "status": "success",
                            "name": "monitor_query_metric_data",
                        }
                    },
                    agent_replies={
                        1: "上一轮失败，可用 uvx fusion-monitor 替代排查。",
                        2: "请选择要查看的指标",
                    },
                )
        finally:
            opspilot_logger.removeHandler(handler)

        assert len(captured["planner_calls"]) == 1
        _assert_visible_tool_steps(
            captured["visible_tool_calls"][:2],
            [
                ["monitor_query_metric_data", "request_user_choice"],
                ["monitor_query_metric_data", "request_user_choice"],
            ],
        )
        nudge_text = "\n".join(str(getattr(message, "content", "") or "") for message in captured["ainvoke_messages"][1])
        assert "request_user_choice" in nudge_text
        assert "禁止编造 uvx" in nudge_text
        joined = "\n".join(str(getattr(message, "content", "") or "") for message in result["messages"])
        assert "uvx fusion-monitor" not in joined
        assert "请选择要查看的指标" in joined

        nudges = [rec for rec in caplog.records if rec.name == "opspilot" and rec.msg == MISSING_PARAMS_NUDGE_LOG]
        assert len(nudges) == 1
        rec = nudges[0]
        assert rec.args == ("查询指标", "MissingToolParams", "missing_params", "thread-ut-1")
        message = rec.getMessage()
        assert message.startswith("event=deepagent_missing_params_nudge ")
        assert "objective=查询指标" in message
        assert "error_type=MissingToolParams" in message
        assert "failed_stage=missing_params" in message
        assert "thread_id=thread-ut-1" in message
        assert sentinel not in message
        assert sentinel not in rec.args
        assert sentinel not in log_output.getvalue()

    def test_missing_params_abort_logs_without_failure_body(self, caplog):
        node = ToolsNodes()
        node.all_tools = [_tool("monitor_query_metric_data")]
        req = _request(user_message="fusion-collector近30天的情况")
        captured = {}
        sentinel = "SENTINEL_MISSING_PARAMS_ABORT_BODY"

        caplog.set_level(logging.DEBUG, logger="opspilot")
        log_output = io.StringIO()
        handler = logging.StreamHandler(log_output)
        handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        opspilot_logger.addHandler(handler)
        try:
            with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
                result = self._run_wrapper(
                    node,
                    req,
                    captured,
                    plan_payload={
                        "goal": "查看主机近30天情况",
                        "steps": [
                            {
                                "objective": "查询指标",
                                "tools": ["monitor_query_metric_data"],
                            }
                        ],
                    },
                    failing_agent_calls={
                        1: {
                            "content": f'{{"success": false, "error": "metric is required {sentinel}"}}',
                            "status": "success",
                            "name": "monitor_query_metric_data",
                        },
                        2: {
                            "content": f'{{"success": false, "error": "metric is required {sentinel}"}}',
                            "status": "success",
                            "name": "monitor_query_metric_data",
                        },
                    },
                    agent_replies={
                        1: f"上一轮失败，可用 uvx fusion-monitor {sentinel} 替代排查。",
                        2: f"仍缺参数 {sentinel}",
                    },
                )
        finally:
            opspilot_logger.removeHandler(handler)

        assert result["messages"]
        assert len(captured["planner_calls"]) == 1

        aborts = [rec for rec in caplog.records if rec.name == "opspilot" and rec.msg == MISSING_PARAMS_ABORT_LOG]
        assert len(aborts) == 1
        rec = aborts[0]
        assert rec.args == ("查询指标", "MissingToolParams", "missing_params", "thread-ut-1")
        message = rec.getMessage()
        assert message.startswith("event=deepagent_missing_params_abort ")
        assert "objective=查询指标" in message
        assert "error_type=MissingToolParams" in message
        assert "failed_stage=missing_params" in message
        assert "thread_id=thread-ut-1" in message
        assert sentinel not in message
        assert sentinel not in rec.args
        assert sentinel not in log_output.getvalue()

    def test_missing_params_exception_path_logs_stable_template(self, caplog):
        node = ToolsNodes()
        node.all_tools = [_tool("monitor_query_metric_data")]
        req = _request(user_message="fusion-collector近30天的情况")
        captured = {}
        sentinel = "SENTINEL_MISSING_PARAMS_EXC_BODY"

        caplog.set_level(logging.DEBUG, logger="opspilot")
        log_output = io.StringIO()
        handler = logging.StreamHandler(log_output)
        handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        opspilot_logger.addHandler(handler)
        try:
            with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
                result = self._run_wrapper(
                    node,
                    req,
                    captured,
                    plan_payload={
                        "goal": "查看主机近30天情况",
                        "steps": [
                            {
                                "objective": "查询\n指标",
                                "tools": ["monitor_query_metric_data"],
                            }
                        ],
                    },
                    raising_agent_calls={
                        1: ValueError(f"metric is required {sentinel}"),
                        2: ValueError(f"metric is required {sentinel}"),
                    },
                )
        finally:
            opspilot_logger.removeHandler(handler)

        assert result["messages"]
        assert len(captured["planner_calls"]) == 1
        ainvoke_blob = "\n".join(str(getattr(message, "content", "") or "") for messages in captured["ainvoke_messages"] for message in messages)
        assert "缺少必要查询参数" in ainvoke_blob

        nudges = [rec for rec in caplog.records if rec.name == "opspilot" and rec.msg == MISSING_PARAMS_NUDGE_LOG]
        aborts = [rec for rec in caplog.records if rec.name == "opspilot" and rec.msg == MISSING_PARAMS_ABORT_LOG]
        assert len(nudges) == 1
        assert len(aborts) == 1
        assert nudges[0].args == ("查询 指标", "MissingToolParams", "missing_params", "thread-ut-1")
        assert aborts[0].args == ("查询 指标", "MissingToolParams", "missing_params", "thread-ut-1")
        assert "event=deepagent_missing_params_nudge " in nudges[0].getMessage()
        assert "event=deepagent_missing_params_abort " in aborts[0].getMessage()
        assert "\n" not in nudges[0].getMessage()
        assert sentinel not in nudges[0].getMessage()
        assert sentinel not in aborts[0].getMessage()
        assert sentinel not in log_output.getvalue()

    def test_auth_tool_error_aborts_remaining_steps_without_replan(self):
        node = ToolsNodes()
        node.all_tools = [
            _tool("diagnose_kubernetes_pod_issues"),
            _tool("validate_probe_configuration"),
        ]
        req = _request(user_message="定位 Pod 告警")
        captured = {}

        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            result = self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "定位 Pod 告警",
                    "steps": [
                        {
                            "objective": "诊断 Pod",
                            "tools": ["diagnose_kubernetes_pod_issues"],
                        },
                        {
                            "objective": "验证探针配置",
                            "tools": ["validate_probe_configuration"],
                        },
                    ],
                },
                failing_agent_calls={
                    1: {
                        "content": '{"error": "获取Pod列表失败: (401)\\nReason: Unauthorized"}',
                        "status": "success",
                        "name": "diagnose_kubernetes_pod_issues",
                    }
                },
                agent_reply="kubeconfig 鉴权失败，请检查 Token 或证书后重试。",
            )

        _assert_visible_tool_steps(
            captured["visible_tool_calls"],
            [
                ["diagnose_kubernetes_pod_issues"],
            ],
        )
        assert len(captured["planner_calls"]) == 1
        joined = "\n".join(str(getattr(message, "content", "") or "") for message in result["messages"])
        assert "401" in joined or "鉴权" in joined or "Unauthorized" in joined

    def test_cmdb_inventory_hit_skips_monitor_fallback_step(self):
        node = ToolsNodes()
        node.all_tools = [
            _tool("cmdb_search_instances"),
            _tool("monitor_list_objects"),
            _tool("monitor_list_object_instances"),
        ]
        req = _request(user_message="目前纳管多少台主机了")
        captured = {}

        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "统计纳管主机",
                    "steps": [
                        {"objective": "先查CMDB", "tools": ["cmdb_search_instances"]},
                        {
                            "objective": "若CMDB无数据再查监控中心",
                            "tools": ["monitor_list_objects", "monitor_list_object_instances"],
                        },
                    ],
                },
                failing_agent_calls={
                    1: {
                        "content": '{"success": true, "data": [{"name": "fusion-collector"}]}',
                        "status": "success",
                        "name": "cmdb_search_instances",
                    }
                },
                agent_reply="当前纳管 1 台主机。",
            )

        _assert_visible_tool_steps(
            captured["visible_tool_calls"],
            [
                ["cmdb_search_instances"],
                [],
            ],
        )
        assert len(captured["planner_calls"]) == 1

    def test_cmdb_then_metric_query_still_runs_monitor_step(self):
        node = ToolsNodes()
        node.all_tools = [
            _tool("cmdb_search_instances"),
            _tool("monitor_query_metric_data"),
        ]
        req = _request(user_message="这些主机的CPU使用率情况如何")
        captured = {}

        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "查CPU",
                    "steps": [
                        {"objective": "查CMDB主机", "tools": ["cmdb_search_instances"]},
                        {"objective": "查监控CPU", "tools": ["monitor_query_metric_data"]},
                    ],
                },
                failing_agent_calls={
                    1: {
                        "content": '{"success": true, "data": [{"name": "web-1", "monitor_id": "m1"}]}',
                        "status": "success",
                        "name": "cmdb_search_instances",
                    }
                },
            )

        _assert_visible_tool_steps(
            captured["visible_tool_calls"],
            [
                ["cmdb_search_instances"],
                ["monitor_query_metric_data"],
                [],
            ],
        )

    def test_unresolved_k8s_target_skips_namespace_required_followup_without_replan(self):
        node = ToolsNodes()
        node.all_tools = [
            _tool("resolve_k8s_target_from_alert"),
            _tool("diagnose_kubernetes_pod_issues"),
            _tool("generate_attachment_file"),
        ]
        req = _request(user_message="告警：Unhealthy server-69bf94649c-b8szc")
        captured = {}
        unresolved = json.dumps(
            {
                "cluster": "bk-lite-k3s",
                "namespace": None,
                "resource_type": "pod",
                "resource_name": "server-69bf94649c-b8szc",
                "resolved": False,
                "lookup_exhausted": True,
                "conclusive": True,
                "missing_data": ["namespace"],
                "reason": "Namespace not found for resource server-69bf94649c-b8szc via pods/events lookup",
            },
            ensure_ascii=False,
        )

        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "定位 Pod 告警",
                    "steps": [
                        {
                            "objective": "反查命名空间",
                            "tools": ["resolve_k8s_target_from_alert"],
                        },
                        {
                            "objective": "诊断 Pod",
                            "tools": ["diagnose_kubernetes_pod_issues"],
                        },
                        {
                            "objective": "写报告",
                            "tools": ["generate_attachment_file"],
                        },
                    ],
                },
                failing_agent_calls={
                    1: {
                        "content": unresolved,
                        "status": "success",
                        "name": "resolve_k8s_target_from_alert",
                    }
                },
                agent_reply="当前集群无法定位该对象。",
            )

        _assert_visible_tool_steps(
            captured["visible_tool_calls"],
            [
                ["resolve_k8s_target_from_alert"],
                ["generate_attachment_file"],
                [],
            ],
        )
        assert len(captured["planner_calls"]) == 1

    def test_unresolved_k8s_target_still_runs_alert_rca_summary(self):
        node = ToolsNodes()
        node.all_tools = [
            _tool("resolve_k8s_target_from_alert"),
            _tool("diagnose_kubernetes_pod_issues"),
            _tool("get_kubernetes_pod_logs"),
        ]
        req = _request(
            user_message="告警：Unhealthy (kubernetes, bk-lite-k3s, server-fc88f89f4-j2s5z) 检测到异常",
            system_message_prompt="你是 Kubernetes 集群 RCA 助手。\n## 告警怎么读\n## 输出格式\n# RCA 报告\n",
        )
        captured = {}
        unresolved = json.dumps(
            {
                "cluster": "bk-lite-k3s",
                "namespace": None,
                "resource_type": "pod",
                "resource_name": "server-fc88f89f4-j2s5z",
                "resolved": False,
                "lookup_exhausted": True,
                "conclusive": True,
                "missing_data": ["namespace"],
                "reason": "Namespace not found for resource server-fc88f89f4-j2s5z via pods/events lookup",
            },
            ensure_ascii=False,
        )

        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "告警 RCA",
                    "steps": [
                        {
                            "objective": "反查命名空间",
                            "tools": ["resolve_k8s_target_from_alert"],
                        },
                        {
                            "objective": "诊断 Pod",
                            "tools": ["diagnose_kubernetes_pod_issues"],
                        },
                        {
                            "objective": "拉日志",
                            "tools": ["get_kubernetes_pod_logs"],
                        },
                    ],
                },
                failing_agent_calls={
                    1: {
                        "content": unresolved,
                        "status": "success",
                        "name": "resolve_k8s_target_from_alert",
                    }
                },
                agent_reply=("本步结果：resolve_k8s_target_from_alert 已收口。" "resolved=false，lookup_exhausted=true，无法确定 namespace。" "后续步骤应按对象不可见结束。"),
            )

        _assert_visible_tool_steps(
            captured["visible_tool_calls"],
            [
                ["resolve_k8s_target_from_alert"],
                [],
            ],
        )
        assert len(captured["planner_calls"]) == 1
        summary_prompt = "\n".join(str(getattr(message, "content", "") or "") for message in captured["ainvoke_messages"][-1])
        assert "必须以「# RCA 报告」" in summary_prompt
        assert "对象在当前集群不可见" in summary_prompt

    def test_permission_tool_error_aborts_without_replan(self):
        node = ToolsNodes()
        node.all_tools = [
            _tool("list_kubernetes_deployments"),
            _tool("analyze_deployment_configurations"),
        ]
        req = _request(user_message="检查部署配置")
        captured = {}

        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "检查部署配置",
                    "steps": [
                        {
                            "objective": "列出 Deployment",
                            "tools": ["list_kubernetes_deployments"],
                        },
                        {
                            "objective": "分析配置",
                            "tools": ["analyze_deployment_configurations"],
                        },
                    ],
                },
                failing_agent_calls={
                    1: {
                        "content": '{"error": "获取Deployment列表失败: (403)\\nReason: Forbidden"}',
                        "status": "success",
                        "name": "list_kubernetes_deployments",
                    }
                },
            )

        _assert_visible_tool_steps(
            captured["visible_tool_calls"],
            [
                ["list_kubernetes_deployments"],
                [],
            ],
        )
        assert len(captured["planner_calls"]) == 1

    def test_internal_tool_exception_aborts_without_replan(self):
        node = ToolsNodes()
        node.all_tools = [
            _tool("list_kubernetes_nodes"),
            _tool("diagnose_kubernetes_pod_issues"),
        ]
        req = _request(user_message="列出节点")
        captured = {}

        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "列出节点",
                    "steps": [
                        {"objective": "列出节点", "tools": ["list_kubernetes_nodes"]},
                        {
                            "objective": "诊断 Pod",
                            "tools": ["diagnose_kubernetes_pod_issues"],
                        },
                    ],
                },
                failing_agent_calls={
                    1: {
                        "content": "AttributeError: 'NoneType' object has no attribute 'items'",
                        "status": "error",
                        "name": "list_kubernetes_nodes",
                    }
                },
            )

        _assert_visible_tool_steps(
            captured["visible_tool_calls"],
            [
                ["list_kubernetes_nodes"],
                [],
            ],
        )
        assert len(captured["planner_calls"]) == 1

    def test_skill_auth_error_aborts_remaining_steps_without_replan(self):
        node = ToolsNodes()
        node.all_tools = []
        req = _request(user_message="查 AD 用户")
        captured = {}
        pkgs = [{"name": "ad-domain-ops", "package_id": "ad-domain-ops", "description": "AD"}]
        fake_backend = MagicMock()

        with (
            patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None),
            patch.object(ToolsNodes, "_resolve_skill_packages", return_value=pkgs),
            patch.object(ToolsNodes, "_build_skill_backend_and_sources", return_value=(fake_backend, ["/skills/"], None)),
        ):
            result = self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "查 AD 用户",
                    "steps": [
                        {"objective": "查用户", "tools": ["__use_skills__"]},
                        {"objective": "查组", "tools": ["__use_skills__"]},
                    ],
                },
                failing_agent_calls={
                    1: {
                        "content": ('{"ok":false,"error":"invalid credentials"}\n' "[OPSPILOT_SKILL_RESULT] 脚本失败。最多修正参数后重试 1 次。"),
                        "status": "success",
                        "name": "execute",
                    }
                },
                agent_reply="LDAP 凭据无效，请检查技能包连接配置后重试。",
            )

        _assert_visible_tool_steps(captured["visible_tool_calls"], [["execute"]])
        assert len(captured["planner_calls"]) == 1
        joined = "\n".join(str(getattr(message, "content", "") or "") for message in result["messages"])
        assert "invalid credentials" in joined or "凭据" in joined

    def test_wires_skills_and_approval_when_configured(self):
        node = ToolsNodes()
        node.all_tools = [_tool("shell")]
        req = _request(approval_config=SimpleNamespace(enabled=True, tools=["shell"]))
        captured = {}
        fake_backend = MagicMock()
        pkgs = [{"name": "kubernetes-specialist", "description": "K8s"}]
        with (
            patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None),
            patch.object(ToolsNodes, "_resolve_skill_packages", return_value=pkgs),
            patch.object(ToolsNodes, "_build_skill_backend_and_sources", return_value=(fake_backend, ["/skills/"], None)),
        ):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "按技能排查",
                    "steps": [{"objective": "读技能并执行", "tools": ["__use_skills__", "shell"]}],
                },
            )
        kwargs = captured["create_kwargs"]
        assert kwargs["backend"].default is fake_backend
        assert kwargs["skills"] == ["/skills/"]
        assert kwargs["interrupt_on"] == {"shell": True}

    def test_build_skill_backend_and_sources_called_only_once_per_run(self):
        """S2 回归测试:每次 deepagent 流只调一次 _build_skill_backend_and_sources。

        之前 node.py 的 deep_wrapper_node 把 setup 块 copy-paste 了两遍(2664-2682 一次,
        2684-2693 一次),导致 _build_skill_backend_and_sources 被双倍调,每次请求多 mkdtemp
        一个沙箱,第一个永远不清理。本测试锁住"setup 只跑一次",防止回退。

        改后版本里 _build_skill_backend_and_sources 应在规划需要技能运行时时恰好 1 次;
        回退到旧版本时会变 2 次,本测试 fail 并报具体计数。
        """
        node = ToolsNodes()
        # _skill_package_capabilities 是 ToolsNodes 实例属性,deep_wrapper_node 路径会读,
        # 手动设一个空集合(测试不依赖具体 capability,只关心调用次数)
        node._skill_package_capabilities = set()
        node.all_tools = [_tool("shell")]
        req = _request()
        captured = {}
        pkgs = [{"name": "kubernetes-specialist", "description": "K8s"}]

        fake_backend = MagicMock()
        call_counter = {"n": 0}

        def _counting_side_effect(*args, **kwargs):
            call_counter["n"] += 1
            return (fake_backend, ["/skills/"], None)

        with (
            patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None),
            patch.object(ToolsNodes, "_resolve_skill_packages", return_value=pkgs),
            patch.object(ToolsNodes, "_build_skill_backend_and_sources", side_effect=_counting_side_effect),
        ):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "按技能排查",
                    "steps": [{"objective": "读技能", "tools": ["__use_skills__"]}],
                },
            )

        assert call_counter["n"] == 1, (
            f"期望 deep_wrapper_node 整个 setup 期间 _build_skill_backend_and_sources " f"只调 1 次,实际 {call_counter['n']} 次。" f"S2 修复前为 2 次(setup 块被复制粘贴)。"
        )
        # 同时确认 kwargs 透传正确(防御 setup 块改坏后端到端数据流)
        kwargs = captured["create_kwargs"]
        assert kwargs["backend"].default is fake_backend
        assert kwargs["skills"] == ["/skills/"]

    def test_planned_execution_keeps_hitl_tools_always_on_until_summary(self):
        node = ToolsNodes()
        node.all_tools = [
            _tool("list_kubernetes_events"),
            _tool("request_user_choice"),
            _tool("restart_pod"),
        ]
        req = _request(user_message="检查事件")
        captured = {}

        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "检查事件",
                    "steps": [
                        {
                            "objective": "读取事件",
                            "tools": ["list_kubernetes_events"],
                        }
                    ],
                },
            )

        _assert_visible_tool_steps(
            captured["visible_tool_calls"],
            [
                ["list_kubernetes_events", "request_user_choice"],
                [],
            ],
        )

    def test_planned_execution_skips_summary_when_step_already_showed_table(self):
        node = ToolsNodes()
        node.all_tools = [_tool("execute")]
        req = _request(user_message="查询域控前10个用户")
        captured = {}
        table = "已成功查询\n\n| 序号 | sAMAccountName |\n| --- | --- |\n| 1 | Administrator |"

        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            result = self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "查用户",
                    "steps": [{"objective": "调用 AD 技能包", "tools": ["execute"]}],
                },
                agent_reply=table,
            )

        assert len(captured["ainvoke_messages"]) == 1
        assert len(result["messages"]) == 1
        assert result["messages"][0].content == table

    def test_planned_execution_skips_summary_when_earlier_step_already_showed_table(self):
        node = ToolsNodes()
        node.all_tools = [_tool("list_kubernetes_pods"), _tool("list_kubernetes_events")]
        req = _request(user_message="统计今天 pod 重启")
        captured = {}
        table = "| Pod | 重启次数 |\n" "| --- | --- |\n" "| calico-kube-controllers | 9 |"

        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            result = self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "统计重启",
                    "steps": [
                        {"objective": "取重启次数", "tools": ["list_kubernetes_pods"]},
                        {"objective": "取最后重启时间", "tools": ["list_kubernetes_events"]},
                    ],
                },
                agent_reply=table,
            )

        assert len(captured["ainvoke_messages"]) == 2
        ai_messages = [message for message in result["messages"] if getattr(message, "type", "") == "ai"]
        assert len(ai_messages) == 1
        assert table in str(ai_messages[0].content)
        assert captured["hide_during_ainvoke"] == [True, True]
        assert req.extra_config.get("opspilot_hide_planned_step_text") is False

    def test_planned_summary_stays_hidden_until_enforced_answer(self):
        """总结轮正文先藏起来。可见终稿改写完成后再作为唯一终稿放出。"""
        node = ToolsNodes()
        node.all_tools = [_tool("openapi_http")]
        req = _request(user_message="我们订单这边好像挂了，顾客说下不了单，你帮我看看是什么问题")
        captured = {}
        contradicted = (
            "顾客下不了单，是因为 web-1 连接超时。\n\n" "**这两条异常同时存在，但不是本次原因**\n\n" "- pay-callback：回调没有写回订单，不是这次下不了单的原因。\n" "- bj-web-server-01：磁盘使用率 96%，也不是这次的原因。"
        )
        record = json.dumps(
            wrap_success(
                {
                    "status": 200,
                    "body": {
                        "result": True,
                        "data": {
                            "items": [
                                {
                                    "title": "web-1 下单失败",
                                    "content": "web-1 下单失败，连接超时。",
                                    "resource_name": "web-1",
                                },
                                {
                                    "title": "pay-callback 支付没有返回",
                                    "content": "pay-callback 支付回包超时，回调没有写回订单。",
                                    "resource_name": "pay-callback",
                                },
                                {
                                    "title": "bj-web-server-01 磁盘空间不足",
                                    "content": "bj-web-server-01 磁盘 /data 空间不足。",
                                    "resource_name": "bj-web-server-01",
                                },
                            ]
                        },
                    },
                }
            ),
            ensure_ascii=False,
        )

        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            result = self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "查下不了单",
                    "steps": [
                        {"objective": "查告警", "tools": ["openapi_http"]},
                        {"objective": "查日志", "tools": ["openapi_http"]},
                    ],
                },
                agent_replies={1: "先看告警。", 2: "再看日志。", 3: contradicted},
                agent_step_tool_results={1: ("openapi_http", record), 2: ("openapi_http", record)},
            )

        assert captured["hide_during_ainvoke"] == [True, True, True]
        answer = [message for message in result["messages"] if getattr(message, "type", "") == "ai"][-1]
        text = str(answer.content)
        assert "pay-callback" in text
        assert "写回订单" in text
        assert "不是这次下不了单的原因" not in text
        assert "这两条异常同时存在，但" not in text
        assert req.extra_config.get("opspilot_planned_final_text") == text.strip()
        assert req.extra_config.get("opspilot_hide_planned_step_text") is False

    def test_planned_execution_keeps_last_table_when_step_tables_conflict(self):
        node = ToolsNodes()
        node.all_tools = [_tool("get_high_restart_kubernetes_pods"), _tool("get_resource_events_timeline")]
        req = _request(user_message="统计今天 pod 重启")
        captured = {}
        cumulative = "| Pod | 累计重启 |\n| --- | --- |\n| calico-kube-controllers | 9 |"
        today = "| Pod | 今天重启 |\n| --- | --- |\n| calico-kube-controllers | 0 |"

        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            result = self._run_wrapper(
                node,
                req,
                captured,
                plan_payload={
                    "goal": "统计今天重启",
                    "steps": [
                        {"objective": "取累计重启", "tools": ["get_high_restart_kubernetes_pods"]},
                        {"objective": "取今天事件", "tools": ["get_resource_events_timeline"]},
                    ],
                },
                agent_replies={1: cumulative, 2: today},
            )

        assert len(captured["ainvoke_messages"]) == 2
        ai_messages = [message for message in result["messages"] if getattr(message, "type", "") == "ai"]
        assert len(ai_messages) == 1
        assert "今天重启" in str(ai_messages[0].content)
        assert "累计重启" not in str(ai_messages[0].content)
        assert captured["hide_during_ainvoke"] == [True, True]
        assert "不要输出 Markdown 表" in str(captured["ainvoke_messages"][0][-1].content)
        assert "只保留一张表" in str(captured["ainvoke_messages"][1][-1].content)
        assert "事件概述" in str(captured["ainvoke_messages"][1][-1].content)

    def test_progressive_disabled_skips_planner_and_binds_all_tools(self, monkeypatch):
        monkeypatch.setenv("OPSPILOT_DEEPAGENT_PROGRESSIVE_TOOLS", "0")
        assert is_progressive_tools_enabled() is False

        node = ToolsNodes()
        node.all_tools = [_tool("shell"), _tool("k8s")]
        req = _request(user_message="随便问问")
        captured = {}

        with patch.object(ToolsNodes, "_build_knowledge_retrieve_tool", return_value=None):
            self._run_wrapper(node, req, captured, plan_payload={"goal": "x", "steps": []})

        assert "planner_calls" not in captured
        _assert_registered_tool_names(captured["create_kwargs"]["tools"], ["shell", "k8s"])
        middleware = captured["create_kwargs"].get("middleware") or []
        assert not any(isinstance(item, ToolVisibilityMiddleware) for item in middleware)
        assert len(captured["ainvoke_messages"]) == 1
        assert captured["ainvoke_messages"][0][0].content == "排查 pod 崩溃"


def test_planned_step_already_answered_detects_markdown_table():
    from langchain_core.messages import AIMessage, ToolMessage

    table = "已成功查询\n\n| 序号 | sAMAccountName |\n| --- | --- |\n| 1 | Administrator |"
    assert ToolsNodes._planned_step_already_answered([AIMessage(content=table)]) is True
    assert ToolsNodes._planned_step_already_answered([AIMessage(content="执行结果 1")]) is False
    assert ToolsNodes._planned_step_already_answered([ToolMessage(content=table, tool_call_id="t1")]) is False
    evidence = "日志获取完成。\n\n**关键证据确认：**\n- MLflow 返回 RESOURCE_DOES_NOT_EXIST。\n" "证据链已闭环，确认为模型依赖缺失导致的启动失败。"
    assert ToolsNodes._planned_step_already_answered([AIMessage(content=evidence)]) is False
    dump = (
        "## 事件描述\nPod 重启。\n\n## 涉及对象清单\n| Pod | Status | Reason | Restart Count |\n"
        "| --- | --- | --- | --- |\n| a | Running | OOMKilled | 5 |\n\n## 链路分析\n步骤 1：OOM。\n\n## 调查结论\n堆内存不足。"
    )
    assert ToolsNodes._looks_like_step_investigation_dump(dump) is True
    assert ToolsNodes._planned_step_already_answered([AIMessage(content=dump)]) is False
    partial = (
        "## 事件概述\n探针失败。\n\n## 异常对象清单\n| 对象 | 状态/现象 | 重启次数 | 关键事件 | 是否已定位 |\n"
        "| --- | --- | --- | --- | --- |\n| pod/a | Ready=false | 1 | connection refused | 是 |\n\n## 根因分析\n模型缺失。"
    )
    assert ToolsNodes._looks_like_complete_rca_report(partial) is False
    assert ToolsNodes._planned_step_already_answered([AIMessage(content=partial)]) is False
    untitled = (
        "## 事件概述\n探针失败。\n\n## 异常对象清单\n| 对象 | 状态/现象 | 重启次数 | 关键事件 | 是否已定位 |\n"
        "| --- | --- | --- | --- | --- |\n| pod/a | Ready=false | 1 | connection refused | 是 |\n\n"
        "## 根因分析\n模型缺失。\n\n## 修复建议\n核对模型 URI。\n\n## 待确认项\n无。"
    )
    assert ToolsNodes._looks_like_complete_rca_report(untitled) is False
    assert ToolsNodes._planned_step_already_answered([AIMessage(content=untitled)]) is False
    report = (
        "# RCA 报告\n\n## 事件概述\n探针失败。\n\n## 异常对象清单\n| 对象 | 状态/现象 | 重启次数 | 关键事件 | 是否已定位 |\n"
        "| --- | --- | --- | --- | --- |\n| pod/a | Ready=false | 1 | connection refused | 是 |\n\n"
        "## 根因分析\n模型缺失。\n\n## 修复建议\n核对模型 URI。\n\n## 待确认项\n无。"
    )
    assert ToolsNodes._looks_like_complete_rca_report(report) is True
    assert ToolsNodes._looks_like_evidence_note(report) is False
    assert ToolsNodes._planned_step_already_answered([AIMessage(content=report)]) is True
    restart = (
        "## 时间基准\n现在 2026-09-04。\n\n## 对象与结论\nCrashLoop 仍在发生。\n\n"
        "## 证据\nlast_state exit=1；previous_tail 含 bind() failed。\n\n"
        "## 原因\nNginx 无法绑定 80 端口，置信度高。\n\n## 建议与待确认\n检查 hostPort/权限。"
    )
    assert ToolsNodes._looks_like_complete_restart_reason_report(restart) is True
    assert ToolsNodes._looks_like_complete_rca_report(restart) is False
    assert ToolsNodes._planned_step_already_answered([AIMessage(content=restart)]) is True


def test_should_skip_planned_summary_for_multi_step_table():
    from langchain_core.messages import AIMessage

    table = "| Pod | 重启次数 |\n| --- | --- |\n| a | 1 |"
    later = "以上名单累计重启均发生在 24 小时前，今天 0 次。"
    messages = [AIMessage(content=table), AIMessage(content=later)]
    assert ToolsNodes._planned_output_has_markdown_table(messages) is True
    assert ToolsNodes._should_skip_planned_summary(messages, completed_step_count=3) is True
    stubs = [AIMessage(content="执行结果 1"), AIMessage(content="执行结果 2")]
    assert ToolsNodes._should_skip_planned_summary(stubs, completed_step_count=2) is False
    prose = [AIMessage(content="已拿到事件时间，今天没有新的重启。")]
    assert ToolsNodes._should_skip_planned_summary(prose, completed_step_count=2) is False
    assert ToolsNodes._should_skip_planned_summary(prose, completed_step_count=1) is True
    evidence = [AIMessage(content=("日志获取完成。\n\n**关键证据确认：**\n" "- 应用启动失败，端口 3000 未监听。\n" "证据链已闭环，确认为模型依赖缺失导致的启动失败。"))]
    assert ToolsNodes._should_skip_planned_summary(evidence, completed_step_count=1) is False
    assert ToolsNodes._should_skip_planned_summary(evidence, completed_step_count=3) is False
    dump = [AIMessage(content=("## 事件描述\nPod 重启。\n\n## 涉及对象清单\n| Pod | Reason |\n| --- | --- |\n" "| a | OOMKilled |\n\n## 调查结论\n堆内存不足。"))]
    assert ToolsNodes._should_skip_planned_summary(dump, completed_step_count=1) is False
    assert ToolsNodes._should_skip_planned_summary(dump, completed_step_count=3) is False
    restart = [AIMessage(content=("## 时间基准\n现在 2026-09-04。\n\n## 对象与结论\nCrashLoop。\n\n" "## 证据\nprevious_tail bind failed。\n\n## 原因\n端口占用。"))]
    assert ToolsNodes._should_skip_planned_summary(restart, completed_step_count=1) is True
    assert ToolsNodes._should_skip_planned_summary(restart, completed_step_count=2) is True
    rca_prompt_mode = "alert_rca"
    assert ToolsNodes._should_skip_planned_summary(prose, completed_step_count=1, report_mode=rca_prompt_mode) is False
    assert ToolsNodes._should_skip_planned_summary(dump, completed_step_count=1, report_mode=rca_prompt_mode) is False
    complete_rca = [
        AIMessage(
            content=(
                "# RCA 报告\n\n## 事件概述\n对象不可见。\n\n## 异常对象清单\n| 对象 | 状态/现象 | 重启次数 | 关键事件 | 是否已定位 |\n"
                "| --- | --- | --- | --- | --- |\n| pod/a | 当前集群无匹配 | 未知 | lookup_exhausted | 否 |\n\n"
                "## 根因分析\n无法定位 namespace。\n\n## 修复建议\n核对集群。\n\n## 待确认项\n对象是否已删除。"
            )
        )
    ]
    assert ToolsNodes._should_skip_planned_summary(complete_rca, completed_step_count=1, report_mode=rca_prompt_mode) is True
    assert ToolsNodes._should_skip_planned_summary(prose, completed_step_count=1, require_formatted_report=True) is False


def test_should_not_skip_planned_summary_for_transitional_last_step():
    """最后一步写成「接下来将…」过渡句时，即使前面有表也不跳过总结轮。"""
    from langchain_core.messages import AIMessage

    transitional = "工单 ALERT-2023-0824-001：nginx 返回 403。\n\n" "| 工单 | 现象 |\n| --- | --- |\n| ALERT-001 | 403 |\n\n" "已获取该工单中的集群信息。接下来将进行排查这些业务组件告警详情。"
    assert ToolsNodes._looks_like_transitional_step_answer(transitional) is True
    assert ToolsNodes._planned_step_already_answered([AIMessage(content=transitional)]) is False
    assert ToolsNodes._should_skip_planned_summary([AIMessage(content=transitional)], completed_step_count=4) is False

    earlier_table = "| Pod | 状态 |\n| --- | --- |\n| nginx | Ready |"
    later_transition = "已拿到节点列表。接下来我们将验证这些业务组件的告警详情。"
    messages = [AIMessage(content=earlier_table), AIMessage(content=later_transition)]
    assert ToolsNodes._planned_output_has_markdown_table(messages) is True
    assert ToolsNodes._looks_like_transitional_step_answer(later_transition) is True
    assert ToolsNodes._should_skip_planned_summary(messages, completed_step_count=4) is False

    finished = "根因是上游 upstream 超时导致 502，建议扩容并检查健康检查配置。"
    assert ToolsNodes._looks_like_transitional_step_answer(finished) is False
    assert ToolsNodes._should_skip_planned_summary([AIMessage(content=finished)], completed_step_count=1) is True


def test_should_not_skip_planned_summary_when_returned_records_exist():
    """最后一步已经写出表格时，只要本轮返回了记录，仍要进入带记录清单的总结轮。"""
    from langchain_core.messages import AIMessage, ToolMessage

    from apps.opspilot.metis.llm.tools.rpc_identity import wrap_success

    table = "| 主机 | 错误 |\n| --- | --- |\n| web-1 | 超时 |\n\n下单失败是因为连接超时。"
    record = ToolMessage(
        content=json.dumps(
            wrap_success(
                {
                    "status": 200,
                    "body": {
                        "result": True,
                        "data": {
                            "alert_id": "A-1",
                            "title": "web-1 下单失败",
                            "content": "10.10.41.11 下单失败，连接超时。",
                            "resource_name": "web-1",
                        },
                    },
                }
            ),
            ensure_ascii=False,
        ),
        tool_call_id="A-1",
        name="openapi_http",
    )
    catalog = ToolMessage(
        content=json.dumps(
            wrap_success(
                {
                    "status": 200,
                    "body": {
                        "result": True,
                        "data": {"endpoints": [{"method": "GET", "path": "alerts/list", "summary": "告警列表"}]},
                    },
                }
            ),
            ensure_ascii=False,
        ),
        tool_call_id="catalog",
        name="openapi_http",
    )
    messages = [catalog, record, AIMessage(content=table)]
    assert ToolsNodes._planned_output_has_markdown_table(messages) is True
    assert ToolsNodes._should_skip_planned_summary(messages, completed_step_count=4) is False
    assert ToolsNodes._should_skip_planned_summary([catalog, AIMessage(content=table)], completed_step_count=4) is True
    assert ToolsNodes._should_skip_planned_summary([AIMessage(content=table)], completed_step_count=4) is True


def test_visible_answer_follows_evidence_brief_labels():
    brief = "\n".join(
        [
            "本轮返回记录。同一对象的记录放在一起。标为相关的对象写进用户所问的故障。标为无关的对象单独列出，并写明它不是该故障的原因。",
            "- 相关 web-1",
            "  resource_name=web-1 content=10.10.41.11 下单失败，连接 MySQL 10.8.3.21 超时。",
            "- 相关 pay-callback",
            "  resource_name=pay-callback content=10.10.41.88 支付回包超时，回调没有写回订单。",
            "- 无关 bj-web-server-01",
            "  resource_name=bj-web-server-01 content=172.16.196.222 磁盘 /data 空间不足，当前使用率 96%。",
        ]
    )
    contradicted = (
        "顾客下不了单，是因为 web-1（10.10.41.11）连接 MySQL 10.8.3.21 超时。\n\n"
        "**另外两处异常，不是这次下不了单的原因，但要单独跟进**\n\n"
        "- pay-callback（10.10.41.88）：告警为支付回包超时，回调没有写回订单。"
        "证据里并未写到下单失败，所以不能算作本次原因。\n"
        "- bj-web-server-01（172.16.196.222）：磁盘 /data 使用率 96%。因此不是本次故障原因。"
    )
    fixed = ToolsNodes._enforce_evidence_brief_answer(contradicted, brief)
    assert "web-1" in fixed
    assert "10.8.3.21" in fixed
    assert "pay-callback" in fixed
    assert "写回订单" in fixed
    assert "不能算作本次原因" not in fixed
    assert "不是这次下不了单的原因" not in fixed
    assert "bj-web-server-01" in fixed
    assert "不是本次故障原因" in fixed

    aligned = (
        "顾客下不了单，是因为 web-1（10.10.41.11）连接 MySQL 10.8.3.21 超时。\n\n"
        "pay-callback（10.10.41.88）的告警写到回调没有写回订单，这些记录留在这条故障里。\n\n"
        "bj-web-server-01（172.16.196.222）磁盘 /data 使用率 96%，不是该故障的原因。"
    )
    assert ToolsNodes._enforce_evidence_brief_answer(aligned, brief) == aligned
    assert ToolsNodes._enforce_evidence_brief_answer(contradicted, "") == contradicted

    headed = (
        "顾客下不了单，是因为 web-1（10.10.41.11）连接 MySQL 10.8.3.21 超时。\n\n"
        "## 同时存在、但不是这次故障原因的异常\n\n"
        "- pay-callback（10.10.41.88）：回调没有写回订单，但不能解释这次故障。\n"
        "- bj-web-server-01（172.16.196.222）：磁盘 /data 使用率 96%，与这次故障没有因果关系。"
    )
    headed_fixed = ToolsNodes._enforce_evidence_brief_answer(headed, brief)
    assert "pay-callback" in headed_fixed
    assert "写回订单" in headed_fixed
    assert "不能解释这次故障" not in headed_fixed
    assert "不是这次故障原因" not in headed_fixed
    assert "没有因果关系" in headed_fixed

    bold = (
        "顾客下不了单，是因为 web-1（10.10.41.11）连接 MySQL 10.8.3.21 超时。\n\n"
        "**这两条异常同时存在，但不是本次原因**\n\n"
        "- pay-callback（10.10.41.88）：回调没有写回订单，日志里没有写下单失败，不是这次下不了单的原因。\n"
        "- bj-web-server-01（172.16.196.222）：磁盘 /data 使用率 96%，也不是这次的原因。"
    )
    bold_fixed = ToolsNodes._enforce_evidence_brief_answer(bold, brief)
    assert "pay-callback" in bold_fixed
    assert "写回订单" in bold_fixed
    assert "不是这次下不了单的原因" not in bold_fixed
    assert "这两条异常同时存在，但" not in bold_fixed
    assert "本轮返回的其他记录" in bold_fixed
    assert "也不是这次的原因" in bold_fixed

    trailed = bold + "\n\n**建议的处置方向**：先核对 web-1 到数据库的连接，再处理仍未认领的告警。"
    trailed_fixed = ToolsNodes._enforce_evidence_brief_answer(trailed, brief)
    assert "先核对 web-1 到数据库的连接" in trailed_fixed
    assert "不是这次下不了单的原因" not in trailed_fixed


def test_unapplied_dashboard_reply_replaces_a_false_success():
    import json

    from langchain_core.messages import AIMessage, ToolMessage

    from apps.opspilot.metis.llm.chain.node import ToolsNodes

    rejected = json.dumps(
        {"success": False, "error": "方案未写入画布。编号对不上。", "data": {"ok": False, "reason": "canvas_target"}},
        ensure_ascii=False,
    )
    applied = json.dumps(
        {"success": True, "data": {"ok": True, "pageAction": {"name": "dashboard_config_apply", "value": {}}}},
        ensure_ascii=False,
    )
    claim = "分组方案已提交到画布，仅新增了两个分组归属。"
    missed = [
        ToolMessage(content=rejected, tool_call_id="1", name="prepare_dashboard_proposal"),
        AIMessage(content=claim),
    ]
    visible = ToolsNodes._select_visible_planned_messages(missed, summary_ran=False)
    answer = [item for item in visible if getattr(item, "type", "") == "ai"][-1]
    assert "没有写入画布" in str(answer.content)
    assert "已提交" not in str(answer.content)
    summary = ToolsNodes._summarize_planned_step_messages(missed)
    assert "没有写入画布" in summary
    assert "已提交" not in summary

    honest = [
        ToolMessage(content=rejected, tool_call_id="1", name="prepare_dashboard_proposal"),
        AIMessage(content="方案没有写入画布，分组字段不完整。"),
    ]
    kept = ToolsNodes._select_visible_planned_messages(honest, summary_ran=False)
    assert "分组字段不完整" in str([item for item in kept if getattr(item, "type", "") == "ai"][-1].content)

    later = [
        ToolMessage(content=rejected, tool_call_id="1", name="prepare_dashboard_proposal"),
        ToolMessage(content=applied, tool_call_id="2", name="prepare_dashboard_proposal"),
        AIMessage(content=claim),
    ]
    kept_claim = ToolsNodes._select_visible_planned_messages(later, summary_ran=False)
    assert "已提交" in str([item for item in kept_claim if getattr(item, "type", "") == "ai"][-1].content)


def test_select_visible_planned_messages_keeps_last_table_not_cumulative():
    from langchain_core.messages import AIMessage, ToolMessage

    cumulative = "| Pod | 累计重启 |\n| --- | --- |\n| calico | 9 |"
    today = "| Pod | 今天重启 |\n| --- | --- |\n| calico | 0 |"
    messages = [
        AIMessage(content="", tool_calls=[{"id": "1", "name": "get_high_restart_kubernetes_pods", "args": {}}]),
        ToolMessage(content="[{}]", tool_call_id="1"),
        AIMessage(content=cumulative),
        AIMessage(content="", tool_calls=[{"id": "2", "name": "get_resource_events_timeline", "args": {}}]),
        ToolMessage(content="[]", tool_call_id="2"),
        AIMessage(content=today),
    ]
    visible = ToolsNodes._select_visible_planned_messages(messages, summary_ran=False)
    ai = [item for item in visible if getattr(item, "type", "") == "ai" and not getattr(item, "tool_calls", None)]
    assert len(ai) == 1
    assert "今天重启" in str(ai[0].content)
    assert "累计重启" not in str(ai[0].content)
    assert sum(1 for item in visible if getattr(item, "type", "") == "tool") == 2


def test_select_visible_planned_messages_keeps_last_prose_over_earlier_table():
    from langchain_core.messages import AIMessage, ToolMessage

    cumulative = "| Pod | 累计重启 |\n| --- | --- |\n| calico | 9 |"
    later = "以上名单累计重启均发生在 24 小时前，今天 0 次。"
    messages = [
        AIMessage(content="", tool_calls=[{"id": "1", "name": "get_high_restart_kubernetes_pods", "args": {}}]),
        ToolMessage(content="[{}]", tool_call_id="1"),
        AIMessage(content=cumulative),
        AIMessage(content="", tool_calls=[{"id": "2", "name": "get_resource_events_timeline", "args": {}}]),
        ToolMessage(content="[]", tool_call_id="2"),
        AIMessage(content=later),
    ]
    visible = ToolsNodes._select_visible_planned_messages(messages, summary_ran=False)
    ai = [item for item in visible if getattr(item, "type", "") == "ai" and not getattr(item, "tool_calls", None)]
    assert len(ai) == 1
    assert str(ai[0].content) == later
    assert "| Pod |" not in str(ai[0].content)
    assert sum(1 for item in visible if getattr(item, "type", "") == "tool") == 2


def test_select_visible_planned_messages_prefers_complete_rca():
    from langchain_core.messages import AIMessage, ToolMessage

    dump = "## 事件描述\nPod 重启。\n\n| Pod | Reason |\n| --- | --- |\n| a | OOMKilled |\n\n## 调查结论\nOOM。"
    rca = (
        "# RCA 报告\n\n## 事件概述\nOOM 导致重启。\n\n## 异常对象清单\n| 对象 | 状态/现象 | 重启次数 | 关键事件 | 是否已定位 |\n"
        "| --- | --- | --- | --- | --- |\n| pod/a | OOMKilled | 5 | Java heap space | 是 |\n\n"
        "## 根因分析\nJVM 堆不足。\n\n## 修复建议\n提高堆上限。\n\n## 待确认项\n无。"
    )
    messages = [
        ToolMessage(content="{}", tool_call_id="1"),
        AIMessage(content=dump),
        AIMessage(content=rca),
    ]
    visible = ToolsNodes._select_visible_planned_messages(messages, summary_ran=False)
    ai = [item for item in visible if getattr(item, "type", "") == "ai" and not getattr(item, "tool_calls", None)]
    assert len(ai) == 1
    assert "事件概述" in str(ai[0].content)
    assert "# RCA 报告" in str(ai[0].content)
    assert "调查结论" not in str(ai[0].content)


def test_summarize_planned_step_keeps_tool_result_not_investigation_dump():
    from langchain_core.messages import AIMessage, ToolMessage

    dump = "## 事件描述\n重启。\n\n## 调查结论\nOOM。"
    messages = [
        AIMessage(content="", tool_calls=[{"id": "1", "name": "diagnose_kubernetes_pod", "args": {}}]),
        ToolMessage(content='{"last_state":"OOMKilled","exit_code":137}', tool_call_id="1", name="diagnose_kubernetes_pod"),
        AIMessage(content=dump),
    ]
    summary = ToolsNodes._summarize_planned_step_messages(messages)
    assert "OOMKilled" in summary
    assert "事件描述" not in summary
    assert "调查结论" not in summary


def test_summarize_planned_step_for_limit_continue_keeps_carry_over():
    import json

    from langchain_core.messages import AIMessage, ToolMessage

    from apps.opspilot.metis.llm.middleware.planned_execution_limits import build_limit_exceeded_message

    instances = json.dumps(
        {
            "success": True,
            "data": [
                {
                    "instance_id": "3f0e6d2a-1c2b-4a5d-9e8f-7a6b5c4d3e2f",
                    "name": "bj-web-server-01",
                }
            ],
        },
        ensure_ascii=False,
    )
    messages = [
        AIMessage(content="", tool_calls=[{"id": "1", "name": "monitor_list_object_instances", "args": {}}]),
        ToolMessage(content=instances, tool_call_id="1", name="monitor_list_object_instances"),
        AIMessage(content="已获取 1 个主机实例。"),
        AIMessage(content=build_limit_exceeded_message("model_calls", used=10, limit=10)),
    ]
    summary = ToolsNodes._summarize_planned_step_for_limit_continue(messages)
    assert "3f0e6d2a-1c2b-4a5d-9e8f-7a6b5c4d3e2f" in summary
    assert "[OPSPILOT_LIMIT:" not in summary
    assert "暂时停止" not in summary


def test_summarize_planned_step_for_limit_continue_stitches_carry_over_on_tool_bits_path():
    """无结论文案且工具原文超过 400 字时，tool_bits 路径也必须带上结构化 carry-over。"""
    import json

    from langchain_core.messages import AIMessage, ToolMessage

    from apps.opspilot.metis.llm.chain.deepagent_assembly import _CARRY_OVER_MARKER
    from apps.opspilot.metis.llm.middleware.planned_execution_limits import build_limit_exceeded_message

    instance_id = "9a8b7c6d-5e4f-3a2b-1c0d-ef9876543210"
    padding = "x" * 500
    instances = json.dumps(
        {
            "success": True,
            "padding": padding,
            "data": [{"instance_id": instance_id, "name": "host-far"}],
        },
        ensure_ascii=False,
    )
    assert instance_id not in instances[:400]
    messages = [
        AIMessage(content="", tool_calls=[{"id": "1", "name": "monitor_list_object_instances", "args": {}}]),
        ToolMessage(content=instances, tool_call_id="1", name="monitor_list_object_instances"),
        AIMessage(content=build_limit_exceeded_message("model_calls", used=10, limit=10)),
    ]
    summary = ToolsNodes._summarize_planned_step_for_limit_continue(messages)
    assert _CARRY_OVER_MARKER in summary
    assert f"instance_id={instance_id}" in summary
    assert "[OPSPILOT_LIMIT:" not in summary


def test_summarize_planned_step_carries_row_fields_not_only_counts():
    """写文件的下一步只有摘要。列表结果按原字段留下短标量，长正文不进摘要。"""
    import json

    from langchain_core.messages import AIMessage, ToolMessage

    def summary_for(tool_name, payload, prose):
        messages = [
            AIMessage(content="", tool_calls=[{"id": "1", "name": tool_name, "args": {}}]),
            ToolMessage(content=json.dumps(payload, ensure_ascii=False), tool_call_id="1", name=tool_name),
            AIMessage(content=prose),
        ]
        return ToolsNodes._summarize_planned_step_messages(messages)

    logs = summary_for(
        "logs_search",
        {"success": True, "data": {"items": [{"message": "连接超时", "host": "web-01", "level": "error", "body": "正文" * 800}]}},
        "日志共 5 条。",
    )
    assert "message=连接超时" in logs
    assert "host=web-01" in logs
    assert "level=error" in logs
    assert "正文" * 100 not in logs

    alerts = summary_for(
        "alerts_list_alerts",
        {
            "success": True,
            "data": {
                "count": 5,
                "items": [
                    {
                        "alert_id": "SEED-AC-01",
                        "title": "CPU过高",
                        "content": "正文" * 800,
                        "resource_name": "web-01",
                        "created_at": "2026-11-18 10:00:00",
                        "owners": ["张三"],
                    }
                ],
            },
        },
        "活动告警共 5 条。",
    )
    assert "alert_id=SEED-AC-01" in alerts
    assert "resource_name=web-01" in alerts
    assert "created_at=2026-11-18 10:00:00" in alerts
    assert "owners=张三" in alerts
    assert "正文" * 100 not in alerts
    assert "rows_truncated=true" in alerts
    assert "shown=1" in alerts
    assert "total=5" in alerts

    long_title = "标" * 80 + "尾"
    titled = summary_for(
        "alerts_list_alerts",
        {
            "success": True,
            "data": {
                "count": 1,
                "items": [{"title": long_title, "owners": [{"name": "张三"}]}],
            },
        },
        "活动告警共 1 条。",
    )
    assert "title=" + ("标" * 80) in titled
    assert "title=" + long_title not in titled
    assert "owners=张三" in titled
    assert "rows_truncated" not in titled

    page = [{"alert_id": f"A-{index}", "title": "cpu"} for index in range(20)]
    truncated = summary_for(
        "alerts_list_alerts",
        {"success": True, "data": {"count": 100, "items": page}},
        "活动告警共 100 条。",
    )
    assert "rows_truncated=true" in truncated
    assert "shown=20" in truncated
    assert "total=100" in truncated
    assert "total=20" not in truncated

    nested = summary_for(
        "openapi_http",
        {
            "success": True,
            "data": {
                "status": 200,
                "body": {
                    "result": True,
                    "data": {
                        "count": 51,
                        "page": 1,
                        "page_size": 20,
                        "items": [
                            {"alert_id": "A-1", "title": "disk full", "resource_name": "disk-1"},
                            {"alert_id": "A-2", "title": "order failed", "resource_name": "web-1"},
                        ],
                    },
                },
            },
        },
        "先看了第一条。",
    )
    assert "title=order failed" in nested
    assert "resource_name=web-1" in nested
    assert "rows_truncated=true" in nested
    assert "total=51" in nested

    from apps.opspilot.metis.llm.tools.rpc_identity import wrap_success

    log_items = [
        {
            "message": f"checkout failed on web-{index}",
            "fields": {"level": "ERROR", "app": "checkout-web", "host": f"web-{index}"},
            "truncated": False,
            "time": "2026-12-21T10:00:00Z",
        }
        for index in range(25)
    ]
    logs = summary_for(
        "openapi_http",
        wrap_success(
            {
                "status": 200,
                "body": {"result": True, "data": {"limit": 25, "items": log_items}},
            }
        ),
        "先看了日志分组。",
    )
    assert "host=web-0" in logs
    assert "host=web-24" in logs
    assert "truncated=true" in logs
    assert "limit=25" in logs

    metrics = summary_for(
        "openapi_http",
        {
            "success": True,
            "data": {
                "status": 200,
                "body": {
                    "result": True,
                    "data": {
                        "metric_id": 5176,
                        "instance_id": "web-1",
                        "series": [
                            {
                                "labels": {"instance_id": "web-1", "path": "/data"},
                                "points": [{"timestamp": 1, "value": "61"}, {"timestamp": 2, "value": "63"}],
                            }
                        ],
                    },
                },
            },
        },
        "查了区间。",
    )
    assert "instance_id=web-1" in metrics
    assert "metric_id=5176" in metrics
    assert "path=/data" in metrics
    assert "value=63" in metrics


def test_step_summary_keeps_last_non_null_series_value():
    """区间末点为空时，摘要仍要留下最后一个有效值，不能只剩定位字段。"""
    from langchain_core.messages import AIMessage, ToolMessage

    summary = ToolsNodes._summarize_planned_step_messages(
        [
            AIMessage(content="", tool_calls=[{"id": "1", "name": "openapi_http", "args": {}}]),
            ToolMessage(
                content=json.dumps(
                    {
                        "success": True,
                        "data": {
                            "status": 200,
                            "body": {
                                "result": True,
                                "data": {
                                    "metric_id": 206,
                                    "instance_id": "web-1",
                                    "series": [
                                        {
                                            "labels": {"instance_id": "web-1", "path": "/data"},
                                            "points": [
                                                {"timestamp": 1, "value": "62"},
                                                {"timestamp": 2, "value": "59"},
                                                {"timestamp": 3, "value": None},
                                            ],
                                        }
                                    ],
                                },
                            },
                        },
                    },
                    ensure_ascii=False,
                ),
                tool_call_id="1",
                name="openapi_http",
            ),
            AIMessage(content="查了磁盘区间。"),
        ]
    )

    assert "metric_id=206" in summary
    assert "instance_id=web-1" in summary
    assert "path=/data" in summary
    assert "value=59" in summary


def test_step_summary_keeps_later_values_when_carry_over_exceeds_budget():
    """目录行先把额度占满时，后面查到的指标值和截断标记仍要留给下一步。"""
    import json

    from langchain_core.messages import AIMessage, ToolMessage

    from apps.opspilot.metis.llm.chain.deepagent_assembly import compact_completed_step_line
    from apps.opspilot.metis.llm.tools.rpc_identity import wrap_success

    catalog = wrap_success(
        {
            "status": 200,
            "body": {
                "result": True,
                "data": {
                    "count": 400,
                    "page": 1,
                    "page_size": 400,
                    "items": [
                        {
                            "id": index,
                            "name": f"object-{index}",
                            "description": "目录说明文字" * 12,
                        }
                        for index in range(400)
                    ],
                },
            },
        }
    )
    series = wrap_success(
        {
            "status": 200,
            "body": {
                "result": True,
                "data": {
                    "metric_id": 5176,
                    "instance_id": "web-1",
                    "series": [
                        {
                            "labels": {"instance_id": "web-1", "path": "/data"},
                            "points": [{"timestamp": 2, "value": "63"}],
                        }
                    ],
                },
            },
        }
    )
    logs = wrap_success(
        {
            "status": 200,
            "body": {
                "result": True,
                "data": {
                    "limit": 2,
                    "items": [
                        {"message": "checkout failed", "fields": {"host": "web-1"}},
                        {"message": "checkout failed again", "fields": {"host": "pay-callback"}},
                    ],
                },
            },
        }
    )
    messages = [
        AIMessage(content="", tool_calls=[{"id": "1", "name": "openapi_http", "args": {}}]),
        ToolMessage(content=json.dumps(catalog, ensure_ascii=False), tool_call_id="1", name="openapi_http"),
        AIMessage(content="", tool_calls=[{"id": "2", "name": "openapi_http", "args": {}}]),
        ToolMessage(content=json.dumps(series, ensure_ascii=False), tool_call_id="2", name="openapi_http"),
        AIMessage(content="", tool_calls=[{"id": "3", "name": "openapi_http", "args": {}}]),
        ToolMessage(content=json.dumps(logs, ensure_ascii=False), tool_call_id="3", name="openapi_http"),
        AIMessage(content="本步已查询。"),
    ]

    summary = ToolsNodes._summarize_planned_step_messages(messages)
    published = compact_completed_step_line("查监控", summary)

    assert "value=63" in summary
    assert "instance_id=web-1" in summary
    assert "returned=2 limit=2 truncated=true" in summary
    assert "结构化结果已截断" in summary
    assert "value=63" in published
    assert "returned=2 limit=2 truncated=true" in published


def test_summarize_planned_step_carries_instance_id_into_next_step():
    """查全部主机时第 3 步要用第 2 步查到的 instance_id，摘要只留正文会把它丢掉。"""
    import json

    from langchain_core.messages import AIMessage, ToolMessage

    instances = json.dumps(
        {
            "success": True,
            "data": [
                {
                    "id": "3f0e6d2a-1c2b-4a5d-9e8f-7a6b5c4d3e2f",
                    "name": "bj-web-server-01",
                    "ip": "172.16.196.222",
                    "instance_id": "3f0e6d2a-1c2b-4a5d-9e8f-7a6b5c4d3e2f",
                }
            ],
        },
        ensure_ascii=False,
    )
    messages = [
        AIMessage(content="", tool_calls=[{"id": "1", "name": "monitor_list_object_instances", "args": {}}]),
        ToolMessage(content=instances, tool_call_id="1", name="monitor_list_object_instances"),
        AIMessage(content="已获取 1 个主机实例。"),
    ]

    summary = ToolsNodes._summarize_planned_step_messages(messages)

    assert "已获取 1 个主机实例。" in summary
    assert "3f0e6d2a-1c2b-4a5d-9e8f-7a6b5c4d3e2f" in summary
    assert "instance_id=" in summary


def test_published_step_result_keeps_instance_ids_beyond_prose_cap():
    """下一步不能只看前 400 字，否则全部实例会被裁成几条。"""
    import json

    from langchain_core.messages import AIMessage, ToolMessage

    from apps.opspilot.metis.llm.chain.deepagent_assembly import compact_completed_step_line

    rows = [{"id": f"1_10.10.60.{index}", "name": f"host-{index}", "instance_id": f"1_10.10.60.{index}"} for index in range(11, 41)]
    messages = [
        AIMessage(content="", tool_calls=[{"id": "1", "name": "monitor_list_object_instances", "args": {}}]),
        ToolMessage(content=json.dumps({"success": True, "data": rows}, ensure_ascii=False), tool_call_id="1", name="monitor_list_object_instances"),
        AIMessage(content="已获取全部主机。" + ("过程说明。" * 80)),
    ]
    published = compact_completed_step_line("列出实例", ToolsNodes._summarize_planned_step_messages(messages))
    assert "1_10.10.60.11" in published
    assert "1_10.10.60.40" in published
    assert published.find("1_10.10.60.40") > 400


def test_summarize_planned_step_carries_monitor_metric_name():
    import json

    from langchain_core.messages import AIMessage, ToolMessage

    metrics = json.dumps(
        {"success": True, "data": [{"name": "disk.used_percent", "display_name": "磁盘使用率", "unit": "%"}]},
        ensure_ascii=False,
    )
    messages = [
        AIMessage(content="", tool_calls=[{"id": "1", "name": "monitor_list_object_metrics", "args": {}}]),
        ToolMessage(content=metrics, tool_call_id="1", name="monitor_list_object_metrics"),
        AIMessage(content="已列出指标。"),
    ]

    summary = ToolsNodes._summarize_planned_step_messages(messages)

    assert "metric=disk.used_percent" in summary


def test_summarize_planned_step_does_not_treat_instance_name_as_metric():
    """列实例结果里的 name 是主机名，不能被当成指标名带进下一步。"""
    import json

    from langchain_core.messages import AIMessage, ToolMessage

    instances = json.dumps(
        {"success": True, "data": [{"id": "abc-123", "name": "bj-web-server-01", "ip": "172.16.196.222"}]},
        ensure_ascii=False,
    )
    messages = [
        AIMessage(content="", tool_calls=[{"id": "1", "name": "monitor_list_object_instances", "args": {}}]),
        ToolMessage(content=instances, tool_call_id="1", name="monitor_list_object_instances"),
        AIMessage(content="已获取 1 个主机实例。"),
    ]

    summary = ToolsNodes._summarize_planned_step_messages(messages)

    assert "instance_id=abc-123" in summary
    assert "metric=" not in summary


def test_summarize_planned_step_skips_failed_tool_result_facts():
    """失败结果里的 id 不能作为已取得的证据传给后续步骤。"""
    import json

    from langchain_core.messages import AIMessage, ToolMessage

    failed = json.dumps({"success": False, "error": "instance_ids 不能为空"}, ensure_ascii=False)
    messages = [
        AIMessage(content="", tool_calls=[{"id": "1", "name": "monitor_list_object_instances", "args": {}}]),
        ToolMessage(content=failed, tool_call_id="1", name="monitor_list_object_instances", status="error"),
        AIMessage(content="查询失败。"),
    ]

    summary = ToolsNodes._summarize_planned_step_messages(messages)

    assert "instance_id=" not in summary
    assert "结构化结果" not in summary


def test_summarize_planned_step_keeps_final_report_and_ids():
    """本步已写出终稿时，正文照旧保留，同时仍带上结构化字段。"""
    import json

    from langchain_core.messages import AIMessage, ToolMessage

    instances = json.dumps({"success": True, "data": [{"id": "abc-123", "name": "web-01"}]}, ensure_ascii=False)
    messages = [
        AIMessage(content="", tool_calls=[{"id": "1", "name": "monitor_list_object_instances", "args": {}}]),
        ToolMessage(content=instances, tool_call_id="1", name="monitor_list_object_instances"),
        AIMessage(content="当前主机共 1 台，磁盘使用率正常，未发现异常。"),
    ]

    summary = ToolsNodes._summarize_planned_step_messages(messages)

    assert "磁盘使用率正常" in summary
    assert "instance_id=abc-123" in summary


def test_missing_params_detects_monitor_chinese_empty_param_errors():
    from apps.opspilot.metis.llm.common.tool_failure import is_missing_tool_params_failure

    assert is_missing_tool_params_failure("instance_ids 不能为空") is True
    assert is_missing_tool_params_failure("instance_ids 必须是列表") is True
    assert is_missing_tool_params_failure("metric is required") is True
    assert is_missing_tool_params_failure("缺少必要参数") is True
    # namespace 仍走 K8s 反查重规划，不算用户缺参。
    assert is_missing_tool_params_failure("namespace 不能为空") is False
    # 凭据/权限失败不能被误判成缺参，否则会弹无意义的补参卡。
    assert is_missing_tool_params_failure("401 Unauthorized") is False
    assert is_missing_tool_params_failure("403 Forbidden") is False


def test_planned_step_already_answered_detects_tool_sentence():
    from langchain_core.messages import AIMessage

    answer = "当前时间是 **2026-08-18 17:54:29**（默认时区：Asia/Shanghai）。"
    tool_call = AIMessage(content="", tool_calls=[{"id": "1", "name": "get_current_time", "args": {}}])
    assert ToolsNodes._planned_step_already_answered([tool_call, AIMessage(content=answer)]) is True
    assert ToolsNodes._planned_step_already_answered([tool_call]) is False


def test_plan_is_skills_only_and_step_guidance():
    from apps.opspilot.metis.llm.agent.tool_execution_planner import ToolExecutionPlan, ToolExecutionStep

    skills_only = ToolExecutionPlan(
        goal="查 AD",
        steps=[ToolExecutionStep(objective="跑技能", tools=["__use_skills__"])],
    )
    mixed = ToolExecutionPlan(
        goal="查 AD",
        steps=[ToolExecutionStep(objective="跑技能", tools=["__use_skills__", "shell"])],
    )
    assert ToolsNodes._plan_is_skills_only(skills_only) is True
    assert ToolsNodes._plan_is_skills_only(mixed) is False
    guidance = ToolsNodes._skill_only_step_guidance([{"package_id": "ad-domain-ops"}])
    assert "禁止 echo" in guidance or "禁止" in guidance
    assert "/skills/ad-domain-ops/scripts/" in guidance
    assert "一张表" in guidance
    assert "禁止发明" in guidance
    assert "--help" in guidance
    assert "管道" in guidance
    assert "不要重试" in guidance or "凭据" in guidance


def test_planned_tool_step_guidance_is_policy_not_skill_scan():
    guidance = ToolsNodes._planned_tool_step_guidance()
    assert "【工具执行】" in guidance
    assert "当前不可见的工具" in guidance
    assert "空列表" in guidance
    assert "monitor_list_object_instances" in guidance
    assert "禁止猜测" in guidance
    assert "重规划" in guidance
    assert "request_user_choice" in guidance
    assert "对象类型" in guidance
    assert "查无此实例" in guidance
    assert "已声明" in guidance
    assert "alerts_*" in guidance
    assert "monitor_list_active_alerts" in guidance
    assert "Missing parameters" in guidance
    assert "查不到再查" in guidance
    assert "monitor_list_object_metrics" in guidance
    assert "不要改成类别词" in guidance
    assert "目录里没有的指标名" in guidance
    assert "空矩阵" in guidance
    assert "instance_ids" in guidance
    assert "禁止用 name" in guidance or "禁止用实例名" in guidance
    assert "负数" in guidance
    assert "不要输出 Markdown 表" in guidance
    assert "禁止降低 lines" in guidance
    assert "execute" not in guidance
    assert "扫技能包" not in guidance
    last = ToolsNodes._planned_tool_step_guidance(is_last_step=True)
    assert "只输出一份报告" in last
    assert "不要套「# RCA 报告」" in last
    assert "必须以「# RCA 报告」" not in last
    assert "异常对象清单必须是 Markdown 表" not in last
    assert "只保留一张表" in last
    assert "不是告警 RCA" in last
    assert "调查结论" in last
    assert "关键证据确认" in last
    assert "时间窗" in last
    assert "last_restart_time" in last
    assert "last_state" in last
    assert "previous" in last
    assert "不要输出 Markdown 表" not in last
    mid = ToolsNodes._planned_tool_step_guidance()
    assert "调查结论" in mid
    assert "一两句话" in mid


def test_bounded_log_field_collapses_newlines_and_truncates():
    assert _bounded_log_field("查询\n指标\r\n") == "查询 指标"
    assert _bounded_log_field("") == "-"
    assert len(_bounded_log_field("x" * 200)) == 120
    assert _missing_params_log_args("查询\n指标", "thread-1") == (
        "查询 指标",
        "MissingToolParams",
        "missing_params",
        "thread-1",
    )


def test_planned_tool_step_guidance_alert_rca_keeps_report_template():
    last = ToolsNodes._planned_tool_step_guidance(
        is_last_step=True,
        user_message="告警：Unhealthy 检测到异常\nReadiness probe failed",
        agent_system_prompt="你是 Kubernetes 集群 RCA 助手。\n## 告警怎么读\n## 输出格式\n# RCA 报告\n",
    )
    assert "必须以「# RCA 报告」" in last
    assert "写完整 Markdown" in last
    assert "写完整中文 Markdown" not in last
    assert "事件概述" in last
    assert "对象在当前集群不可见" in last
    assert "异常对象清单" in last
    assert "根因分析" in last
    assert "修复建议" in last
    assert "待确认项" in last
    assert "第一行" in last
    summary = ToolsNodes._planned_summary_guidance(
        user_message="告警：Unhealthy 检测到异常",
        agent_system_prompt="你是 Kubernetes 集群 RCA 助手。\n## 告警怎么读\n",
    )
    assert "必须以「# RCA 报告」" in summary
    assert "对象在当前集群不可见" in summary


def test_planned_tool_step_guidance_restart_reason_forbids_rca_template():
    question = "分析下pod gateway-proxy-7d4bc9778-tczng的重启原因，所属namespace：production"
    last = ToolsNodes._planned_tool_step_guidance(
        is_last_step=True,
        user_message=question,
        agent_system_prompt="你是 Kubernetes Pod 重启原因分析助手。",
    )
    assert "重启原因报告" in last
    assert "时间基准" in last
    assert "对象与结论" in last
    assert "禁止写「# RCA 报告」" in last
    assert "必须以「# RCA 报告」" not in last
    assert "collect_pod_restart_evidence" in last
    summary = ToolsNodes._planned_summary_guidance(
        user_message=question,
        agent_system_prompt="你是 Kubernetes Pod 重启原因分析助手。",
    )
    assert "重启原因报告" in summary
    assert "禁止写「# RCA 报告」" in summary
    assert "必须以「# RCA 报告」" not in summary


def test_planned_final_answer_keeps_concurrent_findings_off_the_reported_failure():
    last = ToolsNodes._planned_tool_step_guidance(is_last_step=True)
    summary = ToolsNodes._planned_summary_guidance()
    for text in (last, summary):
        assert "用户所问的故障" in text
        assert "即使报错句子不同" in text
        assert "缓存写入失败" in text
        assert "证据正文写到用户所问的业务结果" in text
        assert "要写进这条故障" in text
        assert "写明它不是该故障的原因" in text
        assert "不要让用户在这两个地址之间确认" in text
        assert "查询结果里没有出现的错误码" in text
    assert "不要写成某一步的核查结论" in last
    assert "本轮返回记录" in summary
    assert "最终答案以相关和无关标记为准" in summary
    assert "不要因为其中一句没有重复用户原词就拆出去" in summary


def test_summary_evidence_brief_groups_records_by_question_object():
    from langchain_core.messages import ToolMessage

    from apps.opspilot.metis.llm.tools.rpc_identity import wrap_success

    question = "我们订单这边好像挂了，顾客说下不了单，你帮我看看是什么问题"

    def detail(alert_id, title, content, resource_name):
        return ToolMessage(
            content=json.dumps(
                wrap_success(
                    {
                        "status": 200,
                        "body": {
                            "result": True,
                            "data": {
                                "alert_id": alert_id,
                                "title": title,
                                "content": content,
                                "resource_name": resource_name,
                            },
                        },
                    }
                ),
                ensure_ascii=False,
            ),
            tool_call_id=alert_id,
            name="openapi_http",
        )

    catalog = ToolMessage(
        content=json.dumps(
            wrap_success(
                {
                    "status": 200,
                    "body": {
                        "result": True,
                        "data": {"endpoints": [{"method": "GET", "path": "alerts/list", "summary": "订单告警"}]},
                    },
                }
            ),
            ensure_ascii=False,
        ),
        tool_call_id="catalog",
        name="openapi_http",
    )
    log_row = ToolMessage(
        content=json.dumps(
            wrap_success(
                {
                    "status": 200,
                    "body": {
                        "result": True,
                        "data": {
                            "limit": 1,
                            "items": [
                                {
                                    "message": "pay-callback 10.10.41.88 支付回包超时，等待支付结果超过 8 秒。",
                                    "fields": {"host": "pay-callback", "level": "ERROR"},
                                }
                            ],
                        },
                    },
                }
            ),
            ensure_ascii=False,
        ),
        tool_call_id="log",
        name="openapi_http",
    )
    brief = ToolsNodes._planned_summary_evidence_brief(
        question,
        [
            catalog,
            detail("A-1", "web-1 下单失败", "10.10.41.11 下单失败，连接 MySQL 10.8.3.21 超时。", "web-1"),
            detail("A-2", "pay-callback 支付没有返回", "10.10.41.88 支付回包超时，回调没有写回订单。", "pay-callback"),
            detail("A-3", "bj-web-server-01 磁盘空间不足", "172.16.196.222 磁盘 /data 空间不足，当前使用率 96%。", "bj-web-server-01"),
            log_row,
        ],
    )
    assert "本轮返回记录" in brief
    assert "相关" in brief
    assert "无关" in brief
    assert "回调没有写回订单" in brief
    assert "支付回包超时" in brief
    assert "磁盘 /data 空间不足" in brief
    assert "- 相关 web-1" in brief
    assert "- 相关 pay-callback" in brief
    assert "- 无关 bj-web-server-01" in brief
    assert "alerts/list" not in brief
    prompt = ToolsNodes._planned_summary_prompt(
        question=question,
        goal=question,
        completed_text="- 查告警: 已返回记录",
        messages=[catalog, detail("A-2", "pay-callback 支付没有返回", "10.10.41.88 支付回包超时，回调没有写回订单。", "pay-callback")],
        agent_system_prompt="",
    )
    assert "本轮返回记录" in prompt
    assert "回调没有写回订单" in prompt
    assert "已完成步骤及结果" in prompt


def test_skill_only_step_guidance_lists_real_scripts(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "ad_search.py").write_text("# search\n", encoding="utf-8")
    (scripts / "_lib.py").write_text("# private\n", encoding="utf-8")
    guidance = ToolsNodes._skill_only_step_guidance(
        [{"package_id": "ad-domain-ops", "extracted_root": tmp_path}],
    )
    assert "python3 /skills/ad-domain-ops/scripts/ad_search.py" in guidance
    assert "_lib.py" not in guidance
    assert "query_users.py" not in guidance


def test_authored_package_without_scripts_does_not_invent_a_path(tmp_path):
    guidance = ToolsNodes._skill_only_step_guidance(
        [{"package_id": "disk", "source_type": "conversation", "extracted_root": tmp_path}],
    )
    assert "这份没有脚本" in guidance
    assert "<脚本>" not in guidance
