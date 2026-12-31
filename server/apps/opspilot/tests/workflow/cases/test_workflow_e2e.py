"""
E2E tests for the ChatFlowEngine workflow execution.

These tests exercise the full path:
  BotWorkFlow (DB) -> ChatFlowEngine -> node executors -> DB result records

Real database, fake node executors (no LLM calls).
"""

import pytest
from django.utils import timezone

from apps.opspilot.enum import SkillTypeChoices, WorkFlowTaskStatus
from apps.opspilot.models import LLMSkill, WorkflowAttachmentAsset
from apps.opspilot.models.bot_mgmt import WorkFlowConversationHistory, WorkFlowTaskNodeResult, WorkFlowTaskResult
from apps.opspilot.services import builtin_tools
from apps.opspilot.services.workflow_attachment_service import create_workflow_attachment_asset
from apps.opspilot.utils.chat_flow_utils.engine.core.base_executor import BaseNodeExecutor
from apps.opspilot.utils.chat_flow_utils.engine.core.variable_manager import VariableManager
from apps.opspilot.utils.chat_flow_utils.engine.factory import create_chat_flow_engine
from apps.opspilot.utils.chat_flow_utils.nodes.action.action import NotifyNode, optimize_email_content_with_llm
from apps.opspilot.utils.chat_flow_utils.nodes.agent.agent import AgentNode

# ---------------------------------------------------------------------------
# Fake executor: replaces the real AgentNode so we never call an LLM.
# ---------------------------------------------------------------------------


class FakeAgentExecutor(BaseNodeExecutor):
    """Returns a deterministic response for testing."""

    def execute(self, node_id, node_config, input_data):
        # Echo back the input with a prefix so tests can verify data flow
        input_key = node_config.get("data", {}).get("config", {}).get("inputParams", "last_message")
        output_key = node_config.get("data", {}).get("config", {}).get("outputParams", "last_message")
        received = input_data.get(input_key, "")
        return {output_key: f"agent_processed: {received}"}


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
class TestWorkflowE2ESuccess:
    """Two-node workflow (entry -> agents) executes successfully end-to-end."""

    def test_two_node_workflow_produces_correct_result(self, bot_workflow):
        """Engine returns the agent-processed message."""
        engine = create_chat_flow_engine(bot_workflow, "entry_node")
        # Inject fake executor for "agents" node type
        engine.custom_node_executors["agents"] = FakeAgentExecutor(engine.variable_manager)

        result = engine.execute({"last_message": "hello world"})

        # The engine extracts the final `last_message` variable value
        # (not the dict wrapper) — see engine.py:1365
        assert result == "agent_processed: hello world"

    def test_two_node_workflow_creates_task_result_record(self, bot_workflow):
        """A WorkFlowTaskResult with status=SUCCESS is persisted."""
        engine = create_chat_flow_engine(bot_workflow, "entry_node")
        engine.custom_node_executors["agents"] = FakeAgentExecutor(engine.variable_manager)

        engine.execute({"last_message": "hello world"})

        task_results = WorkFlowTaskResult.objects.filter(
            bot_work_flow=bot_workflow,
            execution_id=engine.execution_id,
        )
        assert task_results.count() == 1
        task_result = task_results.first()
        assert task_result.status == WorkFlowTaskStatus.SUCCESS

    def test_two_node_workflow_creates_node_result_records(self, bot_workflow):
        """Two WorkFlowTaskNodeResult records (entry + agent) are persisted."""
        engine = create_chat_flow_engine(bot_workflow, "entry_node")
        engine.custom_node_executors["agents"] = FakeAgentExecutor(engine.variable_manager)

        engine.execute({"last_message": "hello world"})

        node_results = WorkFlowTaskNodeResult.objects.filter(
            execution_id=engine.execution_id,
        ).order_by("node_index")

        assert node_results.count() == 2

        entry_result = node_results[0]
        assert entry_result.node_id == "entry_node"
        assert entry_result.status == "completed"

        agent_result = node_results[1]
        assert agent_result.node_id == "agent_node"
        assert agent_result.status == "completed"

    def test_two_node_workflow_records_conversation_history(self, bot_workflow):
        """User input and bot output conversation records are persisted."""
        engine = create_chat_flow_engine(bot_workflow, "entry_node")
        engine.custom_node_executors["agents"] = FakeAgentExecutor(engine.variable_manager)

        engine.execute(
            {
                "last_message": "hello world",
                "user_id": "tester@test.com",
                "node_id": "entry_node",
            }
        )

        histories = WorkFlowConversationHistory.objects.filter(
            execution_id=engine.execution_id,
        ).order_by("conversation_time")

        assert histories.count() == 2
        assert histories[0].conversation_role == "user"
        assert histories[0].conversation_content == "hello world"
        assert histories[1].conversation_role == "bot"
        assert "agent_processed" in histories[1].conversation_content

    def test_task_result_output_data_contains_execution_summary(self, bot_workflow):
        """The output_data summary tracks completed node counts."""
        engine = create_chat_flow_engine(bot_workflow, "entry_node")
        engine.custom_node_executors["agents"] = FakeAgentExecutor(engine.variable_manager)

        engine.execute({"last_message": "hello world"})

        task_result = WorkFlowTaskResult.objects.get(execution_id=engine.execution_id)
        summary = task_result.output_data.get("summary", {})

        assert summary["total_nodes"] == 2
        assert summary["completed_nodes"] == 2
        assert summary["failed_nodes"] == 0


