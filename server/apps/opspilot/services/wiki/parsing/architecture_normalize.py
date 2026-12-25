"""Normalize sparse product-architecture grids into a clean module table.

Layout PDFs (e.g. 节点管理产品架构) become multi-column empty-cell tables,
often split by MarkItDown into several small tables interleaved with module
labels as plain text. Rebuild as:

| 模块 | 功能 |
"""

from __future__ import annotations

import re

from apps.core.logger import opspilot_logger as logger
from apps.opspilot.services.wiki.parsing.fragmented_table import (
    _DASH_CONTENT_RE,
    MarkdownTable,
    escape_table_cell,
    extract_markdown_tables,
    replace_tables,
)

_CATEGORY_SUFFIX_RE = re.compile(r"(?:管理|历史|配置|中心|平台|服务)$")
# Action / qualifier tokens that mark a feature under a module, not the module title.
_FEATURE_INFIX_RE = re.compile(r"(状态|安装|查看|添加|维护|创建|详情|环境|普通|批量|Proxy|GSE|任务配置)")
_ARCH_TITLE_RE = re.compile(r"产品架构|功能架构|模块架构")


_Module = tuple[str, list[str]]


def _is_category_label(text: str) -> bool:
    t = (text or "").strip()
    if not t or len(t) > 12 or len(t) < 2:
        return False
    if _DASH_CONTENT_RE.match(t):
        return False
    if _FEATURE_INFIX_RE.search(t):
        return False
    return bool(_CATEGORY_SUFFIX_RE.search(t))


def _is_feature_label(text: str) -> bool:
    t = (text or "").strip()
    if not t or len(t) > 24 or _is_category_label(t):
        return False
    return not _DASH_CONTENT_RE.match(t)


def _rejection_reason(table: MarkdownTable, m: dict) -> str:
    if m["col_count"] < 4 or m["nonempty_count"] < 6:
        return "too_few_cols_or_cells"
    # Header+feature rows of architecture grids are often only mildly sparse.
    if m["empty_ratio"] < 0.3:
        return "empty_ratio_low"
    if m["avg_len"] < 3 or m["short_ratio"] > 0.25:
        return "labels_look_fragmented"
    categories = sum(_is_category_label(cell) for row in table.rows for cell in row)
    return f"category_count={categories}" if categories < 2 else ""


def _row_cells(row: list[str]) -> list[tuple[int, str]]:
    return [(i, cell) for i, cell in enumerate(row) if cell and not _DASH_CONTENT_RE.match(cell)]


