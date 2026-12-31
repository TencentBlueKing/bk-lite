"""PDF hybrid parse: MarkItDown per page; rasterize pages with fragmented tables.

Uses pymupdf for single-page export + PNG render. Images are persisted via
`save_media_bytes` so Markdown references stable `wiki/media/...` locators.
"""

from __future__ import annotations

import base64
import re
from collections.abc import Callable
from logging import DEBUG

import fitz

from apps.core.logger import opspilot_logger as logger
from apps.core.logger import safe_exception_info
from apps.opspilot.metis.llm.common.internal_output import require_complete
from apps.opspilot.services.wiki.parsed_media_service import save_media_bytes
from apps.opspilot.services.wiki.parsing.architecture_normalize import normalize_architecture_feature_maps_in_markdown
from apps.opspilot.services.wiki.parsing.flow_table_normalize import normalize_numbered_flow_tables_in_markdown
from apps.opspilot.services.wiki.parsing.fragmented_table import (
    extract_markdown_tables,
    salvage_sparse_layout_tables_in_markdown,
    should_rasterize_pdf_page,
)
from apps.opspilot.services.wiki.parsing.markitdown_parser import MarkItDownParser, convert_bytes

# ~144 DPI (2x default 72)
_RENDER_MATRIX = fitz.Matrix(2, 2)

_DescribePage = Callable[[bytes, int], str | None]


def _safe_alt(text: str) -> str:
    cleaned = re.sub(r"[\r\n\[\]]", " ", text or "")
    return re.sub(r"\s+", " ", cleaned).strip() or "page"


def _export_single_page_pdf(src: fitz.Document, page_index: int) -> bytes:
    with fitz.open() as out:
        out.insert_pdf(src, from_page=page_index, to_page=page_index)
        return out.tobytes()


def _render_page_png(page: fitz.Page) -> bytes:
    pix = page.get_pixmap(matrix=_RENDER_MATRIX, alpha=False)
    return pix.tobytes("png")


def _page_image_markdown(
    material,
    page: fitz.Page,
    page_number: int,
    *,
    describe_page: _DescribePage | None = None,
) -> str:
    png = _render_page_png(page)
    locator = save_media_bytes(material, png, "image/png")
    alt = f"第 {page_number} 页"
    if describe_page is not None:
        try:
            described = describe_page(png, page_number)
            if described:
                alt = _safe_alt(described)
        except Exception as exc:
            logger.warning(
                "wiki_pdf_page_fallback material=%s page=%s failed_stage=alt_text fallback=default_alt error_type=%s",
                getattr(material, "id", None),
                page_number,
                type(exc).__name__,
            )
    return f"![{alt}]({locator})"


def describe_page_with_vision(
    vision_client,
    vision_model: str,
    png_bytes: bytes,
    page_number: int,
) -> str | None:
    """Ask vision model for a short alt text of a page PNG. Returns None on failure."""
    if vision_client is None or not vision_model:
        return None
    b64 = base64.b64encode(png_bytes).decode("ascii")
    data_url = f"data:image/png;base64,{b64}"
    try:
        resp = vision_client.chat.completions.create(
            model=vision_model,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": (f"用一两句中文概括这张 PDF 第 {page_number} 页的主要内容，作为图片 alt 文本。不要使用方括号或换行。"),
                        },
                        {
                            "type": "image_url",
                            "image_url": {"url": data_url},
                        },
                    ],
                }
            ],
            max_tokens=200,
        )
        choice = resp.choices[0]
        try:
            require_complete(getattr(choice, "finish_reason", None))
        except ValueError:
            return None
        content = (choice.message.content or "").strip()
        return content or None
    except Exception as exc:
        logger.warning(
            "wiki_pdf_page_fallback page=%s failed_stage=vision fallback=default_alt error_type=%s",
            page_number,
            type(exc).__name__,
        )
        return None


def _page_body(material, page, page_number, markdown, *, convert_failed, describe_page):
    if not convert_failed and not should_rasterize_pdf_page(markdown):
        return markdown or "", "keep_text"
    try:
        return _page_image_markdown(material, page, page_number, describe_page=describe_page), "rasterize"
    except Exception as exc:
        logger.error(
            "wiki_pdf_page_failed material=%s page=%s failed_stage=rasterize fallback=salvage error_type=%s",
            getattr(material, "id", None),
            page_number,
            type(exc).__name__,
            exc_info=safe_exception_info(exc),
        )
        return salvage_sparse_layout_tables_in_markdown(markdown or ""), "salvage"


def convert_pdf_hybrid(
    material,
    data: bytes,
    *,
    vision_client=None,
    vision_model=None,
    parser: MarkItDownParser | None = None,
    describe_page: _DescribePage | None = None,
) -> str:
    """Convert PDF bytes to markdown with fragmented pages replaced by page images.

    When MarkItDown fails for a page, that page is rasterized (plan default).
    """
    if not data:
        return ""
    material_id = getattr(material, "id", None)
    parser = parser or MarkItDownParser()
    parts: list[str] = []
    with fitz.open(stream=data, filetype="pdf") as doc:
        page_count = doc.page_count
        logger.info(
            "material %s PDF hybrid start pages=%s bytes=%s vision=%s",
            material_id,
            page_count,
            len(data),
            bool(describe_page),
        )
        for page_index in range(page_count):
            page_number = page_index + 1
            page = doc.load_page(page_index)
            try:
                raw = convert_bytes(
                    parser,
                    _export_single_page_pdf(doc, page_index),
                    ".pdf",
                    vision_client=vision_client,
                    vision_model=vision_model,
                )
                convert_failed = False
            except Exception as exc:
                raw = ""
                convert_failed = True
                logger.warning(
                    "wiki_pdf_page_fallback material=%s page=%s failed_stage=convert fallback=rasterize error_type=%s",
                    material_id,
                    page_number,
                    type(exc).__name__,
                )

            # Restore recognizable diagrams before deciding whether the page needs a PNG.
            flow = normalize_numbered_flow_tables_in_markdown(raw) if raw else raw
            markdown = normalize_architecture_feature_maps_in_markdown(flow) if raw else raw
            body, disposition = _page_body(material, page, page_number, markdown, convert_failed=convert_failed, describe_page=describe_page)
            if logger.isEnabledFor(DEBUG):
                logger.debug(
                    "wiki_pdf_page material=%s page=%s disposition=%s convert_failed=%s raw_chars=%s "
                    "raw_tables=%s flow_normalized=%s arch_normalized=%s after_chars=%s",
                    material_id,
                    page_number,
                    disposition,
                    convert_failed,
                    len(raw or ""),
                    len(extract_markdown_tables(raw)),
                    flow != raw,
                    markdown != flow,
                    len(markdown or ""),
                )
            parts.append(f"<!-- Page number: {page_number} -->\n{body}".strip())

    result = "\n\n".join(parts).strip()
    logger.info(
        "material %s PDF hybrid done pages=%s out_chars=%s",
        material_id,
        page_count,
        len(result),
    )
    return result
