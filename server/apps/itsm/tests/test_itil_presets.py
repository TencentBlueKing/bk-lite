from unittest.mock import patch

import pytest
from django.core.management import call_command

from apps.itsm.flowable.client import FlowableError
from apps.itsm.models import FormModel, Service, Workflow, WorkflowVersion
from apps.itsm.services.ticket.service import workflow_schema
from apps.itsm.tests.test_review_regressions import request
from apps.itsm.views.api import publish_workflow

pytestmark = pytest.mark.django_db


@pytest.fixture
def engine(settings):
    settings.FLOWABLE_PASSWORD = "test-only"
    with patch("apps.itsm.flowable.client.FlowableClient.deploy_bpmn") as deploy, patch(
        "apps.itsm.flowable.client.FlowableClient.definition_for_deployment"
    ) as definition:
        deploy.side_effect = lambda key, xml: {"id": f"deployment-{key}"}
        definition.side_effect = lambda deployment, key: f"{key}:1"
        yield deploy, definition


def publish(workflow):
    return publish_workflow(request("post", permissions=["workflow-Publish", "form-Publish"]), workflow.pk)


def test_batch_init_only_seeds_drafts_even_when_engine_is_configured(engine):
    deploy, definition = engine
    call_command("batch_init", apps="itsm")
    call_command("batch_init", apps="itsm")
    assert FormModel.objects.count() == Workflow.objects.count() == Service.objects.count() == 3
    assert not Service.objects.filter(is_enabled=True).exists()
    for workflow in Workflow.objects.select_related("form__current_version", "current_version"):
        version = workflow.versions.get()
        assert workflow.form.current_version.is_published
        assert workflow.current_version is None and not version.is_published
        assert version.version_no == 1 and not version.flowable_deployment_id
        assert version.design["form_model_id"] == workflow.form_id
        assert version.design["form_schema"] == workflow.form.current_version.schema
        fields = {field["key"]: field for field in workflow_schema(version)["fields"]}
        assert fields["title"]["required"] and fields["description"]["type"] == "textarea"
        assert {fields[key]["fetch"]["resource_key"] for key in ("priority", "impact")} == {"priority", "impact"}
        for node in version.design["nodes"]:
            if node["id"] in {"approve", "handle"}:
                assert node["assignee"] == {"source": "service_group", "value": []}
                assert not node.get("fallback")
    deploy.assert_not_called()
    definition.assert_not_called()


def test_install_does_not_publish_or_overwrite_an_administrator_draft(engine):
    deploy, _ = engine
    call_command("init_itsm_itil")
    req = Workflow.objects.get(key="itsm_request")
    assert publish(req).status_code == 200
    req.refresh_from_db()
    existing = req.current_version
    edited = {**existing.design, "settings": {"draft_note": "处理中"}}
    draft = WorkflowVersion.objects.create(workflow=req, version_no=2, design=edited, created_by="designer", domain=req.domain)
    call_command("init_itsm_itil")
    req.refresh_from_db()
    draft.refresh_from_db()
    assert req.current_version_id == existing.pk
    assert not draft.is_published and draft.design == edited
    assert deploy.call_count == 1
    assert FormModel.objects.count() == 3
    assert WorkflowVersion.objects.count() == 4


def test_unpublished_first_version_is_also_preserved_on_rerun(engine, settings):
    settings.FLOWABLE_PASSWORD = ""
    call_command("init_itsm_itil")
    req = Workflow.objects.get(key="itsm_request")
    draft = req.versions.get()
    modified = {**draft.design, "notes": "待管理员审核"}
    draft.design = modified
    draft.save()
    settings.FLOWABLE_PASSWORD = "test-only"
    call_command("init_itsm_itil")
    draft.refresh_from_db()
    assert req.versions.count() == 1 and draft.design == modified
    assert not draft.is_published
    assert not Workflow.objects.filter(current_version__isnull=False).exists()
    deploy, _ = engine
    deploy.assert_not_called()


