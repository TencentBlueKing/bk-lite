import json
from datetime import timedelta
from io import BytesIO
from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.storage import InMemoryStorage
from django.utils import timezone
from docx import Document

from apps.base.models import User
from apps.opspilot.enum import SkillTypeChoices
from apps.opspilot.models import WorkflowAttachmentAsset
from apps.opspilot.models.conversation_run import ConversationQueue, ConversationRun
from apps.opspilot.services import conversation_runs as runs
from apps.opspilot.services import workflow_attachment_service as files

pytestmark = pytest.mark.django_db


@pytest.fixture
def turn(monkeypatch):
    actor = User.objects.create_user(username="reports", domain="local", group_list=[{"id": 1}])
    queue = ConversationQueue.objects.create(owner=actor, team_id=1, entry="test", target_id=3, session_id="reports")
    run = queue.runs.create(client_id="report", include_children=False, status="running", message="梳理成word报告")
    skill = SimpleNamespace(pk=3, skill_type=SkillTypeChoices.BASIC_TOOL, tools=[])
    monkeypatch.setattr(runs, "authorize_run", lambda *a: (skill, None))
    monkeypatch.setattr("apps.opspilot.services.conversation_execution._current_user", lambda _: actor)
    storage = InMemoryStorage()
    monkeypatch.setattr(WorkflowAttachmentAsset._meta.get_field("file"), "storage", storage)

    def upload(*, filename, content_bytes, mime_type):
        return storage.save(filename, files.ContentFile(content_bytes))

    monkeypatch.setattr(files, "_upload_workflow_attachment_bytes", upload)

    def command(action="state", team=1, children=False, **kwargs):
        return runs.handle_command(
            actor,
            {"team_id": team, "include_children": children},
            dict(action=action, entry="test", target_id=3, session_id="reports", run_id=str(run.pk), version=run.version, **kwargs),
        )["runs"][0]["file_delivery"]

    return run, command, skill


def save_draft(run, coverage=None):
    from apps.opspilot.services.report_recovery import save_report

    save_report(
        run.execution_id,
        "docx",
        {"filename": "风险.docx", "content": "# 风险分析\n\n原始分析结果", "file_type": "docx"},
        coverage=coverage,
    )
    runs.finish_run(run, ConversationRun.Status.COMPLETED)
    run.refresh_from_db()


def test_recover_original_report_and_expire_together(turn, monkeypatch):
    run, command, _ = turn
    save_draft(run)
    failed = command()
    assert failed["status"] == "failed" and failed["can_retry"]
    assert "原始分析结果" not in json.dumps(failed, ensure_ascii=False)
    assert run.report_delivery.draft and "原始分析结果".encode() not in bytes(run.report_delivery.draft)
    now = timezone.now()
    monkeypatch.setattr(timezone, "now", lambda: now + timedelta(days=1))
    ready = command("retry_file")
    assert ready["status"] == "ready" and ready["expires_at"] == failed["expires_at"]
    assert ready["url_expires_at"] < ready["expires_at"]
    asset = WorkflowAttachmentAsset.objects.get(pk=ready["attachment_asset_id"])
    assert asset.filename.endswith(".docx")
    assert "原始分析结果" in [p.text for p in Document(BytesIO(asset.file.read())).paragraphs]
    token = ready["file_url"].split("/")[-2]
    assert files.resolve_signed_attachment_token(token).pk == asset.pk
    with pytest.raises(runs.RunConflict):
        command("retry_file")
    assert WorkflowAttachmentAsset.objects.count() == 1
    monkeypatch.setattr(timezone, "now", lambda: now + timedelta(days=3))
    assert command()["status"] == "expired"
    assert not files.resolve_signed_attachment_token(token)
    run.refresh_from_db()
    with pytest.raises(runs.RunConflict):
        command("retry_file")
    assert files.cleanup_expired_workflow_attachments() == 1
    assert files.cleanup_expired_workflow_attachments() == 0
    run.refresh_from_db()
    assert not run.report_delivery.draft and command()["status"] == "expired"


def test_retry_checks_owner_scope_and_current_tool_access(turn):
    run, command, skill = turn
    save_draft(run)
    with pytest.raises(ConversationQueue.DoesNotExist):
        command("retry_file", team=2)
    with pytest.raises(PermissionDenied):
        command("retry_file", children=True)
    skill.skill_type = SkillTypeChoices.KNOWLEDGE_TOOL
    with pytest.raises(PermissionDenied):
        command("retry_file")
    assert not WorkflowAttachmentAsset.objects.exists()


