import json
from unittest.mock import AsyncMock, Mock

import pytest
from langchain_core.messages import ToolMessage

from apps.opspilot.metis.llm.chain import job_report_delivery as delivery


def attachment_payload(filename):
    return {
        "attachment_asset_id": 210,
        "attachment_id": "job-report",
        "filename": filename,
        "mime_type": "text/html",
        "file_url": "/api/proxy/opspilot/bot_mgmt/workflow_attachment/download/job-report/",
    }


@pytest.fixture
def report_delivery(monkeypatch):
    report = delivery.JobReportTask(execution_id="report-210", request="采集容器配置并生成 HTML 报告", file_type="html", task_id=210)
    draft = delivery.JobReportDraft(
        title="容器配置分析",
        summary="分析以本次采集为准。",
        findings=[
            delivery.JobReportFinding(
                area="内存",
                evidence="Mem: 945Mi available",
                assessment="这是单次内存快照。",
                recommendation="结合历史变化判断。",
            ),
        ],
    )
    draft_report = AsyncMock(return_value=(draft, ""))
    persist = Mock()
    monkeypatch.setattr(delivery, "_draft_report", draft_report)
    monkeypatch.setattr(delivery, "restore_job_report", AsyncMock(return_value=report))
    monkeypatch.setattr(delivery, "_save_task", persist)
    monkeypatch.setattr(delivery, "_saved_attachment", Mock(return_value=None))

    async def publish(call, config):
        payload = attachment_payload(call["args"]["filename"])
        return ToolMessage(content=json.dumps(payload), name=call["name"], tool_call_id=call["id"])

    publisher = Mock(ainvoke=AsyncMock(side_effect=publish))

    async def invoke(receipt, *, allow_query=False):
        return await delivery.deliver_job_report(
            scope="test-report-scope",
            report=report,
            config={"configurable": {}},
            model=Mock(),
            publisher=publisher,
            receipt=receipt,
            allow_query=allow_query,
            progress=AsyncMock(),
        )

    return report, draft, invoke, draft_report, publisher, persist


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["失败", "已超时", "已取消"])
@pytest.mark.parametrize("resume", [False, True])
async def test_uncollected_job_cannot_publish_html(status, resume, report_delivery, monkeypatch):
    _, _, invoke, draft_report, publisher, persist = report_delivery
    error = "unsupported shell: python3"
    receipt = {"task_id": 210, "status": status, "targets": [{"exit_code": 1, "stdout": error, "stderr": error}]}
    read_receipt = AsyncMock(return_value=receipt)
    monkeypatch.setattr(delivery, "_read_job_receipt", read_receipt)

    outputs, answer, reason = await invoke(None if resume else receipt, allow_query=resume)

    assert outputs == []
    assert "#210" in answer and status in answer and "采集" in reason
    assert read_receipt.await_count == int(resume)
    draft_report.assert_not_awaited()
    publisher.ainvoke.assert_not_awaited()
    persist.assert_not_called()


@pytest.mark.asyncio
async def test_success_without_usable_collected_output_cannot_publish_html(report_delivery):
    _, _, invoke, draft_report, publisher, _ = report_delivery
    receipt = {
        "task_id": 210,
        "status": "成功",
        "targets": [
            {"exit_code": 0, "stdout": "  "},
            {"exit_code": 0, "stderr": "采集器启动警告"},
            {"exit_code": None, "stdout": "尚未取得退出状态"},
            {"exit_code": 0, "stdout": "timeout partial stdout", "timed_out": True},
        ],
    }

    outputs, answer, reason = await invoke(receipt)

    assert outputs == [] and "成功" in answer and "采集" in reason
    draft_report.assert_not_awaited()
    publisher.ainvoke.assert_not_awaited()


@pytest.mark.asyncio
async def test_saved_draft_from_failed_job_cannot_publish_on_continue(report_delivery, monkeypatch):
    report, draft, invoke, draft_report, publisher, _ = report_delivery
    report.draft = draft
    report.job_status = "失败"
    read_receipt = AsyncMock(return_value={"task_id": 210, "status": "失败", "targets": [{"exit_code": 1, "stderr": "unsupported shell: python3"}]})
    monkeypatch.setattr(delivery, "_read_job_receipt", read_receipt)

    outputs, answer, reason = await invoke(None, allow_query=True)

    assert outputs == [] and "失败" in answer and "采集" in reason
    read_receipt.assert_awaited_once_with({"configurable": {}}, 210)
    draft_report.assert_not_awaited()
    publisher.ainvoke.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("stdout", ["", "Mem: 999Mi available", "Mem: 945Mi available"])
