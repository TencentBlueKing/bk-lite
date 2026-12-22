"""Normalize MarkItDown zigzag flowcharts into a clean step table.

PDF process diagrams often become sparse multi-column tables with numbered
steps (`1. 版本打包`) scattered across columns. Rebuild as:

| 步骤 | 名称 | 说明 |
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from apps.core.logger import opspilot_logger as logger
from apps.opspilot.services.wiki.parsing.fragmented_table import MarkdownTable, escape_table_cell, extract_markdown_tables, replace_tables

_STEP_CELL_RE = re.compile(r"^(\d+)\.\s*(.+)$")


def _join_cjk_chunks(parts: list[str]) -> str:
    text = "".join(parts)
    # Soft-join PDF mid-line cuts between CJK without inserting spaces
    return re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text)


@dataclass
class _Step:
    title: str
    description: list[str] = field(default_factory=list)


def _step_headings(table: MarkdownTable):
    """Keep headings together when multiple steps share a row."""
    headings = {}
    for i, row in enumerate(table.rows):
        for column, cell in enumerate(row):
            if match := _STEP_CELL_RE.match(cell):
                headings.setdefault(i, []).append((column, match[1], match[2].strip()))
    return headings


def _extract_steps(rows: list[list[str]], headings) -> dict[int, _Step]:
    steps: dict[int, _Step] = {}
    starts = [*headings, len(rows)]
    for index, (start, group) in enumerate(headings.items()):
        descriptions = rows[start + 1 : starts[index + 1]]
        for column, number, title in group:
            step = steps.setdefault(int(number), _Step(title))
            if len(title) > len(step.title):
                step.title = title
            for row in descriptions:
                # Zigzags can spill to the right, then to the left.
                for pos in (column, column + 1, column - 1):
                    if 0 <= pos < len(row) and row[pos]:
                        if row[pos] != title and row[pos] not in step.description:
                            step.description.append(row[pos])
                        break
    return steps


def normalize_numbered_flow_table(table_md: str) -> str | None:
    """Return a clean step table, or None if the block is not a flow chart."""
    table = MarkdownTable.parse(table_md)
    headings = _step_headings(table)
    if sum(map(len, headings.values())) < 3:
        return None
    metrics = table.metrics()
    if metrics["col_count"] < 4 and not metrics["leaked_sep_rows"] and metrics["wrap_count"] < 2:
        return None
    steps = _extract_steps(table.rows, headings)
    if len(steps) < 3:
        return None
    lines = ["| 步骤 | 名称 | 说明 |", "| --- | --- | --- |"]
    for num, step in sorted(steps.items()):
        title = escape_table_cell(step.title)
        desc = escape_table_cell(_join_cjk_chunks(step.description))
        lines.append(f"| {num} | {title} | {desc or '--'} |")
    return "\n".join(lines)


def normalize_numbered_flow_tables_in_markdown(page_md: str) -> str:
    """Replace zigzag numbered flow tables on a page with clean step tables."""
    tables = extract_markdown_tables(page_md)
    result, replaced = replace_tables(page_md or "", tables, normalize_numbered_flow_table)
    if replaced:
        logger.info("flow normalize page replaced_tables=%s of %s", replaced, len(tables))
    return result
