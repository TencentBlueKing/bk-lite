# -- coding: utf-8 --
"""内置模型/分类标识符拼写纠正的存量图数据迁移。

历史种子 model_config.xlsx 存在拼写错误：
- classification_id: harware -> hardware
- model_id: physcial_server -> physical_server
- model_id: qcloud_plusar_cluster -> qcloud_pulsar_cluster

本模块提供幂等的图数据重命名：更新 model/instance 节点归属、分类节点、
subordinate 关联边的 classification_model_asst_id，以及 model_association
边的 src_model_id/dst_model_id/model_asst_id。重复执行结果一致。
"""

import os

from falkordb import FalkorDB

from apps.core.logger import cmdb_logger as logger

CLASSIFICATION_RENAMES = {"harware": "hardware"}
MODEL_RENAMES = {
    "physcial_server": "physical_server",
    "qcloud_plusar_cluster": "qcloud_pulsar_cluster",
}


def _graph():
    return FalkorDB(
        host=os.getenv("FALKORDB_HOST", "127.0.0.1"),
        port=int(os.getenv("FALKORDB_PORT", "6379")),
        password=os.getenv("FALKORDB_REQUIREPASS", "") or None,
    ).select_graph(os.getenv("FALKORDB_DATABASE", "cmdb_graph"))


def _scalar(graph, cypher: str, params: dict | None = None) -> int:
    result = graph.query(cypher, params or {}).result_set
    return int(result[0][0]) if result and result[0] else 0


def _plan_counts(graph) -> dict:
    counts = {"classifications": {}, "models": {}}
    for old, new in CLASSIFICATION_RENAMES.items():
        counts["classifications"][f"{old}->{new}"] = {
            "classification_nodes": _scalar(graph, "MATCH (c:classification) WHERE c.classification_id=$v RETURN count(c)", {"v": old}),
            "models": _scalar(graph, "MATCH (m:model) WHERE m.classification_id=$v RETURN count(m)", {"v": old}),
        }
    for old, new in MODEL_RENAMES.items():
        counts["models"][f"{old}->{new}"] = {
            "model_nodes": _scalar(graph, "MATCH (m:model) WHERE m.model_id=$v RETURN count(m)", {"v": old}),
            "instances": _scalar(graph, "MATCH (n:instance) WHERE n.model_id=$v RETURN count(n)", {"v": old}),
            "assoc_edges": _scalar(
                graph,
                "MATCH ()-[e:model_association]->() WHERE e.src_model_id=$v OR e.dst_model_id=$v RETURN count(e)",
                {"v": old},
            ),
            "subordinate_edges": _scalar(
                graph,
                "MATCH (:classification)-[e:subordinate_model]->(:model) WHERE tostring(e.classification_model_asst_id) CONTAINS $v RETURN count(e)",
                {"v": old},
            ),
        }
    return counts


def _apply_classification(graph, old: str, new: str) -> None:
    graph.query("MATCH (c:classification) WHERE c.classification_id=$old SET c.classification_id=$new", {"old": old, "new": new})
    graph.query("MATCH (m:model) WHERE m.classification_id=$old SET m.classification_id=$new", {"old": old, "new": new})
    # 重算该分类下所有 subordinate 边的 asst id
    graph.query(
        "MATCH (c:classification)-[e:subordinate_model]->(m:model) "
        "WHERE c.classification_id=$new "
        "SET e.classification_model_asst_id = $new + '_subordinate_model_' + m.model_id",
        {"new": new},
    )


def _apply_model(graph, old: str, new: str) -> None:
    graph.query("MATCH (m:model) WHERE m.model_id=$old SET m.model_id=$new", {"old": old, "new": new})
    graph.query("MATCH (n:instance) WHERE n.model_id=$old SET n.model_id=$new", {"old": old, "new": new})
    graph.query(
        "MATCH ()-[e:model_association]->() WHERE e.src_model_id=$old SET e.src_model_id=$new",
        {"old": old, "new": new},
    )
    graph.query(
        "MATCH ()-[e:model_association]->() WHERE e.dst_model_id=$old SET e.dst_model_id=$new",
        {"old": old, "new": new},
    )
    # 重算涉及该模型的关联边 model_asst_id = src_asst_dst
    graph.query(
        "MATCH ()-[e:model_association]->() WHERE e.src_model_id=$new OR e.dst_model_id=$new "
        "SET e.model_asst_id = e.src_model_id + '_' + e.asst_id + '_' + e.dst_model_id",
        {"new": new},
    )
    # 重算该模型 subordinate 边 asst id
    graph.query(
        "MATCH (c:classification)-[e:subordinate_model]->(m:model) WHERE m.model_id=$new "
        "SET e.classification_model_asst_id = c.classification_id + '_subordinate_model_' + $new",
        {"new": new},
    )


def rename_builtin_identifiers(apply: bool = False) -> dict:
    """执行（或仅评估）内置标识符拼写纠正。apply=False 时只返回影响面计数。"""
    graph = _graph()
    counts = _plan_counts(graph)
    logger.info("[cmdb-rename-identifiers] apply=%s counts=%s", apply, counts)
    if not apply:
        return {"applied": False, "counts": counts}

    for old, new in CLASSIFICATION_RENAMES.items():
        _apply_classification(graph, old, new)
    for old, new in MODEL_RENAMES.items():
        _apply_model(graph, old, new)

    logger.info("[cmdb-rename-identifiers] 完成标识符迁移")
    return {"applied": True, "counts": counts}