async def test_legacy_unpublished_success_draft_rechecks_collected_evidence(stdout, report_delivery, monkeypatch):
    report, draft, invoke, draft_report, publisher, persist = report_delivery
    report.draft = draft
    report.job_status = "成功"
    target = {"exit_code": 0, "stdout": stdout, "stderr": "Mem: 945Mi available"}
    read_receipt = AsyncMock(return_value={"task_id": 210, "status": "成功", "targets": [target]})
    monkeypatch.setattr(delivery, "_read_job_receipt", read_receipt)
    publish = publisher.ainvoke.side_effect
    publisher.ainvoke.side_effect = RuntimeError("附件存储暂不可用")

    outputs, answer, reason = await invoke(None, allow_query=True)

    read_receipt.assert_awaited_once_with({"configurable": {}}, 210)
    draft_report.assert_not_awaited()
    if stdout != draft.findings[0].evidence:
        assert outputs == [] and "本次未生成报告" in answer
        assert "采集" in reason
        publisher.ainvoke.assert_not_awaited()
        persist.assert_not_called()
        return

    assert not outputs and "附件发布失败" in reason
    publisher.ainvoke.side_effect = publish
    outputs, _, reason = await invoke(None, allow_query=True)
    assert outputs and not reason
    read_receipt.assert_awaited_once()
    assert publisher.ainvoke.await_count == 2
    persist.assert_called_once()


@pytest.mark.asyncio
async def test_legacy_unpublished_draft_requires_query_authorization(report_delivery, monkeypatch):
    report, draft, invoke, draft_report, publisher, _ = report_delivery
    report.draft = draft
    report.job_status = "成功"
    read_receipt = AsyncMock()
    monkeypatch.setattr(delivery, "_read_job_receipt", read_receipt)

    outputs, _, reason = await invoke(None, allow_query=False)

    assert outputs == [] and "授权" in reason
    read_receipt.assert_not_awaited()
    draft_report.assert_not_awaited()
    publisher.ainvoke.assert_not_awaited()


@pytest.mark.asyncio
async def test_previously_published_legacy_report_replays_without_read_or_publication(report_delivery, monkeypatch):
    report, draft, invoke, draft_report, publisher, _ = report_delivery
    report.draft = draft
    report.job_status = "成功"
    read_receipt = AsyncMock()
    monkeypatch.setattr(delivery, "_read_job_receipt", read_receipt)
    saved = attachment_payload("作业-210-分析报告.html")
    monkeypatch.setattr(delivery, "_saved_attachment", Mock(return_value=saved))

    outputs, _, reason = await invoke(None, allow_query=False)

    assert not reason and json.loads(outputs[-1].content) == saved
    read_receipt.assert_not_awaited()
    draft_report.assert_not_awaited()
    publisher.ainvoke.assert_not_awaited()


@pytest.mark.asyncio
async def test_partial_job_reports_successful_target_evidence_and_coverage(report_delivery):
    _, _, invoke, draft_report, publisher, _ = report_delivery
    successful = {"name": "成功节点", "exit_code": 0, "stdout": "Mem: 945Mi available"}
    failed = {"name": "失败节点", "exit_code": 1, "stderr": "unsupported shell: python3"}
    receipt = {"task_id": 210, "status": "部分失败", "targets": [successful, failed]}

    outputs, answer, reason = await invoke(receipt)
    resumed, resumed_answer, resumed_reason = await invoke(None, allow_query=True)

    assert outputs and not reason and "1/2" in answer
    assert resumed and not resumed_reason and "1/2" in resumed_answer
    draft_report.assert_awaited_once()
    _, _, _, report_receipt, sources = draft_report.await_args.args
    assert report_receipt["targets"] == [successful] and sources == [successful["stdout"]]
    assert receipt["targets"] == [successful, failed]
    published = publisher.ainvoke.await_args.args[0]["args"]["content"]
    assert "1/2" in published and successful["stdout"] in published and failed["stderr"] not in published
