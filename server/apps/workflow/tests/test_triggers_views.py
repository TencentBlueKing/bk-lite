from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.workflow.models import TriggerInvocation, Workflow, WorkflowExecution, WorkflowTrigger, WorkflowVersion
from apps.workflow.services.conductor import ConductorUnavailable
from apps.workflow.services.schedules import bind_published_schedules
from apps.workflow.services.triggers import invoke_trigger, run_due_cron_triggers
from apps.workflow.views import WorkflowTriggerViewSet


@pytest.fixture
def trigger_admin(db):
    return get_user_model().objects.create(username="trigger-admin", domain="example.com", is_superuser=True)


def _request(method, path, user, data=None, *, team=7):
    request = getattr(APIRequestFactory(), method)(
        path,
        data or {},
        format="json",
        HTTP_COOKIE=f"current_team={team}",
    )
    force_authenticate(request, user=user)
    return request


def _workflow():
    definition = {
        "tasks": [
            {
                "name": "bklite_notification",
                "taskReferenceName": "passthrough",
                "type": "SIMPLE",
                "inputParameters": {
                    "notification_type": "EMAIL",
                    "channel_id": 1,
                    "recipients": ["ops@example.com"],
                    "title": "Webhook 通知",
                    "body": "${workflow.input.message}",
                },
            }
        ]
    }
    workflow = Workflow.objects.create(
        name="Webhook 流程",
        team=[7],
        definition=definition,
        current_version=1,
        status=Workflow.Status.PUBLISHED,
        enabled=True,
        canvas_metadata={
            "input_schema": {
                "type": "object",
                "properties": {"message": {"type": "string"}},
                "required": ["message"],
            }
        },
    )
    WorkflowVersion.objects.create(
        workflow=workflow,
        version=1,
        definition=definition,
        canvas_metadata=workflow.canvas_metadata,
    )
    return workflow


@pytest.mark.django_db
def test_trigger_is_managed_by_workflow_draft_and_duplicate_invocation_is_idempotent(trigger_admin, mocker):
    workflow = _workflow()
    create = WorkflowTriggerViewSet.as_view({"post": "create"})
    created = create(
        _request(
            "post",
            "/triggers/",
            trigger_admin,
            {
                "workflow": workflow.id,
                "name": "发布回调",
                "trigger_type": "WEBHOOK",
                "enabled": True,
                "idempotency_window_seconds": 3600,
            },
        )
    )
    assert created.status_code == 405
    trigger = WorkflowTrigger.objects.create(
        workflow=workflow,
        name="发布回调",
        trigger_type=WorkflowTrigger.Type.WEBHOOK,
        enabled=True,
        team=[7],
        idempotency_window_seconds=3600,
    )
    conductor = mocker.patch("apps.workflow.services.triggers.ConductorClient").return_value
    conductor.start_workflow.return_value = "triggered-conductor-1"
    invoke = WorkflowTriggerViewSet.as_view({"post": "invoke"})

    first = invoke(
        _request(
            "post",
            f"/triggers/{trigger.id}/invoke/",
            trigger_admin,
            {"idempotency_key": "event-42", "inputs": {"message": "deploy"}},
        ),
        pk=trigger.id,
    )
    duplicate = invoke(
        _request(
            "post",
            f"/triggers/{trigger.id}/invoke/",
            trigger_admin,
            {"idempotency_key": "event-42", "inputs": {"message": "deploy"}},
        ),
        pk=trigger.id,
    )

    assert first.status_code == 201
    assert duplicate.status_code == 200
    assert duplicate.data["id"] == first.data["id"]
    assert conductor.start_workflow.call_count == 1


