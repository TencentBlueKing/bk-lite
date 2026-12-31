"""Word 排版和 OOXML。仅在生成 Word 时加载。"""

from __future__ import annotations

from io import BytesIO

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

from apps.opspilot.services import attachment_document as theme

_BODY_HEADING_PT = {1: 16, 2: 14, 3: 12, 4: 12}
_BODY_HEADING_COLOR = {1: theme.TITLE, 2: theme.SECTION, 3: theme.TEXT, 4: theme.TEXT}
_TOC_TAB_TWIPS = "8306"
_USABLE_MM = 146
_TABLE_GAP_PT = 10


def render_docx(content: str, title: str, *, genre: str = "business_report") -> bytes:
    kind = theme.document_genre(genre)
    document = Document()
    _prepare_docx(document, title)
    cover, body = theme.document_front(content, title, kind, page_breaks=True)
    if kind.toc:
        _add_docx_cover(document, title, cover, kind)
        toc_section = document.add_section(WD_SECTION.NEW_PAGE)
        _prepare_page(toc_section)
        _add_docx_toc(document, theme.toc_targets(body))
        body_section = document.add_section(WD_SECTION.NEW_PAGE)
        _prepare_page(body_section)
        _show_body_chrome(body_section, title)
        _restart_page_numbers(document.sections[-1])
    else:
        _show_body_chrome(document.sections[0], title, blank_first_header=True)
        _restart_page_numbers(document.sections[0])
        if kind.cover:
            _add_docx_cover(document, title, cover, kind)
        else:
            _add_docx_official_title(document, title)
    _add_docx_body(document, body, kind)
    if not body and kind.cover:
        _add_docx_paragraph(document, [theme.TextRun(title or content or " ")], kind.rhythm)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _add_docx_body(document, body, genre: theme.DocumentGenre) -> None:
    open_level = 0
    bookmark = 0
    for block in body:
        if block[0] != "heading":
            _add_docx_block(document, block, genre, callout=bool(open_level))
            continue

        _, level, runs = block
        text = theme.inline_text(runs)
        if level <= open_level:
            open_level = 0
        if text in genre.callout_titles:
            open_level = level
        in_toc = level <= 3 and bool(text)
        if in_toc:
            bookmark += 1
        _add_docx_heading(document, runs, level, bookmark_id=bookmark if in_toc else 0, callout=bool(open_level))


def _prepare_docx(document, title) -> None:
    _prepare_page(document.sections[0])
    normal = document.styles["Normal"]
    normal.font.name = theme.FONT
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = RGBColor.from_string(theme.TEXT)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), theme.FONT)
    for level, size in _BODY_HEADING_PT.items():
        heading_style = document.styles[f"Heading {level}"]
        heading_style.font.name = theme.FONT
        heading_style.font.size = Pt(size)
        heading_style.font.bold = True
        heading_style.font.color.rgb = RGBColor.from_string(_BODY_HEADING_COLOR[level])
        heading_style.element.rPr.rFonts.set(qn("w:eastAsia"), theme.FONT)
    document.core_properties.title = title or ""


def _prepare_page(section) -> None:
    section.page_width = Mm(210)
    section.page_height = Mm(297)
    section.left_margin = Mm(31.8)
    section.right_margin = Mm(31.8)
    section.top_margin = Mm(25.4)
    section.bottom_margin = Mm(25.4)
    section.header_distance = Mm(8)
    section.footer_distance = Mm(8)


def _show_body_chrome(section, title, *, blank_first_header: bool = False) -> None:
    section.header.is_linked_to_previous = False
    section.footer.is_linked_to_previous = False
    if blank_first_header:
        section.different_first_page_header_footer = True
        section.first_page_header.is_linked_to_previous = False
        section.first_page_footer.is_linked_to_previous = False
        _write_page_footer(section.first_page_footer.paragraphs[0])
    _write_running_header(section.header.paragraphs[0], title)
    _write_page_footer(section.footer.paragraphs[0])


def _write_running_header(header, title) -> None:
    header.alignment = WD_ALIGN_PARAGRAPH.LEFT
    header_run = header.add_run(title or "")
    _paint_docx_run(header_run, size=9, color=theme.MUTED)
    _mark_edge(header, edge="bottom", size="6", space="1", color=theme.LINE)


def _word_element(tag: str, **attributes: str):
    return OxmlElement(f"w:{tag}", attrs={qn(f"w:{name}"): value for name, value in attributes.items()})


