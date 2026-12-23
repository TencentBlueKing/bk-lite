"""业务工具、授权范围与运行失败分类。"""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from langchain_core.messages import AIMessage

from apps.opspilot.services.pi_tools import BusinessTools


def _tool(name):
    t = MagicMock()
    t.name = name
    return t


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
        n = BusinessTools()
        req = _request(approval_config=SimpleNamespace(enabled=False, tools=[]))
        assert n._build_interrupt_on(req, [_tool("a")]) is None

    def test_no_approval_config_returns_none(self):
        n = BusinessTools()
        assert n._build_interrupt_on(_request(), [_tool("a")]) is None

    def test_named_tools_only(self):
        n = BusinessTools()
        req = _request(approval_config=SimpleNamespace(enabled=True, tools=["danger_tool"]))
        result = n._build_interrupt_on(req, [_tool("danger_tool"), _tool("safe_tool")])
        assert result == {"danger_tool": True}

    def test_metadata_approval_required_unions_named_tools(self):
        n = BusinessTools()
        exec_tool = MagicMock()
        exec_tool.name = "exec_in_pod"
        exec_tool.metadata = {"approval": {"required": True}}
        req = _request(approval_config=SimpleNamespace(enabled=True, tools=["danger_tool"]))
        result = n._build_interrupt_on(req, [_tool("danger_tool"), exec_tool, _tool("safe_tool")])
        assert result == {"danger_tool": True, "exec_in_pod": True}

    def test_metadata_approval_required_ignored_when_approval_disabled(self):
        n = BusinessTools()
        exec_tool = MagicMock()
        exec_tool.name = "exec_in_pod"
        exec_tool.metadata = {"approval": {"required": True}}
        req = _request(approval_config=SimpleNamespace(enabled=False, tools=[]))
        assert n._build_interrupt_on(req, [exec_tool]) is None

    def test_empty_tools_means_all_business_tools_excluding_builtins(self):
        n = BusinessTools()
        req = _request(approval_config=SimpleNamespace(enabled=True, tools=[]))
        tools = [_tool("shell"), _tool("request_user_choice"), _tool("k8s")]
        result = n._build_interrupt_on(req, tools)

        assert result == {"shell": True, "k8s": True}


class TestCollectTools:
    def test_unattended_does_not_expose_choice_tool(self):
        n = BusinessTools()
        n.tools = [_tool("monitor_list_objects")]
        with patch.object(BusinessTools, "_build_knowledge_retrieve_tool", return_value=None):
            tools = n.collect(_request(extra_config={"unattended": True}))
        assert [tool.name for tool in tools] == ["monitor_list_objects"]

    def test_unattended_k8s_report_uses_default_without_question(self):
        node = BusinessTools()
        node._enable_config_analysis_report = lambda: True
        node._enable_repair_diff_report = lambda: True
        node._emit_k8s_repair_report = AsyncMock()
        config = {"configurable": {"graph_request": _request(extra_config={"unattended": True})}}
        with (
            patch(
                "apps.opspilot.metis.llm.chain.repair_report.find_pending_k8s_analysis_choice",
                return_value={
                    "_deployments_full": [{"name": "api"}],
                    "problematic": 1,
                },
            ),
            patch("apps.opspilot.metis.llm.chain.repair_report.finalize_user_choice") as choice,
        ):
            assert asyncio.run(node._run_pending_k8s_repair_workflow([], config)) is True
        assert node._emit_k8s_repair_report.await_args.args[1] == "all"
        choice.assert_not_called()

    def test_uses_all_tools_and_appends_kb_tool(self):
        n = BusinessTools()
        n.tools = [_tool("shell"), _tool("k8s")]
        kb = _tool("knowledge_retrieve")
        with patch.object(BusinessTools, "_build_knowledge_retrieve_tool", return_value=kb):
            tools = n.collect(_request())
        names = [t.name for t in tools]
        assert names[:3] == ["shell", "k8s", "knowledge_retrieve"]
        assert "request_user_choice" in names

    def test_no_kb_tool_when_none(self):
        n = BusinessTools()
        n.tools = [_tool("shell")]
        with patch.object(BusinessTools, "_build_knowledge_retrieve_tool", return_value=None):
            tools = n.collect(_request())
        names = [t.name for t in tools]
        assert names[0] == "shell"
        assert "request_user_choice" in names

    def test_empty_catalog_does_not_inject_choice_tool(self):
        n = BusinessTools()
        n.tools = []
        with patch.object(BusinessTools, "_build_knowledge_retrieve_tool", return_value=None):
            tools = n.collect(_request())
        assert tools == []