@pytest.mark.django_db
def test_different_triggers_of_same_workflow_create_independent_execution_records(trigger_admin, mocker):
    workflow = _workflow()
    form_trigger = WorkflowTrigger.objects.create(
        workflow=workflow,
        node_key="trigger_form",
        name="人工表单",
        trigger_type=WorkflowTrigger.Type.FORM,
        enabled=True,
        team=[7],
    )
    webhook_trigger = WorkflowTrigger.objects.create(
        workflow=workflow,
        node_key="trigger_webhook",
        name="告警 Webhook",
        trigger_type=WorkflowTrigger.Type.WEBHOOK,
        enabled=True,
        team=[7],
    )
    conductor = mocker.patch("apps.workflow.services.triggers.ConductorClient").return_value
    conductor.start_workflow.side_effect = ["conductor-form", "conductor-webhook"]
    invoke = WorkflowTriggerViewSet.as_view({"post": "invoke"})

    form_response = invoke(
        _request(
            "post",
            f"/triggers/{form_trigger.id}/invoke/",
            trigger_admin,
            {"inputs": {"message": "manual"}},
        ),
        pk=form_trigger.id,
    )
    webhook_response = invoke(
        _request(
            "post",
            f"/triggers/{webhook_trigger.id}/invoke/",
            trigger_admin,
            {"idempotency_key": "alert-42", "inputs": {"message": "alert"}},
        ),
        pk=webhook_trigger.id,
    )

    assert form_response.status_code == 201
    assert webhook_response.status_code == 201
    assert form_response.data["id"] != webhook_response.data["id"]
    assert {(item.trigger_type, item.trigger_id, item.input["message"]) for item in WorkflowExecution.objects.filter(workflow=workflow)} == {
        (WorkflowTrigger.Type.FORM, str(form_trigger.id), "manual"),
        (WorkflowTrigger.Type.WEBHOOK, str(webhook_trigger.id), "alert"),
    }
    assert conductor.start_workflow.call_count == 2


@pytest.mark.django_db
def test_trigger_cannot_be_created_outside_workflow_editor(trigger_admin):
    workflow = _workflow()
    create = WorkflowTriggerViewSet.as_view({"post": "create"})

    response = create(
        _request(
            "post",
            "/triggers/",
            trigger_admin,
            {
                "workflow": workflow.id,
                "name": "无效计划",
                "trigger_type": "CRON",
                "enabled": True,
                "config": {"expression": "not-a-cron", "timezone": "Asia/Shanghai"},
            },
        )
    )

    assert response.status_code == 405


@pytest.mark.django_db
def test_schedule_preview_uses_authenticated_user_timezone_without_registering_trigger(trigger_admin):
    trigger_admin.timezone = "Asia/Shanghai"
    preview = WorkflowTriggerViewSet.as_view({"post": "schedule_preview"})
    before = WorkflowTrigger.objects.count()

    response = preview(
        _request(
            "post",
            "/triggers/schedule-preview/",
            trigger_admin,
            {
                "config": {
                    "frequency": "daily",
                    "time": ["09:00", "18:30"],
                    "timezone": "UTC",
                },
                "count": 3,
            },
        )
    )

    assert response.status_code == 200
    assert response.data["timezone"] == "Asia/Shanghai"
    assert response.data["expressions"] == ["0 9 * * *", "30 18 * * *"]
    assert len(response.data["next_runs"]) == 3
    assert response.data["test_output"]["test"] is True
    assert response.data["test_output"]["timezone"] == "Asia/Shanghai"
    assert response.data["test_output"]["schedule"] == ["0 9 * * *", "30 18 * * *"]
    assert WorkflowTrigger.objects.count() == before


@pytest.mark.django_db
def test_schedule_preview_rejects_invalid_structured_config(trigger_admin):
    preview = WorkflowTriggerViewSet.as_view({"post": "schedule_preview"})

    response = preview(
        _request(
            "post",
            "/triggers/schedule-preview/",
            trigger_admin,
            {"config": {"frequency": "weekly", "time": ["09:00"], "weekdays": []}},
        )
    )

    assert response.status_code == 400
    assert "weekdays" in response.data["detail"]


@pytest.mark.django_db
def test_nats_test_session_uses_saved_draft_and_returns_captured_payload(trigger_admin, mocker):
    workflow = _workflow()
    workflow.canvas_metadata = {
        "trigger_nodes": [
            {
                "id": "trigger_nats",
                "name": "事件触发器（NATS）",
                "trigger_type": "NATS",
                "input_schema": {},
                "config": {},
            }
        ]
    }
    workflow.save(update_fields=("canvas_metadata", "updated_at"))
    create_session = WorkflowTriggerViewSet.as_view({"post": "nats_test_session"})
    listen = WorkflowTriggerViewSet.as_view({"post": "nats_test_listen"})

    created = create_session(
        _request(
            "post",
            "/triggers/nats-test-session/",
            trigger_admin,
            {"workflow_id": workflow.id, "node_key": "trigger_nats"},
        )
    )

    assert created.status_code == 200
    assert created.data["subject"].startswith(f"bklite.workflow.test.{workflow.id}.trigger_nats.")
    wait = mocker.patch(
        "apps.workflow.views.wait_for_nats_test_event",
        return_value={
            "event": {
                "event_id": "evt-1",
                "occurred_at": "2026-09-18T10:00:00Z",
                "producer": "job-platform",
                "payload": {"status": "SUCCESS"},
            },
            "inputs": {"status": "SUCCESS"},
        },
    )

    captured = listen(
        _request(
            "post",
            "/triggers/nats-test-listen/",
            trigger_admin,
            {"token": created.data["token"]},
        )
    )

    assert captured.status_code == 200
    assert captured.data["inputs"] == {"status": "SUCCESS"}
    wait.assert_called_once_with(created.data["subject"])


