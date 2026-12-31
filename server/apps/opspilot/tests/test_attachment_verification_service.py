from contextlib import closing
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest

from apps.opspilot.metis.llm.tools.attachment import generate_attachment as attachment
from apps.opspilot.services.workflow_attachment_service import build_attachment_bytes

pytestmark = pytest.mark.unit


@pytest.fixture
def publish(monkeypatch):
    files = []

    def register(**kwargs):
        files.append(kwargs["content_bytes"])
        return SimpleNamespace(id=1, **kwargs)

    monkeypatch.setattr(attachment, "create_workflow_attachment_asset", register)
    return files


def _generate(filename, content="", *, scope=None, **args):
    config = {"execution_id": "turn-1", "attachment_id": "file", "attachment_run_token": uuid4().hex, **(scope or {})}
    return attachment.generate_attachment_file.func(filename=filename, content=content, config={"configurable": config}, **args)


@pytest.mark.parametrize(
    ("filename", "file_type", "scope"),
    [
        ("磁盘报告.docx", None, {}),
        ("磁盘报告.md", "md", {"requested_attachment_file_type": "docx", "prior_attachment_filenames": ["磁盘报告_v1.0.md"]}),
    ],
)
def test_word_delivery_uses_real_docx_and_ignores_second_call(publish, filename, file_type, scope):
    from docx import Document

    scope["attachment_run_token"] = uuid4().hex
    result = _generate(filename, "# 磁盘报告\n\n磁盘风险\n\n| 主机 | 数量 |\n|---|---|\n| A | 260 |", file_type=file_type, scope=scope)
    assert result["filename"] == "磁盘报告.docx"
    assert result["mime_type"].endswith("wordprocessingml.document")
    assert Document(BytesIO(publish[0])).tables[-1].cell(1, 1).text == "260"
    assert _generate("磁盘报告.docx", "第二次生成", scope=scope)["skipped"] is True
    assert len(publish) == 1


@pytest.mark.parametrize("kind", ["docx", "xlsx", "pptx", "pdf"])
def test_sandbox_never_publishes_damaged_files_or_consumes_retry(publish, kind):
    scope = {"attachment_run_token": uuid4().hex, "python_sandbox": SimpleNamespace(read_workspace_file=lambda path: b"invalid")}
    with pytest.raises(ValueError, match="校验"):
        _generate("report." + kind, scope=scope, sandbox_path="report." + kind)
    assert not publish
    assert _generate("report.md", "修改后的正文", scope=scope)["filename"] == "report.md"


def test_invalid_render_is_retried_once_and_only_valid_result_is_published(publish, mocker):
    good = build_attachment_bytes("机房,数量\nA,7", "xlsx")
    render = mocker.patch.object(attachment, "build_attachment_bytes", side_effect=[b"not xlsx", good])
    result = _generate("report.xlsx", "机房,数量\nA,7")
    assert render.call_count == 2
    assert publish == [good]
    assert result["filename"] == "report.xlsx"


def test_valid_file_missing_data_rows_cannot_be_delivered(publish, mocker):
    bad = build_attachment_bytes("机房,数量\nA,7", "xlsx")
    render = mocker.patch.object(attachment, "build_attachment_bytes", return_value=bad)
    with pytest.raises(ValueError, match="校验"):
        _generate("report.xlsx", "机房,数量\nA,7\nB,14")
    assert render.call_count == 2
    assert not publish


def test_word_missing_table_is_rejected(publish, mocker):
    incomplete = build_attachment_bytes("是报告但无表格", "docx")
    mocker.patch.object(attachment, "build_attachment_bytes", return_value=incomplete)
    with pytest.raises(ValueError, match="校验"):
        _generate("报告.docx", "# 数据\n\n| 行 | 数量 |\n|---|---|\n| A | 1 |")
    assert not publish


@pytest.mark.parametrize("kind", ["docx", "xlsx", "pptx", "pdf"])
def test_no_empty_report_is_registered(publish, kind):
    with pytest.raises(ValueError, match="正文"):
        _generate("report." + kind, "   ")
    assert not publish


def test_sandbox_and_saved_bytes_can_publish_an_image_only_pdf(publish):
    import pymupdf

    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.draw_rect((40, 40, 240, 240), fill=(0.5, 0.4, 0.1))
        data = pdf.tobytes()
    saved = []
    scope = {"python_sandbox": SimpleNamespace(read_workspace_file=lambda path: data), "save_attachment_bytes": lambda *args: saved.append(args)}
    result = _generate("报告.pdf", sandbox_path="源文件.pdf", scope=scope)
    assert saved == [("报告.pdf", data, "pdf")]
    asset = attachment.publish_saved_bytes(
        execution_id="turn-1", attachment_id="report", filename="报告.pdf", content=data, file_type="pdf", created_by="tester"
    )
    assert result["filename"] == asset.filename == "报告.pdf"
    assert publish == [data, data]


