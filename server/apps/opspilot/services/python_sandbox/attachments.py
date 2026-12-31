"""Server-issued attachment capabilities; only scoped object URLs are handed to task processes."""
from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from pathlib import Path

from django.core import signing

from apps.opspilot.models import ChatAttachment, WorkflowAttachmentAsset
from apps.opspilot.services.workflow_attachment_service import _ATTACHMENT_DOWNLOAD_URL_RE, WORKFLOW_ATTACHMENT_DOWNLOAD_SALT

ATTACHMENT_GRANT_KEY = "sandbox_attachment_grant"
_GRANT_SALT = "opspilot.sandbox.attachments"
_MAX_FILES = 100


_POLICIES = Path("/etc/opspilot/workspaces")


def _check_system_path(path):
    from .execution_root import _trusted

    for parent in (*path.parents, path):
        _trusted(parent)


def _channel_policy(conversation):
    channel = getattr(conversation, "channel_id", None)
    if type(channel) is not int or channel <= 0:
        return None
    path = _POLICIES / str(channel)
    try:
        path.lstat()
    except FileNotFoundError:
        return None
    _check_system_path(path)
    return {"channel": channel, "session": conversation.session_id}


def resolve_workspace_policy(token, session_id):
    """Apply only the channel policy selected when issuing a server capability."""
    if not token:
        return {}
    grant = signing.loads(token, salt=_GRANT_SALT, max_age=3600)
    policy = grant.get("workspace")
    if not policy:
        return {}
    from apps.opspilot.models import SkillConversation

    channel = policy["channel"]
    owner = grant["owner"]
    team = grant["team"]
    if (
        not session_id
        or session_id != policy["session"]
        or not owner
        or not SkillConversation.objects.filter(
            pk=grant["conversation"],
            channel_id=channel,
            session_id=session_id,
            external_user_id=owner,
        ).exists()
    ):
        raise PermissionError("工作区授权与当前会话不符")
    base = _POLICIES / str(channel)
    _check_system_path(base)
    profile = {"execution_root": str(base / "runtime")}
    if not team:
        return profile
    binding = hashlib.sha256(json.dumps([owner, team, session_id], separators=(",", ":")).encode()).hexdigest()
    path = base / (binding + ".json")
    try:
        path.lstat()
    except FileNotFoundError:
        return profile
    _check_system_path(path)
    export = json.loads(path.read_text())
    profile["authorized_export"] = (Path(export["directory"]), export["files"])
    return profile


def local_attachment(asset, *, kind, remaining):
    limit = min(remaining, 20 * 1024 * 1024)
    with asset.file.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("附件超过隔离工作区读取上限")
    return {
        "id": f"{kind}-{asset.pk}",
        "name": asset.original_name if kind == "upload" else asset.filename,
        "size": len(data),
        "data": data,
    }


def issue_attachment_grant(*, owner_key, team_id, conversation=None, attachments=(), document_turn=None):
    """Call only after the entry point has authenticated the conversation/ uploads."""
    uploaded = list(attachments)
    turn = None
    if uploaded and document_turn:
        text, message = document_turn
        if isinstance(message, str) and message.startswith(text) and not any((item.mime_type or "").startswith("image/") for item in uploaded):
            # Seal the exact document rendering, never its contents. Later page/context additions must survive.
            turn = {
                "text_length": len(text),
                "digest": hashlib.sha256(message.encode()).hexdigest(),
                "ids": [f"upload-{item.id}" for item in uploaded],
            }
    if conversation is not None:
        scoped = ChatAttachment.objects.filter(
            conversation=conversation,
            owner_key=owner_key,
            team_id=str(team_id),
            status=ChatAttachment.STATUS_READY,
        )
        current = list(scoped.filter(pk__in=[item.pk for item in uploaded])) if uploaded else []
        recent = list(scoped.order_by("-id")[:_MAX_FILES])
        uploaded = list({item.pk: item for item in current + recent}.values())[:_MAX_FILES]
    uploaded_ids = [item.id for item in uploaded if item.owner_key == owner_key and item.team_id == str(team_id)]
    generated = {}
    if conversation is not None:
        # Only server-persisted assistant replies in the authenticated conversation.
        messages = conversation.messages.filter(role="assistant").order_by("-id").values_list("content", flat=True)[:100]
        for content in messages:
            for match in _ATTACHMENT_DOWNLOAD_URL_RE.finditer(content):
                try:
                    payload = signing.loads(match.group(1), salt=WORKFLOW_ATTACHMENT_DOWNLOAD_SALT)
                except signing.BadSignature:
                    continue
                if isinstance(payload, dict) and isinstance(payload.get("aid"), int) and len(generated) < _MAX_FILES:
                    generated[str(payload["aid"])] = payload.get("eid")
    return signing.dumps(
        {
            "uploads": uploaded_ids,
            "document_turn": turn,
            "workspace": _channel_policy(conversation),
            "generated": generated,
            "owner": owner_key,
            "team": str(team_id),
            "conversation": conversation.pk if conversation is not None else None,
        },
        salt=_GRANT_SALT,
        compress=True,
    )