@pytest.mark.django_db(transaction=True)
class TestWorkflowE2EFailure:
    """Workflow execution handles node failure correctly."""

    def test_agent_failure_produces_fail_status(self, bot_workflow):
        """When the agent node raises, task result status is FAIL."""

        class FailingAgentExecutor(BaseNodeExecutor):
            def execute(self, node_id, node_config, input_data):
                raise RuntimeError("LLM service unavailable")

        engine = create_chat_flow_engine(bot_workflow, "entry_node")
        engine.custom_node_executors["agents"] = FailingAgentExecutor(engine.variable_manager)

        result = engine.execute({"last_message": "hello world"})

        # Engine should return error info, not raise
        assert isinstance(result, dict)
        assert result.get("error") is not None or result.get("success") is False

        task_result = WorkFlowTaskResult.objects.get(execution_id=engine.execution_id)
        assert task_result.status == WorkFlowTaskStatus.FAIL

    def test_agent_failure_records_failed_node_in_summary(self, bot_workflow):
        """The output_data summary includes the failed node info."""

        class FailingAgentExecutor(BaseNodeExecutor):
            def execute(self, node_id, node_config, input_data):
                raise RuntimeError("LLM service unavailable")

        engine = create_chat_flow_engine(bot_workflow, "entry_node")
        engine.custom_node_executors["agents"] = FailingAgentExecutor(engine.variable_manager)

        engine.execute({"last_message": "hello world"})

        task_result = WorkFlowTaskResult.objects.get(execution_id=engine.execution_id)
        summary = task_result.output_data.get("summary", {})

        assert summary["failed_nodes"] >= 1
        failed_node = summary.get("failed_node")
        assert failed_node is not None
        assert failed_node["node_id"] == "agent_node"