def test_retry_never_requeries_metrics_or_republishes_after_revocation(turn, monkeypatch):
    from apps.opspilot.metis.llm.tools import trend_report

    run, command, _ = turn
    save_draft(run, {"partial": True, "authorized_ids": ["original"]})
    checks = []

    def allow(user, team, children, coverage):
        checks.append((user.pk, team, children, coverage))
        return len(checks) == 2

    monkeypatch.setattr(trend_report, "can_access_report", allow)
    with pytest.raises(PermissionDenied):
        command("retry_file")
    assert command()["status"] == "failed"
    ready = command("retry_file")
    assert ready["partial"]
    assert checks[0] == (run.owner_id, 1, False, {"partial": True, "authorized_ids": ["original"]})
    assert not files.resolve_signed_attachment_token(ready["file_url"].split("/")[-2])
    assert len(checks) == 3


def test_deleting_conversation_revokes_download_immediately(turn):
    run, command, _ = turn
    save_draft(run)
    ready = command("retry_file")
    run.conversation.delete()
    assert not files.resolve_signed_attachment_token(ready["file_url"].split("/")[-2])
    assert files.cleanup_expired_workflow_attachments() == 1


def test_failed_upload_keeps_source_for_next_click(turn, monkeypatch):
    run, command, _ = turn
    save_draft(run)
    attempts = []

    def broken(**kwargs):
        attempts.append(kwargs["filename"])
        raise ConnectionError

    with monkeypatch.context() as context:
        context.setattr(files, "_upload_workflow_attachment_bytes", broken)
        with pytest.raises(runs.RunConflict):
            command("retry_file")
    assert len(attempts) == 2
    assert command()["can_retry"]
    assert command("retry_file")["status"] == "ready"


def test_prevalidated_bytes_round_trip_and_existing_asset_reuse(turn):
    from apps.opspilot.services.report_recovery import save_report

    run, command, _ = turn
    doc = Document()
    doc.add_paragraph("保留原始排版")
    buf = BytesIO()
    doc.save(buf)
    save_report(run.execution_id, "docx", {"filename": "原版.docx"}, content=buf.getvalue())
    runs.finish_run(run, "completed")
    ready = command("retry_file")
    assert ready["status"] == "ready"
    assert WorkflowAttachmentAsset.objects.get().file.read() == buf.getvalue()
    run.refresh_from_db()
    assert command("retry_file")["attachment_asset_id"] == ready["attachment_asset_id"]
    assert WorkflowAttachmentAsset.objects.count() == 1


def test_corrupt_saved_bytes_cannot_be_republished(turn):
    from apps.opspilot.services.report_recovery import save_report

    run, command, _ = turn
    save_report(run.execution_id, "docx", {"filename": "原版.docx"}, content=b"damaged")
    runs.finish_run(run, "completed")
    with pytest.raises(runs.RunConflict):
        command("retry_file")
    assert not WorkflowAttachmentAsset.objects.exists()


def test_storage_cleanup_retries_only_failed_objects(turn, monkeypatch):
    run, command, _ = turn
    save_draft(run)
    command("retry_file")
    asset = WorkflowAttachmentAsset.objects.get()
    files.create_workflow_attachment_asset(
        execution_id="older", attachment_id="test", filename="old.txt", content_bytes=b"old", mime_type="text/plain"
    )
    now = timezone.now()
    monkeypatch.setattr(timezone, "now", lambda: now + timedelta(days=4))
    delete = asset.file.storage.delete

    def fail_first_object(name):
        if name == asset.file.name:
            raise ConnectionError
        delete(name)

    with monkeypatch.context() as context:
        context.setattr(asset.file.storage, "delete", fail_first_object)
        with pytest.raises(ConnectionError):
            files.cleanup_expired_workflow_attachments()
    assert WorkflowAttachmentAsset.objects.get().pk == asset.pk
    assert command()["status"] == "expired"
    assert files.cleanup_expired_workflow_attachments() == 1
    assert not WorkflowAttachmentAsset.objects.exists()


def test_corrected_draft_does_not_extend_retention_or_replace_an_existing_file(turn, monkeypatch):
    from apps.opspilot.services.report_recovery import REPORT_ATTACHMENT_ID, save_report

    run, _, _ = turn
    args = {"filename": "报告.docx", "content": "起草中", "file_type": "docx"}
    save_report(run.execution_id, "docx", args)
    expires = run.report_delivery.expires_at
    monkeypatch.setattr(timezone, "now", lambda: expires - timedelta(hours=1))
    save_report(run.execution_id, "docx", {**args, "content": "已修正"})
    run.refresh_from_db()
    assert run.report_delivery.expires_at == expires
    original = files.build_attachment_bytes("已修正", "docx")
    files.create_workflow_attachment_asset(
        execution_id=str(run.execution_id),
        attachment_id=REPORT_ATTACHMENT_ID,
        filename=args["filename"],
        content_bytes=original,
        mime_type=files.ATTACHMENT_FILE_TYPE_CONFIG["docx"]["mime_type"],
    )
    with pytest.raises(ValueError, match="已有报告"):
        save_report(run.execution_id, "docx", args)
    assert WorkflowAttachmentAsset.objects.get().file.read() == original
