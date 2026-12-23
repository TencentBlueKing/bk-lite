"""从离线目录提取更新编号、KB 和替代关系。"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from django.core.files.base import ContentFile

from apps.core.logger import patch_mgmt_logger as logger
from apps.patch_mgmt.models import ScanSetting
from apps.patch_mgmt.services.offline_catalog import OfflineCatalogError

_UPDATE_ID_RE = re.compile(r'UpdateID="([0-9a-fA-F-]{36})"')
_SUPERSEDED_RE = re.compile(r"<SupersededUpdates>(.*?)</SupersededUpdates>", re.DOTALL)
_KB_RE = re.compile(r"<KBArticleID>(\d+)</KBArticleID>")
_MAX_INDEX_BYTES = 64 * 1024 * 1024


def catalog_index_object_name(sha256: str) -> str:
    return f"offline-catalog/index-{sha256.lower()}.json"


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
    try:
        with tempfile.NamedTemporaryFile(suffix=".cab") as handle:
            with setting.offline_catalog_file.open("rb") as source:
                shutil.copyfileobj(source, handle)
            handle.flush()
            return save_catalog_index(setting, handle.name)
    except OfflineCatalogError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("offline catalog index rebuild failed error_type=%s", type(exc).__name__)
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
        logger.warning("offline catalog index read failed error_type=%s", type(exc).__name__)
        return {}
    if len(payload) > _MAX_INDEX_BYTES:
        raise OfflineCatalogError("离线目录索引超过大小上限")
    data = json.loads(payload.decode())
    if not isinstance(data, dict):
        return {}
    return data


def superseding_kbs(index: dict, update_ids: list[str]) -> tuple[str, ...]:
    wanted = {str(item).strip().lower() for item in update_ids if str(item).strip()}
    if not wanted:
        return ()
    found: set[str] = set()
    updates = index.get("updates") or {}
    for item in updates.values():
        kb = str(item.get("kb") or "").strip().upper()
        superseded = {str(value).strip().lower() for value in item.get("superseded") or []}
        if kb and wanted & superseded:
            found.add(kb if kb.startswith("KB") else f"KB{kb}")
    return tuple(sorted(found))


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
    return sorted(chosen)[-1]


def _extract(cab_path: str | Path, dest: Path, pattern: str | None) -> None:
    command = ["cabextract", "-q", "-d", str(dest)]
    if pattern:
        command.extend(["-F", pattern])
    command.append(str(cab_path))
    try:
        subprocess.run(command, check=True, capture_output=True, text=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        logger.warning("offline catalog extract failed pattern=%s error_type=%s", pattern or "", type(exc).__name__)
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
