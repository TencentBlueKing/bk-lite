import asyncio
import json
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from django.core.files.storage import InMemoryStorage

from apps.opspilot.harness.steering import SteeringInbox, active_inbox
from apps.opspilot.models import WorkflowAttachmentAsset
from apps.opspilot.services import workflow_attachment_service as files
from apps.opspilot.services.pi_tools import ToolSession
from apps.opspilot.services.python_sandbox.virtual_paths import resolve_workspace_path, virtualize_text
from apps.opspilot.tests.pi_business import _request


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("queued", [False, True])
@pytest.mark.parametrize(("first_name", "second_name"), [("索引", "摘要"), ("数据索引", "数据索引_摘要")])
def test_chat_delivers_distinct_files_but_skips_repeat_publication(monkeypatch, queued, first_name, second_name):
    storage = InMemoryStorage()
    monkeypatch.setattr(WorkflowAttachmentAsset._meta.get_field("file"), "storage", storage)
    monkeypatch.setattr(files, "_upload_workflow_attachment_bytes", lambda **kw: storage.save(kw["filename"], files.ContentFile(kw["content_bytes"])))
    execution_id = str(uuid4())
    request = _request(
        user_message="把这两份资料分别做成文件发给我",
        tools_servers=[{"name": "attachment_file", "url": "langchain:attachment_file"}],
        extra_config={"execution_id": execution_id, "node_id": "skill_test", "skill_session_id": "chat"},
    )

    async def publish():
        inbox = SteeringInbox(execution_id, lambda *_: [], lambda *_: None) if queued else None
        token = active_inbox.set(inbox)
        try:
            async with ToolSession(request, AsyncMock()) as session:
                sandbox = session.workspace.sandbox
                path = sandbox.workspace + "/summary.txt"
                sandbox.write_workspace_file(path, b"second")
                first = {"filename": f"{first_name}.txt", "file_type": "txt", "content": "first"}
                second = {"filename": f"{second_name}.txt", "sandbox_path": path}
                index = await session.call("generate_attachment_file", first, "c1")
                summary = await session.call("generate_attachment_file", second, "c2")
                assert "artifact" in index, index
                assert "artifact" in summary, summary
                retry = await session.call("generate_attachment_file", {**first, "filename": index["artifact"]["filename"]}, "c3")
                assert "artifact" not in retry and json.loads(retry["content"])["skipped"]
                return index["artifact"], summary["artifact"]
        finally:
            active_inbox.reset(token)

    results = asyncio.run(publish())
    assert [receipt["attachment_id"] for receipt in results] == ["skill_test", "skill_test__1"]
    assert [receipt["filename"] for receipt in results] == [f"{first_name}_v1.0.txt", f"{second_name}_v1.0.txt"]
    assert WorkflowAttachmentAsset.objects.filter(execution_id=execution_id).count() == 2
    for receipt, content in zip(results, (b"first", b"second"), strict=True):
        asset = files.resolve_signed_attachment_token(receipt["file_url"].split("/")[-2])
        assert asset.source_node_id == "skill_test"
        assert asset.file.read() == content


@pytest.mark.parametrize("filename", ["summary.txt", "exports/summary.txt", "skills/example/summary.txt"])
def test_workspace_output_paths_round_trip_without_exposing_host_paths(tmp_path, filename):
    root = tmp_path / "workspace"
    target = root / filename
    virtual = virtualize_text(str(target), str(root))
    assert str(root) not in virtual
    assert resolve_workspace_path(virtual, root) == target
    with pytest.raises(ValueError):
        resolve_workspace_path(str(tmp_path / "outside.txt"), root)
    with pytest.raises(ValueError):
        resolve_workspace_path("../outside.txt", root)


@pytest.mark.django_db(transaction=True)
def test_delayed_publication_uses_inline_extension_and_reports_only_committed_files(monkeypatch):
    storage = InMemoryStorage()
    monkeypatch.setattr(WorkflowAttachmentAsset._meta.get_field("file"), "storage", storage)
    monkeypatch.setattr(files, "_upload_workflow_attachment_bytes", lambda **kw: storage.save(kw["filename"], files.ContentFile(kw["content_bytes"])))
    execution_id = str(uuid4())
    request = _request(
        user_message="两份资料整理好可以发给我吗？",
        tools_servers=[{"name": "attachment_file", "url": "langchain:attachment_file"}],
        extra_config={"execution_id": execution_id, "node_id": "skill_test"},
    )

    async def publish():
        async with ToolSession(request, AsyncMock()) as session:
            assert not session.expects_file
            sandbox = session.workspace.sandbox
            sandbox.write_workspace_file(sandbox.workspace + "/draft.txt", b"scratch")
            assert session.finalize_answer("收到") == "收到"
            tool = "generate_attachment_file"
            missing = await session.call(tool, {"filename": "list.csv", "sandbox_path": "/list.csv"}, "bad")
            assert missing["error"] and "artifact" not in missing
            assert "未取得附件发布回执" in session.finalize_answer("文件已发出。")
            table = await session.call(tool, {"filename": "list.csv", "content": "item,n\nx,2"}, "table")
            text = await session.call(tool, {"filename": "memo.txt", "content": "hello"}, "note")
            assert table["artifact"]["mime_type"] == "text/csv" and text["artifact"]["mime_type"] == "text/plain"
            assert "memo_v1.0.txt" in text["content"] and "list_v1.0.csv" in text["content"]
            assert "draft.txt" not in text["content"] and "/download/" not in str(session.messages)
            assert session.finalize_answer("两份") == "两份"
            return table["artifact"], text["artifact"]

    table, note = asyncio.run(publish())
    assert WorkflowAttachmentAsset.objects.filter(execution_id=execution_id).count() == 2
    for receipt, expected in [(table, b"\xef\xbb\xbfitem,n\nx,2"), (note, b"hello")]:
        assert files.resolve_signed_attachment_token(receipt["file_url"].split("/")[-2]).file.read() == expected
