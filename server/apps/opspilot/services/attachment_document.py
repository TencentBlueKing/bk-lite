"""Word、PDF、网页和幻灯片共用的主题、Markdown 内容和文档分区。"""

from __future__ import annotations

import re

TITLE = "1A237E"
SECTION = "1565C0"
HEADER_FILL = "E3EBFD"
TABLE_HEADER = "F5F7FA"
TEXT = "212121"
MUTED = "616161"
CODE_FILL = "F2F3F5"
LINE = "D9DEE7"
RULE = "E0E0E0"
EMPHASIS = "C62828"
_TOC_LABELS = frozenset({"目录", "目 录"})
_COVER_LABELS = frozenset({"封面"})
_COVER_LINE_LIMIT = 80
_EMPHASIS_LIMIT = 2
_EMPHASIS_RE = re.compile(r"^\d+(?:\.\d+)?%?$")
_PAGE_BODY_PT = 640
FONT = "微软雅黑"
CODE_FONT = "Consolas"
PAGE_BREAK = "{{< pagebreak >}}"

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
_UL_RE = re.compile(r"^(?:[ \t]*)[-*]\s+(.*)$")
_OL_RE = re.compile(r"^(?:[ \t]*)\d+[.)]\s+(.*)$")
_TABLE_SEP_RE = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?$")
_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\([^)]+\)")
_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_SAFE_HREF_RE = re.compile(r"^(https?://|mailto:)\S+$", re.IGNORECASE)


class TextRun:
    def __init__(self, text: str, *, bold: bool = False, code: bool = False, href: str = "", emphasis: bool = False):
        self.text = text
        self.bold = bold
        self.code = code
        self.href = href
        self.emphasis = emphasis


class DocumentGenre:
    def __init__(
        self,
        name: str,
        *,
        rhythm: str,
        eyebrow: str,
        cover: bool,
        toc: bool,
        callout_titles: frozenset[str],
        meta_prefixes: tuple[str, ...],
        emphasize_numbers: bool,
    ):
        self.name = name
        self.rhythm = rhythm
        self.eyebrow = eyebrow
        self.cover = cover
        self.toc = toc
        self.callout_titles = callout_titles
        self.meta_prefixes = meta_prefixes
        self.emphasize_numbers = emphasize_numbers


_GENRES = {
    "business_report": DocumentGenre(
        "business_report",
        rhythm="spaced",
        eyebrow="运维分析报告",
        cover=True,
        toc=True,
        callout_titles=frozenset({"核心结论", "执行摘要"}),
        meta_prefixes=("数据来源", "查询时间", "报告版本"),
        emphasize_numbers=True,
    ),
    "official": DocumentGenre(
        "official",
        rhythm="official",
        eyebrow="",
        cover=False,
        toc=False,
        callout_titles=frozenset(),
        meta_prefixes=(),
        emphasize_numbers=False,
    ),
    "meeting_minutes": DocumentGenre(
        "meeting_minutes",
        rhythm="spaced",
        eyebrow="会议纪要",
        cover=True,
        toc=False,
        callout_titles=frozenset({"决议"}),
        meta_prefixes=("会议时间", "会议地点", "主持人", "记录人"),
        emphasize_numbers=False,
    ),
}


def inline_text(runs: list[TextRun]) -> str:
    return "".join(run.text for run in runs).strip()


def document_genre(value: str) -> DocumentGenre:
    name = str(value or "business_report").strip().lower()
    genre = _GENRES.get(name)
    if genre is None:
        raise ValueError("文档种类无效")
    return genre