def test_source_saved_once_after_format_resolution_and_before_rendering(publish):
    saved = []
    scope = {"attachment_run_token": uuid4().hex, "requested_attachment_file_type": "docx", "save_report_source": lambda *args: saved.append(args)}
    _generate("报告.md", "分析正文", scope=scope)
    _generate("报告.md", "不覆盖正文", scope=scope)
    assert len(saved) == 1
    kind, source = saved[0]
    assert kind == source["file_type"] == "docx"
    assert source["filename"] == "报告.docx" and source["content"] == "分析正文"


def test_missing_slides_rejected_before_registration(tmp_path, monkeypatch, mocker):
    from apps.opspilot.services.ppt_master_runtime import begin_ppt_run, publish_latest_export

    monkeypatch.setenv("OPSPILOT_PPT_TMP_ROOT", str(tmp_path))
    request = SimpleNamespace(extra_config={"execution_id": "report-1"})
    project = begin_ppt_run(request) / "projects" / "disk"
    (project / "svg_output").mkdir(parents=True)
    for i in range(3):
        (project / "svg_output" / f"{i}.svg").write_text("<svg/>")
    (project / "exports").mkdir()
    (project / "exports" / "disk.pptx").write_bytes(build_attachment_bytes("# 仅一页", "pptx"))
    create = mocker.patch("apps.opspilot.services.workflow_attachment_service.create_workflow_attachment_asset")
    assert publish_latest_export(request, []) == ""
    create.assert_not_called()
    assert "校验" in request._ppt_user_notice
    assert not getattr(request, "_ppt_download_event", None)


@pytest.mark.django_db
@pytest.mark.parametrize("kind", ["docx", "xlsx", "pptx", "pdf"])
def test_downloaded_file_opens_in_native_reader(kind, monkeypatch):
    import os
    from pathlib import Path

    from django.core.files.storage import InMemoryStorage

    from apps.opspilot.services import workflow_attachment_service as service
    from apps.opspilot.views.chat_flow import download_workflow_attachment

    if kind == "pdf" and not os.environ.get("EXECUTABLE_PATH"):
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            if not Path(playwright.chromium.executable_path).exists():
                pytest.skip("当前未安装 Playwright Chromium，需提供 EXECUTABLE_PATH")
    storage = InMemoryStorage()
    monkeypatch.setattr(service.WorkflowAttachmentAsset._meta.get_field("file"), "storage", storage)
    requests = []

    def upload(*, filename, content_bytes, mime_type):
        requests.append(filename)
        if len(requests) == 1:
            raise ConnectionRefusedError
        return storage.save(filename, service.ContentFile(content_bytes))

    monkeypatch.setattr(service, "_upload_workflow_attachment_bytes", upload)
    source = "Host,Total\nA,260" if kind == "xlsx" else "# Overview\n\n## Risk\n\nTotal 260"
    result = _generate("report." + kind, source)
    assert requests == ["report." + kind] * 2
    token = result["file_url"].split("/")[-2]
    with closing(download_workflow_attachment(None, token)) as response:
        assert response.status_code == 200 and response["Content-Type"] == result["mime_type"]
        payload = BytesIO(b"".join(response.streaming_content))
    if kind == "docx":
        from docx import Document

        assert "Total 260" in [p.text for p in Document(payload).paragraphs]
    elif kind == "xlsx":
        from openpyxl import load_workbook

        assert list(load_workbook(payload).active.values) == [("Host", "Total"), ("A", 260)]
    elif kind == "pptx":
        from pptx import Presentation

        assert any("260" in shape.text for slide in Presentation(payload).slides for shape in slide.shapes if shape.has_text_frame)
    else:
        import pymupdf

        with pymupdf.open(stream=payload, filetype="pdf") as doc:
            assert any("260" in page.get_text() for page in doc)


def test_interactive_file_id_reserved_for_documents(publish):
    result = _generate("report.md", "其他内容", scope={"attachment_id": "interactive-report"})
    assert result["attachment_id"] != "interactive-report"
    assert publish == ["其他内容".encode()]


