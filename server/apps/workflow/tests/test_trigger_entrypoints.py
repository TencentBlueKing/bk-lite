import pytest
from django.test import override_settings

from apps.core.openapi.tests.contract_plugin import assert_response_contract
from apps.system_mgmt.models import User
from apps.workflow.management.commands.run_workflow_worker import _build_runtime_inputs
from apps.workflow.models import Workflow, WorkflowExecution, WorkflowTrigger, WorkflowVersion
from apps.workflow.openapi_api import openapi_workflow_trigger, openapi_workflow_webhook_test
from apps.workflow.services.webhook_test_sessions import create_webhook_test_session, wait_for_webhook_test_event


@pytest.mark.django_db
def test_openapi_trigger_uses_trusted_team_and_rejects_other_tenant(mocker):
    workflow = Workflow.objects.create(
        name="API 流程", team=[9, 7], definition={"tasks": []}, current_version=1, status=Workflow.Status.PUBLISHED, enabled=True
    )
    WorkflowVersion.objects.create(workflow=workflow, version=1, definition={"tasks": []})
    trigger = WorkflowTrigger.objects.create(workflow=workflow, name="API", trigger_type=WorkflowTrigger.Type.WEBHOOK, enabled=True, team=[7])
    conductor = mocker.patch("apps.workflow.openapi_api.ConductorClient").return_value
    conductor.start_workflow.return_value = "gateway-webhook-run"
    caller = User.objects.create(username="alice", domain="example.com", locale="en")
    mocker.patch(
        "apps.workflow.permissions.get_permission_rules",
        return_value={"team": [], "instance": [{"id": workflow.id, "permission": ["View", "Operate"]}]},
    )

    allowed = openapi_workflow_trigger(
        str(trigger.id),
        "evt-1",
        {"message": "ok"},
        team=[8, 7],
        user_info={"user": "alice", "domain": "example.com"},
    )
    caller.locale = "zh-Hans"
    caller.save(update_fields=["locale"])
    replay = openapi_workflow_trigger(
        str(trigger.id),
        "evt-1",
        {"message": "ok"},
        team=[7],
        user_info={"user": "alice", "domain": "example.com"},
    )
    assert_response_contract("POST workflow/trigger", allowed)
    assert replay["execution_id"] == allowed["execution_id"]
    assert replay["created"] is False
    denied = openapi_workflow_trigger(
        str(trigger.id),
        "evt-2",
        {"message": "no"},
        team=[8],
        user_info={"user": "mallory", "domain": "example.com"},
    )

    execution = WorkflowExecution.objects.get(pk=allowed["execution_id"])
    assert execution.caller_identity == {"username": "alice", "domain": "example.com", "team_id": 7, "include_children": False}
    assert (execution.started_by, execution.domain, execution.effective_execution_team_id) == ("alice", "example.com", 7)
    context = _build_runtime_inputs(inputs={}, atom_execution=None, task_type="bklite_agent", execution=execution)["__bklite_context"]
    assert context["caller_identity"] == execution.caller_identity
    assert context["organization_id"] == 7
    assert execution.locale == context["locale"] == "en"
    assert denied == {"result": False, "message": "触发器不存在或不属于调用方组织"}
    for invalid in ({}, {"user": "alice", "domain": ""}, {"user": "a" * 33, "domain": "example.com"}):
        refused = openapi_workflow_trigger(str(trigger.id), "bad-id", {}, team=[7], user_info=invalid)
        assert refused["result"] is False
    assert WorkflowExecution.objects.count() == 1


@pytest.mark.django_db
def test_openapi_trigger_requires_instance_operate_like_rest(mocker):
    workflow = Workflow.objects.create(name="只读流程", team=[7], definition={"tasks": []}, current_version=1, status=Workflow.Status.PUBLISHED)
    trigger = WorkflowTrigger.objects.create(workflow=workflow, name="API", trigger_type=WorkflowTrigger.Type.WEBHOOK, enabled=True, team=[7])
    invoke = mocker.patch("apps.workflow.openapi_api.invoke_trigger")
    mocker.patch(
        "apps.workflow.permissions.get_permission_rules",
        return_value={"team": [], "instance": [{"id": workflow.id, "permission": ["View"]}]},
    )

    denied = openapi_workflow_trigger(
        str(trigger.id),
        "evt-view-only",
        {"message": "no"},
        team=[7],
        user_info={"user": "alice", "domain": "example.com"},
    )

    assert denied == {"result": False, "message": "缺少流程实例操作权限"}
    invoke.assert_not_called()


