"""把 Markdown / CSV 收成带主题的 Word、PDF 和 Excel。

Word 与 PDF 共用一份文档结构。PDF 先排成 HTML，再由服务器里的 Chromium 打印。
Excel 是一张表，表头样式和合并范围在写入时套上。python-docx、openpyxl、Playwright
只在真正生成时导入，避免拖慢 Django 启动。
"""

from __future__ import annotations

import csv
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO, StringIO

from apps.core.logger import opspilot_logger as logger
from apps.opspilot.services.attachment_document import (
    CODE_FILL,
    CODE_FONT,
    EMPHASIS,
    FONT,
    HEADER_FILL,
    LINE,
    MUTED,
    RULE,
    SECTION,
    TABLE_HEADER,
    TEXT,
    TITLE,
    DocumentGenre,
    TextRun,
    column_weights,
)
from apps.opspilot.services.attachment_document import cover_notes as _cover_notes
from apps.opspilot.services.attachment_document import document_front as _document_front
from apps.opspilot.services.attachment_document import (
    document_genre,
    inline_text,
    iter_markdown_blocks,
    safe_href,
    should_prefix_title,
    toc_targets,
    with_emphasis,
)

__all__ = [
    "CODE_FILL",
    "CODE_FONT",
    "EMPHASIS",
    "FONT",
    "HEADER_FILL",
    "LINE",
    "MUTED",
    "RULE",
    "SECTION",
    "TABLE_HEADER",
    "TEXT",
    "TITLE",
    "DocumentGenre",
    "TextRun",
    "build_docx_bytes",
    "build_pdf_bytes",
    "build_xlsx_bytes",
    "document_genre",
    "header_row_count",
    "inline_text",
    "iter_markdown_blocks",
    "merge_ranges",
    "print_html_to_pdf",
    "render_document_html",
    "should_prefix_title",
]

_INTEGER_RE = re.compile(r"-?\d+")
_DECIMAL_RE = re.compile(r"-?\d+\.\d+")


def header_row_count(value) -> int:
    if isinstance(value, bool):
        raise ValueError("表头行数无效")
    try:
        count = int(value)
    except (TypeError, ValueError):
        raise ValueError("表头行数无效") from None
    if count < 1:
        raise ValueError("表头行数无效")
    return count


def merge_ranges(value) -> list[str]:
    if value is None or value == "":
        return []
    items = value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        if text.startswith("["):
            try:
                items = json.loads(text)
            except json.JSONDecodeError:
                raise ValueError("合并范围无效") from None
        else:
            items = [part.strip() for part in text.split(",")]
    if isinstance(items, (str, bytes)) or not isinstance(items, (list, tuple)):
        raise ValueError("合并范围无效")
    ranges = [str(item).strip() for item in items if str(item).strip()]
    return ranges


def render_document_html(content: str, title: str, genre: str = "business_report") -> str:
    kind = document_genre(genre)
    cover, body = _document_front(content, title, kind, page_breaks=True)
    parts = [
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">',
        f"<title>{_escape(title)}</title><style>{_DOCUMENT_CSS}</style></head>",
        f'<body class="{kind.rhythm}">',
    ]
    if kind.cover:
        parts.append(_html_cover(title, cover, kind))
    if kind.toc:
        parts.append(_html_toc(toc_targets(body)))
    parts.append('<section class="body">')
    if not kind.cover:
        parts.append(f"<p class=\"doc-title\">{_escape(title or ' ')}</p>")
    parts.append(_html_body(body, kind))
    if not body and kind.cover:
        parts.append(f"<p>{_escape(title or content or ' ')}</p>")
    parts.append("</section></body></html>")
    return "".join(parts)


def _html_body(body: list, genre: DocumentGenre) -> str:
    parts = []
    open_level = 0
    for block in body:
        emphasize = False
        if block[0] == "heading":
            level = block[1]
            text = inline_text(block[2]).strip()
            if open_level and level <= open_level:
                parts.append("</aside>")
                open_level = 0
            if text in genre.callout_titles:
                parts.append('<aside class="callout">')
                open_level = level
        elif open_level and genre.emphasize_numbers:
            emphasize = True
        parts.append(_html_block(block, emphasize=emphasize))
    if open_level:
        parts.append("</aside>")
    return "".join(parts)


