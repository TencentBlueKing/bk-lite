"""解析 Windows 补丁的微软更新目录编号。"""

from __future__ import annotations

import re
from urllib.error import URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from apps.core.logger import patch_mgmt_logger as logger

_CATALOG_SEARCH = "https://www.catalog.update.microsoft.com/Search.aspx?q="
_UPDATE_ID_RE = re.compile(r'goToDetails\("([0-9a-fA-F-]{36})"\)')
_MAX_RESPONSE_BYTES = 2 * 1024 * 1024
_TIMEOUT_SECONDS = 15


def normalize_update_ids(values) -> list[str]:
    found = []
    seen = set()
    for value in values or []:
        text = str(value or "").strip().lower()
        if not text or text in seen:
            continue
        seen.add(text)
        found.append(text)
    return found


def lookup_catalog_update_ids(kb_number: str) -> list[str]:
    kb = str(kb_number or "").strip().upper()
    if not kb.startswith("KB") or not kb[2:].isdigit():
        return []
    request = Request(_CATALOG_SEARCH + quote(kb), headers={"User-Agent": "bk-lite-patch-mgmt"})
    try:
        with urlopen(request, timeout=_TIMEOUT_SECONDS) as response:
            payload = response.read(_MAX_RESPONSE_BYTES + 1)
    except (URLError, TimeoutError, OSError) as exc:
        logger.warning("catalog update id lookup failed kb=%s error_type=%s", kb, type(exc).__name__)
        return []
    if len(payload) > _MAX_RESPONSE_BYTES:
        logger.warning("catalog update id lookup exceeded size kb=%s", kb)
        return []
    html = payload.decode("utf-8", errors="ignore")
    if kb[2:] not in html:
        return []
    return normalize_update_ids(_UPDATE_ID_RE.findall(html))