@pytest.mark.django_db
def test_openapi_wait_webhook_returns_selected_task_output(mocker):
    workflow = Workflow.objects.create(name="同步 API", team=[7], definition={"tasks": []}, current_version=1, status=Workflow.Status.PUBLISHED)
    metadata = {
        "trigger_nodes": [{"id": "trigger_webhook", "trigger_type": "WEBHOOK", "config": {"response_mode": "WAIT"}}],
        "return_nodes": [{"id": "return_webhook", "return_type": "WEBHOOK", "config": {"body": "${report.output.result}"}}],
        "edges": [
            {"source": "trigger_webhook", "target": "report"},
            {"source": "report", "target": "return_webhook"},
        ],
    }
    WorkflowVersion.objects.create(workflow=workflow, version=1, definition={"tasks": []}, canvas_metadata=metadata)
    trigger = WorkflowTrigger.objects.create(
        workflow=workflow,
        node_key="trigger_webhook",
        name="API",
        trigger_type=WorkflowTrigger.Type.WEBHOOK,
        enabled=True,
        team=[7],
        config={"response_mode": "WAIT"},
    )
    execution = WorkflowExecution.objects.create(
        workflow=workflow,
        workflow_version=1,
        conductor_workflow_id="conductor-1",
        status=WorkflowExecution.Status.RUNNING,
        team=[7],
    )
    mocker.patch("apps.workflow.openapi_api.invoke_trigger", return_value=(execution, True))
    mocker.patch(
        "apps.workflow.permissions.get_permission_rules",
        return_value={"team": [], "instance": [{"id": workflow.id, "permission": ["View", "Operate"]}]},
    )
    conductor = mocker.patch("apps.workflow.openapi_api.ConductorClient").return_value
    conductor.get_execution.return_value = {
        "status": "COMPLETED",
        "output": {},
        "tasks": [{"referenceTaskName": "report", "status": "COMPLETED", "outputData": {"result": {"download_url": "/reports/1"}}}],
    }

    result = openapi_workflow_trigger(
        str(trigger.id),
        "evt-sync-1",
        {"body": {"host": "10.0.0.8"}},
        team=[7],
        user_info={"user": "alice", "domain": "example.com"},
    )

    assert_response_contract("POST workflow/trigger", result)
    assert result == {
        "execution_id": str(execution.id),
        "created": True,
        "status": "SUCCEEDED",
        "response": {"download_url": "/reports/1"},
    }


@pytest.mark.django_db
def test_openapi_wait_webhook_also_requires_instance_operate(mocker):
    workflow = Workflow.objects.create(name="WAIT 只读", team=[7], definition={"tasks": []}, current_version=1, status=Workflow.Status.PUBLISHED)
    trigger = WorkflowTrigger.objects.create(
        workflow=workflow,
        node_key="trigger_webhook",
        name="API",
        trigger_type=WorkflowTrigger.Type.WEBHOOK,
        enabled=True,
        team=[7],
        config={"response_mode": "WAIT"},
    )
    invoke = mocker.patch("apps.workflow.openapi_api.invoke_trigger")
    mocker.patch(
        "apps.workflow.permissions.get_permission_rules",
        return_value={"team": [], "instance": [{"id": workflow.id, "permission": ["View"]}]},
    )

    denied = openapi_workflow_trigger(
        str(trigger.id),
        "evt-wait-view-only",
        {"body": {"host": "10.0.0.8"}},
        team=[7],
        user_info={"user": "alice", "domain": "example.com"},
    )

    assert denied == {"result": False, "message": "缺少流程实例操作权限"}
    invoke.assert_not_called()


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "webhook-test-sessions"}})
@pytest.mark.django_db
def test_webhook_test_session_captures_body_only_for_its_tenant():
    session = create_webhook_test_session(team_id=7, workflow_id=1, node_key="trigger_webhook")

    denied = openapi_workflow_webhook_test(
        session["token"],
        {"host": "other"},
        team=[8],
        user_info={"user": "mallory", "domain": "example.com"},
    )
    allowed = openapi_workflow_webhook_test(
        session["token"],
        {"host": "10.0.0.8", "severity": "critical"},
        team=[7],
        user_info={"user": "alice", "domain": "example.com"},
    )

    assert denied == {"result": False, "message": "Webhook 测试会话不属于调用方组织"}
    assert_response_contract("POST workflow/webhook-test", allowed)
    assert allowed == {"captured": True}
    assert wait_for_webhook_test_event(session["token"], timeout_seconds=0.1) == {"body": {"host": "10.0.0.8", "severity": "critical"}}
