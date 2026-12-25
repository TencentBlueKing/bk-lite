"""仅在查询联动告警时加载 CMDB。返回授权源实例与按关联顺序去重的对端。"""

from typing import Any

from apps.cmdb.nats.nats import _resolve_nats_cmdb_language as language  # noqa: F401
from apps.cmdb.services.application_system import query_association_edges
from apps.cmdb.services.asset_overview_query import list_model_association_options
from apps.cmdb.services.context_permission import build_permission_map as permissions  # noqa: F401
from apps.cmdb.services.instance import InstanceManage

_RELATION_ALERT_PAGE_SIZE = 5000


def resolve_path(locale: str, source_model_id: str, association_ids: list[str], peer_model_id: str):
    """单跳使用原模型目录保证的端点，多跳逐段验证连接方向。"""
    current = source_model_id
    single = len(association_ids) == 1
    hops = []
    for index, association_id in enumerate(association_ids, start=1):
        options = list_model_association_options(locale, current)
        match = next((item for item in options if str(item.get("model_asst_id") or "") == association_id), None)
        if match is None:
            return None, "模型关联不存在，或没有连接到该模型" if single else f"关联路径第 {index} 跳不存在，或没有连接到上一跳模型"
        src = str(match.get("src_model_id") or "")
        dst = str(match.get("dst_model_id") or "")
        peer = dst if src == current else src
        if not single and (current not in (src, dst) or not peer):
            return None, f"关联路径第 {index} 跳没有连接到上一跳模型"
        hops.append((association_id, peer))
        current = peer
    if current != peer_model_id:
        return None, "模型关联的对端不是指定模型" if single else "关联路径的最终对端不是指定模型"
    return hops, ""


def _list_relation_source_instances(source_model_id, permission_map):
    """翻完 CMDB 实例页再汇总，避免超过单页上限时静默截断。"""
    collected = []
    page = 1
    while True:
        batch, count = InstanceManage.instance_list(
            model_id=source_model_id,
            params=[],
            page=page,
            page_size=_RELATION_ALERT_PAGE_SIZE,
            order="inst_name",
            permission_map=permission_map,
        )
        batch = list(batch or [])
        collected.extend(batch)
        total = int(count or 0)
        if len(batch) < _RELATION_ALERT_PAGE_SIZE or len(collected) >= total:
            break
        page += 1
    return collected


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def peers_by_source_from_edges(
    edges: list[dict[str, Any]] | None,
    source_uuids: list[str],
    source_model_id: str,
    peer_model_id: str,
) -> dict[str, list[str]]:
    """每条源实例保留自己的对端，同一对端可同时属于多个源。"""
    peers_by_source: dict[str, dict[str, None]] = {uuid: {} for uuid in source_uuids}
    for edge in edges or []:
        if not isinstance(edge, dict):
            continue
        src_model = _text(edge.get("src_model_id"))
        dst_model = _text(edge.get("dst_model_id"))
        src_uuid = _text(edge.get("src_inst_uuid"))
        dst_uuid = _text(edge.get("dst_inst_uuid"))
        if src_uuid in peers_by_source and src_model == source_model_id and dst_model == peer_model_id:
            source_uuid, peer_uuid = src_uuid, dst_uuid
        elif dst_uuid in peers_by_source and dst_model == source_model_id and src_model == peer_model_id:
            source_uuid, peer_uuid = dst_uuid, src_uuid
        else:
            continue
        if not source_uuid or not peer_uuid:
            continue
        peers_by_source[source_uuid][peer_uuid] = None
    return {source: list(peers) for source, peers in peers_by_source.items()}


def load_peers(source_model_id: str, permission_map, hops: list[tuple[str, str]]):
    """每走一跳更新源到对端的映射，下一跳只查询已到达的实例。"""
    instances = _list_relation_source_instances(source_model_id, permission_map)
    ids = [str(item.get("inst_uuid") or "").strip() for item in instances if isinstance(item, dict)]
    current_ids = [item for item in ids if item]
    current_model = source_model_id
    peers = None
    for association_id, next_model in hops:
        edges = query_association_edges(association_id, current_ids)
        adjacent = peers_by_source_from_edges(edges, current_ids, current_model, next_model)
        if peers is None:
            peers = adjacent
        else:
            peers = {
                source: list(dict.fromkeys(peer for mid in mids for peer in adjacent.get(mid, ())))
                for source, mids in peers.items()
            }
        current_ids = list(dict.fromkeys(peer for targets in peers.values() for peer in targets))
        current_model = next_model
    return instances, peers or {}
