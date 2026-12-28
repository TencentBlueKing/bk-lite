"""运营分析 3D 场景读取 CMDB 单跳关系。仅在场景满足安装和权限条件后加载。"""

from apps.cmdb.constants.constants import INSTANCE_ASSOCIATION
from apps.cmdb.graph.drivers.graph_client import GraphClient


def _endpoint(row: dict, side: str) -> tuple[str, str]:
    # 部分历史边缺模型或 UUID，优先边属性，再从对应实体补齐。
    flat = "edge" not in row and ("src_inst_uuid" in row or "dst_inst_uuid" in row)
    edge = row if flat else row.get("edge") or {}
    entity = {} if flat else row.get(side) or {}
    model = edge.get(f"{side}_model_id") or entity.get("model_id")
    uuid = edge.get(f"{side}_inst_uuid") or entity.get("inst_uuid")
    return str(model or ""), str(uuid or "")


def project_association_peers(
    uuids: list[str], association: str, source_model: str, peer_model: str, *, batch_size: int
) -> dict[str, list[str]]:
    """不改写原始 UUID 或批次。只保留指定模型对，按首次出现顺序去重。"""
    if not uuids:
        return {}
    peers: dict[str, dict[str, None]] = {uuid: {} for uuid in uuids}
    with GraphClient() as graph:
        for index in range(0, len(uuids), batch_size):
            batch = uuids[index : index + batch_size]
            for field in ("src_inst_uuid", "dst_inst_uuid"):
                params = [
                    {"field": "model_asst_id", "type": "str=", "value": association},
                    {"field": field, "type": "str[]", "value": batch},
                ]
                for row in graph.query_edge(INSTANCE_ASSOCIATION, params, return_entity=True) or []:
                    src_model, src = _endpoint(row, "src")
                    dst_model, dst = _endpoint(row, "dst")
                    if src_model == source_model and dst_model == peer_model and src in peers and dst:
                        peers[src][dst] = None
                    elif dst_model == source_model and src_model == peer_model and dst in peers and src:
                        peers[dst][src] = None
    return {uuid: list(targets) for uuid, targets in peers.items()}
