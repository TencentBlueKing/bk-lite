"""启动种子的内容哈希和一次性修复阶段。

哈希写在 CmdbRepairState.fingerprint。命令成功返回之后才记完成。
没有记录、哈希不同或阶段未完成时，下次启动会再执行。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from apps.cmdb.constants.constants import INIT_MODEL_GROUP, MODEL
from apps.cmdb.models.repair_state import CmdbRepairState
from apps.cmdb.services.oid_catalog import SYSTEMOID_METADATA_PATH, SYSTEMOID_PATH
from apps.cmdb.services.port_fingerprint import BUILTIN_PORT_FINGERPRINTS
from apps.cmdb.services.process_fingerprint import BUILTIN_PROCESS_FINGERPRINTS
from apps.core.logger import cmdb_logger as logger
from apps.core.logger import safe_exception_info

SEED_MODEL = "seed:model_config"
SEED_OID = "seed:oid"
SEED_PORT = "seed:port_fingerprint"
SEED_PROCESS = "seed:process_fingerprint"
STAGE_FIELD_GROUPS = "field_groups_backfill"
STAGE_FIELD_CONSTRAINTS = "field_constraints"
STAGE_MODEL_ORGANIZATION = "model_organization"
STAGE_COLLECT_TASK_TEAM = "collect_task_team"
DISPLAY_MODEL_PREFIX = "display_backfill:"

_MODEL_CONFIG = Path(__file__).resolve().parents[1] / "support-files" / "model_config.xlsx"


def _sha256_text(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def model_config_fingerprint() -> str:
    return hashlib.sha256(_MODEL_CONFIG.read_bytes()).hexdigest()


def oid_fingerprint() -> str:
    digest = hashlib.sha256()
    digest.update(SYSTEMOID_PATH.read_bytes())
    digest.update(b"\0")
    digest.update(SYSTEMOID_METADATA_PATH.read_bytes())
    return digest.hexdigest()


def port_catalog_fingerprint() -> str:
    payload = json.dumps(list(BUILTIN_PORT_FINGERPRINTS), ensure_ascii=False, separators=(",", ":"))
    return _sha256_text(payload)


def process_catalog_fingerprint() -> str:
    payload = json.dumps(list(BUILTIN_PROCESS_FINGERPRINTS), ensure_ascii=False, separators=(",", ":"))
    return _sha256_text(payload)


def seed_is_current(stage: str, fingerprint: str) -> bool:
    row = CmdbRepairState.objects.filter(stage=stage).only("completed", "fingerprint").first()
    return bool(row and row.completed and row.fingerprint == fingerprint)


def mark_seed(stage: str, fingerprint: str) -> None:
    CmdbRepairState.objects.update_or_create(
        stage=stage,
        defaults={"completed": True, "fingerprint": fingerprint, "cursor": "", "outcome": ""},
    )


def stage_completed(stage: str) -> bool:
    row = CmdbRepairState.objects.filter(stage=stage).only("completed").first()
    return bool(row and row.completed)


def mark_stage_complete(stage: str) -> None:
    CmdbRepairState.objects.update_or_create(
        stage=stage,
        defaults={"completed": True, "cursor": "", "outcome": "", "fingerprint": ""},
    )


def startup_step_succeeded(result) -> bool:
    """None 和 0 算成功。False 和正整数算失败。命令不能返回 True，否则 Django 会把它写进 stdout。"""
    if result is False:
        return False
    if isinstance(result, int):
        return result == 0
    return True


def defer_display_model_backfill(model_id: str) -> None:
    """只打开这个模型的展示回填。不改全局完成标记。"""
    stage = f"{DISPLAY_MODEL_PREFIX}{model_id}"
    row, created = CmdbRepairState.objects.get_or_create(
        stage=stage,
        defaults={"completed": False, "cursor": "", "outcome": "", "fingerprint": "1"},
    )
    if created:
        return
    try:
        generation = int(row.fingerprint or "0")
    except ValueError:
        generation = 0
    row.completed = False
    row.cursor = ""
    row.outcome = ""
    row.fingerprint = str(generation + 1)
    row.save(update_fields=["completed", "cursor", "outcome", "fingerprint", "updated_at"])


def repair_model_organization() -> bool:
    """给缺组织或组织仍是单个整数的模型补默认组织。失败时返回 False，不抛出。"""
    try:
        from apps.cmdb.graph.drivers.graph_client import GraphClient
        from apps.cmdb.utils.base import get_default_group_id

        with GraphClient() as graph:
            models, _count = graph.query_entity(MODEL, [])
            missing_ids = []
            for model in models:
                if INIT_MODEL_GROUP not in model or not model[INIT_MODEL_GROUP]:
                    missing_ids.append(model["_id"])
                elif isinstance(model[INIT_MODEL_GROUP], int):
                    missing_ids.append(model["_id"])
            if missing_ids:
                graph.batch_update_node_properties(
                    label=MODEL,
                    node_ids=missing_ids,
                    properties={INIT_MODEL_GROUP: get_default_group_id()},
                )
        return True
    except Exception as exc:
        logger.warning(
            "event=model_organization_repair_failed failed_stage=repair error_type=%s",
            type(exc).__name__,
            exc_info=safe_exception_info(exc),
        )
        return False