@pytest.mark.django_db(transaction=True)
def test_agent_node_sets_attachment_link_variable(mocker):
    variable_manager = VariableManager()
    variable_manager.set_variable("flow_id", "flow-1")
    variable_manager.set_variable(
        "flow_input",
        {
            "execution_id": "exec-attachment",
            "user_id": "tester",
            "node_id": "agent_node",
            "locale": "zh-Hans",
        },
    )
    skill = LLMSkill.objects.create(
        name="attachment-skill",
        team=[1],
        created_by="tester",
        domain="test.com",
        skill_prompt="system",
        tools=[
            {
                "id": builtin_tools.BUILTIN_ATTACHMENT_FILE_TOOL_ID,
                "name": builtin_tools.BUILTIN_ATTACHMENT_FILE_TOOL_NAME,
                "kwargs": [],
            }
        ],
    )

    def invoke_chat_side_effect(params, *, execution_timeout_seconds=None):
        create_workflow_attachment_asset(
            execution_id=params["execution_id"],
            attachment_id="agent_node",
            filename="report.md",
            content_bytes=b"# workflow report",
            mime_type="text/markdown",
            source_node_id="agent_node",
            flow_id="flow-1",
            created_by="tester",
        )
        return (
            {
                "message": "attachment generated",
                "success": True,
                "browser_steps": [],
            },
            {},
            {},
        )

    mocker.patch("apps.opspilot.utils.chat_flow_utils.nodes.agent.agent.ChatService.invoke_chat", side_effect=invoke_chat_side_effect)

    node = AgentNode(variable_manager)
    result = node.execute(
        "agent_node",
        {
            "data": {
                "config": {
                    "inputParams": "last_message",
                    "outputParams": "last_message",
                    "agent": skill.id,
                }
            }
        },
        {"last_message": "generate report"},
    )

    asset = WorkflowAttachmentAsset.objects.get(execution_id="exec-attachment", attachment_id="agent_node")
    # F001: the agent node now emits a SIGNED, expiring download URL (TimestampSigner),
    # not the raw asset.download_url. The signed token varies per call, so resolve it
    # back and assert it points to this exact asset.
    from apps.opspilot.services.workflow_attachment_service import resolve_signed_attachment_token

    def _token_of(url):
        return url.rstrip("/").rsplit("/", 1)[-1]

    assert resolve_signed_attachment_token(_token_of(result["agent_node"])).id == asset.id
    assert resolve_signed_attachment_token(_token_of(variable_manager.get_variable("agent_node"))).id == asset.id
    assert result["generated_attachment"]["filename"] == "report.md"


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    ("skill_type", "passes_link"),
    [
        (SkillTypeChoices.BASIC_TOOL, True),
        (SkillTypeChoices.KNOWLEDGE_TOOL, False),
    ],
)
def test_agent_node_passes_resident_attachment_without_listing_the_tool(mocker, skill_type, passes_link):
    variable_manager = VariableManager()
    variable_manager.set_variable("flow_id", "flow-1")
    variable_manager.set_variable(
        "flow_input",
        {
            "execution_id": f"exec-resident-{skill_type}",
            "user_id": "tester",
            "node_id": "agent_node",
            "locale": "zh-Hans",
        },
    )
    skill = LLMSkill.objects.create(
        name=f"resident-attachment-{skill_type}",
        team=[1],
        created_by="tester",
        domain="test.com",
        skill_prompt="system",
        skill_type=skill_type,
        tools=[{"name": "monitor", "kwargs": []}],
    )
    mocker.patch(
        "apps.opspilot.services.workflow_attachment_service._upload_workflow_attachment_bytes",
        return_value="workflow/report.md",
    )

    def invoke_chat_side_effect(params, *, execution_timeout_seconds=None):
        create_workflow_attachment_asset(
            execution_id=params["execution_id"],
            attachment_id="agent_node",
            filename="report.md",
            content_bytes=b"# workflow report",
            mime_type="text/markdown",
            source_node_id="agent_node",
            flow_id="flow-1",
            created_by="tester",
        )
        return ({"message": "attachment generated", "success": True, "browser_steps": []}, {}, {})

    mocker.patch("apps.opspilot.utils.chat_flow_utils.nodes.agent.agent.ChatService.invoke_chat", side_effect=invoke_chat_side_effect)
    result = AgentNode(variable_manager).execute(
        "agent_node",
        {"data": {"config": {"inputParams": "last_message", "outputParams": "last_message", "agent": skill.id}}},
        {"last_message": "generate report"},
    )

    assert ("generated_attachment" in result) is passes_link


