import importlib
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.apps import apps
from django.db import connection

from apps.itsm.flowable.validator import validate_design
from apps.itsm.models import AutoExecution, Service, Workflow, WorkflowVersion
from apps.itsm.serializers.service import ServiceSerializer
from apps.itsm.services.auto_runner import run_auto_action
from apps.itsm.tests.test_review_regressions import request
from apps.itsm.views.ticket_operations import run_auto


def design(kind):
    return {
        "nodes": [
            {"id": "start", "type": "start"},
            {"id": "action", "type": "auto", "auto": {"kind": kind}},
            {"id": "end", "type": "end"},
        ],
        "edges": [{"from": "start", "to": "action"}, {"from": "action", "to": "end"}],
    }


@pytest.mark.parametrize("kind", ["job", "workflow", "cmdb"])
def test_retired_actions_cannot_be_published(kind):
    assert any("已停用" in error for error in validate_design(design(kind)))


def test_malformed_action_is_rejected_without_server_error():
    assert any("已停用" in error for error in validate_design(design(["job"])))


@pytest.mark.django_db
@pytest.mark.parametrize("kind", ["job", "workflow", "cmdb"])
def test_retired_actions_cannot_be_reenabled_or_run(kind):
    workflow = Workflow.objects.create(key=f"retired_{kind}", name=kind)
    version = WorkflowVersion.objects.create(workflow=workflow, version_no=1, is_published=True, design=design(kind))
    workflow.current_version = version
    workflow.save(update_fields=["current_version"])
    service = Service.objects.create(workflow=workflow, name=kind, is_enabled=False)
    serializer = ServiceSerializer(service, data={"is_enabled": True}, partial=True, context={"domain": service.domain})
    assert not serializer.is_valid() and "已停用" in str(serializer.errors)
    with patch("apps.job_mgmt.nats_api.job_script_execute") as job, patch("apps.workflow.services.runtime.start_execution") as start:
        status, _ = run_auto_action(SimpleNamespace(domain=service.domain, sn="REQ1"), kind, {"target_list": [1], "team": [1]}, "admin")
    assert status == "skipped"
    job.assert_not_called()
    start.assert_not_called()


@pytest.mark.django_db
def test_missing_platform_api_cannot_be_reenabled(monkeypatch):
    from apps.core.openapi.registry import default_registry

    monkeypatch.setattr(default_registry, "find", lambda *args: None)
    workflow = Workflow.objects.create(key="removed_api", name="接口下线")
    version = WorkflowVersion.objects.create(
        workflow=workflow,
        version_no=1,
        is_published=True,
        design={
            "form_schema": {
                "fields": [
                    {
                        "key": "group",
                        "children": [{"key": "choice", "fetch": {"snapshot": {"kind": "api", "config": {"path": "itsm/removed", "method": "GET"}}}}],
                    }
                ]
            }
        },
    )
    workflow.current_version = version
    workflow.save(update_fields=["current_version"])
    service = Service.objects.create(workflow=workflow, name="接口下线", is_enabled=False)
    serializer = ServiceSerializer(service, data={"is_enabled": True}, partial=True, context={"domain": service.domain})
    assert not serializer.is_valid() and "下线" in str(serializer.errors)


@pytest.mark.django_db
@pytest.mark.parametrize("kind", ["job", "workflow", "cmdb", "job_template", ["job"]])
def test_manual_auto_endpoint_rejects_retired_and_template_actions(kind):
    with patch("apps.itsm.views.ticket_operations.get_ticket", return_value=SimpleNamespace(id=1)), patch(
        "apps.itsm.services.auto_runner.run_auto_action"
    ) as execute:
        response = run_auto(request("post", {"kind": kind}, permissions=["ticket-Operate", "workflow-Edit"]), 1)
    assert response.status_code == 400
    execute.assert_not_called()
    assert not AutoExecution.objects.exists()


@pytest.mark.django_db
def test_new_migration_disables_existing_unsafe_services(monkeypatch):
    from apps.core.openapi.registry import default_registry

    monkeypatch.setattr(default_registry, "find", lambda service, path, method: None if path == "removed" else object())
    cases = [
        ("legacy", {"nodes": [{"type": "auto", "auto": {"kind": "job"}}]}),
        ("api", {"form_schema": {"fields": [{"fetch": {"snapshot": {"kind": "api", "config": {"path": "itsm/removed"}}}}]}}),
        ("valid", {"nodes": [{"type": "auto", "auto": {"kind": "job_template"}}]}),
    ]
    services = []
    for key, value in cases:
        workflow = Workflow.objects.create(key=f"migrate_{key}", name=key)
        version = WorkflowVersion.objects.create(workflow=workflow, version_no=1, is_published=True, design=value)
        workflow.current_version = version
        workflow.save(update_fields=["current_version"])
        services.append(Service.objects.create(workflow=workflow, name=key, is_enabled=True))
    migration = importlib.import_module("apps.itsm.migrations.0033_disable_unsafe_services")
    migration.disable_unsafe_services(apps, SimpleNamespace(connection=connection))
    migration.disable_unsafe_services(apps, SimpleNamespace(connection=connection))
    assert [Service.objects.get(pk=item.pk).is_enabled for item in services] == [False, False, True]
