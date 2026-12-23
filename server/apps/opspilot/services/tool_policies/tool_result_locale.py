# -*- coding: utf-8 -*-
"""把工具返回里已收录的中文换成当前对话语言。"""

from types import SimpleNamespace
from typing import Any

from langchain_core.messages import ToolMessage

from apps.opspilot.utils.returned_messages import localize_embedded_text


def _localize_result(result: Any, locale: str) -> Any:
    loader = SimpleNamespace(default_lang=locale)
    if isinstance(result, ToolMessage):
        content = result.content
        if isinstance(content, str):
            translated = localize_embedded_text(content, loader)
            if translated != content:
                return result.model_copy(update={"content": translated})
        return result
    if isinstance(result, str):
        return localize_embedded_text(result, loader)
    return result
