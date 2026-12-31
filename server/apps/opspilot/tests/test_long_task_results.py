import json
from types import SimpleNamespace

import pytest
from langchain_core.messages import ToolMessage

from apps.opspilot.harness.delivery import _Presentation
from apps.opspilot.harness.types import RunEvent, RunRequest
from apps.opspilot.metis.llm.common.token_usage import TokenUsageAccumulator
from apps.opspilot.services.pi_tools import ToolSession


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,ok,failed",
    [(400, False, True), (500, True, True), (200, False, True), (200, True, False)],
)
async def test_http_receipt_preserves_business_status(status, ok, failed):
    session = ToolSession(RunRequest(user_message="查询磁盘"), None)
    session.workspace = SimpleNamespace(offload=lambda k, content, limit, *, query=False: content, result_path=lambda k: None)
    body = {"success": True, "data": {"status": status, "body": {"result": ok}}}
    msg = ToolMessage(name="openapi_http", tool_call_id="call", content=json.dumps(body))
    result = await session._record_result(msg.name, {}, "call", msg)
    assert result["error"] is failed
    assert not result["stop"]
    assert json.loads(result["content"]) == body


def test_skipped_generation_is_visible_without_persisting_the_draft():
    view = _Presentation(RunRequest(), TokenUsageAccumulator(), "thread", "run")
    tool = {"id": "file", "name": "generate_attachment_file"}
    events = list(view.present(RunEvent("tool_start", {**tool, "args": {"filename": "report.docx", "content": "private-draft"}})))
    assert "private-draft" not in str(events)
    assert "report.docx" in str(events)
    end = RunEvent("tool_end", {**tool, "content": '{"skipped":true}', "is_error": False})
    steps = [e.value for e in view.present(end) if getattr(e, "name", "") == "planned_execution_step"]
    assert steps[0]["status"] == "skipped"


@pytest.mark.asyncio
async def test_a_markdown_receipt_cannot_complete_an_explicit_word_request():
    question = "基于历史监控数据分析所有主机未来7天是否存在磁盘资源爆满的风险，梳理成word报告"
    session = ToolSession(RunRequest(user_message=question), None)
    session.expects_file = True
    session.workspace = SimpleNamespace(offload=lambda k, content, limit, *, query=False: content, result_path=lambda k: None)
    wrong = {
        "filename": "报告.md",
        "attachment_asset_id": 2,
        "attachment_id": "report",
        "file_url": "/api/proxy/opspilot/bot_mgmt/workflow_attachment/download/fake/",
        "mime_type": "text/markdown",
    }
    msg = ToolMessage(name="generate_attachment_file", tool_call_id="first", content=json.dumps(wrong))
    result = await session._record_result(msg.name, {"filename": "报告.docx"}, "first", msg)
    assert "artifact" not in result and result["error"] and "fake" not in result["content"]
    assert not session.published_files
    assert "可直接下载" not in session.finalize_answer("报告.docx 可直接下载")