@pytest.mark.django_db
def test_webhook_test_session_uses_saved_draft_and_returns_captured_body(trigger_admin, mocker):
    workflow = _workflow()
    workflow.canvas_metadata = {
        "trigger_nodes": [
            {
                "id": "trigger_webhook",
                "name": "Webhook 触发器",
                "trigger_type": "WEBHOOK",
                "input_schema": {},
                "config": {"response_mode": "IMMEDIATE"},
            }
        ]
    }
    workflow.save(update_fields=("canvas_metadata", "updated_at"))
    create_session = WorkflowTriggerViewSet.as_view({"post": "webhook_test_session"})
    listen = WorkflowTriggerViewSet.as_view({"post": "webhook_test_listen"})

    created = create_session(
        _request(
            "post",
            "/triggers/webhook-test-session/",
            trigger_admin,
            {"workflow_id": workflow.id, "node_key": "trigger_webhook"},
        )
    )

    assert created.status_code == 200
    assert created.data["timeout_seconds"] == 60
    wait = mocker.patch(
        "apps.workflow.views.wait_for_webhook_test_event",
        return_value={"body": {"host": "10.0.0.8", "severity": "critical"}},
    )

    captured = listen(
        _request(
            "post",
            "/triggers/webhook-test-listen/",
            trigger_admin,
            {"token": created.data["token"]},
        )
    )

    assert captured.status_code == 200
    assert captured.data == {"body": {"host": "10.0.0.8", "severity": "critical"}}
    wait.assert_called_once_with(created.data["token"])


@pytest.mark.django_db
def test_published_schedule_captures_server_resolved_timezone_without_mutating_draft(trigger_admin):
    from apps.system_mgmt.models import Group

    Group.objects.create(id=7, name="team")
    trigger_admin.timezone = "Asia/Shanghai"
    draft = {
        "trigger_nodes": [
            {
                "id": "trigger_schedule",
                "trigger_type": "SCHEDULE",
                "config": {"frequency": "weekly", "time": ["09:05"], "weekdays": [1, 5], "timezone": "UTC"},
            }
        ]
    }

    published = bind_published_schedules(draft, user=trigger_admin, current_team=7)

    assert published["trigger_nodes"][0]["config"] == {
        "frequency": "weekly",
        "time": ["09:05"],
        "weekdays": [1, 5],
        "expressions": ["5 9 * * 1,5"],
        "expression": "5 9 * * 1,5",
        "execution_username": trigger_admin.username,
        "execution_team_id": 7,
        "timezone": "Asia/Shanghai",
    }
    assert draft["trigger_nodes"][0]["config"]["timezone"] == "UTC"


@pytest.mark.django_db
def test_form_trigger_detail_is_tenant_scoped_for_generated_form(trigger_admin):
    workflow = _workflow()
    trigger = WorkflowTrigger.objects.create(
        workflow=workflow,
        node_key="trigger_form",
        name="巡检表单",
        trigger_type=WorkflowTrigger.Type.FORM,
        enabled=True,
        team=[7],
        input_schema={"type": "object", "properties": {"hostname": {"type": "string"}}},
    )
    retrieve = WorkflowTriggerViewSet.as_view({"get": "retrieve"})

    visible = retrieve(_request("get", f"/triggers/{trigger.id}/", trigger_admin), pk=trigger.id)
    other_team_request = _request("get", f"/triggers/{trigger.id}/", trigger_admin, team=8)
    hidden = retrieve(other_team_request, pk=trigger.id)

    assert visible.status_code == 200
    assert visible.data["node_key"] == "trigger_form"
    assert visible.data["input_schema"]["properties"]["hostname"]["type"] == "string"
    assert hidden.status_code == 404