@pytest.mark.django_db(transaction=True)
def test_notification_node_sends_all_execution_attachments(mocker):
    variable_manager = VariableManager()
    variable_manager.set_variable("execution_id", "exec-notify")
    create_workflow_attachment_asset(
        execution_id="exec-notify",
        attachment_id="daily_report",
        filename="report.md",
        content_bytes=b"# workflow report",
        mime_type="text/markdown",
        source_node_id="agent_node",
        flow_id="flow-1",
        created_by="tester",
    )
    create_workflow_attachment_asset(
        execution_id="exec-notify",
        attachment_id="agent_node__1",
        filename="report-2.md",
        content_bytes=b"# workflow report 2",
        mime_type="text/markdown",
        source_node_id="agent_node",
        flow_id="flow-1",
        created_by="tester",
    )
    send_mock = mocker.patch(
        "apps.opspilot.utils.chat_flow_utils.nodes.action.action.SystemMgmt.send_msg_with_channel",
        return_value={"result": True, "message": "ok"},
    )

    node = NotifyNode(variable_manager)
    result = node.execute(
        "notify_node",
        {
            "data": {
                "config": {
                    "notificationType": "email",
                    "notificationMethod": 1,
                    "notificationTitle": "Daily Report",
                    "notificationContent": "See attachment",
                    "notificationRecipients": [1],
                    "outputParams": "last_message",
                }
            }
        },
        {"last_message": "ignored"},
    )

    attachments = send_mock.call_args.kwargs["attachments"]
    current_date = timezone.localtime().strftime("%Y%m%d")
    assert len(attachments) == 2
    assert attachments[0]["filename"] == f"{current_date}.md"
    assert attachments[1]["filename"] == f"{current_date}_2.md"
    assert result["last_message"] == "通知已发送: Daily Report"


@pytest.mark.django_db(transaction=True)
def test_notification_node_falls_back_to_flow_input_user_ids(mocker):
    variable_manager = VariableManager()
    variable_manager.set_variable("execution_id", "exec-notify")
    variable_manager.set_variable("flow_input", {"user_ids": ["alice", "bob"]})

    send_mock = mocker.patch(
        "apps.opspilot.utils.chat_flow_utils.nodes.action.action.SystemMgmt.send_msg_with_channel",
        return_value={"result": True, "message": "ok"},
    )

    node = NotifyNode(variable_manager)
    node.execute(
        "notify_node",
        {
            "data": {
                "config": {
                    "notificationType": "email",
                    "notificationMethod": 1,
                    "notificationTitle": "Daily Report",
                    "notificationContent": "See attachment",
                    "notificationRecipients": [],
                    "outputParams": "last_message",
                }
            }
        },
        {"last_message": "ignored"},
    )

    assert send_mock.call_args.kwargs["receivers"] == ["alice", "bob"]


@pytest.mark.django_db(transaction=True)
def test_notification_node_optimizes_email_content_before_sending(mocker):
    variable_manager = VariableManager()
    variable_manager.set_variable("execution_id", "exec-notify")
    variable_manager.set_variable("last_message", "ignored")
    variable_manager.set_variable("flow_input", {"locale": "en"})
    optimizer_mock = mocker.patch(
        "apps.opspilot.utils.chat_flow_utils.nodes.action.action.optimize_email_content_with_llm",
        return_value="优化后的邮件正文",
    )
    send_mock = mocker.patch(
        "apps.opspilot.utils.chat_flow_utils.nodes.action.action.SystemMgmt.send_msg_with_channel",
        return_value={"result": True, "message": "ok"},
    )
    info_mock = mocker.patch("apps.opspilot.utils.chat_flow_utils.nodes.action.action.logger.info")

    node = NotifyNode(variable_manager)
    node.execute(
        "notify_node",
        {
            "data": {
                "config": {
                    "notificationType": "email",
                    "notificationMethod": 1,
                    "notificationTitle": "Daily Report",
                    "notificationContent": "{{last_message}}",
                    "notificationRecipients": [1],
                    "llmOptimizeModel": 8,
                    "outputParams": "last_message",
                }
            }
        },
        {"last_message": "ignored"},
    )

    optimizer_mock.assert_called_once_with(model_id=8, title="Daily Report", content="ignored", node_id="notify_node", locale="en")
    assert send_mock.call_args.kwargs["content"] == "优化后的邮件正文"
    info_mock.assert_any_call("通知节点 notify_node 邮件正文已完成 LLM 优化: model_id=8")


