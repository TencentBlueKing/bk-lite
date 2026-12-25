from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

LINK_CONFLICT = "link_conflict"
EVENT_UPSERT = "upsert"
EVENT_LIFECYCLE = "lifecycle"

REQUIRED = ("source_module", "source_id", "event_type", "occurred_at", "raw")


@dataclass
class IngestResult:
    id: str | int | None
    created: bool = False
    updated: bool = False
    ignored: bool = False
    conflict: str | None = None
    claimed: bool = False  # 存量认领
    # 扫描带凭据重复推送：目标已有 cmdb_id+采集时返回；node_mgmt/无凭据路径不使用。
    skipped: bool = False

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def causation_id_for(source_module: str, source_id: str, target: str) -> str:
    return f"{source_module}:{source_id}:{target}"


def build_ingest_payload(
    source_module: str,
    source_id: str,
    raw: dict[str, Any],
    link_ids: dict[str, Any],
    *,
    target: str | None = None,
    event_type: str = EVENT_UPSERT,
) -> dict[str, Any]:
    """未指定目标的节点报文保持省略 causation_id，避免向旧接收方传入空值。"""
    payload = {
        "source_module": source_module,
        "source_id": source_id,
        "event_type": event_type,
        "occurred_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "raw": raw,
        "link_ids": link_ids,
    }
    if target is not None:
        payload["causation_id"] = causation_id_for(source_module, source_id, target)
    return payload


def validate_envelope(data: dict[str, Any]) -> tuple[bool, str | None]:
    if not isinstance(data, dict):
        return False, "envelope must be a dict"
    for key in REQUIRED:
        if key not in data or data[key] in (None, ""):
            return False, f"{key} is required"
    if not isinstance(data.get("raw"), dict):
        return False, "raw must be an object"
    link_ids = data.get("link_ids") or {}
    if not isinstance(link_ids, dict):
        return False, "link_ids must be an object"
    return True, None


def ingest_auth_kwargs(actor_scope: dict[str, Any] | None) -> dict[str, Any]:
    """跨模块 ingest 的授权字段：有 user_info 才带上，供对端与报文组织取交集。"""
    scope = actor_scope or {}
    kwargs: dict[str, Any] = {
        "allowed_org_ids": list(scope.get("allowed_org_ids") or []),
        "operator": str(scope.get("operator") or ""),
    }
    user_info = scope.get("user_info")
    if isinstance(user_info, dict) and user_info:
        kwargs["user_info"] = user_info
    return kwargs


def org_ids_from_values(values: Any) -> list[int]:
    """从实例组织字段抽出整数 ID；空值或非法项跳过，不抛。"""
    if values in (None, ""):
        return []
    if not isinstance(values, (list, tuple, set, frozenset)):
        values = [values]
    ids: list[int] = []
    seen: set[int] = set()
    for item in values:
        try:
            number = int(item)
        except (TypeError, ValueError):
            continue
        if number in seen:
            continue
        seen.add(number)
        ids.append(number)
    return ids


def actor_scope_with_instance_orgs(
    actor_scope: dict[str, Any] | None,
    instance_orgs: Any,
) -> dict[str, Any]:
    """删除通知：操作者范围为空时，用被删对象自身组织作为对端 lifecycle 授权。

    不从对端 payload 反推权限；组织来自本模块已加载的对象快照。
    """
    scope = dict(actor_scope or {})
    if org_ids_from_values(scope.get("allowed_org_ids")):
        return scope
    filled = org_ids_from_values(instance_orgs)
    if filled:
        scope["allowed_org_ids"] = filled
    return scope
