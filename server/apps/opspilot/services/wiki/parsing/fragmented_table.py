"""Detect MarkItDown-produced fragmented / fake markdown tables.

Layout PDFs often become GFM tables where Chinese words/phrases are split
across rows, or separator rules leak as body rows. Frontend cannot repair
that; callers should rasterize the page instead.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import pairwise

_TABLE_BLOCK_RE = re.compile(
    r"(?:^|\n)((?:\|[^\n]*\|(?:\n|$))+)",
    re.MULTILINE,
)
_SEP_CELL_RE = re.compile(r"^:?-{3,}:?$")
_DASH_CONTENT_RE = re.compile(r"^-{3,}$")
# Phrase likely cut mid-thought (no terminal punctuation).
_TERMINAL_PUNCT_RE = re.compile(r"[。！？；…：.!?;:）\)】」』]$")
# Common “dangling” Chinese endings when line-wrapped by PDF extractors.
_DANGLING_END_RE = re.compile(r"(?:分|配|收|查|获|操|将|的|与|及|和|或|给|把|被|从|向|对|按|以)$")


def _split_row(line: str) -> list[str]:
    line = line.strip()
    if not line.startswith("|"):
        return []
    inner = line.strip("|")
    return [c.strip() for c in inner.split("|")]


def _is_separator_row(cells: Sequence[str]) -> bool:
    if not cells:
        return False
    return all(_SEP_CELL_RE.match(c or "") or c == "" for c in cells) and any(_SEP_CELL_RE.match(c or "") for c in cells)


def extract_markdown_tables(markdown: str) -> list[str]:
    """Return raw GFM table blocks found in markdown."""
    if not markdown:
        return []
    return [m.group(1).strip() for m in _TABLE_BLOCK_RE.finditer(markdown) if m.group(1).strip()]


def escape_table_cell(text: str) -> str:
    return (text or "").replace("\n", " ").strip().replace("|", "\\|")


def replace_tables(page: str, tables: list[str], normalize: Callable[[str], str | None]) -> tuple[str, int]:
    """Use longest blocks first so a shorter embedded table does not consume a larger one."""
    replaced = 0
    for table in sorted(tables, key=len, reverse=True):
        value = normalize(table)
        if value:
            page = page.replace(table, value, 1)
            replaced += 1
    return page, replaced


@dataclass
class MarkdownTable:
    rows: list[list[str]]
    leaked_separators: int

    @classmethod
    def parse(cls, text: str) -> MarkdownTable:
        rows = []
        separators = 0
        for line in text.splitlines():
            cells = _split_row(line)
            if _is_separator_row(cells):
                separators += 1
            elif cells:
                rows.append(cells)
        return cls(rows, max(0, separators - 1))

    def metrics(self) -> dict:
        filled = [cell for row in self.rows for cell in row if cell]
        count = len(filled)
        # The established empty-table contract reports zero width and size.
        cells = sum(map(len, self.rows)) if count else 0
        wraps, candidates = _count_hard_wraps(self.rows)
        return {
            "cell_count": cells,
            "nonempty_count": count,
            "avg_len": sum(map(len, filled)) / count if count else 0.0,
            "short_ratio": sum(len(cell) <= 2 for cell in filled) / count if count else 0.0,
            "dash_ratio": sum(1 for cell in filled if _DASH_CONTENT_RE.match(cell)) / count if count else 0.0,
            "col_count": max(map(len, self.rows)) if count else 0,
            "leaked_sep_rows": self.leaked_separators,
            "wrap_count": wraps,
            "wrap_candidates": candidates,
            "wrap_ratio": wraps / candidates if candidates else 0.0,
            "empty_ratio": (cells - count) / cells if cells else 0.0,
        }


def _count_hard_wraps(content_rows: Sequence[Sequence[str]]) -> tuple[int, int]:
    """Count cells that look line-wrapped into the next row (same column)."""
    wraps = 0
    candidates = 0
    for current, following in pairwise(content_rows):
        for a, b in zip(current, following, strict=False):
            if not a or not b:
                continue
            if _DASH_CONTENT_RE.match(a) or _DASH_CONTENT_RE.match(b):
                continue
            candidates += 1
            if _TERMINAL_PUNCT_RE.search(a):
                continue
            # Dangling function/cut word, or short stump continued by typical wrap head
            continued = bool(_DANGLING_END_RE.search(a) or (len(a) <= 10 and b[:1] in "作得回限员录权制护用防全志操"))
            if continued:
                wraps += 1
    return wraps, candidates


def analyze_table_fragmentation(table_md: str) -> dict:
    """Return metrics used by the heuristic (useful for tests/debugging)."""
    return MarkdownTable.parse(table_md).metrics()


_SEP_LINE_RE = re.compile(r"^\|\s*[:\-]+(?:\s*\|\s*[:\-]+)+\s*\|\s*$", re.MULTILINE)
_SINGLE_CJK_LINE_RE = re.compile(r"^[\u4e00-\u9fff]$", re.MULTILINE)


def is_fragmented_table(table_md: str) -> bool:
    """True if a single GFM table looks like layout-extraction garbage."""
    return _is_fragmented(analyze_table_fragmentation(table_md))


def _is_fragmented(m: dict) -> bool:
    if m["nonempty_count"] < 4:
        return False
    # Extra dash-only rows after the header separator (rules drawn as text)
    if m["leaked_sep_rows"] >= 1:
        return True
    # separator lines leaked as body cells
    if m["dash_ratio"] >= 0.15 and m["nonempty_count"] >= 6:
        return True
    # many columns + very short cells (vertical Chinese split)
    if m["col_count"] >= 4 and m["avg_len"] < 2.5 and m["short_ratio"] > 0.4:
        return True
    # extreme short-cell dominance even with fewer columns
    if m["col_count"] >= 3 and m["short_ratio"] > 0.5 and m["avg_len"] < 2.5:
        return True
    # Medium-bad: sentences hard-wrapped across rows (permission/flow diagrams)
    if m["col_count"] >= 3 and m["wrap_candidates"] >= 4 and m["wrap_ratio"] >= 0.35 and m["wrap_count"] >= 3:
        return True
    # Sparse grid + many wraps (empty spacer columns from layout PDF)
    if m["col_count"] >= 4 and m["empty_ratio"] >= 0.35 and m["wrap_count"] >= 2 and m["wrap_ratio"] >= 0.25:
        return True
    # Architecture / feature-map: many empty spacer cells, labels intact
    # (e.g. 节点管理产品架构) — not a data table, just a layout grid.
    return m["col_count"] >= 4 and m["empty_ratio"] >= 0.45 and m["nonempty_count"] >= 8 and m["avg_len"] >= 3 and m["short_ratio"] <= 0.2


def is_fragmented_table_markdown(page_md: str) -> bool:
    """True if the page has fragmented tables (single block or many shards)."""
    if not (page_md or "").strip():
        return False
    tables = extract_markdown_tables(page_md)
    if not tables:
        return False
    # MarkItDown can split one layout into several individually readable shards.
    nonempty: list[str] = []
    for raw in tables:
        table = MarkdownTable.parse(raw)
        if _is_fragmented(table.metrics()):
            return True
        nonempty.extend(cell for row in table.rows for cell in row if cell)

    sep_lines = len(_SEP_LINE_RE.findall(page_md))
    single_cjk_lines = len(_SINGLE_CJK_LINE_RE.findall(page_md))
    if len(tables) >= 4 and sep_lines >= 4:
        return True
    if sep_lines >= 5 and single_cjk_lines >= 3:
        return True
    if len(tables) >= 3 and single_cjk_lines >= 4:
        return True
    if len(nonempty) >= 8 and sep_lines >= 3:
        short = sum(1 for c in nonempty if len(c) <= 2)
        if short / len(nonempty) >= 0.3:
            return True
    return False


# Multi-column brochure text jammed onto one line: "…心 服务器性能 数据链路"
_JAMMED_COLUMNS_RE = re.compile(r"[\u4e00-\u9fff]{3,}\s+[\u4e00-\u9fffA-Za-z0-9/%．.]{2,}" r"(?:\s+[\u4e00-\u9fffA-Za-z0-9/%．.]{2,})+")


def _prose_content_lines(page_md: str) -> list[str]:
    """Non-table, non-heading text lines used for layout-prose quality checks."""
    lines: list[str] = []
    for raw in (page_md or "").splitlines():
        s = raw.strip()
        if not s:
            continue
        if s.startswith(("<!--", "|", "![", "```", ">", "- ", "* ", "+ ")):
            continue
        if s.startswith("#"):
            continue
        # skip pure markdown separators
        if re.fullmatch(r"[:\-|]+", s):
            continue
        lines.append(s)
    return lines


def is_fragmented_prose_markdown(page_md: str) -> bool:
    """True when multi-column layout text was extracted as broken prose shards."""
    lines = _prose_content_lines(page_md)
    if len(lines) < 8:
        return False

    single_cjk = sum(1 for line in lines if len(line) == 1 and "\u4e00" <= line <= "\u9fff")
    short = sum(1 for line in lines if len(line) <= 8)
    jammed = sum(1 for line in lines if _JAMMED_COLUMNS_RE.search(line))
    soft_wraps = 0
    for i in range(len(lines) - 1):
        a, b = lines[i], lines[i + 1]
        if _TERMINAL_PUNCT_RE.search(a):
            continue
        if _DASH_CONTENT_RE.match(a) or _DASH_CONTENT_RE.match(b):
            continue
        # Mid-phrase wrap / cut word across lines (代\\n理, 保\\n护)
        if _DANGLING_END_RE.search(a) and len(b) <= 40:
            soft_wraps += 1
            continue
        if (
            4 <= len(a) <= 24
            and len(b) <= 24
            and not _TERMINAL_PUNCT_RE.search(b)
            and (b[:1] in "作得回限员录权制护用防全志操理升高机制" or len(b) <= 6)
        ):
            soft_wraps += 1

    short_ratio = short / len(lines)
    if single_cjk >= 2 and short_ratio >= 0.35:
        return True
    if jammed >= 2 and (short_ratio >= 0.25 or soft_wraps >= 2):
        return True
    if soft_wraps >= 3 and short_ratio >= 0.3:
        return True
    return len(lines) >= 12 and short_ratio >= 0.55 and (single_cjk + short) >= 8


def should_rasterize_pdf_page(page_md: str) -> bool:
    """Whether a MarkItDown page should be replaced by a full-page image."""
    return is_fragmented_table_markdown(page_md) or is_fragmented_prose_markdown(page_md)


def salvage_sparse_layout_table(table_md: str) -> str | None:
    """Flatten a sparse architecture/feature-map table into a label list.

    Used when rasterize fails: readable labels beat an empty-cell grid.
    Character-split garbage is left untouched (caller should keep rasterize).
    """
    table = MarkdownTable.parse(table_md)
    m = table.metrics()
    if m["col_count"] < 4 or m["empty_ratio"] < 0.4 or m["nonempty_count"] < 6:
        return None
    if m["avg_len"] < 3 or m["short_ratio"] > 0.25:
        return None

    labels = dict.fromkeys(cell for row in table.rows for cell in row if cell and not _DASH_CONTENT_RE.match(cell))
    if len(labels) < 4:
        return None
    return "\n".join(f"- {lab}" for lab in labels)


def salvage_sparse_layout_tables_in_markdown(page_md: str) -> str:
    """Replace sparse layout tables with label lists; leave other content as-is."""
    if not (page_md or "").strip():
        return page_md or ""
    result, _ = replace_tables(page_md, extract_markdown_tables(page_md), salvage_sparse_layout_table)
    return result
