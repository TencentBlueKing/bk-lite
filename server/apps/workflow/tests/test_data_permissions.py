import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.workflow.models import ExecutionArtifact, Workflow, WorkflowExecution, WorkflowInteraction, WorkflowTrigger
from apps.workflow.views import (
    ExecutionArtifactViewSet,
    WorkflowExecutionViewSet,
    WorkflowInteractionViewSet,
    WorkflowTriggerViewSet,
    WorkflowViewSet,
)


@pytest.fixture
def scoped_user(db):
    user = get_user_model().objects.create(username="workflow-user", domain="example.com")
    user.group_list = [{"id": 7, "name": "Current"}]
    user.group_tree = []
    user.permission = {
        "workflow": {
            "workflow-View",
            "workflow-Edit",
            "workflow-Execute",
            "workflow_execution-View",
        }
    }
    return user


def request(factory, method, path, user, data=None):
    value = getattr(factory, method)(path, data or {}, format="json")
    value.COOKIES["current_team"] = "7"
    force_authenticate(value, user=user)
    return value


@pytest.mark.django_db
def test_workflow_list_is_filtered_by_instance_data_rules_and_returns_permission(scoped_user, mocker):
    allowed = Workflow.objects.create(name="allowed", team=[7], definition={})
    Workflow.objects.create(name="denied", team=[7], definition={})
    mocker.patch(
        "apps.workflow.permissions.get_permission_rules",
        return_value={"team": [], "instance": [{"id": allowed.id, "permission": ["View"]}]},
    )

    response = WorkflowViewSet.as_view({"get": "list"})(request(APIRequestFactory(), "get", "/workflows/", scoped_user))

    assert response.status_code == 200
    assert [item["id"] for item in response.data["items"]] == [allowed.id]
    assert response.data["items"][0]["permission"] == ["View"]


@pytest.mark.django_db
def test_workflow_write_requires_instance_operate_permission(scoped_user, mocker):
    workflow = Workflow.objects.create(name="read-only", team=[7], definition={})
    rules = mocker.patch(
        "apps.workflow.permissions.get_permission_rules",
        return_value={"team": [], "instance": [{"id": workflow.id, "permission": ["View"]}]},
    )
    update = WorkflowViewSet.as_view({"patch": "partial_update"})

    denied = update(
        request(APIRequestFactory(), "patch", f"/workflows/{workflow.id}/", scoped_user, {"name": "changed"}),
        pk=workflow.id,
    )

    assert denied.status_code == 404
    workflow.refresh_from_db()
    assert workflow.name == "read-only"

    rules.return_value = {"team": [], "instance": [{"id": workflow.id, "permission": ["View", "Operate"]}]}
    allowed = update(
        request(APIRequestFactory(), "patch", f"/workflows/{workflow.id}/", scoped_user, {"name": "changed"}),
        pk=workflow.id,
    )

    assert allowed.status_code == 200
    assert allowed.data["permission"] == ["View", "Operate"]
    workflow.refresh_from_db()
    assert workflow.name == "changed"


@pytest.mark.django_db
def test_workflow_operator_cannot_move_workflow_to_unauthorized_organization(scoped_user, mocker):
    workflow = Workflow.objects.create(name="巡检", team=[7], definition={}, current_version=1)
    mocker.patch("apps.workflow.permissions.get_permission_rules", return_value={"team": [7]})
    update = WorkflowViewSet.as_view({"patch": "partial_update"})

    response = update(request(APIRequestFactory(), "patch", f"/workflows/{workflow.id}/", scoped_user, {"team": [8]}), pk=workflow.id)

    assert response.status_code == 403
    workflow.refresh_from_db()
    assert workflow.team == [7]


@pytest.mark.django_db
def test_workflow_list_unions_all_view_with_named_operate(scoped_user, mocker):
    operable = Workflow.objects.create(name="operable", team=[7], definition={})
    Workflow.objects.create(name="view-only", team=[7], definition={})
    mocker.patch(
        "apps.workflow.permissions.get_permission_rules",
        return_value={
            "team": [{"id": 7, "permission": ["View"]}],
            "instance": [{"id": operable.id, "permission": ["View", "Operate"]}],
        },
    )

    response = WorkflowViewSet.as_view({"get": "list"})(request(APIRequestFactory(), "get", "/workflows/", scoped_user))

    assert response.status_code == 200
    permissions = {item["name"]: item["permission"] for item in response.data["items"]}
    assert permissions["operable"] == ["View", "Operate"]
    assert permissions["view-only"] == ["View"]


