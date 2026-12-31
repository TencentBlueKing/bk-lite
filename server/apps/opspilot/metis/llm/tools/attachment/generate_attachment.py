import hashlib
import re
import threading
import time
from typing import Literal

from django.core.cache import cache
from django.utils.html import strip_tags
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from apps.core.logger import opspilot_logger as logger
from apps.opspilot.models import WorkflowAttachmentAsset
from apps.opspilot.services.attachment_document import PAGE_BREAK
from apps.opspilot.services.attachment_verification import DOCUMENT_TYPES, InvalidDocument, verify_document
from apps.opspilot.services.attachment_web import render_web_attachment
from apps.opspilot.services.workflow_attachment_service import (
    ATTACHMENT_FILE_TYPE_CONFIG,
    attachment_expectations,
    attachment_name_parts,
    attachment_version_base,
    build_attachment_bytes,
    build_signed_attachment_download_url,
    build_workflow_attachment_id,
    create_workflow_attachment_asset,
    lock_revision_attachment_type,
    normalize_attachment_file_type,
    version_attachment_filename,
)

_ATTACHMENT_RUN_LOCK = threading.Lock()
_ATTACHMENT_RUNS_STARTED: dict[str, float] = {}
_ATTACHMENT_RUN_TTL_SECONDS = 3600
_ATTACHMENT_RUN_CACHE_PREFIX = "opspilot:attachment-run:"
_ATTACHMENT_RUN_TOKEN_RE = re.compile(r"[^A-Za-z0-9_.:-]")


def _attachment_run_cache_key(token: str) -> str:
    safe = _ATTACHMENT_RUN_TOKEN_RE.sub("_", token)[:200]
    return f"{_ATTACHMENT_RUN_CACHE_PREFIX}{safe}"


def _purge_expired_attachment_runs(now: float) -> None:
    expired = [key for key, started in _ATTACHMENT_RUNS_STARTED.items() if now - started > _ATTACHMENT_RUN_TTL_SECONDS]
    for key in expired:
        _ATTACHMENT_RUNS_STARTED.pop(key, None)


def _claim_local_attachment_run(token: str) -> bool:
    now = time.monotonic()
    with _ATTACHMENT_RUN_LOCK:
        _purge_expired_attachment_runs(now)
        if token in _ATTACHMENT_RUNS_STARTED:
            return False
        _ATTACHMENT_RUNS_STARTED[token] = now
        return True


def _remember_attachment_run(token: str) -> None:
    now = time.monotonic()
    with _ATTACHMENT_RUN_LOCK:
        _purge_expired_attachment_runs(now)
        _ATTACHMENT_RUNS_STARTED[token] = now


def claim_attachment_run(token: str) -> bool:
    """同一交付项只占位一次。

    非空 token 用 cache.add 做跨进程原子占位；共享缓存（Redis）下其他 worker 不能再次占位。
    缓存后端不落盘时降级为进程内字典，只保证本进程去重。空 token 无法跨进程识别，直接拒绝。
    """
    normalized = str(token or "").strip()
    if not normalized:
        logger.warning("attachment run claim rejected reason=empty_token")
        return False
    key = _attachment_run_cache_key(normalized)
    try:
        added = cache.add(key, "1", _ATTACHMENT_RUN_TTL_SECONDS)
        stored = cache.get(key) is not None
    except Exception as exc:
        logger.warning(
            "attachment run claim degraded backend=process_local error_type=%s",
            type(exc).__name__,
        )
        return _claim_local_attachment_run(normalized)
    if stored:
        if not added:
            return False
        _remember_attachment_run(normalized)
        return True
    logger.debug("attachment run claim degraded backend=process_local")
    return _claim_local_attachment_run(normalized)


def release_attachment_run(token: str) -> None:
    normalized = str(token or "").strip()
    if not normalized:
        return
    try:
        cache.delete(_attachment_run_cache_key(normalized))
    except Exception as exc:
        logger.warning(
            "attachment run claim release degraded error_type=%s",
            type(exc).__name__,
        )
    with _ATTACHMENT_RUN_LOCK:
        _ATTACHMENT_RUNS_STARTED.pop(normalized, None)


CONSTRUCTOR_PARAMS = []