def test_ppt_publish_retains_bytes_and_reports_registration_failure(tmp_path, monkeypatch, mocker):
    from apps.opspilot.services.ppt_master_runtime import begin_ppt_run, publish_latest_export

    monkeypatch.setenv("OPSPILOT_PPT_TMP_ROOT", str(tmp_path))
    request = SimpleNamespace(extra_config={"execution_id": "report-1"})
    directory = begin_ppt_run(request)
    saved = []
    data = build_attachment_bytes("# 财务简报", "pptx")
    (directory / "deck.pptx").write_bytes(data)
    scope = {"save_attachment_bytes": lambda *args: saved.append(args), "attachment_id": "interactive-report"}
    register = mocker.patch("apps.opspilot.services.workflow_attachment_service.create_workflow_attachment_asset", side_effect=ConnectionError)
    assert publish_latest_export(request, [], configurable=scope) == ""
    assert saved == [("deck_v1.0.pptx", data, "pptx")]
    assert register.call_args.kwargs["attachment_id"] == "interactive-report"
    assert "失败" in request._ppt_user_notice
    assert not getattr(request, "_ppt_download_event", None)


def test_long_word_table_preserves_all_rows_and_repeats_column_names(publish):
    from docx import Document

    source = "# 风险明细\n\n| 主机 | 使用率 |\n|---|---|\n" + "\n".join(f"| host-{i} | 90% |" for i in range(260))
    _generate("风险明细.docx", source)
    table = Document(BytesIO(publish[0])).tables[0]
    assert len(table.rows) == 261 and table.rows[-1].cells[0].text == "host-259"
    assert table.rows[0]._tr.xpath("./w:trPr/w:tblHeader")
    assert all(row._tr.xpath("./w:trPr/w:cantSplit") for row in table.rows)


def test_explicit_word_request_accepts_markdown_source(publish):
    _generate("磁盘报告.md", "风险明细", scope={"requested_attachment_file_type": "docx"}, content_format="markdown")
    assert publish[0].startswith(b"PK")


def test_empty_render_is_retried_and_wrong_worksheet_columns_detected(publish, mocker):
    missing = build_attachment_bytes("城市,数量\nA,7", "xlsx")
    render = mocker.patch.object(attachment, "build_attachment_bytes", side_effect=[b"", missing])
    with pytest.raises(ValueError, match="校验"):
        _generate("report.xlsx", "机房,数量\nA,7")
    assert render.call_count == 2
    assert not publish


def test_ppt_failure_to_sign_has_no_success_event(tmp_path, monkeypatch, mocker):
    from apps.opspilot.services.ppt_master_runtime import begin_ppt_run, publish_latest_export

    monkeypatch.setenv("OPSPILOT_PPT_TMP_ROOT", str(tmp_path))
    request = SimpleNamespace(extra_config={"execution_id": "report-1"})
    directory = begin_ppt_run(request)
    (directory / "deck.pptx").write_bytes(build_attachment_bytes("# 财务简报", "pptx"))
    mocker.patch("apps.opspilot.services.workflow_attachment_service.create_workflow_attachment_asset")
    mocker.patch("apps.opspilot.services.workflow_attachment_service.build_signed_attachment_download_url", side_effect=RuntimeError)
    assert publish_latest_export(request, []) == ""
    assert "下载链接失败" in request._ppt_user_notice
    assert not getattr(request, "_ppt_download_event", None)


def test_transient_pdf_renderer_failure_can_recover_once(publish, mocker):
    import pymupdf

    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((100, 100), "Risk details")
        valid = pdf.tobytes()
    render = mocker.patch("apps.opspilot.services.attachment_theme._launch_chromium_pdf", side_effect=[TimeoutError, valid])
    _generate("report.pdf", "Risk details")
    assert render.call_count == 2
    assert publish == [valid]


@pytest.mark.parametrize("kind", ["docx", "xlsx"])
def test_renderer_repairs_illegal_xml_controls_without_dropping_visible_data(kind, publish):
    from docx import Document
    from openpyxl import load_workbook

    content = "主机,使用率\nweb\x00-01,90%" if kind == "xlsx" else "主机 web\x00-01，使用率 90%"
    _generate("report." + kind, content)
    if kind == "xlsx":
        assert load_workbook(BytesIO(publish[0])).active.cell(2, 1).value == "web�-01"
    else:
        assert any("web�-01" in row.text for row in Document(BytesIO(publish[0])).paragraphs)