def document_references(token, message, names):
    """Only replace the exact current upload rendering, in upload order, with resolved file handles."""
    turn = signing.loads(token, salt=_GRANT_SALT, max_age=3600).get("document_turn")
    if not turn or hashlib.sha256(message.encode()).hexdigest() != turn["digest"]:
        return message
    if any(key not in names for key in turn["ids"]):
        return message
    files = [{"id": key, "name": names[key]} for key in turn["ids"]]
    return message[: turn["text_length"]] + "\n\n本轮附件原件：" + json.dumps(files, ensure_ascii=False)


def authorized_upload_texts(token, requested_ids) -> list[str]:
    """本轮附件 id 与签发时的归属再对一次。签坏、过期或不属于该上传者的 id 不返回正文。"""
    if not token or not requested_ids:
        return []
    try:
        payload = signing.loads(token, salt=_GRANT_SALT, max_age=3600)
    except signing.BadSignature:
        return []
    if not isinstance(payload, dict):
        return []
    allowed = {item for item in payload.get("uploads") or [] if isinstance(item, int)}
    ordered = [item for item in requested_ids if isinstance(item, int) and item in allowed]
    if not ordered:
        return []
    rows = ChatAttachment.objects.filter(
        id__in=ordered,
        owner_key=payload.get("owner"),
        team_id=str(payload.get("team")),
        status=ChatAttachment.STATUS_READY,
    ).values_list("id", "parsed_text")
    by_id = {row_id: text or "" for row_id, text in rows}
    return [by_id[item] for item in ordered if item in by_id]


def attachment_descriptor(asset, *, kind):
    """A short-lived GET capability for one private object, never bucket access."""
    storage = asset.file.storage
    url = storage.client.presigned_get_object(storage.bucket, asset.file.name, expires=timedelta(hours=1))
    return {
        "id": f"{kind}-{asset.pk}",
        "name": asset.original_name if kind == "upload" else asset.filename,
        "size": asset.size if kind == "upload" else None,
        "url": url,
    }


def resolve_attachment_grant(token, *, local=False):
    if not token:
        return []
    payload = signing.loads(token, salt=_GRANT_SALT, max_age=3600)
    # Recheck the uploaded-file ownership and session association at execution time.
    uploads = ChatAttachment.objects.filter(
        pk__in=payload["uploads"],
        owner_key=payload["owner"],
        team_id=payload["team"],
        status=ChatAttachment.STATUS_READY,
    )
    if payload["conversation"] is not None:
        uploads = uploads.filter(conversation_id=payload["conversation"])
    remaining = 64 * 1024 * 1024

    def describe(item, kind):
        nonlocal remaining
        if not local:
            return attachment_descriptor(item, kind=kind)
        entry = local_attachment(item, kind=kind, remaining=remaining)
        remaining -= entry["size"]
        return entry

    entries = [describe(item, "upload") for item in uploads]
    generated = payload["generated"]
    for asset in WorkflowAttachmentAsset.objects.filter(pk__in=generated):
        if asset.execution_id == generated[str(asset.pk)]:
            entries.append(describe(asset, "generated"))
    return entries


ATTACHMENT_README = """当前会话授权附件清单：/attachments/index.json（名称、ID、大小）。
使用本轮附件 ID 直接读取原件，按需处理，不必把文件内容抄入代码。
Python 中执行 `from attachments.read import attachment_path`，用 `attachment_path("附件ID")` 获取原件的 pathlib.Path。
Shell 中执行 `python attachments/read.py <附件ID>` 返回本轮下载路径。/attachments/ 仅是文件工具的虚拟路径。
不要向用户展示临时下载地址。
原始对象只授予 GET 权限；不能覆盖存储中的原附件。
修改后必须调用 generate_attachment_file(filename=新文件名, file_type=类型, sandbox_path=产物路径) 保存新附件。
"""

# Runs as a local child process; the reader only selects from the issued manifest.
ATTACHMENT_READER = """import json, pathlib, sys

def _read(attachment_id):
    root = pathlib.Path(__file__).resolve().parent
    entries = json.loads((root / 'index.json').read_text(encoding='utf-8'))
    entry = next(item for item in entries if item['id'] == attachment_id)
    target = (root / 'downloads') / entry['id'] / pathlib.PurePosixPath(entry['name'].replace('\\\\', '/')).name
    target.parent.mkdir(parents=True, exist_ok=True)
    if 'url' not in entry:
        if not target.is_file():
            raise ValueError('missing local attachment')
        return target
    import urllib.request
    with urllib.request.urlopen(entry['url'], timeout=60) as source:
        data = source.read(20 * 1024 * 1024 + 1)
    if len(data) > 20 * 1024 * 1024:
        raise ValueError('file too large')
    target.write_bytes(data)
    return target

def attachment_path(attachment_id):
    try:
        return _read(attachment_id)
    except Exception:
        raise ValueError('附件读取失败：请确认附件 ID、有效期及存储连通性') from None

if __name__ == '__main__':
    try:
        print(attachment_path(sys.argv[1] if len(sys.argv) > 1 else None))
    except ValueError as error:
        sys.exit(str(error))
"""