@pytest.mark.django_db(transaction=True)
def test_notification_node_sends_original_content_when_llm_optimization_fails(mocker):
    variable_manager = VariableManager()
    variable_manager.set_variable("execution_id", "exec-notify")
    mocker.patch(
        "apps.opspilot.utils.chat_flow_utils.nodes.action.action.optimize_email_content_with_llm",
        side_effect=RuntimeError("llm timeout"),
    )
    send_mock = mocker.patch(
        "apps.opspilot.utils.chat_flow_utils.nodes.action.action.SystemMgmt.send_msg_with_channel",
        return_value={"result": True, "message": "ok"},
    )

    node = NotifyNode(variable_manager)
    node.execute(
        "notify_node",
        {
            "data": {
                "config": {
                    "notificationType": "email",
                    "notificationMethod": 1,
                    "notificationTitle": "Daily Report",
                    "notificationContent": "原始正文",
                    "notificationRecipients": [1],
                    "llmOptimizeModel": 8,
                    "outputParams": "last_message",
                }
            }
        },
        {"last_message": "ignored"},
    )

    assert send_mock.call_args.kwargs["content"] == "原始正文"


def test_email_content_optimizer_requests_html_output(mocker):
    llm_model = mocker.Mock()
    llm_model.openai_api_base = "https://example.com/v1"
    llm_model.openai_api_key = "key"
    llm_model.model_name = "gpt-4o"
    llm_model.protocol_type = "openai"
    llm_model.vendor_id = None
    filter_mock = mocker.patch("apps.opspilot.utils.chat_flow_utils.nodes.action.action.LLMModel.objects.filter")
    filter_mock.return_value.select_related.return_value.first.return_value = llm_model

    llm_client = mocker.Mock()
    llm_client.invoke.return_value = mocker.Mock(response_metadata={"finish_reason": "stop"}, content="<p>优化后的邮件正文</p>")
    mocker.patch(
        "apps.opspilot.utils.chat_flow_utils.nodes.action.action.LLMClientFactory.create_client",
        return_value=llm_client,
    )

    result = optimize_email_content_with_llm(
        model_id=8,
        title="Daily Report",
        content="**根因**: FailedScheduling",
        node_id="notify_node",
    )

    messages = llm_client.invoke.call_args.args[0]
    system_prompt = messages[0].content
    assert "HTML" in system_prompt
    assert "Markdown" in system_prompt
    assert "保留全部事实信息" in system_prompt
    assert "请用简体中文回复" in system_prompt
    assert "<p>" in result


def test_email_content_optimizer_requests_english_for_en_locale(mocker):
    llm_model = mocker.Mock()
    llm_model.openai_api_base = "https://example.com/v1"
    llm_model.openai_api_key = "key"
    llm_model.model_name = "gpt-4o"
    llm_model.protocol_type = "openai"
    llm_model.vendor_id = None
    filter_mock = mocker.patch("apps.opspilot.utils.chat_flow_utils.nodes.action.action.LLMModel.objects.filter")
    filter_mock.return_value.select_related.return_value.first.return_value = llm_model

    llm_client = mocker.Mock()
    llm_client.invoke.return_value = mocker.Mock(response_metadata={"finish_reason": "stop"}, content="<p>Optimized</p>")
    mocker.patch(
        "apps.opspilot.utils.chat_flow_utils.nodes.action.action.LLMClientFactory.create_client",
        return_value=llm_client,
    )

    result = optimize_email_content_with_llm(
        model_id=8,
        title="Daily Report",
        content="**cause**: FailedScheduling",
        node_id="notify_node",
        locale="en",
    )

    system_prompt = llm_client.invoke.call_args.args[0][0].content
    assert "HTML" in system_prompt
    assert "保留全部事实信息" in system_prompt
    assert "Reply in English" in system_prompt
    assert "请用简体中文回复" not in system_prompt
    assert "<p>" in result


