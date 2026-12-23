"""从离线目录提取更新编号、KB 和替代关系。"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from django.core.files.base import ContentFile

from apps.core.logger import patch_mgmt_logger as logger
from apps.patch_mgmt.models import ScanSetting
from apps.patch_mgmt.services.offline_catalog import OfflineCatalogError

_UPDATE_ID_RE = re.compile(r'UpdateID="([0-9a-fA-F-]{36})"')
_SUPERSEDED_RE = re.compile(r"<SupersededUpdates>(.*?)</SupersededUpdates>", re.DOTALL)
_KB_RE = re.compile(r"<KBArticleID>(\d+)</KBArticleID>")
_MAX_INDEX_BYTES = 64 * 1024 * 1024
_EXTRACT_TIMEOUT_SECONDS = 180
_BUILD_LOCK = threading.Lock()
_FAILED_INDEX_TTL_SECONDS = 900
_FAILED_INDEX_SHA256: dict[str, float] = {}


def catalog_index_object_name(sha256: str) -> str:
    return f"offline-catalog/index-{sha256.lower()}.json"


def _index_build_recently_failed(digest: str) -> bool:
    failed_at = _FAILED_INDEX_SHA256.get(digest)
    return bool(digest and failed_at and time.monotonic() - failed_at < _FAILED_INDEX_TTL_SECONDS)


def _remember_index_failure(digest: str) -> None:
    if digest:
        _FAILED_INDEX_SHA256[digest] = time.monotonic()


def build_catalog_index(cab_path: str | Path) -> dict:
    if shutil.which("cabextract") is None:
        raise OfflineCatalogError("服务器缺少 cabextract，无法读取离线目录替代关系")
    with tempfile.TemporaryDirectory(prefix="bk-catalog-") as tmp:
        root = Path(tmp)
        outer = root / "outer"
        packages = root / "packages"
        outer.mkdir()
        packages.mkdir()
        _extract(cab_path, outer, None)
        nested = sorted(outer.glob("package*.cab"))
        if not nested:
            raise OfflineCatalogError("离线目录缺少更新元数据")
        updates: dict[str, dict] = {}
        for cab in nested:
            target = packages / cab.stem
            target.mkdir()
            _extract(cab, target, "c/*")
            _extract(cab, target, "x/*")
            _merge_package_metadata(target, updates)
        if not updates:
            raise OfflineCatalogError("离线目录没有可用的更新记录")
        kb_to_ids: dict[str, list[str]] = {}
        for update_id, item in updates.items():
            kb = item.get("kb") or ""
            if kb:
                kb_to_ids.setdefault(kb, []).append(update_id)
        return {"updates": updates, "kb_to_ids": kb_to_ids}


def save_catalog_index(setting: ScanSetting, cab_path: str | Path) -> dict:
    index = build_catalog_index(cab_path)
    payload = json.dumps(index, separators=(",", ":"), sort_keys=True).encode()
    if len(payload) > _MAX_INDEX_BYTES:
        raise OfflineCatalogError("离线目录索引超过大小上限")
    storage = setting.offline_catalog_file.storage
    name = catalog_index_object_name(setting.offline_catalog_sha256)
    if storage.exists(name):
        storage.delete(name)
    storage.save(name, ContentFile(payload))
    return index


def ensure_catalog_index(setting: ScanSetting) -> dict:
    index = load_catalog_index(setting)
    if index.get("updates"):
        return index
    if not setting.offline_catalog_file:
        return {}
    digest = str(setting.offline_catalog_sha256 or "").lower()
    if _index_build_recently_failed(digest):
        return {}
    with _BUILD_LOCK:
        index = load_catalog_index(setting)
        if index.get("updates"):
            return index
        if _index_build_recently_failed(digest):
            return {}
        try:
            with tempfile.NamedTemporaryFile(suffix=".cab") as handle:
                with setting.offline_catalog_file.open("rb") as source:
                    shutil.copyfileobj(source, handle)
                handle.flush()
                built = save_catalog_index(setting, handle.name)
            if digest:
                _FAILED_INDEX_SHA256.pop(digest, None)
            return built
        except OfflineCatalogError:
            _remember_index_failure(digest)
            raise
        except Exception as exc:  # noqa: BLE001
            _remember_index_failure(digest)
            logger.warning(
                "event=offline_catalog_index_rebuild_failed failed_stage=rebuild error_type=%s",
                type(exc).__name__,
            )
            raise OfflineCatalogError("离线目录索引生成失败") from exc


def load_catalog_index(setting: ScanSetting) -> dict:
    if not setting.offline_catalog_sha256 or not setting.offline_catalog_file:
        return {}
    storage = setting.offline_catalog_file.storage
    name = catalog_index_object_name(setting.offline_catalog_sha256)
    try:
        if not storage.exists(name):
            return {}
        with storage.open(name, "rb") as handle:
            payload = handle.read(_MAX_INDEX_BYTES + 1)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "event=offline_catalog_index_read_failed failed_stage=read error_type=%s",
            type(exc).__name__,
        )
        return {}
    if len(payload) > _MAX_INDEX_BYTES:
        raise OfflineCatalogError("离线目录索引超过大小上限")
    try:
        data = json.loads(payload.decode())
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        logger.warning("event=offline_catalog_index_corrupt failed_stage=decode error_type=invalid_json")
        return {}
    if not isinstance(data, dict):
        return {}
    return data


def superseding_kbs(index: dict, update_ids: list[str], required_kb: str = "") -> tuple[str, ...]:
    wanted = {str(item).strip().lower() for item in update_ids if str(item).strip()}
    if not wanted:
        return ()
    reverse = _superseded_by(index)
    updates = index.get("updates") or {}
    required = str(required_kb or "").strip().upper()
    per_id: list[set[str]] = []
    for update_id in wanted:
        found: set[str] = set()
        seen = {update_id}
        frontier = {update_id}
        while frontier:
            nxt: set[str] = set()
            for current_id in frontier:
                for later_id in reverse.get(current_id, ()):
                    if later_id in seen:
                        continue
                    seen.add(later_id)
                    nxt.add(later_id)
                    kb = str((updates.get(later_id) or {}).get("kb") or "").strip().upper()
                    if not kb:
                        continue
                    normalized = kb if kb.startswith("KB") else f"KB{kb}"
                    if normalized != required:
                        found.add(normalized)
            frontier = nxt
        per_id.append(found)
    if not per_id or any(not item for item in per_id):
        return ()
    confirmed = set.intersection(*per_id)
    return tuple(sorted(confirmed, key=_kb_sort_key))


def choose_superseding_kb(candidates: tuple[str, ...], missing: set[str], index: dict) -> str:
    if not candidates:
        return ""
    missing_hits = [kb for kb in candidates if kb in missing]
    pool = missing_hits or list(candidates)
    updates = index.get("updates") or {}
    kb_to_ids = index.get("kb_to_ids") or {}
    superseded_ids = set()
    for kb in pool:
        for update_id in kb_to_ids.get(kb, []):
            superseded_ids.update(str(value).lower() for value in (updates.get(update_id) or {}).get("superseded") or [])
    newest = []
    for kb in pool:
        ids = {str(value).lower() for value in kb_to_ids.get(kb, [])}
        if ids and ids & superseded_ids:
            continue
        newest.append(kb)
    chosen = newest or pool
    return sorted(chosen, key=_kb_sort_key)[-1]


def _kb_sort_key(kb: str) -> tuple[int, str]:
    digits = kb[2:] if kb.startswith("KB") else kb
    return (int(digits) if digits.isdigit() else -1, kb)


def _superseded_by(index: dict) -> dict[str, set[str]]:
    cached = index.get("_superseded_by")
    if isinstance(cached, dict):
        return cached
    reverse: dict[str, set[str]] = {}
    for update_id, item in (index.get("updates") or {}).items():
        later_id = str(update_id).strip().lower()
        if not later_id:
            continue
        for superseded_id in item.get("superseded") or []:
            key = str(superseded_id).strip().lower()
            if key:
                reverse.setdefault(key, set()).add(later_id)
    index["_superseded_by"] = reverse
    return reverse


def _extract(cab_path: str | Path, dest: Path, pattern: str | None) -> None:
    command = ["cabextract", "-q", "-d", str(dest)]
    if pattern:
        command.extend(["-F", pattern])
    command.append(str(cab_path))
    try:
        subprocess.run(command, check=True, capture_output=True, text=True, timeout=_EXTRACT_TIMEOUT_SECONDS)
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        logger.warning(
            "event=offline_catalog_extract_failed failed_stage=extract pattern=%s error_type=%s",
            pattern or "",
            type(exc).__name__,
        )
        raise OfflineCatalogError("离线目录解开失败") from exc


def _merge_package_metadata(root: Path, updates: dict[str, dict]) -> None:
    core_dir = root / "c"
    kb_dir = root / "x"
    if not core_dir.is_dir():
        return
    for path in core_dir.iterdir():
        if not path.is_file():
            continue
        text = path.read_text(errors="ignore")
        match = _UPDATE_ID_RE.search(text)
        if not match:
            continue
        update_id = match.group(1).lower()
        superseded_block = _SUPERSEDED_RE.search(text)
        superseded = []
        if superseded_block:
            superseded = [item.lower() for item in _UPDATE_ID_RE.findall(superseded_block.group(1))]
        kb = ""
        kb_path = kb_dir / path.name
        if kb_path.is_file():
            kb_match = _KB_RE.search(kb_path.read_text(errors="ignore"))
            if kb_match:
                kb = f"KB{kb_match.group(1)}"
        current = updates.get(update_id) or {"kb": "", "superseded": []}
        if kb:
            current["kb"] = kb
        current["superseded"] = sorted(set(current.get("superseded") or []) | set(superseded))
        updates[update_id] = current