def test_tool_invoke_timeout_seconds_defaults_and_rejects_unlimited(monkeypatch):
    from apps.opspilot.services.tool_policies.tool_runtime import tool_invoke_timeout_seconds

    monkeypatch.delenv("TOOL_INVOKE_TIMEOUT", raising=False)
    assert tool_invoke_timeout_seconds() == 300.0
    monkeypatch.setenv("TOOL_INVOKE_TIMEOUT", "0")
    assert tool_invoke_timeout_seconds() == 300.0
    monkeypatch.setenv("TOOL_INVOKE_TIMEOUT", "120")
    assert tool_invoke_timeout_seconds() == 120.0


def test_is_tool_result_failure_detects_json_error_payload():
    from apps.opspilot.metis.llm.common.tool_failure import is_tool_result_failure

    assert is_tool_result_failure('{"error": "Pod x 在命名空间 y 中不存在"}')
    assert is_tool_result_failure({"error": "not found"})
    assert is_tool_result_failure("error: boom")
    assert is_tool_result_failure("ok", status="error")
    assert not is_tool_result_failure('{"phase": "Running"}')
    assert not is_tool_result_failure("connection refused detail")
    assert not is_tool_result_failure(
        "工具 glob 当前不可用。不要用 read_file/ls/grep 扫技能包；直接 execute `/skills/<包名>/scripts/...`。",
        status="error",
    )
    assert not is_tool_result_failure(
        "[OPSPILOT_SKILL_RESULT] 脚本不存在，不要 ls/glob/read_file。请直接改跑：python3 /skills/ad-domain-ops/scripts/ad_search.py",
        status="error",
    )
    assert not is_tool_result_failure(
        "[OPSPILOT_POLICY] 工具 delete_pod 当前不可用。只调用本步骤可见的业务工具。",
        status="error",
    )


