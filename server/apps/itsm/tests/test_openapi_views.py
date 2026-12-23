from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.core.management import call_command

from apps.base.models import UserAPISecret
from apps.core.openapi.dispatcher import dispatch
from apps.core.openapi.identity import CallerIdentity
from apps.core.openapi.registry import default_registry
from apps.core.openapi.renderer import render_traefik_config
from apps.core.openapi.testing import acting_headers, bearer, create_api_tenant, create_system_tenant
from apps.core.openapi.tests.test_renderer import GOOD
from apps.itsm.flowable.client import FlowableError
from apps.itsm.models import FormModel, HandlerGroup, Service, Ticket, TicketLog, TicketTask, Workflow
from apps.system_mgmt.models import Menu, Role, SystemAPIToken, User
from nats_client.registry import default_registry as nats_registry

pytestmark = [pytest.mark.integration, pytest.mark.django_db]

ROOT = "/openapi/v1/itsp/"
TICKETS = ROOT + "tickets"
OPERATE = TICKETS + "/operate"


@pytest.fixture(params=["personal", "system"])
def tenants(request, settings):
    settings.FLOWABLE_PASSWORD = ""
    call_command("init_itsm")
    call_command("init_itsm_itil")
    permissions = ("workflow-View", "form-View", "ticket-View", "ticket-Add", "ticket-Operate")
    menus = [Menu.objects.get_or_create(app="itsp", name=name)[0].pk for name in permissions]
    role = Role.objects.create(name="Dispatcher", app="itsp", menu_list=menus)
    result = []
    token = None
    for team, key in ((601, "itsm_request"), (602, "itsm_incident")):
        username = f"tenant-{team}"
        if request.param == "system":
            user, token = create_system_tenant(team, username=username, plaintext_token=token)
            headers = acting_headers(token, user, team)
        else:
            user, token = create_api_tenant(team, username=username)
            headers = bearer(token)
        User.objects.filter(domain=user.domain, username=username).update(group_list=[team], role_list=[role.pk])
        workflow = Workflow.objects.get(key=key)
        version = workflow.versions.get()
        version.is_published = True
        version.save()
        workflow.current_version = version
        workflow.team = [team]
        workflow.save()
        workflow.form.team = [team]
        workflow.form.save()
        service = workflow.services.get()
        service.handler_group = HandlerGroup.objects.create(name=key, members=[username])
        service.is_enabled = True
        service.visibility = "restricted"
        service.visible_users = [username]
        service.save()
        result.append(SimpleNamespace(team=team, username=username, headers=headers, workflow=workflow, service=service))
    return result


def post(client, url, actor, **data):
    return client.post(url, data, content_type="application/json", **actor.headers)


def test_gateway_coexists_with_external_itsm(monkeypatch):
    monkeypatch.setenv("OPENAPI_AUTH_ADDRESS", "http://server:8000/openapi/v1/_auth")
    monkeypatch.setenv("TEST_ITSM_SECRET", "test-only")
    _, report = render_traefik_config({"itsm": GOOD}, default_registry.services(), allowlist=["itsm-svc"])
    assert report["rendered"] == ["itsm"] and "itsm" not in report["skipped"]
    assert "itsp" in default_registry.services()


def test_unsigned_nats_creation_is_not_registered():
    assert all(handler["name"] != "itsm_create_ticket" for handler in nats_registry.registry.values())


@pytest.mark.parametrize("path", ["forms", "workflows"])
def test_catalog_is_scoped_to_domain_and_team(client, tenants, path):
    model = FormModel if path == "forms" else Workflow
    model.objects.create(key="foreign", name="外域", domain="foreign.example", team=[601, 602])
    for actor in tenants:
        expected = actor.workflow.form if path == "forms" else actor.workflow
        response = client.get(ROOT + path, **actor.headers)
        assert response.status_code == 200
        assert response.json()["data"] == {"count": 1, "items": [{"id": expected.pk, "key": expected.key, "name": expected.name}]}


