"""OKF 导入导出共用的 Markdown 路径和正文语法。"""

import re
from pathlib import PurePosixPath

RESERVED_OKF_FILENAMES = frozenset({"index.md", "log.md"})
MARKDOWN_SUFFIXES = {".md", ".markdown"}
_FENCE_RE = re.compile(r"^(`{3,}|~{3,})")
INLINE_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)\n]+)\)")
REF_DEF_RE = re.compile(
    r"^ {0,3}\[([^\]]+)\]:\s+(\S+)(?:\s+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?\s*$",
    re.MULTILINE,
)


def is_reserved_okf_path(path):
    return PurePosixPath(path).name.casefold() in RESERVED_OKF_FILENAMES


def concept_id_from_archive_path(path):
    posix = PurePosixPath(str(path or "").replace("\\", "/"))
    if posix.suffix.lower() in MARKDOWN_SUFFIXES:
        posix = posix.with_suffix("")
    return posix.as_posix().strip("/")


def split_markdown_destination(raw):
    text = str(raw or "").strip()
    title = ""
    if text.startswith("<") and ">" in text:
        closing = text.index(">")
        dest = text[1:closing].strip()
        rest = text[closing + 1 :].strip()
        if rest:
            title = rest
        return dest, title
    if len(text) >= 2 and text[0] in "\"'" and text[-1] == text[0]:
        return text, title
    for quote in ('"', "'"):
        padded = f" {quote}"
        index = text.find(padded)
        if index > 0:
            return text[:index].strip(), text[index:].strip()
    return text, title


def normalized_image_suffix(suffix):
    ext = str(suffix or "").casefold()
    return {".jpeg": ".jpg", ".tif": ".tiff"}.get(ext, ext)


def iter_body_segments(body):
    """保留换行和围栏本身。未闭合围栏以后的正文全部视为代码。"""
    pending = []
    fence = ""
    for line in (body or "").splitlines(keepends=True):
        marker = _FENCE_RE.match(line.lstrip())
        if marker and not fence:
            if pending:
                yield "".join(pending), False
                pending.clear()
            fence = marker.group(1)
        elif marker and marker.group(1).startswith(fence) and line.strip() == marker.group(1):
            pending.append(line)
            yield "".join(pending), True
            pending.clear()
            fence = ""
            continue
        pending.append(line)
    if pending:
        yield "".join(pending), bool(fence)


def rewrite_prose(body, rewrite):
    return "".join(segment if in_code else rewrite(segment) for segment, in_code in iter_body_segments(body))


def rewrite_image_destinations(body, resolve, *, inline_destination=str):
    """仅改写能解析的图片地址。行内图片保留标题，引用定义保留其余原文。"""
    def replace_inline(match):
        dest, title = split_markdown_destination(match.group(2))
        href = resolve(dest)
        if not href:
            return match.group(0)
        suffix = f" {title}" if title else ""
        return f"![{match.group(1)}]({inline_destination(href)}{suffix})"

    def replace_def(match):
        dest = match.group(2)
        href = resolve(dest)
        return match.group(0).replace(dest, href, 1) if href else match.group(0)

    def rewrite(segment):
        return REF_DEF_RE.sub(replace_def, INLINE_IMAGE_RE.sub(replace_inline, segment))

    return rewrite_prose(body, rewrite)
