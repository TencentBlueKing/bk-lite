"""从 Markdown 推导幻灯片内容和分页，不依赖 python-pptx。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import groupby

from apps.opspilot.services.attachment_document import TextRun, inline_text, iter_markdown_blocks, should_prefix_title

_PPT_CALLOUT_TITLES = frozenset({"核心结论", "执行摘要", "决议"})
_PPT_LINES = 4
_PPT_CARD_LIMIT = 4
_PPT_METRIC_RE = re.compile(
    r"^(?P<value>\d+(?:\.\d+)?%?)"
    r"(?:\s*(?P<unit>条|个|次|人|台|分钟|小时|天))?"
    r"\s*(?P<label>[^，,。；;]{0,18})"
    r"(?:[，,。；;]\s*(?P<note>.*))?$"
)
_PPT_INLINE_COUNT_RE = re.compile(r"(?:^|[，,、;；\s])(?P<label>[\u4e00-\u9fffA-Za-z]{1,8})\s*(?P<value>\d+)\s*(?P<unit>条|个|次|台|人|分钟|小时|天)")
_PPT_DIST_RE = re.compile(r"^(?P<label>.{1,48}?)[：:]\s*(?P<value>\d+)\s*(?P<unit>条|个|次|台|人)?\s*(?P<note>.*)$")
_PPT_RECORD_ID_RE = re.compile(r"^(?P<id>[A-Za-z][A-Za-z0-9_-]{2,})[：:]\s*(?P<body>.+)$")
_PPT_VALUE_UNIT_RE = re.compile(r"^(?P<value>\d+)\s*(?P<unit>条|个|次|台|人|分钟|小时|天)")
_PPT_META_LABEL_RE = re.compile(r"([\u4e00-\u9fff]{2,10})：")
_PPT_CLAUSE_LABEL_RE = re.compile(r"(?:^|(?<=\s))([\u4e00-\u9fff]{2,12})：")
_PPT_LABEL_STOP = frozenset({"涉及", "均为", "其中", "约", "共", "有", "达", "为", "的", "均"})
_PPT_STATUS_WORDS = frozenset({"处理中", "待响应", "未分派", "已关闭", "已恢复", "已解决", "自动恢复", "自动关闭"})
_PPT_FIELD_PREFIXES = ("资源", "处理人", "负责人", "等级", "来源", "状态", "主机")


def _normalize_pptx_markdown(content: str) -> str:
    """模型有时把换行写成字面量 \\n，或把标题写成 #标题、1、。先收成能解析的 Markdown。"""
    text = content or ""
    if text.count("\n") < 2 and "\\n" in text:
        text = text.replace("\\r\\n", "\n").replace("\\n", "\n")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"(?m)^(#{1,6})([^\s#])", r"\1 \2", text)
    return re.sub(r"(?m)^(\d+)、[ \t]*", r"\1. ", text)


def _run_text(value) -> str:
    if isinstance(value, str):
        return value.strip()
    return inline_text(value)


def _as_runs(value) -> list:
    if isinstance(value, str):
        return [TextRun(value)] if value.strip() else []
    return [run for run in (value or []) if getattr(run, "text", "")]


@dataclass(slots=True)
class Slide:
    title: str
    role: str
    lines: list[list[TextRun]] = field(default_factory=list)
    table: list[list[str]] | None = None
    header: bool = False
    metrics: list[dict] | None = None
    cards: list[dict] | None = None
    note: list[TextRun] | None = None


def _metric_parts(text: str) -> dict | None:
    if not text or len(text) > 80:
        return None
    match = _PPT_METRIC_RE.match(text.strip())
    if match is None:
        return None
    value = match.group("value")
    digits = value.removesuffix("%")
    if "." not in digits and not value.endswith("%") and len(digits) > 3:
        return None
    label = (match.group("label") or "").strip()
    unit = match.group("unit") or ""
    if not label and not unit:
        return None
    return {"value": value, "unit": unit, "label": label, "note": (match.group("note") or "").strip()}


def _card_parts(runs: list[TextRun]) -> dict | None:
    text = _run_text(runs)
    bold = "".join(run.text for run in runs if run.bold).strip()
    rest = "".join(run.text for run in runs if not run.bold).strip(" ：:;")
    if bold and rest and len(bold) <= 24:
        return {"title": bold, "body": rest}
    if "：" in text:
        title, body = text.split("：", 1)
        if 1 <= len(title.strip()) <= 24 and body.strip():
            return {"title": title.strip(), "body": body.strip()}
    return None


def _block_lines(block) -> list:
    if block[0] in {"ul", "ol"}:
        return block[1]
    if block[0] in {"paragraph", "code"}:
        return [block[1]]
    if block[0] == "heading":
        return [block[2]]
    return []