def _html_cover(title: str, blocks: list, genre: DocumentGenre) -> str:
    subtitle, meta = _cover_notes(blocks, genre)
    compact = "" if genre.toc else " compact"
    parts = [f'<section class="cover{compact}">']
    if genre.eyebrow:
        parts.append(f'<p class="eyebrow">{_escape(genre.eyebrow)}</p>')
    parts.append(f"<h1>{_escape(title or ' ')}</h1>")
    for runs in subtitle:
        parts.append(f'<p class="subtitle">{_html_runs(runs)}</p>')
    for runs in meta:
        parts.append(f'<p class="meta">{_html_runs(runs)}</p>')
    parts.append("</section>")
    return "".join(parts)


def _html_toc(targets: list[tuple[int, str, int]]) -> str:
    parts = ['<section class="toc"><h1>目录</h1>']
    for level, text, _page in targets:
        marker = " sub" if level >= 3 else ""
        parts.append(f'<p class="toc-row{marker}">{_escape(text)}</p>')
    parts.append("</section>")
    return "".join(parts)


def build_pdf_bytes(content: str, title: str, *, genre: str = "business_report") -> bytes:
    html = render_document_html(content, title, genre)
    return print_html_to_pdf(html, title)


def print_html_to_pdf(html: str, title: str) -> bytes:
    try:
        return _launch_chromium_pdf(html, title)
    except Exception as exc:
        logger.error(
            "attachment pdf print failed error_type=%s",
            type(exc).__name__,
            exc_info=True,
        )
        raise ValueError("PDF 生成失败") from exc


def build_docx_bytes(content: str, title: str, *, genre: str = "business_report") -> bytes:
    # python-docx 及其排版逻辑只在生成 Word 时加载。
    from apps.opspilot.services.attachment_docx import render_docx

    return render_docx(content, title, genre=genre)


def build_xlsx_bytes(content: str, *, header_rows: int = 1, merges: list[str] | None = None) -> bytes:
    # 显著启动成本：openpyxl 仅在生成表格时导入。
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter, range_boundaries

    count = header_row_count(header_rows)
    ranges = merge_ranges(merges)
    rows = _csv_rows(content)
    if count > len(rows):
        raise ValueError("表头行数无效")
    width = max(len(row) for row in rows)
    workbook = Workbook()
    sheet = workbook.active
    thin = Border(
        left=Side(style="thin", color=LINE),
        right=Side(style="thin", color=LINE),
        top=Side(style="thin", color=LINE),
        bottom=Side(style="thin", color=LINE),
    )
    header_fill = PatternFill("solid", fgColor=HEADER_FILL)
    for row_index, row in enumerate(rows, start=1):
        padded = list(row) + [""] * (width - len(row))
        for column_index, cell_text in enumerate(padded, start=1):
            value = _excel_value(cell_text)
            cell = sheet.cell(row_index, column_index, value)
            if isinstance(value, str) and _excel_formula_text(value):
                # openpyxl 会把 = 开头写成公式；Excel 还会执行 + @ tab 以及非数字的 -。
                cell.data_type = "s"
                cell.number_format = "@"
            cell.border = thin
            cell.alignment = Alignment(
                vertical="center",
                wrap_text=True,
                horizontal="right" if isinstance(value, (int, float)) else "left",
            )
            if row_index < count:
                cell.font = Font(name=FONT, bold=True, size=14, color=TEXT)
            elif row_index == count:
                cell.font = Font(name=FONT, bold=True, color=TEXT)
                cell.fill = header_fill
            else:
                cell.font = Font(name=FONT, color=TEXT)
    for ref in ranges:
        _merge_sheet(sheet, ref, row_count=len(rows), column_count=width, range_boundaries=range_boundaries)
    for column_index in range(1, width + 1):
        longest = 0
        for row in rows:
            if column_index - 1 < len(row):
                longest = max(longest, len(str(row[column_index - 1])))
        sheet.column_dimensions[get_column_letter(column_index)].width = min(48, max(10, longest + 2))
    sheet.freeze_panes = f"A{count + 1}"
    sheet.page_setup.fitToPage = True
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