@pytest.mark.django_db
def test_workflow_named_operate_can_be_updated_when_all_instances_are_view_only(scoped_user, mocker):
    workflow = Workflow.objects.create(name="operable", team=[7], definition={})
    mocker.patch(
        "apps.workflow.permissions.get_permission_rules",
        return_value={
            "team": [{"id": 7, "permission": ["View"]}],
            "instance": [{"id": workflow.id, "permission": ["View", "Operate"]}],
        },
    )

    response = WorkflowViewSet.as_view({"patch": "partial_update"})(
        request(APIRequestFactory(), "patch", f"/workflows/{workflow.id}/", scoped_user, {"name": "changed"}),
        pk=workflow.id,
    )

    assert response.status_code == 200
    assert response.data["permission"] == ["View", "Operate"]
    workflow.refresh_from_db()
    assert workflow.name == "changed"


@pytest.mark.django_db
def test_workflow_list_keeps_operate_when_all_instances_are_operable_and_named_row_is_view(scoped_user, mocker):
    workflow = Workflow.objects.create(name="named-view", team=[7], definition={})
    mocker.patch(
        "apps.workflow.permissions.get_permission_rules",
        return_value={
            "team": [{"id": 7, "permission": ["View", "Operate"]}],
            "instance": [{"id": workflow.id, "permission": ["View"]}],
        },
    )

    response = WorkflowViewSet.as_view({"get": "list"})(request(APIRequestFactory(), "get", "/workflows/", scoped_user))

    assert response.status_code == 200
    assert response.data["items"][0]["permission"] == ["View", "Operate"]


@pytest.mark.django_db
def test_execution_visibility_inherits_workflow_data_permission(scoped_user, mocker):
    allowed_workflow = Workflow.objects.create(name="allowed", team=[7], definition={})
    denied_workflow = Workflow.objects.create(name="denied", team=[7], definition={})
    allowed_execution = WorkflowExecution.objects.create(workflow=allowed_workflow, workflow_version=1, team=[7])
    WorkflowExecution.objects.create(workflow=denied_workflow, workflow_version=1, team=[7])
    mocker.patch(
        "apps.workflow.permissions.get_permission_rules",
        return_value={"team": [], "instance": [{"id": allowed_workflow.id, "permission": ["View"]}]},
    )

    response = WorkflowExecutionViewSet.as_view({"get": "list"})(request(APIRequestFactory(), "get", "/executions/", scoped_user))

    assert response.status_code == 200
    assert [item["id"] for item in response.data["items"]] == [str(allowed_execution.id)]
    assert response.data["items"][0]["permission"] == ["View"]


@pytest.mark.django_db
@pytest.mark.parametrize("team, granted, visible", [(7, True, True), (7, False, False), (8, True, False)])
def test_deleted_workflow_keeps_scoped_history_but_hides_triggers(scoped_user, mocker, team, granted, visible):
    workflow = Workflow.objects.create(name="历史流程", team=[team])
    execution = WorkflowExecution.objects.create(workflow=workflow, workflow_version=1, team=[team])
    interaction = WorkflowInteraction.objects.create(execution=execution, interaction_type=WorkflowInteraction.Type.APPROVAL, team=[team])
    trigger = WorkflowTrigger.objects.create(workflow=workflow, trigger_type=WorkflowTrigger.Type.FORM, team=[team])
    artifact = ExecutionArtifact.objects.create(execution=execution, size=1, expires_at=timezone.now(), team=[team])
    Workflow.objects.filter(pk=workflow.pk).update(deleted_at=timezone.now())
    instances = [{"id": workflow.pk, "permission": ["View"]}] if granted else []
    mocker.patch("apps.workflow.permissions.get_permission_rules", return_value={"team": [], "instance": instances})

    def get_status(view, item, action="retrieve"):
        endpoint = view.as_view({"get": action})
        return endpoint(request(APIRequestFactory(), "get", "/", scoped_user), pk=item.pk).status_code

    assert get_status(WorkflowTriggerViewSet, trigger) == 404
    assert get_status(WorkflowExecutionViewSet, execution) == (200 if visible else 404)
    assert get_status(WorkflowInteractionViewSet, interaction) == (200 if visible else 404)
    # 只有有权查看所属流程的用户才能获知附件已过期。
    assert get_status(ExecutionArtifactViewSet, artifact, "download") == (410 if visible else 404)
