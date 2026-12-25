"""Recover a verified chat report without executing a conversation again."""

import base64
import json
from datetime import timedelta
from uuid import uuid4

from cryptography.fernet import InvalidToken
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from apps.core.mixinx import EncryptMixin
from apps.opspilot.enum import SkillTypeChoices
from apps.opspilot.models import WorkflowAttachmentAsset
from apps.opspilot.models.conversation_run import ConversationRun, ReportDelivery
from apps.opspilot.services.attachment_verification import DOCUMENT_TYPES, MAX_FILE_BYTES
from apps.opspilot.services.workflow_attachment_service import (
    ATTACHMENT_FILE_TYPE_CONFIG,
    build_signed_attachment_download_url,
    workflow_attachment_download_max_age,
)

RETENTION = timedelta(days=3)
REPORT_ATTACHMENT_ID = "interactive-report"


def save_report(execution_id, file_type, args, *, coverage=None, content=None):
    if file_type not in DOCUMENT_TYPES:
        raise ValueError("不支持的报告类型")
    payload = {"args": args, "coverage": coverage}
    if content is not None:
        if len(content) > MAX_FILE_BYTES:
            raise ValueError("文件超过保存上限")
        payload["bytes"] = base64.b64encode(content).decode("ascii")
    raw = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
    if len(raw) > (MAX_FILE_BYTES * 4 // 3 if content is not None else MAX_FILE_BYTES) + 65536:
        raise ValueError("报告超过保存上限")
    draft = EncryptMixin.get_cipher_suite().encrypt(raw)
    with transaction.atomic():
        run = ConversationRun.objects.select_for_update().only("id").get(execution_id=execution_id, status=ConversationRun.Status.RUNNING)
        if WorkflowAttachmentAsset.objects.filter(execution_id=execution_id, attachment_id=REPORT_ATTACHMENT_ID).exists():
            raise ValueError("本轮已有报告")
        defaults = {"draft": draft, "file_type": file_type, "partial": bool(coverage and coverage["partial"])}
        delivery, created = ReportDelivery.objects.get_or_create(run=run, defaults={**defaults, "expires_at": timezone.now() + RETENTION})
        if not created:
            if delivery.expires_at <= timezone.now():
                raise ValueError("报告已过期")
            ReportDelivery.objects.filter(run=run).update(**defaults)


def _authorized_payload(delivery, actor, skill):
    from apps.opspilot.metis.llm.tools.trend_report import can_access_report

    run = delivery.run
    if not actor.is_active or run.owner_id != actor.pk or skill.skill_type == SkillTypeChoices.KNOWLEDGE_TOOL:
        raise PermissionDenied
    payload = json.loads(EncryptMixin.get_cipher_suite().decrypt(bytes(delivery.draft)))
    if payload.get("coverage") and not can_access_report(actor, run.team_id, run.include_children, payload["coverage"]):
        raise PermissionDenied
    return payload


def asset_available(asset):
    if asset.attachment_id != REPORT_ATTACHMENT_ID:
        return True
    from apps.opspilot.services.conversation_execution import _current_user
    from apps.opspilot.services.conversation_runs import authorize_run

    delivery = (
        ReportDelivery.objects.select_related("run__conversation")
        .defer("run__snapshot")
        .filter(run__execution_id=asset.execution_id, expires_at__gt=timezone.now(), draft__isnull=False)
        .first()
    )
    if not delivery or not _matches(asset, delivery.file_type):
        return False
    run = delivery.run
    try:
        actor = _current_user(run)
        skill, _ = authorize_run(actor, run.team_id, run.include_children, run.entry, run.target_id, run.session_id, {})
        _authorized_payload(delivery, actor, skill)
    except (PermissionDenied, InvalidToken):
        return False
    return True


def _matches(asset, file_type):
    return bool(
        asset
        and asset.file
        and asset.filename.lower().endswith("." + file_type)
        and asset.mime_type == ATTACHMENT_FILE_TYPE_CONFIG[file_type]["mime_type"]
    )


def delivery_states(rows, include_children):
    """Read metadata in two batches. Never load report bodies for polling."""
    finished = {
        row.pk: row.execution_id
        for row in rows
        if row.status in (ConversationRun.Status.COMPLETED, ConversationRun.Status.FAILED) and row.include_children == include_children
    }
    if not finished:
        return {}
    deliveries = list(ReportDelivery.objects.filter(run_id__in=finished).defer("draft"))
    if not deliveries:
        return {}
    assets = {
        asset.execution_id: asset
        for asset in WorkflowAttachmentAsset.objects.filter(
            execution_id__in=[finished[item.run_id] for item in deliveries], attachment_id=REPORT_ATTACHMENT_ID
        )
    }
    result = {}
    for delivery in deliveries:
        asset = assets.get(finished[delivery.run_id])
        info = {
            "file_type": delivery.file_type,
            "expires_at": int(delivery.expires_at.timestamp() * 1000),
            "partial": delivery.partial,
            "can_retry": False,
        }
        if delivery.expires_at <= timezone.now():
            info.update(status="expired")
        elif _matches(asset, delivery.file_type):
            info.update(
                url_expires_at=min(info["expires_at"], (int(timezone.now().timestamp()) + workflow_attachment_download_max_age()) * 1000),
                status="ready",
                attachment_asset_id=asset.pk,
                filename=asset.filename,
                file_url=build_signed_attachment_download_url(asset),
            )
        else:
            info.update(status="failed", can_retry=True)
        result[delivery.run_id] = info
    return result


def _publish(run, delivery, payload, actor):
    from apps.opspilot.metis.llm.tools.attachment.generate_attachment import generate_attachment_file, publish_saved_bytes

    args = payload["args"]
    scope = {"execution_id": run.execution_id, "attachment_id": REPORT_ATTACHMENT_ID, "user_id": str(actor.pk)}
    if "bytes" in payload:
        return publish_saved_bytes(
            execution_id=run.execution_id,
            attachment_id=REPORT_ATTACHMENT_ID,
            filename=args["filename"],
            content=base64.b64decode(payload["bytes"], validate=True),
            file_type=delivery.file_type,
            created_by=str(actor.pk),
        )
    scope.update(requested_attachment_file_type=delivery.file_type, attachment_run_token=uuid4().hex)
    generate_attachment_file.invoke(args, config={"configurable": scope})
    return WorkflowAttachmentAsset.objects.filter(execution_id=run.execution_id, attachment_id=REPORT_ATTACHMENT_ID).first()


def retry_file(queue, actor, include_children, skill, run_id, version):
    from apps.opspilot.services.conversation_runs import RunConflict

    # Lock this report only. No queue lock or replay of the original user request.
    with transaction.atomic():
        delivery = ReportDelivery.objects.select_for_update().get(run__conversation=queue, run_id=run_id)
        run = delivery.run
        if run.include_children != include_children:
            raise PermissionDenied
        if type(version) is not int or run.version != version or run.status not in (ConversationRun.Status.COMPLETED, ConversationRun.Status.FAILED):
            raise RunConflict("任务状态已变化，请刷新后重试")
        if not delivery.draft or delivery.expires_at <= timezone.now():
            raise RunConflict("分析结果已过期，无法重新生成文件")
        try:
            payload = _authorized_payload(delivery, actor, skill)
        except InvalidToken as exc:
            raise RunConflict("分析结果不可用，无法重新生成文件") from exc
        existing = WorkflowAttachmentAsset.objects.filter(execution_id=run.execution_id, attachment_id=REPORT_ATTACHMENT_ID).first()
        if not _matches(existing, delivery.file_type):
            try:
                with transaction.atomic():
                    existing = _publish(run, delivery, payload, actor)
            except (OSError, ValueError, RuntimeError) as exc:
                raise RunConflict("文件生成失败，原分析结果仍可重试") from exc
            if not _matches(existing, delivery.file_type):
                raise RunConflict("未收到所需格式的文件")
        run.version += 1
        run.save(update_fields=["version"])