_DOCUMENT_CSS = """
@page { size: A4; margin: 25.4mm 31.8mm 25.4mm 31.8mm; }
body { margin: 0; color: #212121; font-family: "微软雅黑", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif; font-size: 10.5pt; line-height: 1.7; }
.cover, .toc { page-break-after: always; }
.page-break { break-after: page; }
.cover.compact { page-break-after: auto; }
.cover .eyebrow { margin: 0 0 10px; color: #1565C0; font-size: 12pt; font-weight: 700; text-indent: 0; }
.cover h1 { margin: 0 0 6px; font-size: 26pt; line-height: 1.25; color: #1A237E; }
.cover .subtitle { margin: 4px 0 22px; color: #616161; font-size: 14pt; text-indent: 0; }
.cover .meta { margin: 0 0 2px; color: #616161; font-size: 10.5pt; text-indent: 0; }
.toc h1 { margin: 0 0 12px; font-size: 16pt; color: #1565C0; }
.toc-row { margin: 0; padding: 0; font-size: 12pt; line-height: 2; text-indent: 0; }
.toc-row.sub { padding-left: 1.5em; }
h1, h2, h3, h4 { margin: 14px 0 6px; line-height: 1.35; }
h1 { font-size: 16pt; color: #1A237E; }
h2 { font-size: 14pt; color: #1565C0; }
h3, h4 { font-size: 12pt; color: #212121; }
body .body p { text-indent: 2em; line-height: 1.6; }
body.spaced .body p { margin: 0 0 7.2pt; }
body.official .body p { margin: 0 0 2px; }
body .body p.doc-title { margin: 0 0 16pt; text-align: center; text-indent: 0; font-size: 22pt; font-weight: 700; color: #1A237E; }
.callout { margin: 10pt 0; padding: 10pt 12pt; background: #F5F7FA; border-left: 3pt solid #1565C0; }
body .body .callout p { text-indent: 0; }
.emphasis { color: #C62828; font-weight: 700; }
ul, ol { margin: 0 0 10px; padding-left: 1.2em; }
li { margin: 0 0 3px; }
table { width: 100%; border-collapse: collapse; margin: 10pt 0; table-layout: fixed; }
th, td { border: 1px solid #E0E0E0; padding: 6px 8px; vertical-align: middle; word-wrap: break-word; }
th { background: #F5F7FA; color: #1A237E; font-weight: 700; }
code { font-family: Consolas, "Courier New", monospace; background: #F2F3F5; padding: 0 3px; }
pre { margin: 0 0 12px; padding: 8px 10px; background: #F2F3F5; white-space: pre-wrap; }
pre code { background: transparent; padding: 0; }
a { color: #1565C0; text-decoration: underline; }
hr { border: 0; border-top: 1px solid #E0E0E0; margin: 12px 0; }
"""


def _escape(text: str) -> str:
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _html_runs(runs: list[TextRun]) -> str:
    chunks = []
    for run in runs:
        piece = _escape(run.text)
        if run.code:
            piece = f"<code>{piece}</code>"
        if run.bold:
            piece = f"<strong>{piece}</strong>"
        if run.emphasis:
            piece = f'<span class="emphasis">{piece}</span>'
        href = safe_href(run.href)
        if href:
            piece = f'<a href="{_escape(href)}">{piece}</a>'
        chunks.append(piece)
    return "".join(chunks)