def test_sandbox_workbook_with_unbounded_dimensions_is_rejected(publish):
    from openpyxl import Workbook

    workbook = Workbook()
    workbook.active["XFD1048576"] = "end"
    buf = BytesIO()
    workbook.save(buf)
    scope = {"python_sandbox": SimpleNamespace(read_workspace_file=lambda path: buf.getvalue())}
    with pytest.raises(ValueError, match="资源限制"):
        _generate("report.xlsx", sandbox_path="report.xlsx", scope=scope)
    assert not publish


@pytest.mark.django_db
def test_after_upload_disconnect_existing_registration_prevents_second_upload(mocker):
    from apps.opspilot.services import workflow_attachment_service as service

    def concurrent_registration(**kwargs):
        service.WorkflowAttachmentAsset.objects.create(
            execution_id="turn-1",
            attachment_id="file",
            filename=kwargs["filename"],
            file="already-registered.docx",
            mime_type=kwargs["mime_type"],
        )
        raise ConnectionResetError

    upload = mocker.patch.object(service, "_upload_workflow_attachment_bytes", side_effect=concurrent_registration)
    result = _generate("report.docx", "功能测试")
    assert upload.call_count == 1
    assert result["attachment_asset_id"] == service.WorkflowAttachmentAsset.objects.get(attachment_id="file").id


def test_empty_ppt_placeholders_cannot_be_published(publish):
    from pptx import Presentation

    deck = Presentation()
    deck.slides.add_slide(deck.slide_layouts[0])
    data = BytesIO()
    deck.save(data)
    scope = {"python_sandbox": SimpleNamespace(read_workspace_file=lambda path: data.getvalue())}
    with pytest.raises(ValueError, match="校验"):
        _generate("report.pptx", sandbox_path="report.pptx", scope=scope)
    assert not publish


@pytest.mark.parametrize("kind", ["docx", "xlsx", "pdf"])
def test_changed_totals_in_valid_document_cannot_be_published(kind, publish, mocker):
    source = "Hosts,Count\nTotal,260" if kind == "xlsx" else "Total 260"
    if kind == "pdf":
        import pymupdf

        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((10, 50), "Total 60")
            bad = pdf.tobytes()
    else:
        bad = build_attachment_bytes(source.replace("260", "60"), kind)
    mocker.patch.object(attachment, "build_attachment_bytes", return_value=bad)
    with pytest.raises(ValueError, match="校验"):
        _generate("report." + kind, source)
    assert not publish


def test_excel_merged_titles_and_formula_like_values_survive_verification(publish):
    from openpyxl import load_workbook

    _generate("report.xlsx", "风险,\n主机,数量\n=1+1,260", merges=["A1:B1"], header_rows=2)
    book = load_workbook(BytesIO(publish[0]))
    assert list(book.active.values) == [("风险", None), ("主机", "数量"), ("=1+1", 260)]
    assert book.active["A3"].data_type == "s"


def test_blank_page_inside_generated_pdf_cannot_be_published(publish, mocker):
    import pymupdf

    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((100, 100), "Total 260")
        pdf.new_page()
        pdf.new_page().insert_text((100, 100), "Risk details")
        bad = pdf.tobytes()
    mocker.patch.object(attachment, "build_attachment_bytes", return_value=bad)
    with pytest.raises(ValueError, match="校验"):
        _generate("report.pdf", "Total 260\n\nRisk details")
    assert not publish


def test_paged_content_uses_word_page_breaks_and_replays_saved_source(publish):
    from docx import Document

    saved = []
    pages = ["## 服务台\n\n只读检查", "## 值班组\n\n复核结果"]
    scope = {"save_report_source": lambda kind, source: saved.append(source)}
    _generate("通知.docx", pages, title="通知", scope=scope)
    (source,) = saved
    assert isinstance(source["content"], str)
    _generate(**source)
    assert len(publish) == 2
    for data in publish:
        paragraphs = Document(BytesIO(data)).paragraphs
        assert [p.text for p in paragraphs if p.text.strip()] == ["通知", "服务台", "只读检查", "值班组", "复核结果"]
        assert [i for i, p in enumerate(paragraphs) if p._p.xpath('.//w:br[@w:type="page"]')] == [3]


@pytest.mark.parametrize("pages", [[], [" ", "\n"]])
def test_paged_content_empty_document_stays_unpublished(publish, pages):
    with pytest.raises(ValueError, match="正文不能为空"):
        _generate("记录.pdf", pages)
    assert not publish


def test_paged_content_does_not_convert_csv_rows_to_pages(publish):
    with pytest.raises(ValueError, match="PDF"):
        _generate("清单.csv", ["id", "12"], file_type="csv")
    assert not publish