def iter_markdown_blocks(content: str, *, page_breaks: bool = False):
    """标题、段落、列表、表格、代码。图片留下说明，引用收成段落，嵌套列表并进同一层。"""
    lines = (content or "").splitlines()
    index = 0
    while index < len(lines):
        stripped = lines[index].strip()
        if not stripped:
            index += 1
            continue
        if stripped.startswith("```"):
            index += 1
            body: list[str] = []
            while index < len(lines) and not lines[index].strip().startswith("```"):
                body.append(lines[index])
                index += 1
            if index < len(lines):
                index += 1
            yield ("code", "\n".join(body))
            continue
        heading = _HEADING_RE.match(stripped)
        if heading:
            yield ("heading", len(heading.group(1)), _parse_inlines(heading.group(2)))
            index += 1
            continue
        if page_breaks and stripped == PAGE_BREAK:
            yield ("page_break",)
            index += 1
            continue
        if stripped in {"---", "***", "___"}:
            yield ("hr",)
            index += 1
            continue
        if stripped.startswith(">"):
            quote: list[str] = []
            while index < len(lines) and lines[index].strip().startswith(">"):
                quote.append(_strip_quote(lines[index]))
                index += 1
            yield ("paragraph", _parse_inlines(" ".join(part for part in quote if part)))
            continue
        if stripped.startswith("|") and index + 1 < len(lines) and _TABLE_SEP_RE.match(lines[index + 1].strip()):
            header = _split_row(stripped)
            index += 2
            rows = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                rows.append(_split_row(lines[index]))
                index += 1
            yield ("table", header, rows)
            continue
        item = _UL_RE.match(lines[index]) or _OL_RE.match(lines[index])
        if item:
            pattern = item.re
            items = []
            while item:
                items.append(_parse_inlines(item.group(1)))
                index += 1
                item = pattern.match(lines[index]) if index < len(lines) else None
            yield ("ul" if pattern is _UL_RE else "ol", items)
            continue
        paragraph = [stripped]
        index += 1
        while index < len(lines) and not _breaks_paragraph(lines[index], page_breaks=page_breaks):
            paragraph.append(lines[index].strip())
            index += 1
        yield ("paragraph", _parse_inlines(" ".join(paragraph)))


def should_prefix_title(content: str, title: str) -> bool:
    for block in iter_markdown_blocks(content):
        if block[0] == "heading":
            return inline_text(block[2]) != (title or "").strip()
        return bool((title or "").strip())
    return bool((title or "").strip())


def document_front(content: str, title: str, genre: DocumentGenre, *, page_breaks: bool = False) -> tuple[list, list]:
    """有封面的成稿把正文前的简介和来源行留在封面。模型自写的封面和目录不进正文。"""
    cover: list = []
    body: list = []
    phase = "cover" if genre.cover else "body"
    title_text = (title or "").strip()
    skipped_title = False
    for block in iter_markdown_blocks(content, page_breaks=page_breaks):
        if block[0] == "heading":
            text = inline_text(block[2]).strip()
            if text in _COVER_LABELS or (phase == "cover" and text == title_text):
                continue
            if not genre.cover and not skipped_title and not body and text == title_text:
                skipped_title = True
                continue
            if text in _TOC_LABELS:
                phase = "toc"
                continue
            phase = "body"
            body.append(block)
            continue
        if phase == "toc":
            continue
        if phase == "cover" and block[0] == "paragraph" and _stays_on_cover(inline_text(block[1]), genre):
            cover.append(block)
            continue
        phase = "body"
        body.append(block)
    return cover, body


def _stays_on_cover(text: str, genre: DocumentGenre) -> bool:
    stripped = text.strip()
    if genre.meta_prefixes and stripped.startswith(genre.meta_prefixes):
        return True
    return 0 < len(stripped) <= _COVER_LINE_LIMIT


def cover_notes(blocks: list, genre: DocumentGenre) -> tuple[list, list]:
    subtitle = []
    meta = []
    for block in blocks:
        if block[0] != "paragraph":
            continue
        text = inline_text(block[1]).strip()
        if not text or text == genre.eyebrow:
            continue
        if genre.meta_prefixes and text.startswith(genre.meta_prefixes):
            meta.append(block[1])
        else:
            subtitle.append(block[1])
    return subtitle, meta