def _block_bits(block) -> list[str]:
    return [text for line in _block_lines(block) if (text := _run_text(line))]


def _h3_cards(blocks) -> tuple[list[str], list[dict]] | None:
    headings = [block for block in blocks if block[0] == "heading" and block[1] >= 3]
    if len(headings) < 2 or any(block[0] == "table" for block in blocks):
        return None
    intro: list[str] = []
    cards: list[dict] = []
    current: dict | None = None
    for block in blocks:
        if block[0] == "heading" and block[1] >= 3:
            current = {"kicker": f"{len(cards) + 1:02d}", "title": _run_text(block[2]), "body": []}
            cards.append(current)
            continue
        bits = _block_bits(block)
        if current is None:
            intro.extend(bits)
        else:
            current["body"].extend(bits)
    for card in cards:
        card["body"] = "\n".join(card["body"])
    return intro, cards


def _single_list(blocks):
    """表格、子标题或多组列表需保留原始结构，不能转成单组卡片。"""
    items = None
    for index, block in enumerate(blocks):
        if block[0] in {"table", "heading"}:
            return None
        if block[0] in {"ul", "ol"}:
            if items is not None:
                return None
            items = index, block
    return items


def _prose_runs(blocks) -> list[list[TextRun]]:
    return [runs for block in blocks if block[0] in {"paragraph", "code"} and (runs := _as_runs(block[1]))]


def _list_slides(title: str, blocks, *, cover: bool) -> list[Slide] | None:
    found = _single_list(blocks)
    if found is None:
        return None
    index, (kind, items) = found
    if 2 <= len(items) <= 4:
        metrics = [metric for item in items if (metric := _metric_parts(_run_text(item)))]
        if len(metrics) == len(items):
            headline = _prose_runs(blocks[:index])
            note = _single_note(_prose_runs(blocks[index + 1 :]))
            slide = Slide(title, "metrics", metrics=metrics, note=note)
            if cover and headline:
                return [Slide(title, "cover", lines=headline), slide]
            slide.lines = headline
            return [slide]
    if kind == "ol" and 2 <= len(items) <= 6:
        cards = []
        for number, item in enumerate(items, start=1):
            parts = _card_parts(item)
            if not parts:
                return None
            cards.append({"kicker": f"{number:02d}", **parts})
        return _card_slides(title, _prose_lines(blocks), cards)
    return None


def _card_slides(title: str, intro: list[str], cards: list[dict]) -> list[Slide]:
    return [
        Slide(title, "cards", lines=_text_lines(intro) if start == 0 else [], cards=cards[start : start + _PPT_CARD_LIMIT])
        for start in range(0, len(cards), _PPT_CARD_LIMIT)
    ]


def _content_pieces(blocks) -> list[tuple]:
    """按出现顺序交出正文行或表格。没有分隔行的竖线文本也收成表。"""
    pending: list = []
    pieces: list[tuple] = []

    def flush() -> None:
        if pending:
            pieces.extend(_partition_run_lines(pending))
            pending.clear()

    for block in blocks:
        kind = block[0]
        if kind == "table":
            flush()
            header = [_run_text(cell) for cell in block[1]]
            width = len(header)
            rows = [header]
            for row in block[2]:
                cells = [_run_text(cell) for cell in row]
                rows.append(cells[:width] + [""] * max(0, width - len(cells)))
            pieces.append(("table", rows, True))
            continue
        pending.extend(runs for line in _block_lines(block) if (runs := _as_runs(line)))
    flush()
    return pieces


def _partition_run_lines(lines: list) -> list[tuple]:
    """连续同宽的管道行组成无表头表格。孤立的一行仍按普通正文显示。"""
    pieces = []
    text = []
    parsed = ((_pipe_row(_run_text(line)), line) for line in lines)
    for width, group in groupby(parsed, key=lambda pair: len(pair[0]) if pair[0] else 0):
        if not width:
            text.extend(line for _, line in group)
            continue
        rows = [row for row, _ in group]
        if len(rows) == 1:
            text.append([TextRun(" | ".join(rows[0]))])
            continue
        if text:
            pieces.append(("lines", text, False))
            text = []
        pieces.append(("table", rows, False))
    if text:
        pieces.append(("lines", text, False))
    return pieces


