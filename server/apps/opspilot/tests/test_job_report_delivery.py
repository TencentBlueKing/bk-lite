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

    async def invoke(receipt, *, allow_query=False, evidence=None):
        return await delivery.deliver_job_report(
            scope="test-report-scope",
            report=report,
            config={"configurable": {}},
            model=Mock(),
            publisher=publisher,
            receipt=receipt,
            allow_query=allow_query,
            progress=AsyncMock(),
            evidence=evidence,
        )

    return report, draft, invoke, draft_report, publisher, persist


def indexed_draft(evidence, *ids):
    return delivery.IndexedReport(
        title="版本",
        summary="运行状态",
        findings=[dict(area="指标", evidence_id=index, assessment="实测", recommendation="复查", evidence="伪造原文", evidence_source="伪造来源") for index in ids],
    ).resolve(evidence)


def test_supplement_limits_include_line_numbers_and_do_not_consume_ids(report_delivery):
    report, *_ = report_delivery
    evidence = delivery.ReportEvidence(report, {1: "version: 3"})
    assert not evidence.add("metrics", " \t\n   ")
    with pytest.raises(ValueError):
        evidence.add("", "missing source")
    with pytest.raises(ValueError):
        evidence.add("metrics", "oversized", max_chars=3)
    with pytest.raises(ValueError):
        evidence.add("metrics", "A\nB", max_chars=8)
    with pytest.raises(KeyError):
        indexed_draft(evidence, 2)
    assert evidence.add("metrics", "A\nB", max_chars=9) == "2: A\n3: B"
    line = "甲" * 550 + "  乙"
    assert evidence.add("samples", line) == f"4: {line[:550]}\n5:   乙"
    assert "".join(item.evidence for item in indexed_draft(evidence, 4, 5).findings) == line


@pytest.mark.asyncio
async def test_report_publishes_only_resolved_lines_and_keeps_sources_on_resume(report_delivery):
    report, _, invoke, draft_report, publisher, persist = report_delivery
    receipt = {"task_id": 210, "status": "成功", "targets": [{"exit_code": 0, "stdout": "version: 3"}]}
    evidence = delivery.ReportEvidence(report, delivery.indexed_report_receipt(receipt)[1])
    assert evidence.add("metrics", "latency: 24 ms\nnot selected") == "2: latency: 24 ms\n3: not selected"
    assert evidence.add("inventory", "release: beta") == "4: release: beta"
    with pytest.raises(KeyError):
        indexed_draft(evidence, 5)
    report.draft = indexed_draft(evidence, 1, 2, 4)

    outputs, _, reason = await invoke(receipt, evidence=evidence)
    assert outputs and not reason
    body = publisher.ainvoke.await_args.args[0]["args"]["content"]
    assert all(value in body for value in ("version: 3", "metrics", "latency: 24 ms", "inventory", "release: beta"))
    assert "not selected" not in body and "伪造" not in body
    assert "not selected" not in report.model_dump_json()
    report.draft = delivery.JobReportTask.model_validate_json(report.model_dump_json()).draft
    resumed, _, reason = await invoke(None)
    assert resumed and not reason and publisher.ainvoke.await_args.args[0]["args"]["content"] == body
    draft_report.assert_not_awaited()
    persist.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid", ["substring", "source", "stdout", "execution", "task", "unread", "failed"])
async def test_report_rejects_unbound_or_changed_evidence(invalid, report_delivery):
    report, _, invoke, _, publisher, persist = report_delivery
    target = {"exit_code": 0, "stdout": "version: 3"}
    receipt = {"task_id": 210, "status": "成功", "targets": [target]}
    evidence = delivery.ReportEvidence(report, delivery.indexed_report_receipt(receipt)[1])
    evidence.add("metrics", "latency: 24 ms")
    report.draft = indexed_draft(evidence, 1, 2)
    if invalid == "substring":
        report.draft.findings[1].evidence = "24 ms"
    elif invalid == "source":
        report.draft.findings[1].evidence_source = "inventory"
    elif invalid == "stdout":
        target["stdout"] = "version: 4"
    elif invalid == "execution":
        report.execution_id = "other"
    elif invalid == "task":
        report.task_id = receipt["task_id"] = 211
    elif invalid == "unread":
        evidence = delivery.ReportEvidence(report, delivery.indexed_report_receipt(receipt)[1])
    elif invalid == "failed":
        target["exit_code"] = 1
    outputs, _, reason = await invoke(receipt, evidence=evidence)

    assert not outputs and reason
    publisher.ainvoke.assert_not_awaited()
    persist.assert_not_called()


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
