from functools import lru_cache
from typing import Any

from apps.core.utils.loader import LanguageLoader


def resolve_itsm_language(source: Any = None) -> str:
    if isinstance(source, str):
        locale = source
    else:
        user = getattr(source, "user", source)
        locale = getattr(user, "locale", None) or getattr(source, "LANGUAGE_CODE", None)
    return "zh-Hans" if str(locale or "zh-Hans").strip().lower().startswith("zh") else "en"


def itsm_message(source: Any, key: str, default: str = "", **values: Any) -> str:
    language = resolve_itsm_language(source)
    template = LanguageLoader(app="itsm", default_lang=language).get(key, default) or default or key
    try:
        return str(template).format(**values)
    except (KeyError, ValueError):
        return str(template)


@lru_cache(maxsize=1)
def _service_exception_keys() -> dict[str, str]:
    messages = LanguageLoader(app="itsm", default_lang="zh-Hans").get("error.service_errors", {})
    return {message: key for key, message in messages.items() if isinstance(message, str)}


def localize_itsm_exception(source: Any, exception: Any) -> str:
    message = str(exception)
    language = resolve_itsm_language(source)
    if language == "zh-Hans":
        return message
    key = _service_exception_keys().get(message)
    return itsm_message(source, f"error.service_errors.{key}", message) if key else message


def localize_itsm_error_detail(source: Any, detail: Any) -> Any:
    if isinstance(detail, dict):
        return {key: localize_itsm_error_detail(source, value) for key, value in detail.items()}
    if isinstance(detail, list):
        return [localize_itsm_error_detail(source, value) for value in detail]
    return localize_itsm_exception(source, detail) if isinstance(detail, str) else detail