def _line_slides(title: str, pieces: list[tuple], *, cover: bool) -> list[Slide]:
    slides = []
    headline = []
    role = "callout" if title in _PPT_CALLOUT_TITLES else "points"
    for index, (kind, payload, has_header) in enumerate(pieces):
        if kind == "lines":
            table_next = index + 1 < len(pieces) and pieces[index + 1][0] == "table"
            for start in range(0, len(payload), _PPT_LINES):
                page_role = "cover" if cover and not slides else role
                chunk = payload[start : start + _PPT_LINES]
                # 表格前的最后一两句说明跟随首个表格页，封面除外。
                if table_next and len(chunk) <= 2 and page_role != "cover":
                    headline = chunk
                else:
                    slides.append(Slide(title, page_role, lines=chunk))
            continue
        head = payload[:1] if has_header else []
        body = payload[len(head) :]
        for start in range(0, max(1, len(body)), 7):
            slides.append(Slide(title, "points", lines=headline, table=head + body[start : start + 7], header=bool(head)))
            headline = []
    return slides or [Slide(title, "cover" if cover else role)]


def _section_bullets(blocks) -> list[str]:
    items = []
    for block in blocks:
        if block[0] in {"ul", "ol"}:
            items.extend(text for item in block[1] if (text := _run_text(item)))
    return items


def _label_after_count(tail: str) -> str:
    text = tail.strip(" ，,、的")
    text = text.removeprefix("不同")
    return text[:6]


def _distribution_metrics(items: list[str]) -> list[dict] | None:
    if not 2 <= len(items) <= 6:
        return None
    metrics = []
    for item in items:
        match = _PPT_DIST_RE.match(item.strip())
        if match is None:
            return None
        note = (match.group("note") or "").strip().strip("（）()")
        metrics.append(
            {
                "value": match.group("value"),
                "unit": match.group("unit") or "",
                "label": match.group("label").strip(),
                "note": note[:40],
            }
        )
    return metrics


def _inline_facts(items: list[str]) -> tuple[list[dict], list[str]]:
    metrics = []
    notes = []
    hits = 0
    for item in items:
        found = list(_PPT_INLINE_COUNT_RE.finditer(item))
        if not found:
            notes.append(item)
            continue
        hits += 1
        taken = False
        for index, match in enumerate(found):
            if len(metrics) >= 5:
                leftover = item if not taken else item[match.start() :]
                leftover = leftover.strip(" ，,、")
                if leftover:
                    notes.append(leftover)
                break
            taken = True
            label = match.group("label")
            end = found[index + 1].start() if index + 1 < len(found) else len(item)
            tail = item[match.end() : end].strip(" ，,、")
            if label in _PPT_LABEL_STOP:
                label = _label_after_count(tail) or label
                tail = ""
            metrics.append({"value": match.group("value"), "unit": match.group("unit"), "label": label, "note": tail[:36]})
    if hits < 2 or len(metrics) < 2:
        return [], []
    if len(metrics) >= 5:
        extras = [item["note"] for item in metrics if item["note"]]
        for item in metrics:
            item["note"] = ""
        notes = [*extras, *notes]
    if len(notes) > 1:
        notes = ["；".join(note for note in notes if note)]
    return metrics, notes[:1]


def _named_field(segment: str) -> tuple[str, str] | None:
    for prefix in _PPT_FIELD_PREFIXES:
        if segment.startswith(prefix):
            value = segment[len(prefix) :].strip(" ：:")
            name = "资源" if prefix == "主机" else prefix
            return name, value or "无"
    return None


def _record_table(items: list[str]) -> list[list[str]] | None:
    if len(items) < 2:
        return None
    extras: list[str] = []
    built = []
    for item in items:
        match = _PPT_RECORD_ID_RE.match(item.strip())
        if match is None:
            return None
        segments = [part.strip() for part in re.split(r"[，,]", match.group("body")) if part.strip()]
        if not segments:
            return None
        record_id = match.group("id")
        content = segments[0]
        fields: dict[str, str] = {}
        rest = []
        for segment in segments[1:]:
            named = _named_field(segment)
            if named is not None:
                name, value = named
            elif segment in _PPT_STATUS_WORDS:
                name, value = "状态", segment
            elif segment.startswith("无处理人"):
                name, value = "处理人", "无"
            else:
                rest.append(segment)
                continue
            if name not in extras:
                extras.append(name)
            fields[name] = value
        if rest:
            content = content + "，" + "，".join(rest)
        built.append((record_id, content, fields))
    header = ["编号", "内容", *extras]
    rows = [header]
    for record_id, content, fields in built:
        rows.append([record_id, content, *[fields.get(name, "") for name in extras]])
    return rows


def _insight_cards(items: list[str]) -> list[dict] | None:
    if not 2 <= len(items) <= 6:
        return None
    cards = []
    for item in items:
        title, body = item, ""
        if "，" in item and len(item.split("，", 1)[0]) <= 28:
            title, body = item.split("，", 1)
        cards.append({"kicker": f"{len(cards) + 1:02d}", "title": title.strip(), "body": body.strip()})
    return cards