@pytest.mark.parametrize("model_name", ["haro-1m", "k3-256k"])
def test_email_content_optimizer_uses_model_default(mocker, model_name):
    llm_model = mocker.Mock()
    llm_model.openai_api_base = "https://api.moonshot.cn/v1"
    llm_model.openai_api_key = "key"
    llm_model.model_name = model_name
    llm_model.protocol_type = "openai"
    llm_model.vendor_id = None
    llm_model.vendor = None
    filter_mock = mocker.patch("apps.opspilot.utils.chat_flow_utils.nodes.action.action.LLMModel.objects.filter")
    filter_mock.return_value.select_related.return_value.first.return_value = llm_model

    llm_client = mocker.Mock()
    llm_client.invoke.return_value = mocker.Mock(response_metadata={"finish_reason": "stop"}, content="<p>优化后的邮件正文</p>")
    create_client = mocker.patch(
        "apps.opspilot.utils.chat_flow_utils.nodes.action.action.LLMClientFactory.create_client",
        return_value=llm_client,
    )

    optimize_email_content_with_llm(
        model_id=8,
        title="Daily Report",
        content="**根因**: FailedScheduling",
        node_id="notify_node",
    )

    assert create_client.call_args.args[0].temperature is None


@pytest.mark.parametrize(("configured_timeout", "expected_timeout"), [("17", 17), (None, 300), ("", 300)])
def test_email_content_optimizer_resolves_agent_execute_timeout(mocker, monkeypatch, configured_timeout, expected_timeout):
    if configured_timeout is None:
        monkeypatch.delenv("AGENT_EXECUTE_TIMEOUT", raising=False)
    else:
        monkeypatch.setenv("AGENT_EXECUTE_TIMEOUT", configured_timeout)
    llm_model = mocker.Mock()
    llm_model.openai_api_base = "https://example.com/v1"
    llm_model.openai_api_key = "key"
    llm_model.model_name = "gpt-4o"
    llm_model.protocol_type = "openai"
    llm_model.vendor_id = None
    filter_mock = mocker.patch("apps.opspilot.utils.chat_flow_utils.nodes.action.action.LLMModel.objects.filter")
    filter_mock.return_value.select_related.return_value.first.return_value = llm_model

    llm_client = mocker.Mock()
    llm_client.invoke.return_value = mocker.Mock(response_metadata={"finish_reason": "stop"}, content="<p>优化后的邮件正文</p>")
    create_client_mock = mocker.patch(
        "apps.opspilot.utils.chat_flow_utils.nodes.action.action.LLMClientFactory.create_client",
        return_value=llm_client,
    )

    optimize_email_content_with_llm(
        model_id=8,
        title="Daily Report",
        content="原始正文",
        node_id="notify_node",
    )

    assert create_client_mock.call_args.kwargs["timeout"] == expected_timeout


@pytest.mark.django_db(transaction=True)
def test_nats_trigger_executes_workflow(bot_workflow, mocker):
    """NATS trigger executes workflow, sets execute_type=nats, preserves flow_input."""
    from apps.opspilot.nats_api import trigger_workflow_by_nats  # noqa: PLC0415

    bot_workflow.flow_json = {
        "nodes": [
            {"id": "nats_entry", "type": "nats", "data": {"label": "NATS", "config": {"outputParams": "last_message"}}},
            {
                "id": "agent_node",
                "type": "agents",
                "data": {"label": "Agent", "config": {"inputParams": "last_message", "outputParams": "last_message"}},
            },
        ],
        "edges": [{"source": "nats_entry", "target": "agent_node"}],
    }
    bot_workflow.save(update_fields=["flow_json"])

    # Wrap create_chat_flow_engine to inject FakeAgentExecutor so we don't hit real LLMs.
    _real_factory = create_chat_flow_engine

    def _patched_factory(workflow, start_node_id, *args, **kwargs):
        engine = _real_factory(workflow, start_node_id, *args, **kwargs)
        engine.custom_node_executors["agents"] = FakeAgentExecutor(engine.variable_manager)
        return engine

    mocker.patch("apps.opspilot.nats_api.create_chat_flow_engine", side_effect=_patched_factory)

    result = trigger_workflow_by_nats(
        message="CPU 告警",
        team=2,
        user_ids=["alice", "bob"],
        bot_id=bot_workflow.bot_id,
        node_id="nats_entry",
    )

    assert result["result"] is True
    assert result["entry_type"] == "nats"
    assert "execution_id" in result

    task_result = WorkFlowTaskResult.objects.get(execution_id=result["execution_id"])
    assert task_result.execute_type == "nats"

    # Verify flow_input preserves team and user_ids for downstream nodes.
    engine2 = create_chat_flow_engine(bot_workflow, "nats_entry", entry_type="nats")
    engine2.custom_node_executors["agents"] = FakeAgentExecutor(engine2.variable_manager)
    engine2.execute({"last_message": "CPU 告警", "team": 2, "user_ids": ["alice", "bob"], "entry_type": "nats"})
    assert engine2.variable_manager.get_variable("flow_input")["team"] == 2
    assert engine2.variable_manager.get_variable("flow_input")["user_ids"] == ["alice", "bob"]