def _instruction(text: str):
    instruction = OxmlElement("w:instrText")
    instruction.set(qn("xml:space"), "preserve")
    instruction.text = text
    return instruction


def _write_page_footer(footer) -> None:
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    prefix = footer.add_run("第 ")
    _paint_docx_run(prefix, size=9, color=theme.MUTED)
    field = footer.add_run()
    _paint_docx_run(field, size=9, color=theme.MUTED)
    field._r.append(_word_element("fldChar", fldCharType="begin"))
    field._r.append(_instruction(" PAGE "))
    field._r.append(_word_element("fldChar", fldCharType="end"))
    suffix = footer.add_run(" 页")
    _paint_docx_run(suffix, size=9, color=theme.MUTED)


def _restart_page_numbers(section) -> None:
    section._sectPr.append(_word_element("pgNumType", start="1"))


def _paint_docx_run(run, *, code: bool = False, bold: bool = False, size: float | None = None, color: str = theme.TEXT) -> None:
    font_name = theme.CODE_FONT if code else theme.FONT
    run.font.name = font_name
    run.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)
    if size:
        run.font.size = Pt(size)
    run._element.rPr.rFonts.set(qn("w:eastAsia"), font_name)


def _fill_docx_runs(
    paragraph,
    runs: list[theme.TextRun],
    *,
    bold: bool = False,
    size: float | None = None,
    color: str = theme.TEXT,
) -> None:
    for run in runs:
        href = theme.safe_href(run.href)
        if href:
            _add_docx_hyperlink(paragraph, run, href, bold=bold or run.bold)
            continue
        text_run = paragraph.add_run(run.text)
        run_color = theme.EMPHASIS if run.emphasis else color
        _paint_docx_run(text_run, code=run.code, bold=bold or run.bold or run.emphasis, size=size, color=run_color)
        if run.code:
            text_run._element.get_or_add_rPr().append(_word_element("shd", val="clear", fill=theme.CODE_FILL))


def _add_docx_hyperlink(paragraph, run: theme.TextRun, href: str, *, bold: bool) -> None:
    relation_id = paragraph.part.relate_to(href, RT.HYPERLINK, is_external=True)
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), relation_id)
    text_run = OxmlElement("w:r")
    properties = OxmlElement("w:rPr")
    font_name = theme.CODE_FONT if run.code else theme.FONT
    properties.append(_word_element("rFonts", ascii=font_name, hAnsi=font_name, eastAsia=font_name))
    properties.append(_word_element("color", val=theme.SECTION))
    properties.append(_word_element("u", val="single"))
    if bold:
        properties.append(OxmlElement("w:b"))
    text_run.append(properties)
    text = OxmlElement("w:t")
    text.set(qn("xml:space"), "preserve")
    text.text = run.text
    text_run.append(text)
    hyperlink.append(text_run)
    paragraph._p.append(hyperlink)


def _mark_edge(paragraph, *, edge: str, size: str, space: str, color: str) -> None:
    properties = paragraph._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    borders.append(_word_element(edge, val="single", sz=size, space=space, color=color))
    properties.append(borders)


def _add_docx_official_title(document, title) -> None:
    paragraph = document.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.first_line_indent = Pt(0)
    paragraph.paragraph_format.space_after = Pt(16)
    run = paragraph.add_run((title or "").strip() or " ")
    _paint_docx_run(run, bold=True, size=22, color=theme.TITLE)


def _add_docx_cover(document, title, blocks, genre: theme.DocumentGenre) -> None:
    subtitle, meta = theme.cover_notes(blocks, genre)
    if genre.eyebrow:
        eyebrow = document.add_paragraph()
        eyebrow.paragraph_format.space_after = Pt(10)
        run = eyebrow.add_run(genre.eyebrow)
        _paint_docx_run(run, bold=True, size=12, color=theme.SECTION)
    title_paragraph = document.add_paragraph()
    title_paragraph.paragraph_format.space_after = Pt(6 if subtitle else 22)
    run = title_paragraph.add_run((title or "").strip() or " ")
    _paint_docx_run(run, bold=True, size=26, color=theme.TITLE)
    for index, runs in enumerate(subtitle):
        paragraph = document.add_paragraph()
        paragraph.paragraph_format.space_after = Pt(22 if index == len(subtitle) - 1 else 4)
        _fill_docx_runs(paragraph, runs, size=14, color=theme.MUTED)
    for runs in meta:
        paragraph = document.add_paragraph()
        paragraph.paragraph_format.space_after = Pt(2)
        _fill_docx_runs(paragraph, runs, size=10.5, color=theme.MUTED)