def _labeled_values(text: str, pattern: re.Pattern, *, minimum: int, trim: str | None = None) -> list[tuple[str, str]] | None:
    matches = list(pattern.finditer(text))
    if len(matches) < minimum or text[: matches[0].start()].strip():
        return None
    pairs = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        value = text[match.end() : end].strip(trim)
        if not value:
            return None
        pairs.append((match.group(1), value))
    return pairs


def _decorate_cover(slide: Slide) -> None:
    if slide.role != "cover" or slide.metrics:
        return
    meta = []
    metrics = []
    for line in slide.lines:
        pairs = _labeled_values(_run_text(line), _PPT_META_LABEL_RE, minimum=2)
        if not pairs:
            meta.append(line)
            continue
        for label, value in pairs:
            found = _PPT_VALUE_UNIT_RE.match(value)
            if found is not None:
                metrics.append({"value": found.group("value"), "unit": found.group("unit"), "label": label, "note": ""})
            else:
                meta.append([TextRun(f"{label}：{value}")])
    if not metrics and len(meta) == len(slide.lines):
        return
    slide.lines = meta
    if metrics:
        slide.metrics = metrics[:4]


def _clause_cards(blocks) -> list[dict] | None:
    texts = []
    for block in blocks:
        texts.extend(_block_bits(block))
    if not texts:
        return None
    cards = []
    for text in texts:
        pairs = _labeled_values(text.strip(), _PPT_CLAUSE_LABEL_RE, minimum=1, trim=" ，,、")
        if not pairs:
            return None
        for label, body in pairs:
            cards.append({"kicker": f"{len(cards) + 1:02d}", "title": label, "body": body})
    if not 2 <= len(cards) <= 12:
        return None
    return cards


def _prose_lines(blocks) -> list[str]:
    lines = []
    for block in blocks:
        if block[0] in {"ul", "ol"}:
            continue
        lines.extend(bit for bit in _block_bits(block) if bit)
    return lines


def _text_lines(texts: list[str]) -> list:
    return [[TextRun(text)] for text in texts if text]


def _single_note(notes: list):
    texts = [_run_text(note) for note in notes]
    texts = [text for text in texts if text]
    if not texts:
        return None
    if len(notes) == 1:
        return notes[0]
    return [TextRun("；".join(texts))]


def _section_to_slides(title: str, blocks, *, cover: bool) -> list[Slide]:
    grouped = _h3_cards(blocks)
    if grouped is not None:
        return _card_slides(title, *grouped)
    bullets = _section_bullets(blocks)
    if title in _PPT_CALLOUT_TITLES:
        cards = _insight_cards(bullets)
        if cards is not None:
            return _card_slides(title, _prose_lines(blocks), cards)
        return _line_slides(title, _content_pieces(blocks), cover=cover)

    listed = _list_slides(title, blocks, cover=cover)
    if listed is not None:
        return listed
    records = _record_table(bullets)
    if records is not None:
        return [Slide(title, "points", lines=_text_lines(_prose_lines(blocks)), table=records, header=True)]
    metrics = _distribution_metrics(bullets)
    notes = []
    if not metrics:
        metrics, notes = _inline_facts(bullets)
    if metrics:
        note = [TextRun(notes[0])] if notes and notes[0] else None
        return [Slide(title, "metrics", lines=_text_lines(_prose_lines(blocks)), metrics=metrics, note=note)]
    if not cover and (clauses := _clause_cards(blocks)):
        return _card_slides(title, [], clauses)
    slides = _line_slides(title, _content_pieces(blocks), cover=cover)
    if cover:
        _decorate_cover(slides[0])
    return slides


def plan_slides(content: str, title: str) -> list[Slide]:
    """一、二级标题分页。数字列表成指标卡，三级标题和加粗有序列表成并排卡片，表格成表。"""
    content = _normalize_pptx_markdown(content)
    default_title = (title or " ").strip() or " "
    section = default_title if should_prefix_title(content, title) else None
    slides = []
    blocks = []
    for block in iter_markdown_blocks(content):
        if block[0] == "heading" and block[1] <= 2:
            if section is not None or blocks:
                slides.extend(_section_to_slides(section or default_title, blocks, cover=not slides))
            section = _run_text(block[2]) or default_title
            blocks = []
        else:
            blocks.append(block)
    slides.extend(_section_to_slides(section or default_title, blocks, cover=not slides))
    return slides


def _pipe_row(line: str) -> list[str] | None:
    cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
    if len(cells) < 3 or not all(cells):
        return None
    return cells