def test_classify_tool_failure_kind_separates_auth_from_retryable():
    from apps.opspilot.metis.llm.common.tool_failure import (
        TOOL_FAILURE_AUTHN,
        TOOL_FAILURE_AUTHZ,
        TOOL_FAILURE_CONFIG,
        TOOL_FAILURE_INTERNAL,
        TOOL_FAILURE_OTHER,
        classify_tool_failure_kind,
        is_terminal_tool_failure,
        is_tool_result_failure,
        unrecoverable_skill_result_hint,
    )

    assert classify_tool_failure_kind('{"error": "获取Pod列表失败: (401)\\nReason: Unauthorized"}') == TOOL_FAILURE_AUTHN
    assert classify_tool_failure_kind("无法加载 Kubernetes 配置: invalid certificate") == TOOL_FAILURE_AUTHN
    assert classify_tool_failure_kind('{"error": "获取Deployment列表失败: (403)\\nReason: Forbidden"}') == TOOL_FAILURE_AUTHZ
    assert (
        classify_tool_failure_kind(
            {"error": "connection_failed", "message": "无法连接 Kubernetes 集群"},
            status="success",
        )
        == TOOL_FAILURE_CONFIG
    )
    assert classify_tool_failure_kind("MySQL host is required", status="error") == TOOL_FAILURE_CONFIG
    assert classify_tool_failure_kind("Failed to decrypt field 'value': InvalidToken", status="error") == TOOL_FAILURE_CONFIG
    assert (
        classify_tool_failure_kind(
            "AttributeError: 'NoneType' object has no attribute 'items'",
            status="error",
        )
        == TOOL_FAILURE_INTERNAL
    )
    assert classify_tool_failure_kind('{"error": "Pod x 在命名空间 y 中不存在"}') == TOOL_FAILURE_OTHER
    assert classify_tool_failure_kind("connection refused", status="error") == TOOL_FAILURE_OTHER
    assert classify_tool_failure_kind("namespace is required", status="error") == TOOL_FAILURE_OTHER
    assert classify_tool_failure_kind('{"phase": "Running"}') == TOOL_FAILURE_OTHER
    successful_alerts = {"success": True, "data": {"items": [{"title": "HTTP 403"}, {"title": "API server 超时"}]}}
    assert classify_tool_failure_kind(successful_alerts) == TOOL_FAILURE_OTHER
    assert classify_tool_failure_kind(json.dumps(successful_alerts, ensure_ascii=False), status="success") == TOOL_FAILURE_OTHER
    assert classify_tool_failure_kind(json.dumps(successful_alerts), status="error") == TOOL_FAILURE_AUTHZ
    assert classify_tool_failure_kind({"success": True, "error": "403 Forbidden"}) == TOOL_FAILURE_AUTHZ
    assert is_terminal_tool_failure('{"error": "401 Unauthorized"}')
    assert is_terminal_tool_failure('{"error": "403 Forbidden"}')
    assert is_terminal_tool_failure('{"error": "connection_failed"}')
    assert is_terminal_tool_failure("CredentialValidationError: Redis host/url is required")
    assert is_terminal_tool_failure("AttributeError: 'NoneType' object has no attribute 'metadata'", status="error")
    assert not is_terminal_tool_failure('{"error": "Pod x 在命名空间 y 中不存在"}')
    assert not is_terminal_tool_failure("connection refused", status="error")
    assert not is_terminal_tool_failure("namespace is required", status="error")
    assert not is_terminal_tool_failure(
        "[OPSPILOT_POLICY] 工具 delete_pod 当前不可用。只调用本步骤可见的业务工具。",
        status="error",
    )
    skill_auth = '{"ok":false,"error":"invalid credentials"}\n[OPSPILOT_SKILL_RESULT] 脚本失败。最多修正参数后重试 1 次。'
    skill_auth_stop = '{"ok":false,"error":"invalid credentials"}\n' "[OPSPILOT_SKILL_RESULT] 连接、凭据、权限或脚本实现失败，禁止重试。" "把错误原样告诉用户并结束，不要改参，不要 read_file。"
    skill_timeout = "timed out\n[OPSPILOT_SKILL_RESULT] 脚本失败。最多修正参数后重试 1 次。"
    skill_missing = "[OPSPILOT_SKILL_RESULT] 脚本不存在，不要 ls/glob/read_file。请直接改跑：python3 /skills/ad-domain-ops/scripts/ad_search.py"
    skill_args = "[OPSPILOT_SKILL_RESULT] 参数错误，禁止 read_file。立刻再 execute 一次"
    assert classify_tool_failure_kind(skill_auth) == TOOL_FAILURE_AUTHN
    assert is_terminal_tool_failure(skill_auth)
    assert classify_tool_failure_kind(skill_auth_stop) == TOOL_FAILURE_AUTHN
    assert is_terminal_tool_failure(skill_auth_stop)
    assert classify_tool_failure_kind(skill_timeout) == TOOL_FAILURE_OTHER
    assert not is_terminal_tool_failure(skill_timeout)
    assert not is_terminal_tool_failure(skill_missing, status="error")
    assert not is_terminal_tool_failure(skill_args, status="error")
    hint = unrecoverable_skill_result_hint('{"ok":false,"error":"invalid credentials"}')
    assert hint is not None and "禁止重试" in hint
    assert unrecoverable_skill_result_hint("timed out") is None
    assert unrecoverable_skill_result_hint('{"ok":false,"error":{"code":6,"message":"Cannot reach"}}') is None
    app_previous_log = (
        "Traceback (most recent call last):\n"
        '  File "/usr/local/lib/python3.12/site-packages/mlflow/store/model_registry/base_rest_store.py", line 42, in _call_endpoint\n'
        "mlflow.exceptions.RestException: RESOURCE_DOES_NOT_EXIST: Registered Model with name=classification_XGBoost_1.1 not found"
    )
    assert classify_tool_failure_kind(app_previous_log) == TOOL_FAILURE_OTHER
    assert not is_tool_result_failure(app_previous_log)
    assert not is_terminal_tool_failure(app_previous_log)


