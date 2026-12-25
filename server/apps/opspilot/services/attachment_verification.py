"""在限时子进程内重开最终字节，避免不可信的沙箱文件拖垮聊天进程。"""

import hashlib
import json
import re
import subprocess
import sys
from collections import Counter
from io import BytesIO
from unicodedata import normalize
from zipfile import ZipFile

DOCUMENT_TYPES = frozenset({"docx", "xlsx", "pptx", "pdf"})
MAX_FILE_BYTES = 16 << 20  # 与工具工作区的单文件上限一致。
_MAX_EXPANDED = 64 << 20
_MAX_ENTRIES = 4096
_MAX_PAGES = 512
_MAX_IMAGE_PIXELS = 32_000_000


class InvalidDocument(ValueError):
    """成品损坏、内容缺失或与目标格式不符。"""


def text_counts(text: str) -> Counter:
    # 允许排版换行、附加目录和页码。数字作为整体比较，避免只核对字符时错过总数变化。
    return Counter(re.findall(r"\d+|[^\W\d_]", normalize("NFKC", text)))


def worksheet_digest(rows) -> str:
    from openpyxl.compat.strings import safe_string

    digest = hashlib.sha256()
    for row in rows:
        values = [safe_string(value) if value is not None else "" for value in row]
        while values and values[-1] == "":
            values.pop()
        digest.update(json.dumps(values, ensure_ascii=False).encode() + b"\n")
    return digest.hexdigest()


def verify_document(data: bytes, kind: str, *, expected: dict | None = None) -> None:
    if kind not in DOCUMENT_TYPES:
        return
    if not data:
        raise InvalidDocument("文件校验失败，文件为空。")
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("文件校验失败，文件超过 16 MiB。")
    # 子进程不继承服务凭据。二进制和期望值仅通过 stdin 传输，不写命令行或日志。
    header = json.dumps(expected or {}, ensure_ascii=False).encode() + b"\n"
    try:
        result = subprocess.run(
            [sys.executable, "-I", __file__, kind],
            input=header + data,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
            env={"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"},
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("文件校验超时，请缩小文件后重试。") from exc
    if result.returncode == 2 or result.returncode < 0:
        raise ValueError("文件校验超出资源限制。")
    if result.returncode:
        raise InvalidDocument(f"{kind.upper()} 文件校验失败，格式损坏或内容不完整。")


def _check_package(data: bytes) -> None:
    with ZipFile(BytesIO(data)) as package:
        entries = package.infolist()
        if len(entries) > _MAX_ENTRIES or sum(entry.file_size for entry in entries) > _MAX_EXPANDED:
            raise MemoryError
        if len(set(package.namelist())) != len(entries) or package.testzip() is not None:
            raise InvalidDocument
        for entry in entries:
            if "/media/" in entry.filename and entry.filename.lower().endswith((".jpg", ".png", ".jpeg", ".bmp", ".gif", ".webp", ".tiff")):
                from PIL import Image

                with package.open(entry) as raw, Image.open(raw) as image:
                    if image.width * image.height > _MAX_IMAGE_PIXELS:
                        raise MemoryError
                    image.verify()


def _check_word(data: bytes, expected: dict) -> None:
    from docx import Document

    doc = Document(BytesIO(data))
    if not (doc.inline_shapes or doc.element.body.xpath(".//w:t[normalize-space()] | .//w:drawing")):
        raise InvalidDocument
    if "tables" in expected and [len(t.rows) for t in doc.tables] != expected["tables"]:
        raise InvalidDocument
    if "text" in expected:
        body = "\n".join("".join(p.xpath(".//w:t/text()")) for p in doc.element.body.xpath(".//w:p"))
        if Counter(expected["text"]) - text_counts(body):
            raise InvalidDocument


def _check_workbook(data: bytes, expected: dict) -> None:
    from openpyxl import load_workbook

    book = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
    try:
        if "sheet" in expected and book.sheetnames != [expected["sheet"]]:
            raise InvalidDocument
        nonempty = False
        for sheet in book.worksheets:
            if (sheet.max_row or 0) * (sheet.max_column or 0) > 2_000_000:
                raise MemoryError

            def read_rows(sheet=sheet):
                nonlocal nonempty
                for row in sheet:
                    if expected and any(cell.data_type == "f" for cell in row):
                        raise InvalidDocument
                    values = [cell.value for cell in row]
                    nonempty |= any(value is not None and str(value).strip() for value in values)
                    yield values

            digest = worksheet_digest(read_rows())
            if "digest" in expected and digest != expected["digest"]:
                raise InvalidDocument
        if not nonempty:
            raise InvalidDocument
    finally:
        book.close()


def _check_slides(data: bytes, expected: dict) -> None:
    from pptx import Presentation
    from pptx.oxml.ns import qn

    deck = Presentation(BytesIO(data))
    count = len(deck.slides)
    if count > _MAX_PAGES:
        raise MemoryError
    if not count or count != expected.get("slides", count):
        raise InvalidDocument
    for slide in deck.slides:
        if not slide._element.xpath(".//a:t[normalize-space()] | .//a:blip | .//p:graphicFrame | .//p:cxnSp | .//p:sp[not(.//p:ph)]"):
            raise InvalidDocument
        for item in slide._element.xpath(".//*[@r:embed]"):
            if not slide.part.related_part(item.get(qn("r:embed"))).blob:
                raise InvalidDocument


def _check_pdf(data: bytes, expected: dict) -> None:
    import pymupdf

    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        if not pdf.is_pdf or pdf.needs_pass or pdf.is_repaired or not pdf.page_count:
            raise InvalidDocument
        if pdf.page_count > _MAX_PAGES:
            raise MemoryError
        visible = False
        text = Counter()
        for page in pdf:
            if page.rect.is_empty or page.rect.is_infinite:
                raise InvalidDocument
            if any(img[2] * img[3] > _MAX_IMAGE_PIXELS for img in page.get_images()):
                raise MemoryError
            scale = min(1.0, 512 / max(page.rect.width, page.rect.height))
            thumbnail = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY)
            has_marks = min(thumbnail.samples) < 255
            if expected:
                if not has_marks:
                    raise InvalidDocument
                text.update(text_counts(page.get_text()))
            visible |= has_marks
        if not visible or Counter(expected.get("text", {})) - text:
            raise InvalidDocument


def _check(data: bytes, kind: str, expected: dict) -> None:
    if kind == "pdf":
        _check_pdf(data, expected)
        return
    _check_package(data)
    {"docx": _check_word, "xlsx": _check_workbook, "pptx": _check_slides}[kind](data, expected)


if __name__ == "__main__":
    if sys.platform == "linux":
        import resource

        limit = resource.getrlimit(resource.RLIMIT_AS)[0]
        ceiling = min(limit, 512 << 20) if limit != resource.RLIM_INFINITY else 512 << 20
        resource.setrlimit(resource.RLIMIT_AS, (ceiling, ceiling))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        metadata = json.loads(sys.stdin.buffer.readline())
        _check(sys.stdin.buffer.read(MAX_FILE_BYTES + 1), sys.argv[1], metadata)
    except MemoryError:
        sys.exit(2)
