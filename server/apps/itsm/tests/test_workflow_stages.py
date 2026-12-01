import pytest

from apps.itsm.models import Workflow, WorkflowStage, WorkflowVersion
from apps.itsm.services.workflow.stages import stage_progress, validate_stages


def test_stage_config_rejects_unknown_or_reused_nodes():
    design = {"nodes": [{"id": "start", "type": "start"}, {"id": "approve", "type": "approval"}, {"id": "handle", "type": "handle"}]}
    design["settings"] = {
        "stages": [{"key": "review", "name": "审批", "node_ids": ["approve"]}, {"key": "work", "name": "处理", "node_ids": ["approve"]}]
    }
    with pytest.raises(ValueError, match="重复"):
        validate_stages(design)
    design["settings"]["stages"][1]["node_ids"] = ["missing"]
    with pytest.raises(ValueError, match="不存在"):
        validate_stages(design)


@pytest.mark.django_db
def test_ticket_stage_progress_uses_its_published_version_snapshot():
    workflow = Workflow.objects.create(name="申请", key="apply")
    old = WorkflowVersion.objects.create(
        workflow=workflow,
        version_no=1,
        is_published=True,
        design={"settings": {"stages": [{"key": "review", "name": "旧审批", "node_ids": ["approve"]}]}},
    )
    new = WorkflowVersion.objects.create(
        workflow=workflow,
        version_no=2,
        is_published=True,
        design={"settings": {"stages": [{"key": "review", "name": "新审批", "node_ids": ["handle"]}]}},
    )
    WorkflowStage.objects.create(workflow=workflow, key="review", name="当前配置", node_ids=["handle"])
    assert stage_progress(old, workflow, {"approve"}, set()) == [{"key": "review", "name": "旧审批", "state": "current"}]
    assert stage_progress(new, workflow, {"approve"}, set()) == [{"key": "review", "name": "新审批", "state": "waiting"}]
    legacy = WorkflowVersion.objects.create(workflow=workflow, version_no=3, design={})
    assert stage_progress(legacy, workflow, {"handle"}, set()) == [{"key": "review", "name": "当前配置", "state": "current"}]
