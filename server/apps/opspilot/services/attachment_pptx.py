"""把分页方案排成 PowerPoint。仅在生成 PPTX 时加载。"""

from __future__ import annotations

from io import BytesIO

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

from apps.opspilot.services.attachment_document import FONT, HEADER_FILL, MUTED, RULE, SECTION, TABLE_HEADER, TEXT, TITLE, TextRun
from apps.opspilot.services.attachment_slides import Slide, plan_slides

# 布局以英寸为单位，绘制时再转换成 PowerPoint 长度。
_WIDTH = 13.333
_HEIGHT = 7.5


def _style_run(run, size: int, color: str, *, bold: bool) -> None:
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)
    run.font.name = FONT
    properties = run._r.get_or_add_rPr()
    for tag in ("a:latin", "a:ea", "a:cs"):
        element = properties.find(qn(tag))
        if element is None:
            element = properties.makeelement(qn(tag), {})
            properties.append(element)
        element.set("typeface", FONT)


def _pptx_paragraph(paragraph, *, before: int = 0, after: int = 0, line: float = 1.35) -> None:
    paragraph.space_before = Pt(before)
    paragraph.space_after = Pt(after)
    paragraph.line_spacing = line


def _pptx_run(paragraph, text: str, size: int, color: str, *, bold: bool = False) -> None:
    run = paragraph.add_run()
    run.text = text
    _style_run(run, size, color, bold=bold)


def _pptx_box(slide, left, top, width, height):
    shape = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    shape.text_frame.word_wrap = True
    return shape.text_frame


def _pptx_bar(slide, left, top, width, height, color: str) -> None:
    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(height))
    shape.fill.solid()
    shape.fill.fore_color.rgb = RGBColor.from_string(color)
    shape.line.fill.background()


def _pptx_table(slide, rows: list[list[str]], has_header: bool, *, top: float = 1.55) -> None:
    column_count = max(len(row) for row in rows)
    padded = [row + [""] * (column_count - len(row)) for row in rows]
    table_width = Inches(12.4)
    shape = slide.shapes.add_table(len(padded), column_count, Inches(0.45), Inches(top), table_width, Inches(min(5.3, 0.46 * len(padded))))
    table = shape.table
    column_width = int(table_width / column_count)
    for index in range(column_count):
        table.columns[index].width = Emu(column_width)
    for row_index, row in enumerate(padded):
        header = has_header and row_index == 0
        for column_index, value in enumerate(row):
            cell = table.cell(row_index, column_index)
            cell.text = value
            cell.text_frame.word_wrap = True
            for paragraph in cell.text_frame.paragraphs:
                _pptx_paragraph(paragraph, line=1.2)
                for run in paragraph.runs:
                    _style_run(run, 12, TITLE if header else TEXT, bold=header)
            cell.fill.solid()
            cell.fill.fore_color.rgb = RGBColor.from_string(HEADER_FILL if header else "FFFFFF")


def _pptx_lines(frame, lines: list[list[TextRun]], size: int, color: str, *, bullet: bool) -> None:
    for index, line in enumerate(lines):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        _pptx_paragraph(paragraph, after=10, line=1.4)
        if bullet:
            _pptx_run(paragraph, "• ", size, color)
        for run in line:
            if run.text:
                _pptx_run(paragraph, run.text, size, color, bold=run.bold)


def _pptx_metric_cards(slide, metrics, top: float, *, compact: bool = False) -> None:
    count = max(1, len(metrics))
    gap = 0.16
    width = (12.0 - gap * (count - 1)) / count
    if compact:
        width = min(width, 2.8)
    height = 1.7 if compact else 3.15
    number_size = 26 if compact or count >= 5 else 36
    for index, item in enumerate(metrics):
        left = 0.66 + index * (width + gap)
        _pptx_bar(slide, left, top, width, height, TABLE_HEADER)
        frame = _pptx_box(slide, left + 0.14, top + 0.16, max(0.4, width - 0.28), height - 0.28)
        _pptx_paragraph(frame.paragraphs[0], line=1.05)
        _pptx_run(frame.paragraphs[0], item["value"], number_size, TITLE, bold=True)
        if item["unit"]:
            _pptx_run(frame.paragraphs[0], " " + item["unit"], 14 if compact else 16, SECTION, bold=True)
        if item["label"]:
            label_size = 12 if len(item["label"]) > 16 else 14 if compact else 16
            label = frame.add_paragraph()
            _pptx_paragraph(label, before=6, line=1.25)
            _pptx_run(label, item["label"], label_size, TEXT, bold=True)
        if item["note"] and not compact:
            note = frame.add_paragraph()
            _pptx_paragraph(note, before=6, line=1.45)
            _pptx_run(note, item["note"], 12, MUTED)