def _html_block(block, *, emphasize: bool = False) -> str:
    kind = block[0]
    if kind == "heading":
        level = min(block[1], 4)
        return f"<h{level}>{_html_runs(block[2])}</h{level}>"
    if kind == "paragraph":
        runs = with_emphasis(block[1]) if emphasize else block[1]
        return f"<p>{_html_runs(runs)}</p>"
    if kind == "ul":
        items = "".join(f"<li>{_html_runs(with_emphasis(item) if emphasize else item)}</li>" for item in block[1])
        return f"<ul>{items}</ul>"
    if kind == "ol":
        items = "".join(f"<li>{_html_runs(with_emphasis(item) if emphasize else item)}</li>" for item in block[1])
        return f"<ol>{items}</ol>"
    if kind == "code":
        return f"<pre><code>{_escape(block[1])}</code></pre>"
    if kind == "hr":
        return "<hr>"
    if kind == "page_break":
        return '<div class="page-break"></div>'
    if kind == "table":
        return _html_table(block[1], block[2])
    return ""


def _html_table(header: list, rows: list) -> str:
    weights = column_weights(header, rows)
    total = sum(weights) or 1
    columns = "".join(f'<col style="width:{round(100 * weight / total)}%">' for weight in weights)
    head = "".join(f"<th>{_html_runs(header[index] if index < len(header) else [])}</th>" for index in range(len(weights)))
    body = []
    width = len(weights)
    for row in rows:
        cells = []
        for index in range(width):
            runs = row[index] if index < len(row) else []
            cells.append(f"<td>{_html_runs(runs)}</td>")
        body.append(f"<tr>{''.join(cells)}</tr>")
    return f"<table><colgroup>{columns}</colgroup><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>"


_PDF_PRINT_TIMEOUT_SECONDS = 60


def _launch_chromium_pdf(html: str, title: str) -> bytes:
    header = '<div style="font-family:Microsoft YaHei,sans-serif;font-size:10px;width:100%;' f'padding:0 8px;color:#{MUTED};">{_escape(title)}</div>'
    footer = (
        '<div style="font-family:Microsoft YaHei,sans-serif;font-size:10px;width:100%;'
        f'text-align:center;color:#{MUTED};">第 <span class="pageNumber"></span> 页</div>'
    )

    def _print() -> bytes:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            options = {"headless": True}
            executable = os.environ.get("EXECUTABLE_PATH")
            if executable:
                options["executable_path"] = executable
            browser = playwright.chromium.launch(**options)
            try:
                page = browser.new_page()
                page.set_content(html, wait_until="load")
                return page.pdf(
                    format="A4",
                    print_background=True,
                    display_header_footer=True,
                    header_template=header,
                    footer_template=footer,
                    margin={"top": "25.4mm", "bottom": "25.4mm", "left": "31.8mm", "right": "31.8mm"},
                )
            finally:
                browser.close()

    # 超时后不能 wait=True，否则卡住的 Chromium 仍会拖住调用方。
    executor = ThreadPoolExecutor(max_workers=1)
    try:
        try:
            return executor.submit(_print).result(timeout=_PDF_PRINT_TIMEOUT_SECONDS)
        except TimeoutError as exc:
            raise TimeoutError("pdf print timed out") from exc
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


def _csv_rows(content: str) -> list[list[str]]:
    rows = []
    for row in csv.reader(StringIO((content or "").lstrip("\ufeff"))):
        if any(cell.strip() for cell in row):
            rows.append(row)
    return rows or [[""]]


def _excel_formula_text(value: str) -> bool:
    """Excel 会把这些开头当成公式。已解析成数字的值不会进这里。"""
    probe = value.lstrip(" \t\r\n")
    return bool(probe) and probe[0] in "=+@-\t\r"


def _excel_value(cell: str):
    text = (cell or "").strip()
    if _INTEGER_RE.fullmatch(text):
        return int(text)
    if _DECIMAL_RE.fullmatch(text):
        return float(text)
    return cell


def _merge_sheet(sheet, ref: str, *, row_count: int, column_count: int, range_boundaries) -> None:
    try:
        min_col, min_row, max_col, max_row = range_boundaries(str(ref).replace("$", ""))
    except ValueError:
        raise ValueError(f"合并范围无效: {ref}") from None
    if min_col < 1 or min_row < 1 or max_row > row_count or max_col > column_count or (min_row == max_row and min_col == max_col):
        raise ValueError(f"合并范围无效: {ref}")
    try:
        sheet.merge_cells(ref)
    except ValueError:
        raise ValueError(f"合并范围无效: {ref}") from None