# XML 1.0 禁止的控制字符。仅修复待排版的正文，保留源分析和沙箱原始字节。
_ILLEGAL_XML_CHAR = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def publish_saved_bytes(*, execution_id, attachment_id, filename, content, file_type, created_by) -> WorkflowAttachmentAsset:
    kind, name, mime_type = normalize_attachment_file_type(file_type, filename)
    if kind not in DOCUMENT_TYPES or name != filename:
        raise ValueError("保存的文件与请求格式不匹配")
    verify_document(content, kind)
    return create_workflow_attachment_asset(
        execution_id=execution_id,
        attachment_id=attachment_id,
        filename=name,
        content_bytes=content,
        mime_type=mime_type,
        created_by=created_by,
        retry_upload=True,
    )


def _render_attachment(*, content, file_type, title, genre, header_rows, merges) -> bytes:
    kind = ATTACHMENT_FILE_TYPE_CONFIG[file_type]["extension"]
    if kind not in DOCUMENT_TYPES:
        return build_attachment_bytes(content=content, file_type=file_type, title=title, genre=genre, header_rows=header_rows, merges=merges)
    if not content.strip():
        raise ValueError("文件正文不能为空。")
    content = _ILLEGAL_XML_CHAR.sub("�", content)
    title = _ILLEGAL_XML_CHAR.sub("�", title)
    expected = attachment_expectations(content, kind, title, genre, header_rows, merges)
    for attempt in range(2):
        try:
            data = build_attachment_bytes(content=content, file_type=file_type, title=title, genre=genre, header_rows=header_rows, merges=merges)
            verify_document(data, kind, expected=expected)
            return data
        except (ValueError, TimeoutError, ConnectionError) as exc:
            transient = isinstance(exc, (InvalidDocument, TimeoutError, ConnectionError)) or isinstance(
                exc.__cause__, (TimeoutError, ConnectionError)
            )
            if attempt or not transient:
                raise


