import json
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest

from apps.base.tests.factories import UserFactory
from apps.itsm.flowable.client import FlowableError
from apps.itsm.models import HandlerGroup, Service, Ticket, Workflow, WorkflowVersion
from apps.itsm.models.extend import ScheduledTask
from apps.itsm.services import schedules
from apps.itsm.tasks import schedule_tick
from apps.itsm.tests.test_review_regressions import request
from apps.itsm.views import extend
from apps.system_mgmt.models import Menu, Role, User

pytestmark = pytest.mark.django_db


@pytest.fixture
def workflow():
    workflow = Workflow.objects.create(key="schedule", name="定时建单测试", domain="domain.com")
    version = WorkflowVersion.objects.create(
        workflow=workflow,
        domain=workflow.domain,
        version_no=1,
        is_published=True,
        process_definition_key="schedule-v1",
        design={"nodes": []},
    )
    workflow.current_version = version
    workflow.save()
    return workflow


@pytest.mark.parametrize("case", ["assigned", "ordinary", "ambiguous", "hidden", "revoked", "unconfirmed"])
def test_schedule_tick_rechecks_actor_and_binds_unique_service(workflow, case, settings, monkeypatch):
    settings.FLOWABLE_PASSWORD = "test"
    engine = Mock()
    engine.start_process.return_value = {"id": "instance"}
    engine.list_tasks_including_children.return_value = []
    monkeypatch.setattr("apps.itsm.flowable.client.FlowableClient", Mock(return_value=engine))
    version = workflow.current_version
    if case != "ordinary":
        version.design = {"nodes": [{"id": "dispatch", "type": "approval", "multi": {"mode": "any"}, "assignee": {"source": "service_group"}}]}
    version.process_definition_id = "schedule:1"
    version.save()
    actor = UserFactory(username=f"owner-{case}", domain=workflow.domain)
    menu, _ = Menu.objects.get_or_create(app="itsp", name="ticket-Add")
    role = Role.objects.create(name="申请服务", app="itsp", menu_list=[menu.pk])
    account = User.objects.create(username=actor.username, domain=workflow.domain, role_list=[role.pk])
    handler = User.objects.create(username="operator", domain=workflow.domain)
    group = HandlerGroup.objects.create(name="处理组", members=[handler.username], domain=workflow.domain)
    service = Service.objects.create(
        name="申请", workflow=workflow, domain=workflow.domain, handler_group=group, visibility="restricted", visible_users=[actor.username]
    )
    due = datetime.now(UTC)
    item = ScheduledTask.objects.create(
        name="定时申请",
        created_by=actor.username,
        domain=workflow.domain,
        next_run_at=due,
        action=json.dumps({"task": "create_ticket", "workflow_id": workflow.id, "mode": "once", "once_at": due.isoformat()}),
    )
    schedules._claim(item.pk, due)
    if case == "ambiguous":
        Service.objects.create(name="另一个", workflow=workflow, domain=workflow.domain, handler_group=group)
    elif case == "hidden":
        service.visible_users = []
        service.save()
    elif case == "revoked":
        account.role_list = []
        account.save()
    elif case == "unconfirmed":
        engine.start_process.side_effect = FlowableError(503, "lost reply")

    assert schedule_tick() == {"runs": 1}
    assert schedule_tick() == {"runs": 0}
    run = item.runs.get()
    if case in {"ambiguous", "hidden", "revoked"}:
        assert run.status == "failed" and not run.ticket_id
        assert not Ticket.objects.exists()
        engine.start_process.assert_not_called()
        return
    assert run.status == ("failed" if case == "unconfirmed" else "succeeded")
    assert run.ticket.service == (None if case == "ordinary" else service)
    assert run.ticket.creation_key == f"schedule-{run.pk}"
    engine.start_process.assert_called_once()
    if case != "ordinary":
        assert engine.start_process.call_args.args[2]["itsm_assignees_dispatch"] == ["operator"]