def toc_targets(body: list) -> list[tuple[int, str, int]]:
    """目录条目的级别、标题和正文页码。页码从正文第 1 页起算。"""
    used = 0
    page = 1
    targets = []
    for block in body:
        if block[0] == "page_break":
            page += 1
            used = 0
            continue
        height = _block_height(block)
        if used and height > _PAGE_BODY_PT - used:
            page += 1
            used = 0
        if block[0] == "heading" and block[1] <= 3:
            text = inline_text(block[2]).strip()
            if text:
                targets.append((block[1], text, page))
        if height >= _PAGE_BODY_PT:
            extra, remainder = divmod(int(height), _PAGE_BODY_PT)
            page += extra
            used = remainder
        else:
            used += height
    return targets


def _block_height(block) -> int:
    kind = block[0]
    if kind == "heading":
        return {1: 40, 2: 34, 3: 28}.get(min(block[1], 4), 28)
    if kind in {"ul", "ol"}:
        return 22 * max(1, len(block[1]))
    if kind == "paragraph":
        lines = max(1, (len(inline_text(block[1])) + 31) // 32)
        return 8 + lines * 20
    if kind == "code":
        return 16 + max(1, str(block[1]).count("\n") + 1) * 16
    if kind == "table":
        return 8 + (1 + len(block[2])) * 22
    return 20


def _parse_inlines(text: str) -> list[TextRun]:
    runs: list[TextRun] = []
    plain: list[str] = []
    index = 0

    def flush() -> None:
        if plain:
            runs.append(TextRun("".join(plain)))
            plain.clear()

    while index < len(text):
        if text.startswith("![", index):
            image = _IMAGE_RE.match(text, index)
            if image:
                flush()
                if image.group(1):
                    runs.append(TextRun(image.group(1)))
                index = image.end()
                continue
        if text.startswith("[", index):
            link = _LINK_RE.match(text, index)
            if link:
                flush()
                href = safe_href(link.group(2))
                for run in _parse_inlines(link.group(1)):
                    run.href = href
                    runs.append(run)
                index = link.end()
                continue
        if text.startswith("**", index) or text.startswith("__", index):
            marker = text[index : index + 2]
            end = text.find(marker, index + 2)
            if end != -1:
                flush()
                for run in _parse_inlines(text[index + 2 : end]):
                    run.bold = True
                    runs.append(run)
                index = end + 2
                continue
        if text.startswith("`", index):
            end = text.find("`", index + 1)
            if end != -1:
                flush()
                runs.append(TextRun(text[index + 1 : end], code=True))
                index = end + 1
                continue
        plain.append(text[index])
        index += 1
    flush()
    return runs


def safe_href(href: str) -> str:
    candidate = (href or "").strip()
    if _SAFE_HREF_RE.match(candidate):
        return candidate
    return ""


def _strip_quote(line: str) -> str:
    text = line.strip()
    while text.startswith(">"):
        text = text[1:].lstrip()
    return text


def _split_row(line: str) -> list[list[TextRun]]:
    cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
    return [_parse_inlines(cell) for cell in cells]


def _breaks_paragraph(line: str, *, page_breaks: bool) -> bool:
    stripped = line.strip()
    if page_breaks and stripped == PAGE_BREAK:
        return True
    if not stripped or stripped in {"---", "***", "___"} or stripped.startswith(("|", ">", "```")):
        return True
    return bool(_HEADING_RE.match(stripped) or _UL_RE.match(line) or _OL_RE.match(line))


def with_emphasis(runs: list[TextRun]) -> list[TextRun]:
    """核心结论里的加粗数字才标红，普通加粗保持正文色。一段最多两个。"""
    remaining = _EMPHASIS_LIMIT
    marked: list[TextRun] = []
    for run in runs:
        emphasis = False
        if remaining and run.bold and not run.code and not run.href and _EMPHASIS_RE.match(run.text.strip()):
            emphasis = True
            remaining -= 1
        marked.append(TextRun(run.text, bold=run.bold, code=run.code, href=run.href, emphasis=emphasis))
    return marked


def column_weights(header: list, rows: list) -> list[int]:
    count = max([len(header), *[len(row) for row in rows], 1])
    weights = []
    for index in range(count):
        texts = []
        if index < len(header):
            texts.append(inline_text(header[index]))
        for row in rows:
            if index < len(row):
                texts.append(inline_text(row[index]))
        weights.append(max(4, max((len(text) for text in texts), default=4)))
    return weights