def _distribute_features(pending: dict[str, tuple[int, list[str]]], cells: list[tuple[int, str]], width: int):
    positions = list(pending.values())
    columns = [col for col, _ in positions]
    if max(columns) - min(columns) <= 1:
        # Stacked or adjacent headers divide the table into equal-width bands.
        for col, label in cells:
            positions[col * len(positions) // width][1].append(label)
        return
    for col, label in cells:
        nearest = min(positions, key=lambda item: abs(item[0] - col))
        nearest[1].append(label)


def _extract_modules(table: MarkdownTable) -> list[_Module]:
    """Assign sparse table features to the nearest module or proportional band."""
    width = max(map(len, table.rows), default=1)
    pending: dict[str, tuple[int, list[str]]] = {}
    modules: list[_Module] = []

    def flush():
        for name, (_, labels) in pending.items():
            unique = list(dict.fromkeys(label for label in labels if label != name))
            if unique:
                modules.append((name, unique))
        pending.clear()

    for row in table.rows:
        cells = _row_cells(row)
        if not cells:
            continue
        # Dense rows are always features. Mixed rows only contribute their non-category cells.
        features = cells if len(cells) >= 4 else [(col, label) for col, label in cells if not _is_category_label(label)]
        if not features:
            if any(labels for _, labels in pending.values()):
                flush()
            for col, name in cells:
                pending.setdefault(name, (col, []))
        elif pending:
            _distribute_features(pending, features, width)
    flush()
    return modules


def _format_modules(modules: list[_Module]) -> str | None:
    if len(modules) < 2:
        return None
    lines = ["| 模块 | 功能 |", "| --- | --- |"]
    for name, labels in modules:
        lines.append(f"| {escape_table_cell(name)} | {escape_table_cell('、'.join(labels))} |")
    return "\n".join(lines)


def normalize_architecture_feature_map(table_md: str) -> str | None:
    """Return a clean module table, or None if not an architecture feature-map."""
    table = MarkdownTable.parse(table_md)
    metrics = table.metrics()
    reason = _rejection_reason(table, metrics)
    if reason:
        logger.debug(
            "architecture normalize skip reason=%s columns=%s nonempty=%s empty_ratio=%.3f avg_len=%.2f short_ratio=%.3f",
            reason,
            metrics["col_count"],
            metrics["nonempty_count"],
            metrics["empty_ratio"],
            metrics["avg_len"],
            metrics["short_ratio"],
        )
        return None
    modules = _extract_modules(table)
    result = _format_modules(modules)
    logger.debug("architecture normalize table modules=%s normalized=%s", len(modules), bool(result))
    return result


def _iter_page_segments(page: str, tables: list[str]):
    """Keep the historical first-match ordering for identical table fragments."""
    start = 0
    for table in sorted(tables, key=page.find):
        pos = page.find(table, start)
        if pos < 0:
            continue
        for line in page[start:pos].splitlines():
            if line.strip():
                yield "text", line.strip()
        yield "table", table
        start = pos + len(table)
    for line in page[start:].splitlines():
        if line.strip():
            yield "text", line.strip()


def _extend_page_modules(table: MarkdownTable, pending: dict[str, list[str]], modules: list[_Module]):
    if not pending:
        extracted = _extract_modules(table)
        if extracted:
            modules.extend(extracted)
            return
    labels = list(dict.fromkeys(text for row in table.rows for _, text in _row_cells(row) if not _is_category_label(text)))
    if not labels:
        return
    if pending:
        # Stacked labels split the features in reading order.
        size = (len(labels) + len(pending) - 1) // len(pending)
        for i, bucket in enumerate(pending.values()):
            bucket.extend(labels[i * size : (i + 1) * size])
    elif len(modules) >= 2 and len(labels) >= 2:
        mid = (len(labels) + 1) // 2
        modules[-2][1].extend(labels[:mid])
        modules[-1][1].extend(labels[mid:])
    elif modules:
        modules[-1][1].extend(labels)


def _normalize_split_architecture_page(page_md: str, tables: list[str]) -> str | None:
    """Rebuild architecture pages that MarkItDown split into tables + label lines."""
    segments = list(_iter_page_segments(page_md, tables))
    if not _ARCH_TITLE_RE.search(page_md) and sum(kind == "text" and _is_category_label(text) for kind, text in segments) < 2:
        return None

    modules: list[_Module] = []
    pending: dict[str, list[str]] = {}

    def flush():
        modules.extend((name, list(dict.fromkeys(labels))) for name, labels in pending.items() if labels)
        pending.clear()

    for kind, payload in segments:
        if kind == "table":
            _extend_page_modules(MarkdownTable.parse(payload), pending, modules)
        elif _ARCH_TITLE_RE.search(payload) and len(payload) <= 24:
            continue
        elif _is_category_label(payload):
            if any(pending.values()):
                flush()
            pending.setdefault(payload, [])
        elif pending and _is_feature_label(payload):
            # A single prose label always belongs to the first pending module.
            next(iter(pending.values())).append(payload)
    flush()

    return _format_modules(_merge_modules(modules))


def _merge_modules(modules: list[_Module]) -> list[_Module]:
    """Retain the first block verbatim, then append new labels in reading order."""
    merged: dict[str, list[str]] = {}
    for name, labels in modules:
        if name not in merged:
            merged[name] = labels
        else:
            existing = merged[name]
            seen = set(existing)
            existing.extend(label for label in dict.fromkeys(labels) if label not in seen)
    return list(merged.items())


def normalize_architecture_feature_maps_in_markdown(page_md: str) -> str:
    """Replace sparse architecture tables / split architecture pages."""
    tables = extract_markdown_tables(page_md)
    if len(tables) >= 2:
        split = _normalize_split_architecture_page(page_md, tables)
        if split:
            logger.debug("architecture normalize split-page tables=%s", len(tables))
            for line in page_md.splitlines():
                title = line.strip()
                if not title.startswith("|") and _ARCH_TITLE_RE.search(title):
                    return f"{title}\n\n{split}"
            return split

    result, replaced = replace_tables(page_md or "", tables, normalize_architecture_feature_map)
    if replaced:
        logger.info("architecture normalize page replaced_tables=%s of %s", replaced, len(tables))
    return result