def test_standalone_itil_install_initializes_referenced_dictionary_options(settings):
    from apps.itsm.models import DataDictionary

    settings.FLOWABLE_PASSWORD = ""
    call_command("init_itsm_itil")
    assert set(DataDictionary.objects.get(key="priority").items.values_list("key", flat=True)) == {"P1", "P2", "P3", "P4"}
    assert set(DataDictionary.objects.get(key="impact").items.values_list("key", flat=True)) == {"高", "中", "低"}


def test_explicit_publish_reuses_deployment_after_lookup_failure_and_restart(engine):
    deploy, definition = engine
    call_command("init_itsm_itil")
    workflow = Workflow.objects.get(key="itsm_request")
    definition.side_effect = FlowableError(503, "")
    assert publish(workflow).status_code == 502
    draft = workflow.versions.get()
    assert workflow.current_version is None and not draft.is_published
    assert draft.bpmn_xml and draft.flowable_deployment_id == "deployment-itsm_request"
    call_command("batch_init", apps="itsm")
    draft.refresh_from_db()
    assert not draft.is_published and definition.call_count == 1
    definition.side_effect = lambda deployment, key: f"{key}:1"
    assert publish(workflow).status_code == 200
    definition.assert_called_with("deployment-itsm_request", "itsm_request")
    workflow.refresh_from_db()
    assert workflow.current_version_id == draft.pk and workflow.current_version.is_published
    assert not workflow.services.get().is_enabled
    assert publish(workflow).status_code == 200
    assert deploy.call_count == 1 and definition.call_count == 2


@pytest.mark.parametrize("deployed", [True, False])
def test_ambiguous_deployment_waits_for_reconciliation_before_retry(engine, deployed):
    from django.core.management.base import CommandError

    deploy, definition = engine
    call_command("init_itsm_itil")
    workflow = Workflow.objects.get(key="itsm_request")
    deploy.side_effect = FlowableError(0, "unknown")
    assert publish(workflow).status_code == 502
    draft = workflow.versions.get()
    assert draft.bpmn_xml and not draft.flowable_deployment_id and not draft.is_published
    call_command("batch_init", apps="itsm")
    assert publish(workflow).status_code == 409
    assert deploy.call_count == 1
    definition.assert_not_called()

    command = "reconcile_itsm_deployment"
    options = {"version_id": draft.id, "domain": workflow.domain}
    with pytest.raises(CommandError):
        call_command(command, version_id=draft.id, domain="other.example", confirmed_not_deployed=True)
    assert publish(workflow).status_code == 409
    if deployed:
        definition.side_effect = FlowableError(409, "wrong definition")
        with pytest.raises(CommandError):
            call_command(command, **options, deployment_id="wrong")
        assert publish(workflow).status_code == 409
        definition.side_effect = lambda deployment, key: f"{key}:1"
        call_command(command, **options, deployment_id="recovered")
    else:
        call_command(command, **options, confirmed_not_deployed=True)
        deploy.side_effect = None
        deploy.return_value = {"id": "retry"}
    draft.refresh_from_db()
    assert not draft.is_published
    assert publish(workflow).status_code == 200
    definition.assert_called_with("recovered" if deployed else "retry", "itsm_request")
    assert deploy.call_count == (1 if deployed else 2)
    with pytest.raises(CommandError):
        call_command(command, **options, confirmed_not_deployed=True)


def test_definitely_unsent_deployment_can_be_retried(engine):
    from apps.itsm.flowable.client import FlowableNotSent

    deploy, _ = engine
    call_command("init_itsm_itil")
    workflow = Workflow.objects.get(key="itsm_request")
    deploy.side_effect = [FlowableNotSent(0, ""), {"id": "retry"}]
    assert publish(workflow).status_code == 502
    assert publish(workflow).status_code == 200
    assert deploy.call_count == 2