@tool()
def generate_attachment_file(
    filename: str,
    content: str | list[str] = "",
    file_type: str | None = None,
    title: str = "",
    sandbox_path: str = "",
    genre: str = "business_report",
    header_rows: int = 1,
    merges: list[str] | None = None,
    config: RunnableConfig = None,
    content_format: Literal["auto", "native", "markdown"] = "auto",
) -> dict:
    """Publish a finished file for the user to download. Keep drafts, scripts and intermediate
    data in the task workspace. Each successful publication adds a user-visible download.
    Verify the completed files before publishing. For each requested workspace file, pass its
    sandbox_path directly instead of transcribing the contents or publishing another copy.

    Call this tool only when the user explicitly asks to generate, export, save, or write
    a new file, document, or report. Do not call it because the user mentioned a file,
    uploaded a file, or asked what an existing file contains. Answer those in text.

    After a successful call, briefly summarize what was generated. Do NOT paste the download
    URL, file:// links, /api/proxy paths, or placeholder tokens such as "加密token" into the
    chat or the file body; the UI renders the download button.

    When to call this tool:
    - User says "generate a report / write a file / export data / save as PDF" etc.
    - User wants new content delivered as a downloadable file rather than inline text.

    Parameters:
    - filename: Desired file name including extension (e.g. "report.md", "data.xlsx").
    - content:  For PDF or DOCX with a requested page count or page layout, pass an array of Markdown
                strings in page order, one per page, e.g. ["Day shift details", "Night shift details"].
                Each starts on a new page without an extra cover or contents page. Long pages wrap.
                Otherwise pass one string. For xlsx/csv pass one CSV sheet; for md/txt/pdf/docx/pptx
                pass the full Markdown body. The server renders Markdown into the document or slides.
                Do not expect #, **, or | to remain as visible text. Do not embed Markdown syntax
                into an xlsx sheet. For pptx, a level-1 heading is the cover, level-2 headings start
                pages, a list whose items start with a number becomes metric cards, level-3 headings
                sit side by side, and a bold-led ordered list becomes action cards.
    - content_format: HTML documents use a responsive reading layout by default. Pass complete Markdown
      with headings, lists, code or tables for reports, guides and notes. For a custom interactive
      page, supply complete HTML with its own responsive CSS. Use "native" for verbatim source.
      The server renders the HTML. Use "native" for literal HTML or an existing file. Publish only the final document.
    - file_type: File format — "txt", "md", "html", "pdf", "docx", "pptx", "xlsx", "csv",
                 "gif", "png", "jpg", "jpeg", "webp", "svg", or "zip".
                 In chat, a supported filename extension sets the format if omitted. Without a format
                 or extension the default is "md". Use "txt" for a text file.
                 Use "pptx" when the user asks for PPT/PowerPoint. Never downgrade pptx to docx.
                 gif, png, jpg, jpeg, webp, svg, and zip must use sandbox_path and leave content empty.
    - title:    Optional document title used as the Word/PDF page header.
    - sandbox_path: Existing file under the current task working directory to deliver byte-for-byte. When set,
      content must be empty; file_type must match the file's actual format. Sandbox files are not restyled.
      After a skill script writes a gif, image, or zip, pass that path here. Copying the file inside the
      sandbox does not give the user a download.
    - genre: "business_report" (default), "official", or "meeting_minutes". Word and PDF only.
      Use business_report for summaries and analyses, including briefing material for a meeting.
      Use meeting_minutes for a record of meeting proceedings and official for 公文、函、请示 or 通知.
      Keep the verified figures, scope and uncertainties consistent with the conversation. Excel ignores genre.
    - header_rows: Excel header row count. Default 1. The last of these rows is the column header.
      Rows above it are titles. Excel only.
    - merges: Excel A1 merge ranges, for example ["A1:C1"]. Omit when nothing should be merged.
      Do not guess merges from repeated values. Excel only.
    """

    configurable = (config or {}).get("configurable", {}) if isinstance(config, dict) else {}
    execution_id = str(configurable.get("execution_id", "") or "")
    source_node_id = str(configurable.get("node_id", "") or "")
    flow_id = str(configurable.get("flow_id", "") or "")
    created_by = str(configurable.get("user_id", "") or "")
    history_priors = [str(name) for name in (configurable.get("prior_attachment_filenames") or []) if str(name).strip()]
    requested = configurable.get("requested_attachment_file_type")
    if requested:
        file_type = requested
    else:
        if file_type is None:
            extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
            chat_format = configurable.get("attachment_versioning") and not flow_id and extension in ATTACHMENT_FILE_TYPE_CONFIG
            file_type = "" if (sandbox_path and extension) or extension in DOCUMENT_TYPES or chat_format else "md"
        file_type, filename = lock_revision_attachment_type(file_type, filename, history_priors)
    normalized_type, normalized_filename, mime_type = normalize_attachment_file_type(file_type, filename)
    kind = ATTACHMENT_FILE_TYPE_CONFIG[normalized_type]["extension"]
    if isinstance(content, list):
        if kind not in {"pdf", "docx"}:
            raise ValueError("逐页正文仅适用于 PDF 和 Word，其他格式请传入完整字符串。")
        content = f"\n\n{PAGE_BREAK}\n\n".join(content) if any(page.strip() for page in content) else ""
        genre = "official"
    requested_id = str(configurable.get("attachment_id") or "").strip()
    if requested_id and kind not in DOCUMENT_TYPES:
        from apps.opspilot.services.report_recovery import REPORT_ATTACHMENT_ID

        if requested_id == REPORT_ATTACHMENT_ID:
            requested_id = ""
    attachment_id = build_workflow_attachment_id(execution_id=execution_id, source_node_id=source_node_id, requested_attachment_id=requested_id)
    if ATTACHMENT_FILE_TYPE_CONFIG[normalized_type].get("passthrough") and (str(content or "").strip() or not str(sandbox_path or "").strip()):
        raise ValueError("gif、图片和 zip 只能从沙箱原文件交付。请传 sandbox_path，content 留空。")
    run_token = str(configurable.get("attachment_run_token") or "").strip()
    if configurable.get("attachment_versioning"):
        chat_file = bool(run_token) and not flow_id and not requested_id
        priors = list(history_priors)
        # 普通聊天同轮交付的其他文件不是历史修订，不能用它们推断当前文件名。
        if execution_id and not chat_file:
            db_names = WorkflowAttachmentAsset.objects.filter(execution_id=execution_id).order_by("id").values_list("filename", flat=True)
            priors.extend(db_names)
        name_pattern = re.compile(rf"(?<![\w.-]){re.escape(normalized_filename)}(?![\w.-])")
        explicit_name = any(name_pattern.search(text) for text in configurable.get("user_requests") or ())
        normalized_filename = version_attachment_filename(normalized_filename, priors, preserve_initial=explicit_name)
        if chat_file:
            stem, _ = attachment_name_parts(normalized_filename)
            base, _ = attachment_version_base(stem)
            run_token = hashlib.sha256(f"{run_token}\0{base}.{kind}".encode()).hexdigest()
    if content_format == "markdown" and (kind not in {"html", "docx", "pptx", "pdf"} or sandbox_path or not content.strip()):
        raise ValueError("请在 content 中提供完整 Markdown 正文，输出类型须为 HTML、Word、PPT 或 PDF。")
    if sandbox_path and sandbox_path.rpartition(".")[2].lower() != kind:
        raise ValueError("沙箱文件扩展名与附件类型不匹配")
    if not run_token:
        # 没有轮次 token 时无法做跨进程去重，仍生成文件，避免无 token 的直接调用被静默跳过。
        logger.warning(
            "attachment run claim skipped reason=empty_token execution_id=%s",
            execution_id,
        )
    elif not claim_attachment_run(run_token):
        return {
            "skipped": True,
            "message": "该交付项已生成或正在生成，已跳过重复发布。",
        }
    try:
        if sandbox_path:
            if content:
                raise ValueError("content 与 sandbox_path 只能提供一个")
            sandbox = configurable.get("python_sandbox")
            if sandbox is None:
                raise ValueError("当前任务没有可用的沙箱")
            attachment_bytes = sandbox.read_workspace_file(sandbox_path)
            verify_document(attachment_bytes, kind)
            save = configurable.get("save_attachment_bytes")
            if kind in DOCUMENT_TYPES and save:
                save(normalized_filename, attachment_bytes, kind)
        else:
            save = configurable.get("save_report_source")
            if kind in DOCUMENT_TYPES and save and content.strip():
                save(
                    kind,
                    {
                        "filename": normalized_filename,
                        "file_type": kind,
                        "content": content,
                        "title": title,
                        "genre": genre,
                        "header_rows": header_rows,
                        "merges": merges,
                    },
                )
            attachment_bytes = _render_attachment(
                content=content,
                file_type=normalized_type,
                title=title or normalized_filename,
                genre=genre,
                header_rows=header_rows,
                merges=merges,
            )
        if normalized_type == "html" and "占位".encode() in attachment_bytes:
            # 已发布附件不能被后续脚本覆盖。只拦正文明确声明稍后覆盖的占位页。
            html = attachment_bytes.decode("utf-8", errors="replace")
            body = re.search(r"<body\b[^>]*>(.*?)</body\s*>", html, re.I | re.S)
            visible = strip_tags(body.group(1) if body else html).strip()
            if re.fullmatch(r"占位(?:页|文件)?[，,。\s]+(?:稍后|随后)[^。！？\n]{0,40}(?:覆盖|替换)[。.]?", visible):
                raise ValueError("不能发布占位页。请将完整统计和表格作为 content 传入，content_format 使用 markdown。")
        if normalized_type == "html" and not sandbox_path and content_format != "native":
            attachment_bytes = render_web_attachment(
                content, title=title, filename=normalized_filename, genre=genre, markdown=content_format == "markdown"
            ).encode("utf-8")
        asset = create_workflow_attachment_asset(
            execution_id=execution_id,
            attachment_id=attachment_id,
            filename=normalized_filename,
            content_bytes=attachment_bytes,
            mime_type=mime_type,
            source_node_id=source_node_id,
            flow_id=flow_id,
            created_by=created_by,
            retry_upload=kind in DOCUMENT_TYPES,
        )
    except Exception:
        release_attachment_run(run_token)
        raise
    return {
        "attachment_id": asset.attachment_id,
        "filename": asset.filename,
        "file_url": build_signed_attachment_download_url(asset),
        "mime_type": asset.mime_type,
        "attachment_asset_id": asset.id,
        "message": "文件已生成。",
    }