def _pptx_info_cards(slide, cards, top: float) -> None:
    columns = 2 if len(cards) == 4 else len(cards)
    gap = 0.18
    width = (12.0 - gap * (columns - 1)) / columns
    height = 2.15 if len(cards) == 4 else 3.2
    for index, card in enumerate(cards):
        column = index % columns
        row = index // columns
        left = 0.66 + column * (width + gap)
        card_top = top + row * (height + gap)
        _pptx_bar(slide, left, card_top, width, height, TABLE_HEADER)
        frame = _pptx_box(slide, left + 0.18, card_top + 0.16, width - 0.36, height - 0.28)
        _pptx_paragraph(frame.paragraphs[0], line=1.1)
        _pptx_run(frame.paragraphs[0], card["kicker"], 12, SECTION, bold=True)
        title = frame.add_paragraph()
        _pptx_paragraph(title, before=8, line=1.25)
        _pptx_run(title, card["title"], 16, TEXT, bold=True)
        for line in str(card["body"]).splitlines():
            if line.strip():
                body = frame.add_paragraph()
                _pptx_paragraph(body, before=6, line=1.45)
                _pptx_run(body, line.strip(), 13, MUTED)


def _slide_intro(slide, lines, kind: str) -> float:
    """绘制卡片或表格前的说明，返回正文起始位置（英寸）。"""
    if not lines:
        return 1.5 if kind == "cards" else 1.55
    count = len(lines)
    if kind == "metrics":
        height = 0.8 if count == 1 else min(1.6, 0.4 * count)
        top = 2.35 if count == 1 else 1.4 + height + 0.15
        size, color = 20, TEXT
    elif kind == "cards":
        height = 0.55 if count == 1 else min(1.3, 0.4 * count)
        top = 2.05 if count == 1 else 1.4 + height + 0.1
        size, color = 16, MUTED
    else:
        height = 0.7 if count == 1 else min(1.4, 0.35 * count)
        top = 2.2 if count == 1 else 1.4 + height + 0.1
        size, color = 18, TEXT
    _pptx_lines(_pptx_box(slide, 0.7, 1.4, 11.6, height), lines, size, color, bullet=False)
    return top


def _slide_body(slide, page: Slide) -> None:
    if page.role == "metrics" and page.metrics:
        _pptx_metric_cards(slide, page.metrics, _slide_intro(slide, page.lines, "metrics"))
        if page.note:
            note = _pptx_box(slide, 0.7, 6.4, 9.2, 0.5)
            _pptx_lines(note, [page.note], 14, MUTED, bullet=False)
    elif page.role == "cover" and page.metrics:
        _pptx_metric_cards(slide, page.metrics, 2.15, compact=True)
        if page.lines:
            meta = _pptx_box(slide, 0.7, 4.2, 11.4, 2.4)
            _pptx_lines(meta, page.lines, 16, MUTED, bullet=False)
    elif page.role == "cards" and page.cards:
        _pptx_info_cards(slide, page.cards, _slide_intro(slide, page.lines, "cards"))
    elif page.table:
        _pptx_table(slide, page.table, page.header, top=_slide_intro(slide, page.lines, "table"))
    elif page.lines:
        cover = page.role == "cover"
        callout = page.role == "callout"
        body = _pptx_box(slide, 1.0 if callout else 0.7, 3.6 if cover else 2.5 if callout else 1.7, 11.4, 3.2)
        _pptx_lines(body, page.lines, 22 if callout else 20, MUTED if cover else TEXT, bullet=not cover)


def build_pptx_bytes(content: str, title: str) -> bytes:
    presentation = Presentation()
    presentation.slide_width = Inches(_WIDTH)
    presentation.slide_height = Inches(_HEIGHT)
    blank = presentation.slide_layouts[6]
    slides = plan_slides(content, title)
    total = len(slides)
    for number, page in enumerate(slides, start=1):
        slide = presentation.slides.add_slide(blank)
        role = page.role
        if role == "callout":
            background = slide.background.fill
            background.solid()
            background.fore_color.rgb = RGBColor.from_string(TABLE_HEADER)
            _pptx_bar(slide, 0.7, 1.15, 11.9, 5.5, "FFFFFF")
        elif role == "cover":
            _pptx_bar(slide, 0, 0, 0.16, _HEIGHT, TITLE)
        else:
            _pptx_bar(slide, 0, 0, _WIDTH, 0.1, SECTION)
        if role == "cover":
            top, height = (0.85, 0.9) if page.metrics else (1.9, 1.5)
        else:
            top, height = (1.45 if role == "callout" else 0.4), 0.8
        title_box = _pptx_box(slide, 0.7, top, 11.6, height)
        _pptx_run(title_box.paragraphs[0], page.title[:80], 40 if role == "cover" else 28, SECTION if role == "callout" else TITLE, bold=True)
        if role in {"points", "metrics", "cards"}:
            _pptx_bar(slide, 0.7, 1.25, 2.2, 0.04, RULE)
        _slide_body(slide, page)
        if role != "cover":
            footer = _pptx_box(slide, 10.4, 7.05, 2.3, 0.3)
            footer.paragraphs[0].alignment = PP_ALIGN.RIGHT
            _pptx_run(footer.paragraphs[0], f"{number} / {total}", 12, MUTED)
    buffer = BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()