def test_create_uses_trusted_actor_and_preset_service(client, tenants, settings):
    settings.FLOWABLE_PASSWORD = "test-only"
    with patch("apps.itsm.views.tickets.FlowableClient") as factory:
        engine = factory.return_value
        engine.list_tasks_including_children.return_value = []
        for actor, other in (tenants, reversed(tenants)):
            workflow = actor.workflow
            Workflow.objects.create(key=workflow.key, domain="foreign.example", team=[actor.team])
            workflow.versions.update(process_definition_id=f"{workflow.key}:1")
            engine.start_process.return_value = {"id": f"run-{actor.team}"}
            denied = post(client, TICKETS, other, workflow_key=workflow.key, title="越权")
            assert denied.status_code == 403
            response = post(client, TICKETS, actor, workflow_key=workflow.key, title="工单")
            assert response.status_code == 200
            ticket = Ticket.objects.get(pk=response.json()["data"]["id"])
            assert ticket.creator == actor.username and ticket.domain == workflow.domain
            assert ticket.team == [actor.team] and ticket.service == actor.service and ticket.workflow == workflow
            assert response.json()["data"]["sn"] == ticket.sn
            variables = engine.start_process.call_args.args[2]
            assert variables["initiator"] == actor.username
            assert variables["itsm_assignees_approve"] == [actor.username]
        assert Ticket.objects.count() == engine.start_process.call_count == 2


def test_ticket_list_requires_org_and_personal_visibility(client, tenants):
    for actor, other in (tenants, reversed(tenants)):
        for suffix, domain, team, creator in (
            ("own", "domain.com", actor.team, actor.username),
            ("org", "domain.com", actor.team, "stranger"),
            ("foreign", "foreign.example", actor.team, actor.username),
            ("cross", "domain.com", other.team, actor.username),
        ):
            Ticket.objects.create(workflow=actor.workflow, domain=domain, team=[team], sn=f"{actor.team}-{suffix}", title=suffix, creator=creator)
    for actor in tenants:
        response = client.get(TICKETS, **actor.headers)
        assert response.status_code == 200
        ticket = Ticket.objects.get(sn=f"{actor.team}-own")
        assert response.json()["data"] == {"count": 1, "items": [{"id": ticket.pk, "sn": ticket.sn, "title": "own"}]}


def test_operate_rejects_cross_ticket_tasks_and_wrong_actor(client, tenants):
    for actor in tenants:
        actor.ticket = Ticket.objects.create(
            team=[actor.team],
            sn=str(actor.team),
            workflow=actor.workflow,
            workflow_version=actor.workflow.current_version,
            creator=actor.username,
            form_data={"title": "待处理"},
        )
        actor.task = TicketTask.objects.create(ticket=actor.ticket, node_id="submit", assignee=actor.username)
    for actor, other in (tenants, reversed(tenants)):
        same_org = TicketTask.objects.create(ticket=actor.ticket, node_id="submit", assignee="other")
        other_org = TicketTask.objects.create(ticket=other.ticket, node_id="submit", assignee=actor.username)
        for ticket, task, action in (
            (other.ticket, other_org, "claim"),
            (actor.ticket, other.task, "urge"),
            (actor.ticket, same_org, "claim"),
        ):
            response = post(client, OPERATE, actor, ticket_id=ticket.pk, task_id=task.pk, action=action)
            assert response.status_code == 403
        assert not TicketLog.objects.filter(ticket=actor.ticket).exists()
        other_org.refresh_from_db()
        assert other_org.status == "pending"
        response = post(client, OPERATE, actor, ticket_id=actor.ticket.pk, task_id=actor.task.pk, action="claim")
        assert response.status_code == 200
        actor.task.refresh_from_db()
        assert actor.task.status == "claimed"
        assert TicketLog.objects.get(ticket=actor.ticket, action="claim").operator == actor.username


