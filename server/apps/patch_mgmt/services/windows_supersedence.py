"""把目录替代关系补进 Windows 基线要求。"""

from __future__ import annotations

from django.core.exceptions import ObjectDoesNotExist

from apps.core.logger import patch_mgmt_logger as logger
from apps.patch_mgmt.models import Patch, ScanSetting, WindowsPatchDetail
from apps.patch_mgmt.services.catalog_update_ids import lookup_catalog_update_ids, normalize_update_ids
from apps.patch_mgmt.services.offline_catalog_index import ensure_catalog_index, superseding_kbs


def catalog_index_for_assessment() -> dict:
    try:
        setting = ScanSetting.get_singleton()
        if not setting.offline_catalog_enabled:
            return {}
        return ensure_catalog_index(setting)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "event=offline_catalog_index_unavailable failed_stage=assessment error_type=%s",
            type(exc).__name__,
        )
        return {}


def replacement_kbs_for_requirement(requirement, index: dict) -> tuple[str, ...]:
    detail = _windows_detail(requirement)
    required_kb = str(getattr(detail, "kb_number", "") or "").strip().upper()
    existing = tuple(kb for kb in _stored_replacement_kbs(requirement) if kb != required_kb)
    if detail is None:
        return existing
    update_ids = ensure_update_ids(detail, index, allow_lookup=bool(index.get("updates")))
    catalog_kbs = superseding_kbs(index, update_ids, required_kb=required_kb)
    merged = []
    seen = set()
    for kb in (*existing, *catalog_kbs):
        text = str(kb or "").strip().upper()
        if not text or text == required_kb or text in seen:
            continue
        seen.add(text)
        merged.append(text)
    return tuple(merged)


def ensure_update_ids(detail: WindowsPatchDetail, index: dict, *, allow_lookup: bool = False) -> list[str]:
    current = normalize_update_ids(getattr(detail, "update_ids", None))
    patch = getattr(detail, "patch", None)
    rules = getattr(patch, "applicable_rules", None) or {}
    wsus_id = str(rules.get("wsus_update_id") or "").strip().lower()
    if wsus_id:
        current = normalize_update_ids([*current, wsus_id])
    kb = str(getattr(detail, "kb_number", "") or "").strip().upper()
    if not current:
        catalog_ids = normalize_update_ids((index.get("kb_to_ids") or {}).get(kb) or [])
        if catalog_ids:
            current = catalog_ids
        elif allow_lookup and kb:
            current = lookup_catalog_update_ids(kb)
    if hasattr(detail, "save") and current != normalize_update_ids(getattr(detail, "update_ids", None)):
        detail.update_ids = current
        detail.save(update_fields=["update_ids"])
    return current


def _stored_replacement_kbs(requirement) -> tuple[str, ...]:
    frontier = list(getattr(requirement.patch, "replacement_ids", None) or [])
    seen: set[int] = set()
    found: list[str] = []
    while frontier:
        batch = [patch_id for patch_id in frontier if patch_id not in seen]
        frontier = []
        if not batch:
            break
        seen.update(batch)
        for patch in Patch.objects.filter(id__in=batch).select_related("windows_detail"):
            try:
                kb = str(patch.windows_detail.kb_number or "").strip().upper()
            except ObjectDoesNotExist:
                kb = ""
            if kb:
                found.append(kb)
            frontier.extend(patch.replacement_ids or [])
    return tuple(found)


def _windows_detail(requirement):
    try:
        return requirement.patch.windows_detail
    except (AttributeError, ObjectDoesNotExist):
        return None