@pytest.mark.parametrize("mode", ["once", "cron"])
def test_schedule_has_one_ticket_per_slot(workflow, mode):
    now = datetime(2026, 11, 19, 9, tzinfo=UTC)
    due = now + timedelta(minutes=1)
    item = ScheduledTask.objects.create(
        name="定时建单",
        domain=workflow.domain,
        created_by="owner",
        cron="* * * * *",
        action=json.dumps({"task": "create_ticket", "workflow_id": workflow.id, "mode": mode, "once_at": due.isoformat()}),
    )
    schedules.register_schedule(item, now=now)
    service = Mock()
    service.create.side_effect = lambda version, data, creator, creation_key, service: Ticket.objects.create(
        sn=f"RUN-{Ticket.objects.count()}",
        title=data["title"],
        creator=creator,
        domain=workflow.domain,
        workflow=workflow,
        workflow_version=version,
        service=service,
        process_instance_id="flowable",
    )
    service_for = Mock(return_value=(service, None))
    assert schedules.run_due(service_for, now=now) == 0
    assert schedules.run_due(service_for, now=due) == 1
    assert schedules.run_due(service_for, now=due) == 0
    ScheduledTask.objects.filter(pk=item.pk).update(next_run_at=due)
    assert schedules.run_due(service_for, now=due) == 0
    assert schedules.run_due(service_for, now=due + timedelta(minutes=1)) == (1 if mode == "cron" else 0)
    assert item.runs.filter(status="succeeded", ticket__isnull=False).count() == (2 if mode == "cron" else 1)


def test_schedule_uncertain_start_is_recorded_without_second_attempt(workflow):
    now = datetime(2026, 11, 19, 9, tzinfo=UTC)
    item = ScheduledTask.objects.create(
        name="建单失败",
        domain=workflow.domain,
        created_by="owner",
        cron="* * * * *",
        action=json.dumps({"task": "create_ticket", "workflow_id": workflow.id, "mode": "cron"}),
    )
    schedules.register_schedule(item, now=now)
    service = Mock()
    service.create.side_effect = FlowableError(503, "private")
    due = now + timedelta(minutes=1)
    service_for = Mock(return_value=(service, None))
    assert schedules.run_due(service_for, now=due) == 1
    assert schedules.run_due(service_for, now=due) == 0
    service.create.assert_called_once()
    assert item.runs.get().status == "failed"
    assert "private" not in item.runs.get().message


def test_schedule_validation_and_execution_history_permissions(workflow):
    action = {"task": "create_ticket", "workflow_id": workflow.id, "mode": "cron"}
    body = {"name": "定时", "cron": "invalid", "action": json.dumps(action)}
    actor = ["rule-Add", "rule-View", "ticket-Add"]
    assert extend.resources(request("post", body, username="owner", permissions=["rule-Add"]), "schedules").status_code == 403
    assert extend.resources(request("post", body, username="owner", permissions=actor), "schedules").status_code == 400
    assert (
        extend.resources(request("post", {**body, "cron": "* * * * *"}, username="owner", permissions=actor, domain="other"), "schedules").status_code
        == 400
    )
    assert not ScheduledTask.objects.exists()
    assert extend.resources(request("post", {**body, "cron": "* * * * *"}, username="owner", permissions=actor), "schedules").status_code == 200
    item = ScheduledTask.objects.get()
    ticket = Ticket.objects.create(
        sn="AUDIT",
        title="定时",
        domain=workflow.domain,
        creator="owner",
        workflow=workflow,
        workflow_version=workflow.current_version,
    )
    item.runs.create(schedule_name=item.name, due_at=item.next_run_at, status="succeeded", ticket=ticket, domain=item.domain)
    assert json.loads(extend.schedule_runs(request(permissions=actor)).content)["data"]["items"][0]["ticket_id"] is None
    assert json.loads(extend.schedule_runs(request(permissions=actor, domain="other")).content)["data"]["count"] == 0
    allowed = request(username="owner", permissions=[*actor, "ticket-View"])
    assert json.loads(extend.schedule_runs(allowed).content)["data"]["items"][0]["ticket_id"] == ticket.id