@pytest.mark.django_db
def test_expired_idempotency_key_can_start_a_new_execution(trigger_admin, mocker):
    workflow = _workflow()
    trigger = WorkflowTrigger.objects.create(
        workflow=workflow,
        name="Webhook",
        trigger_type=WorkflowTrigger.Type.WEBHOOK,
        enabled=True,
        team=[7],
        idempotency_window_seconds=60,
    )
    conductor = mocker.Mock()
    conductor.start_workflow.side_effect = ["execution-1", "execution-2"]
    first, created = invoke_trigger(
        trigger,
        inputs={"message": "one"},
        idempotency_key="reusable-key",
        started_by="trigger-admin",
        domain="example.com",
        client=conductor,
    )
    assert created is True
    TriggerInvocation.objects.filter(trigger=trigger).update(expires_at=timezone.now() - timedelta(seconds=1))

    second, created_again = invoke_trigger(
        trigger,
        inputs={"message": "two"},
        idempotency_key="reusable-key",
        started_by="trigger-admin",
        domain="example.com",
        client=conductor,
    )

    assert created_again is True
    assert second.id != first.id
    assert conductor.start_workflow.call_count == 2


@pytest.mark.django_db
def test_invoke_trigger_keeps_idempotency_bound_when_start_result_is_unknown(trigger_admin, mocker):
    workflow = _workflow()
    trigger = WorkflowTrigger.objects.create(
        workflow=workflow,
        name="Webhook",
        trigger_type=WorkflowTrigger.Type.WEBHOOK,
        enabled=True,
        team=[7],
        idempotency_window_seconds=60,
    )
    conductor = mocker.Mock()
    conductor.start_workflow.side_effect = ConductorUnavailable("lost response")
    conductor.find_workflow_ids_by_correlation_id.return_value = ["recovered-1"]

    with pytest.raises(ConductorUnavailable):
        invoke_trigger(
            trigger,
            inputs={"message": "one"},
            idempotency_key="unknown-key",
            started_by="trigger-admin",
            domain="example.com",
            client=conductor,
        )

    invocation = TriggerInvocation.objects.get(trigger=trigger, idempotency_key="unknown-key")
    assert invocation.execution_id is not None
    first_execution = invocation.execution
    assert first_execution.status == WorkflowExecution.Status.UNKNOWN

    recovered, created_again = invoke_trigger(
        trigger,
        inputs={"message": "one"},
        idempotency_key="unknown-key",
        started_by="trigger-admin",
        domain="example.com",
        client=conductor,
    )

    assert created_again is False
    assert recovered.id == first_execution.id
    assert recovered.status == WorkflowExecution.Status.RUNNING
    assert recovered.conductor_workflow_id == "recovered-1"
    assert conductor.start_workflow.call_count == 1


@pytest.mark.django_db(transaction=True)
def test_invoke_trigger_starts_conductor_outside_open_transaction(trigger_admin, mocker):
    from django.db import connection

    workflow = _workflow()
    trigger = WorkflowTrigger.objects.create(
        workflow=workflow,
        name="Webhook",
        trigger_type=WorkflowTrigger.Type.WEBHOOK,
        enabled=True,
        team=[7],
        idempotency_window_seconds=60,
    )
    conductor = mocker.Mock()

    def assert_outside_transaction(*_args, **_kwargs):
        assert connection.in_atomic_block is False
        return "execution-outside"

    conductor.start_workflow.side_effect = assert_outside_transaction

    execution, created = invoke_trigger(
        trigger,
        inputs={"message": "one"},
        idempotency_key="outside-tx",
        started_by="trigger-admin",
        domain="example.com",
        client=conductor,
    )

    assert created is True
    assert execution.conductor_workflow_id == "execution-outside"
    assert TriggerInvocation.objects.get(trigger=trigger, idempotency_key="outside-tx").execution_id == execution.id


@pytest.mark.django_db
def test_due_cron_trigger_runs_once_and_moves_next_run_forward(mocker):
    workflow = _workflow()
    now = timezone.now()
    trigger = WorkflowTrigger.objects.create(
        workflow=workflow,
        name="每分钟",
        trigger_type=WorkflowTrigger.Type.SCHEDULE,
        enabled=True,
        team=[7],
        default_inputs={"message": "scheduled"},
        config={"expression": "* * * * *", "timezone": "Asia/Shanghai"},
        next_run_at=now - timedelta(seconds=1),
    )
    conductor = mocker.patch("apps.workflow.services.triggers.ConductorClient").return_value
    conductor.start_workflow.return_value = "cron-execution-1"

    first = run_due_cron_triggers(now=now)
    second = run_due_cron_triggers(now=now)

    trigger.refresh_from_db()
    assert first == {"succeeded": 1, "skipped": 0, "failed": 0}
    assert second == {"succeeded": 0, "skipped": 0, "failed": 0}
    assert trigger.next_run_at > now
    assert conductor.start_workflow.call_count == 1
    legacy_run = WorkflowExecution.objects.get(workflow=workflow)
    assert legacy_run.started_by == "workflow-scheduler"
    assert legacy_run.caller_identity is None


