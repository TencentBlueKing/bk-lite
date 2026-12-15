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

from django.apps import apps
from django.db import transaction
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


_SQL_MODEL_ID_COLUMNS = ("model_id", "cmdb_model_id")


def _sql_targets():
    """cmdb 下所有带 model_id/cmdb_model_id 字段的 ORM 模型（如 cmdb_field_group）。"""
    targets = []
    for model in apps.get_app_config("cmdb").get_models():
        field_names = {field.name for field in model._meta.concrete_fields}
        columns = [name for name in _SQL_MODEL_ID_COLUMNS if name in field_names]
        if columns:
            targets.append((model, columns))
    return targets


def _sql_plan_counts() -> dict:
    counts = {}
    old_ids = list(MODEL_RENAMES.keys())
    for model, columns in _sql_targets():
        for column in columns:
            n = model.objects.filter(**{f"{column}__in": old_ids}).count()
            if n:
                counts[f"{model._meta.db_table}.{column}"] = n
    return counts


def _apply_sql() -> None:
    with transaction.atomic():
        for model, columns in _sql_targets():
            for column in columns:
                for old, new in MODEL_RENAMES.items():
                    model.objects.filter(**{column: old}).update(**{column: new})


def _repair_state_qs():
    from apps.cmdb.models.repair_state import CmdbRepairState

    return CmdbRepairState


def _repair_state_count() -> int:
    model = _repair_state_qs()
    qs = model.objects.none()
    for old in MODEL_RENAMES:
        qs = qs | model.objects.filter(stage__contains=old)
    return qs.count()


def _apply_repair_state() -> None:
    model = _repair_state_qs()
    with transaction.atomic():
        for old, new in MODEL_RENAMES.items():
            for row in model.objects.filter(stage__contains=old):
                new_stage = row.stage.replace(old, new)
                if model.objects.filter(stage=new_stage).exclude(pk=row.pk).exists():
                    row.delete()
                    continue
                row.stage = new_stage
                row.save(update_fields=["stage"])


def rename_builtin_identifiers(apply: bool = False) -> dict:
    """执行（或仅评估）内置标识符拼写纠正。apply=False 时只返回影响面计数。"""
    graph = _graph()
    counts = _plan_counts(graph)
    counts["sql"] = _sql_plan_counts()
    counts["repair_state"] = _repair_state_count()
    logger.info("[cmdb-rename-identifiers] apply=%s counts=%s", apply, counts)
    if not apply:
        return {"applied": False, "counts": counts}

    for old, new in CLASSIFICATION_RENAMES.items():
        _apply_classification(graph, old, new)
    for old, new in MODEL_RENAMES.items():
        _apply_model(graph, old, new)
    _apply_sql()
    _apply_repair_state()

    logger.info("[cmdb-rename-identifiers] 完成标识符迁移")
    return {"applied": True, "counts": counts}