def test_create_requires_one_authorized_active_service(client, tenants):
    actor, other = tenants
    workflow = actor.workflow
    service = actor.service
    body = {"workflow_key": workflow.key, "title": "请求"}
    second = Service.objects.create(name="另一个", workflow=workflow, team=[actor.team], handler_group=service.handler_group)
    assert post(client, TICKETS, actor, **body).status_code == 400
    second.is_enabled = False
    second.save()
    for field, value in (("is_enabled", False), ("visible_users", []), ("team", [other.team]), ("handler_group", None)):
        original = getattr(service, field)
        setattr(service, field, value)
        service.save()
        assert post(client, TICKETS, actor, **body).status_code in (400, 403)
        setattr(service, field, original)
        service.save()
    workflow.team = []
    workflow.save()
    assert post(client, TICKETS, actor, **body).status_code == 403
    assert not Ticket.objects.exists()


def test_create_rejects_mismatched_or_unpublished_version(client, tenants):
    actor, other = tenants
    workflow = actor.workflow
    body = {"workflow_key": workflow.key, "title": "请求"}
    workflow.current_version = other.workflow.current_version
    workflow.save()
    assert post(client, TICKETS, actor, **body).status_code == 403
    workflow.current_version = workflow.versions.get()
    workflow.save()
    workflow.versions.update(is_published=False)
    assert post(client, TICKETS, actor, **body).status_code == 403
    workflow.versions.update(is_published=True, domain="foreign.example")
    assert post(client, TICKETS, actor, **body).status_code == 403
    assert not Ticket.objects.exists()


def test_unknown_engine_result_preserves_organization(client, tenants, settings):
    actor = tenants[0]
    actor.workflow.versions.update(process_definition_id="test:1")
    settings.FLOWABLE_PASSWORD = "test-only"
    with patch("apps.itsm.views.tickets.FlowableClient") as factory:
        factory.return_value.start_process.side_effect = FlowableError(503, "engine error")
        response = post(client, TICKETS, actor, workflow_key=actor.workflow.key, title="启动待核对")
    assert response.status_code == 400
    ticket = Ticket.objects.get()
    assert ticket.creation_state == "starting" and ticket.team == [actor.team] and ticket.service == actor.service


def test_gateway_denies_missing_role_expired_membership_and_forged_identity(client, tenants):
    actor, other = tenants
    _, token = create_api_tenant(actor.team, username="no-access")
    assert client.get(TICKETS, **bearer(token)).json()["code"] == "PERM_MISSING"
    body = {"workflow_key": actor.workflow.key, "title": "请求"}
    assert post(client, TICKETS, actor, **body, user=other.username, team=[other.team]).json()["code"] == "SCHEMA_INVALID"
    User.objects.filter(username=actor.username).update(group_list=[])
    assert post(client, TICKETS, actor, **body).json()["code"] == "TEAM_OUT_OF_SCOPE"
    assert not Ticket.objects.exists()


def test_gateway_token_scope_denies_unlisted_creation(client, tenants):
    actor = tenants[0]
    scope = {"mode": "allowlist", "endpoints": ["GET itsp/tickets"]}
    UserAPISecret.objects.filter(username=actor.username).update(scope=scope)
    SystemAPIToken.objects.filter(system_id="itsm").update(scope=scope)
    assert client.get(TICKETS, **actor.headers).status_code == 200
    response = post(client, TICKETS, actor, workflow_key=actor.workflow.key, title="请求")
    assert response.json()["code"] == "SCOPE_DENIED"
    assert not Ticket.objects.exists()


@pytest.mark.parametrize("teams", [[], [601, 602], [True]])
def test_gateway_requires_exactly_one_organization(teams):
    identity = CallerIdentity("owner", "domain.com", "jwt", team_ids=teams, permission={"itsp": {"ticket-View"}})
    response = dispatch(identity, default_registry.find("itsp", "tickets", "GET"), {})
    assert response.status_code == 403
