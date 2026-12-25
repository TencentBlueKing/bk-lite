"""知识库内嵌图片的 OCR 输入与临时文件生命周期。"""

import base64
import os
import tempfile

from apps.core.logger import opspilot_logger as logger
from apps.core.logger import safe_exception_info


def recognize_image(ocr, data: bytes, *, allow_base64: bool = False):
    encoded = base64.b64encode(data).decode("utf-8")
    if allow_base64 and hasattr(ocr, "predict_from_base64"):
        return ocr.predict_from_base64(encoded), encoded

    path = None
    try:
        # Windows 上识别器需要在写入句柄关闭后重新打开文件。
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as image:
            path = image.name
            image.write(data)
            image.flush()
        return ocr.predict(path), encoded
    finally:
        if path:
            try:
                os.unlink(path)
            except Exception as exc:
                logger.warning("event=ocr_cleanup_failed failed_stage=unlink error_type=%s", type(exc).__name__)


def log_load_failure(source: str, stage: str, error: Exception, index: int | None = None):
    logger.error(
        "event=document_load_failed source=%s item=%s failed_stage=%s error_type=%s",
        source,
        index or "-",
        stage,
        type(error).__name__,
        exc_info=safe_exception_info(error),
    )