def _add_docx_toc(document, targets) -> None:
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.space_after = Pt(12)
    run = paragraph.add_run("目录")
    _paint_docx_run(run, bold=True, size=16, color=theme.TITLE)
    for index, (level, text, page) in enumerate(targets, start=1):
        item = document.add_paragraph()
        item.paragraph_format.line_spacing = 1.5
        if level >= 3:
            item.paragraph_format.left_indent = Pt(21)
            item.paragraph_format.space_before = Pt(0)
            item.paragraph_format.space_after = Pt(3)
        else:
            item.paragraph_format.space_before = Pt(6)
            item.paragraph_format.space_after = Pt(6)
        tabs = OxmlElement("w:tabs")
        tabs.append(_word_element("tab", val="right", leader="dot", pos=_TOC_TAB_TWIPS))
        item._p.get_or_add_pPr().append(tabs)
        entry = item.add_run(text)
        _paint_docx_run(entry, size=12, color=theme.TEXT)
        _append_pageref(item, f"_Toc{index}", page)


def _append_pageref(paragraph, bookmark: str, page: int) -> None:
    tab_run = paragraph.add_run()
    _paint_docx_run(tab_run, size=12, color=theme.TEXT)
    tab_run._r.append(OxmlElement("w:tab"))

    def append_field(element):
        run = paragraph.add_run()
        _paint_docx_run(run, size=12, color=theme.TEXT)
        run._r.append(element)

    append_field(_word_element("fldChar", fldCharType="begin"))
    append_field(_instruction(f" PAGEREF {bookmark} \\h "))
    append_field(_word_element("fldChar", fldCharType="separate"))
    shown = paragraph.add_run(str(page))
    _paint_docx_run(shown, size=12, color=theme.TEXT)
    append_field(_word_element("fldChar", fldCharType="end"))


def _bookmark_heading(paragraph, bookmark_id: int) -> None:
    start = _word_element("bookmarkStart", id=str(bookmark_id), name=f"_Toc{bookmark_id}")
    end = _word_element("bookmarkEnd", id=str(bookmark_id))
    properties = paragraph._p.find(qn("w:pPr"))
    if properties is None:
        paragraph._p.insert(0, start)
    else:
        properties.addnext(start)
    paragraph._p.append(end)


def _add_docx_heading(document, runs, level, *, bookmark_id: int, callout: bool) -> None:
    level = min(level, 4)
    paragraph = document.add_heading("", level=level)
    paragraph.paragraph_format.space_before = Pt(12 if level == 1 else 10)
    paragraph.paragraph_format.space_after = Pt(6)
    _fill_docx_runs(paragraph, runs, bold=True, size=_BODY_HEADING_PT[level], color=_BODY_HEADING_COLOR[level])
    if bookmark_id:
        _bookmark_heading(paragraph, bookmark_id)
    if callout:
        _shade_callout(paragraph)


def _add_docx_paragraph(document, runs, style, *, callout: bool = False, emphasize: bool = False) -> None:
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.left_indent = Pt(6 if callout else 0)
    paragraph.paragraph_format.first_line_indent = Pt(0 if callout else 21)
    paragraph.paragraph_format.line_spacing = 1.6
    paragraph.paragraph_format.space_after = Pt(2 if style == "official" else 7.2)
    _fill_docx_runs(paragraph, theme.with_emphasis(runs) if emphasize else runs)
    if callout:
        _shade_callout(paragraph)


def _add_docx_block(document, block, genre: theme.DocumentGenre, *, callout: bool) -> None:
    kind = block[0]
    emphasize = callout and genre.emphasize_numbers
    if kind in {"ul", "ol"}:
        _add_docx_list(document, block[1], ordered=kind == "ol", callout=callout, emphasize=emphasize)
    elif kind == "paragraph":
        _add_docx_paragraph(document, block[1], genre.rhythm, callout=callout, emphasize=emphasize)
    elif kind == "code":
        paragraph = document.add_paragraph()
        paragraph.paragraph_format.space_after = Pt(8)
        text_run = paragraph.add_run(block[1])
        _paint_docx_run(text_run, code=True)
        paragraph._p.get_or_add_pPr().append(_word_element("shd", val="clear", fill=theme.CODE_FILL))
        if callout:
            _shade_callout(paragraph)
    elif kind == "page_break":
        document.add_page_break()
    elif kind == "hr":
        _mark_edge(document.add_paragraph(), edge="bottom", size="6", space="1", color=theme.LINE)
    elif kind == "table":
        _add_table_gap(document)
        _add_docx_table(document, block[1], block[2])
        _add_table_gap(document)


