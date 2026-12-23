"""Elasticsearch 运维工具模块

这个模块提供 Elasticsearch 相关的内置工具集，包含集群健康、索引、文档、搜索、mapping 等能力。
"""

from apps.opspilot.metis.llm.tools.common.tool_exports import export_tools as _export_tools
from apps.opspilot.metis.llm.tools.elasticsearch import aliases, cat, cluster, documents, indices, ingest, mappings, search, snapshots

CONSTRUCTOR_PARAMS = [
    {"name": "es_instances", "type": "string", "required": False, "description": "Elasticsearch多实例JSON配置"},
    {"name": "es_default_instance_id", "type": "string", "required": False, "description": "默认Elasticsearch实例ID"},
]

__all__ = _export_tools(
    globals(),
    cluster.es_ping,
    cluster.es_info,
    cluster.es_cluster_health,
    cluster.es_cluster_stats,
    cluster.es_nodes_info,
    cluster.es_nodes_stats,
    aliases.es_get_alias,
    aliases.es_alias_exists,
    aliases.es_update_aliases,
    cat.es_cat_indices,
    cat.es_cat_shards,
    cat.es_cat_nodes,
    cat.es_cat_aliases,
    cat.es_cat_allocation,
    cat.es_cat_recovery,
    indices.es_list_indices,
    indices.es_get_index,
    indices.es_index_exists,
    indices.es_create_index,
    indices.es_delete_index,
    indices.es_open_index,
    indices.es_close_index,
    indices.es_refresh_index,
    indices.es_forcemerge_index,
    indices.es_index_stats,
    search.es_search,
    search.es_count,
    documents.es_get_document,
    documents.es_index_document,
    documents.es_update_document,
    documents.es_delete_document,
    documents.es_multi_get,
    documents.es_bulk,
    mappings.es_get_mapping,
    mappings.es_get_settings,
    mappings.es_put_mapping,
    mappings.es_put_settings,
    mappings.es_field_caps,
    ingest.es_get_pipeline,
    ingest.es_put_pipeline,
    ingest.es_delete_pipeline,
    ingest.es_simulate_pipeline,
    snapshots.es_get_snapshot_repositories,
    snapshots.es_create_snapshot_repository,
    snapshots.es_get_snapshots,
    snapshots.es_create_snapshot,
    snapshots.es_restore_snapshot,
    search.es_validate_query,
    search.es_multi_search,
    search.es_explain,
    search.es_search_template,
    search.es_knn_search,
)
