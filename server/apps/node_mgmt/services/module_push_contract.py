"""保留已交付的 CMDB 和监控版本使用的旧导入路径。新调用直接使用 core 的消息契约。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from apps.core.module_push_contract import (
    EVENT_LIFECYCLE,
    EVENT_UPSERT,
    LINK_CONFLICT,
    REQUIRED,
    IngestResult,
    actor_scope_with_instance_orgs,
    ingest_auth_kwargs,
    org_ids_from_values,
    validate_envelope,
)

__all__ = (
    "EVENT_LIFECYCLE", "EVENT_UPSERT", "LINK_CONFLICT", "REQUIRED", "IngestEnvelope", "IngestResult",
    "PushTargetStatus", "actor_scope_with_instance_orgs", "ingest_auth_kwargs", "org_ids_from_values", "validate_envelope",
)


@dataclass
class IngestEnvelope:
    source_module: str
    source_id: str
    event_type: str
    occurred_at: str
    raw: dict[str, Any]
    link_ids: dict[str, Any] = field(default_factory=dict)
    causation_id: str | None = None


@dataclass
class PushTargetStatus:
    state: str
    error: str | None = None
    attempts: int = 0