def _add_docx_list(document, items, *, ordered: bool, callout: bool = False, emphasize: bool = False) -> None:
    for index, item in enumerate(items, start=1):
        paragraph = document.add_paragraph()
        paragraph.paragraph_format.left_indent = Pt(18)
        paragraph.paragraph_format.first_line_indent = Pt(-14)
        paragraph.paragraph_format.space_after = Pt(3)
        marker = paragraph.add_run(f"{index}. " if ordered else "• ")
        _paint_docx_run(marker, size=10.5)
        runs = theme.with_emphasis(item) if emphasize else item
        _fill_docx_runs(paragraph, runs, size=10.5)
        if callout:
            _shade_callout(paragraph)


def _shade_callout(paragraph) -> None:
    paragraph._p.get_or_add_pPr().append(_word_element("shd", val="clear", fill=theme.TABLE_HEADER))
    _mark_edge(paragraph, edge="left", size="12", space="4", color=theme.SECTION)


def _add_table_gap(document) -> None:
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.space_before = Pt(0)
    paragraph.paragraph_format.space_after = Pt(_TABLE_GAP_PT)
    paragraph.paragraph_format.line_spacing = Pt(1)
    paragraph.paragraph_format.first_line_indent = Pt(0)
    paragraph.paragraph_format.left_indent = Pt(0)
    _paint_docx_run(paragraph.add_run(), size=1)


def _add_docx_table(document, header, rows) -> None:
    weights = theme.column_weights(header, rows)
    table = document.add_table(rows=1 + len(rows), cols=len(weights))
    table.autofit = False
    total_weight = sum(weights) or 1
    # 每列先留出四个汉字与单元格边距，再按内容分配余下宽度。
    minimum = min(18, _USABLE_MM / len(weights))
    available = _USABLE_MM - minimum * len(weights)
    widths = [minimum + available * weight / total_weight for weight in weights]
    _set_docx_table_borders(table)
    _write_docx_row(table.rows[0], header, header=True)
    for row_index, row in enumerate(rows, start=1):
        _write_docx_row(table.rows[row_index], row, header=False)
    _set_docx_widths(table, widths)


def _set_docx_table_borders(table) -> None:
    properties = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        borders.append(_word_element(edge, val="single", sz="4", space="0", color=theme.RULE))
    cell_margin = OxmlElement("w:tblCellMar")
    for edge, width in (("top", "60"), ("left", "100"), ("bottom", "60"), ("right", "100")):
        cell_margin.append(_word_element(edge, w=width, type="dxa"))
    properties.append(borders)
    properties.append(cell_margin)


def _write_docx_row(row, cells, *, header: bool) -> None:
    # 长表跨页时重复列名，并尽量保留每行的完整内容。
    properties = row._tr.get_or_add_trPr()
    properties.append(OxmlElement("w:cantSplit"))
    if header:
        properties.append(OxmlElement("w:tblHeader"))
    for index, cell in enumerate(row.cells):
        runs = cells[index] if index < len(cells) else []
        paragraph = cell.paragraphs[0]
        paragraph.paragraph_format.space_before = Pt(0)
        paragraph.paragraph_format.space_after = Pt(0)
        _fill_docx_runs(paragraph, runs, bold=header, size=10, color=theme.TITLE if header else theme.TEXT)
        if header:
            cell._tc.get_or_add_tcPr().append(_word_element("shd", val="clear", fill=theme.TABLE_HEADER))


def _set_docx_widths(table, widths) -> None:
    grid = OxmlElement("w:tblGrid")
    for width in widths:
        grid.append(_word_element("gridCol", w=str(int(width * 56.7))))
    existing = table._tbl.find(qn("w:tblGrid"))
    if existing is not None:
        table._tbl.remove(existing)
    table._tbl.tblPr.addnext(grid)
    for row in table.rows:
        for index, cell in enumerate(row.cells):
            cell.width = Mm(widths[index])
