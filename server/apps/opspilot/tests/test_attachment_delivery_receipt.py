import json

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from apps.opspilot.metis.llm.agent.tool_execution_planner import (
    GENERATE_ATTACHMENT_FILE_TOOL_NAME,
    ToolExecutionPlan,
    _ensure_forced_steps,
    attachment_delivery_receipt,
    requested_attachment_file_type,
)
from apps.opspilot.metis.llm.tools.resident_builtins import forced_resident_steps, looks_like_attachment_file_task

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("question", "file_type"),
    [
        ("获取容器节点的系统配置并分析是否有需要优化的，并梳理成html报告", "html"),
        ("把 CSV 结果写成 .HTML 报告", "html"),
        ("Save the report as Markdown", "md"),
        ("导出 Excel 文件", "xlsx"),
        ("导出报告，下载成 PPT", "pptx"),
        ("不要生成 PDF，制作 HTML 报告", "html"),
    ],
)
def test_explicit_attachment_format(question, file_type):
    assert looks_like_attachment_file_task(question)
    assert requested_attachment_file_type(question) == file_type


@pytest.mark.parametrize(
    ("question", "file_type"),
    [
        ("麻烦制作 HTML 报告", "html"),
        ("请为我制作 HTML 报告", "html"),
        ("用绘图技能包制作一张 GIF", "gif"),
        ("汇总本次执行结果后制作 PDF 报告", "pdf"),
    ],
)
def test_production_phrasing_adds_attachment_step(question, file_type):
    plan = _ensure_forced_steps(
        ToolExecutionPlan(goal="整理结果", steps=[]),
        forced_resident_steps(question, {GENERATE_ATTACHMENT_FILE_TOOL_NAME}),
        max_steps=4,
    )

    assert requested_attachment_file_type(question) == file_type
    assert [step.tools for step in plan.steps] == [[GENERATE_ATTACHMENT_FILE_TOOL_NAME]]


@pytest.mark.parametrize(
    "question",
    [
        "只预览已经生成的 HTML 报告",
        "讲解如何制作 HTML 报告",
        "请勿生成 HTML 报告",
        "不要生成 HTML 报告",
        "不要用绘图技能包制作 GIF",
        "不可以制作 HTML 报告",
        "请复制作业报告",
        "查看定制作业报告",
        "Do not create an HTML report",
        "你觉得这个 HTML 报告的内容是什么？",
    ],
)
def test_mentioning_report_format_does_not_request_delivery(question):
    assert not looks_like_attachment_file_task(question)
    assert requested_attachment_file_type(question) is None


def _receipt(**overrides):
    payload = {
        "attachment_asset_id": 42,
        "attachment_id": "att-42",
        "filename": "配置报告.html",
        "file_url": "/api/proxy/opspilot/bot_mgmt/workflow_attachment/download/token:123:signature/",
        "mime_type": "text/html",
        **overrides,
    }
    return ToolMessage(content=json.dumps(payload), name=GENERATE_ATTACHMENT_FILE_TOOL_NAME, tool_call_id="publish-42")


def test_delivery_requires_the_requested_format_and_successful_attachment_receipt():
    messages = [AIMessage(content="已生成 HTML 报告"), _receipt()]

    delivery = attachment_delivery_receipt(messages, "html")

    assert delivery is not None
    assert delivery.attachment_asset_id == 42
    assert delivery.filename == "配置报告.html"
    assert attachment_delivery_receipt(messages, "pdf") is None
    assert attachment_delivery_receipt(messages[:1], "html") is None
    assert attachment_delivery_receipt([messages[1].model_copy(update={"status": "error"})], "html") is None


@pytest.mark.parametrize(
    "override",
    [
        {"skipped": True},
        {"attachment_asset_id": True},
        {"attachment_asset_id": None},
        {"attachment_id": " "},
        {"mime_type": "text/plain"},
        {"file_url": "/tmp/report.html"},
        {"file_url": "https://example.net/report.html"},
    ],
)
def test_delivery_rejects_unpublished_or_invalid_artifact_receipts(override):
    assert attachment_delivery_receipt([_receipt(**override)], "html") is None