@pytest.mark.django_db
def test_due_cron_trigger_starts_independent_execution_when_same_workflow_is_still_active(mocker):
    workflow = _workflow()
    now = timezone.now()
    trigger = WorkflowTrigger.objects.create(
        workflow=workflow,
        name="每分钟",
        trigger_type=WorkflowTrigger.Type.SCHEDULE,
        enabled=True,
        team=[7],
        default_inputs={"message": "scheduled"},
        config={"expression": "* * * * *", "timezone": "Asia/Shanghai"},
        next_run_at=now - timedelta(seconds=1),
    )
    WorkflowExecution.objects.create(
        workflow=workflow,
        workflow_version=1,
        status=WorkflowExecution.Status.RUNNING,
        team=[7],
        started_by="workflow-scheduler",
    )
    conductor = mocker.patch("apps.workflow.services.triggers.ConductorClient").return_value
    conductor.start_workflow.return_value = "cron-execution-while-active"

    summary = run_due_cron_triggers(now=now)

    trigger.refresh_from_db()
    assert summary == {"succeeded": 1, "skipped": 0, "failed": 0}
    assert trigger.next_run_at > now
    conductor.start_workflow.assert_called_once()
    executions = WorkflowExecution.objects.filter(workflow=workflow).order_by("created_at")
    assert executions.count() == 2
    assert executions.last().trigger_type == WorkflowTrigger.Type.SCHEDULE
    assert executions.last().trigger_id == str(trigger.id)


@pytest.mark.django_db
@pytest.mark.parametrize(("username", "team"), [("bob", 7), ("alice", 8)])
def test_authenticated_trigger_replay_is_bound_to_account_and_execution_team(mocker, username, team):
    from apps.workflow.services.triggers import TriggerConflict

    workflow = _workflow()
    workflow.team = [7, 8]
    workflow.save()
    trigger = WorkflowTrigger.objects.create(workflow=workflow, trigger_type="WEBHOOK", enabled=True, team=[7, 8])
    conductor = mocker.Mock()
    conductor.start_workflow.return_value = "triggered-once"

    def invoke(user, selected_team):
        return invoke_trigger(
            trigger,
            inputs={"message": "event"},
            idempotency_key="event",
            started_by=user,
            domain="example.com",
            client=conductor,
            caller_identity={"username": user, "domain": "example.com", "team_id": selected_team, "include_children": False},
        )

    original, created = invoke("alice", 7)
    assert created
    with pytest.raises(TriggerConflict):
        invoke(username, team)
    replayed, created = invoke("alice", 7)
    assert replayed.pk == original.pk and not created
    conductor.start_workflow.assert_called_once()


@pytest.mark.django_db
@pytest.mark.parametrize("channel", ["nats", "webhook"])
@pytest.mark.parametrize("scenario, status_code", [("cross_team", 403), ("wrong_channel", 400), ("changed", 400), ("timeout", 408), ("invalid", 400)])
def test_trigger_listen_rechecks_session_and_current_draft(trigger_admin, mocker, channel, scenario, status_code):
    from apps.workflow import views

    workflow = _workflow()
    node = {"id": "event", "trigger_type": channel.upper()}
    workflow.canvas_metadata = {"trigger_nodes": [node]}
    workflow.save(update_fields=("canvas_metadata",))
    other = "webhook" if channel == "nats" else "nats"
    source = other if scenario == "wrong_channel" else channel
    create = getattr(views, f"create_{source}_test_session")
    session = create(team_id=8 if scenario == "cross_team" else 7, workflow_id=workflow.pk, node_key="event")
    if scenario == "changed":
        node["trigger_type"] = other.upper()
        workflow.save(update_fields=("canvas_metadata",))

    timeout = views.NatsTestTimeout if channel == "nats" else views.WebhookTestTimeout
    invalid = views.NatsTestSessionError if channel == "nats" else views.WebhookTestSessionError
    wait = mocker.patch(f"apps.workflow.views.wait_for_{channel}_test_event", side_effect=(timeout if scenario == "timeout" else invalid)("test"))
    listen = WorkflowTriggerViewSet.as_view({"post": f"{channel}_test_listen"})
    response = listen(_request("post", f"/triggers/{channel}-test-listen/", trigger_admin, {"token": session["token"]}))

    assert response.status_code == status_code
    assert set(response.data) == {"detail"}
    if scenario in {"invalid", "timeout"}:
        wait.assert_called_once_with(session["subject"] if channel == "nats" else session["token"])
    else:
        wait.assert_not_called()