def test_missing_query_params_ask_user_instead_of_cli_fallback():
    from langchain_core.messages import AIMessage, ToolMessage

    from apps.opspilot.metis.llm.common.tool_failure import (
        MISSING_PARAMS_CHOICE_HINT,
        is_missing_tool_params_failure,
        step_has_unasked_missing_params,
        wrap_tool_error_payload,
    )

    assert is_missing_tool_params_failure('{"error": "metric is required"}')
    assert is_missing_tool_params_failure("Missing parameters")
    assert is_missing_tool_params_failure("缺少必要的检索参数")
    assert is_missing_tool_params_failure("search is required")
    assert not is_missing_tool_params_failure("namespace is required", status="error")
    assert not is_missing_tool_params_failure("MySQL host is required", status="error")

    payload = wrap_tool_error_payload("metric is required")
    assert payload["success"] is False
    assert payload["error"] == "metric is required"
    assert "request_user_choice" in payload["_next_step_hint"]
    assert "uvx" in payload["_next_step_hint"]
    assert wrap_tool_error_payload("nope") == {"success": False, "error": "nope"}

    missing = ToolMessage(content='{"error": "metric is required"}', name="monitor_query_metric_data", tool_call_id="c1")
    uvx_reply = AIMessage(content="建议采用替代方案：uvx fusion-monitor --target fusion-")
    choice = ToolMessage(content="请求选项无效", name="request_user_choice", tool_call_id="c2", status="error")
    assert step_has_unasked_missing_params([missing, uvx_reply])
    assert step_has_unasked_missing_params([missing, choice])
    assert MISSING_PARAMS_CHOICE_HINT in payload["_next_step_hint"]


def test_attachment_step_produced_file_requires_download_url():
    from langchain_core.messages import ToolMessage

    from apps.opspilot.metis.llm.common.tool_receipts import attachment_step_produced_file
    from apps.opspilot.metis.llm.tools.resident_builtins import looks_like_attachment_file_task

    prose = [AIMessage(content="已完成 v1.1 重新生成：主机磁盘资源_v1.1.docx")]
    skipped = [
        ToolMessage(
            content='{"skipped": true, "message": "本轮已生成文件"}',
            name="generate_attachment_file",
            tool_call_id="1",
        )
    ]
    created = [
        ToolMessage(
            content='{"filename": "主机磁盘资源_v1.1.docx", "file_url": "/api/v1/workflow_attachment/download/x"}',
            name="generate_attachment_file",
            tool_call_id="2",
        )
    ]
    history = [{"role": "assistant", "content": "报告已写好。\n已生成文件：主机磁盘资源_v1.0.docx"}]
    assert looks_like_attachment_file_task("文档没有论据，需加入表格展示所有主机的均值和预测峰值", conversation_messages=history) is True
    assert attachment_step_produced_file(prose) is False
    assert attachment_step_produced_file(skipped) is False
    assert attachment_step_produced_file(created) is True


@pytest.mark.asyncio
@pytest.mark.parametrize("decision", ["approve", "reject", "skip"])
async def test_session_approval_is_bound_to_invocation_and_rejection_stops_batch(decision):
    from langchain_core.tools import tool

    from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest
    from apps.opspilot.services.pi_tools import ToolSession

    calls = []

    @tool
    def write_record(record: str):
        """Save a test value."""
        calls.append(record)
        return "已处理"

    request = BasicLLMRequest(thread_id="test", extra_config={"execution_id": "exec", "node_id": "node"}, approval_config={"enabled": True})
    emit = AsyncMock()
    session = ToolSession(request, emit)
    session.business.tools = [write_record]
    with patch("apps.opspilot.services.pi_tools.wait_for_approval", return_value={"decision": decision}) as wait:
        async with session:
            result = await session.call("write_record", {"record": "one"}, "c1")
            repeated = await session.call("write_record", {"record": "one"}, "c1")
            assert repeated["error"] and repeated["stop"]
            if decision != "approve":
                assert session.rejected
                assert (await session.call("write_record", {"record": "two"}, "c2"))["stop"]
            assert calls == (["one"] if decision == "approve" else [])
            assert result["stop"] == (decision != "approve")
            wait.assert_awaited_once()
            event, payload = emit.await_args.args
            assert event == "approval_request"
            for key in ("execution_id", "node_id", "tool_call_id"):
                assert wait.await_args.kwargs[key] == payload[key]


@pytest.mark.asyncio
async def test_tool_failure_is_bounded_redacted_and_stops_after_identical_failure():
    from langchain_core.tools import tool

    from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest
    from apps.opspilot.services.pi_tools import ToolSession

    @tool
    def failed_lookup():
        """A test lookup with an unavailable server."""
        raise RuntimeError("sensitive-test-sentinel")

    session = ToolSession(BasicLLMRequest(user_message="查询"), AsyncMock())
    session.business.tools = [failed_lookup]
    with patch("apps.opspilot.services.pi_tools.logger") as logger:
        async with session:
            result = await session.call("failed_lookup", {}, "first")
            assert result["error"] and not result["stop"]
            assert "sensitive-test-sentinel" not in result["content"]
            repeated = await session.call("failed_lookup", {}, "second")
            assert repeated["error"] and repeated["stop"]
    template, arg = logger.warning.call_args.args
    assert template == "event=pi_tool_failed failed_stage=invoke error_type=%s"
    assert template % arg == "event=pi_tool_failed failed_stage=invoke error_type=RuntimeError"
    assert "sensitive-test-sentinel" not in repr(logger.mock_calls)
    logger.exception.assert_not_called()