@pytest.mark.django_db(transaction=True)
def test_nats_trigger_rejects_invalid_team_values(bot_workflow):
    from apps.opspilot.nats_api import trigger_workflow_by_nats  # noqa: PLC0415

    bot_workflow.flow_json = {
        "nodes": [{"id": "nats_entry", "type": "nats", "data": {"label": "NATS", "config": {}}}],
        "edges": [],
    }
    bot_workflow.save(update_fields=["flow_json"])

    result = trigger_workflow_by_nats(
        message="CPU 告警",
        team="bad",
        user_ids=["alice"],
        bot_id=bot_workflow.bot_id,
        node_id="nats_entry",
    )

    assert result["result"] is False
    assert "team" in result["message"]


@pytest.mark.django_db(transaction=True)
def test_nats_trigger_uses_latest_workflow_for_bot(bot_workflow, mocker):
    from apps.opspilot.models.bot_mgmt import BotWorkFlow  # noqa: PLC0415
    from apps.opspilot.nats_api import trigger_workflow_by_nats  # noqa: PLC0415

    mocker.patch(
        "apps.opspilot.models.bot_mgmt.ChatApplication.sync_applications_from_workflow",
        return_value=(0, 0, 0),
    )

    bot_workflow.flow_json = {
        "nodes": [{"id": "old_entry", "type": "nats", "data": {"label": "Old", "config": {}}}],
        "edges": [],
    }
    bot_workflow.save(update_fields=["flow_json"])

    latest_workflow = BotWorkFlow.objects.create(
        bot=bot_workflow.bot,
        flow_json={
            "nodes": [
                {"id": "new_entry", "type": "nats", "data": {"label": "New", "config": {}}},
                {
                    "id": "agent_node",
                    "type": "agents",
                    "data": {"label": "Agent", "config": {"inputParams": "last_message", "outputParams": "last_message"}},
                },
            ],
            "edges": [{"source": "new_entry", "target": "agent_node"}],
        },
    )

    captured = {}
    _real_factory = create_chat_flow_engine

    def _patched_factory(workflow, start_node_id, *args, **kwargs):
        captured["workflow_id"] = workflow.id
        engine = _real_factory(workflow, start_node_id, *args, **kwargs)
        engine.custom_node_executors["agents"] = FakeAgentExecutor(engine.variable_manager)
        return engine

    mocker.patch("apps.opspilot.nats_api.create_chat_flow_engine", side_effect=_patched_factory)

    result = trigger_workflow_by_nats(
        message="CPU 告警",
        team=2,
        user_ids=["alice"],
        bot_id=bot_workflow.bot_id,
        node_id="new_entry",
    )

    assert result["result"] is True
    assert captured["workflow_id"] == latest_workflow.id


@pytest.mark.django_db(transaction=True)
def test_nats_trigger_returns_failure_when_engine_execution_fails(bot_workflow, mocker):
    from apps.opspilot.nats_api import trigger_workflow_by_nats  # noqa: PLC0415

    class FailingEngine:
        execution_id = "nats-failed-execution"

        @staticmethod
        def execute(input_data):
            return {"success": False, "error": "workflow failed"}

    mocker.patch("apps.opspilot.nats_api.create_chat_flow_engine", return_value=FailingEngine())

    result = trigger_workflow_by_nats(
        message="CPU 告警",
        team=2,
        user_ids=["alice"],
        bot_id=bot_workflow.bot_id,
        node_id="entry_node",
    )

    assert result["result"] is False
    assert result["execution_id"] == "nats-failed-execution"