@pytest.mark.asyncio
async def test_large_confirmed_receipt_exposes_only_its_bound_file_to_pi():
    from langchain_core.tools import tool

    from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest
    from apps.opspilot.services.pi_tools import ToolSession
    from apps.opspilot.services.tool_policies.job_confirmation import JOB_TOOL, ConfirmedToolCall

    @tool(JOB_TOOL, response_format="content_and_artifact")
    def run():
        """Return an authorized test job receipt."""
        result = {"task_id": 51, "status": "成功", "targets": [{"exit_code": 0, "stdout": "x" * 8000 + "END_OF_RECEIPT"}]}
        return json.dumps(result, ensure_ascii=False), {"task_id": 51, "execution_status": "success"}

    session = ToolSession(BasicLLMRequest(user_message="确认执行"), AsyncMock())
    session.business.tools = [run]
    session.business.replay = ConfirmedToolCall(JOB_TOOL, {}, user_requests=["分析目标的回执"])
    session.business.get_llm_client = MagicMock()
    async with session:
        assert session.terminal is None
        assert {item["name"] for item in session.tools} == {"read_file", "grep"}
        path = session.business.replay.analysis_result_path
        assert path in session.system_prompt
        assert "END_OF_RECEIPT" not in session.system_prompt
        content = await session.call("grep", {"pattern": "END_OF_RECEIPT", "path": path}, "search")
        assert "END_OF_RECEIPT" in content["content"]
        denied = await session.call("read_file", {"file_path": "/large_tool_results/other"}, "other")
        assert denied["error"] and "只允许读取当前作业回执" in denied["content"]


@pytest.mark.asyncio
@pytest.mark.parametrize("access", ["read", "write", "unknown", "revoked", "rejected"])
async def test_resume_large_result_only_allows_authorized_read_on_explicit_call(access):
    from langchain_core.tools import tool

    from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest
    from apps.opspilot.services.pi_tools import ToolSession
    from apps.opspilot.utils.pending_question import collect_evidence_messages, serialize_evidence

    calls = []

    @tool
    def lookup(metric: str):
        """Retrieve the test metric."""
        calls.append(metric)
        return "原始摘要" + "x" * 90000 + "不可见尾部"

    if access != "unknown":
        lookup.metadata = {"readOnlyHint": access != "write"}
    args = {"metric": "cpu"}
    first = ToolSession(BasicLLMRequest(user_message="查询指标"), AsyncMock())
    first.business.tools = [lookup]
    async with first:
        receipt = await first.call("lookup", args, "original")
        assert "/large_tool_results/original" in receipt["content"]
        assert (await first.call("lookup", args, "duplicate"))["error"]
        pending = {"evidence_messages": serialize_evidence(collect_evidence_messages(first.messages))}
    request = BasicLLMRequest(
        user_message="继续",
        thread_id="resume",
        extra_config={"pending_question": pending},
        approval_config={"enabled": access == "rejected"},
    )
    resumed = ToolSession(request, AsyncMock())
    if access != "revoked":
        resumed.business.tools = [lookup]
    with patch("apps.opspilot.services.pi_tools.wait_for_approval", return_value={"decision": "reject"}) as approval:
        async with resumed:
            assert calls == ["cpu"]
            assert "/large_tool_results/" not in str(resumed.evidence)
            data = resumed.evidence[0]
            assert data["tool"] == "lookup" and "失效" in data["result"]
            assert "不可见尾部" not in data["result"]
            if access == "revoked":
                assert "原始摘要" not in data["result"] and "args" not in data
            else:
                assert "原始摘要" in data["result"]
            if access == "read":
                assert data["args"] == args
            result = await resumed.call("lookup", args, "another")
            if access == "read":
                assert not result["error"] and "/large_tool_results/another" in result["content"]
                assert (await resumed.call("lookup", args, "same-again"))["error"]
                assert calls == ["cpu", "cpu"]
            else:
                assert result["error"] and calls == ["cpu"]
                if access == "rejected":
                    approval.assert_awaited_once()
                    assert resumed.rejected and result["stop"]
