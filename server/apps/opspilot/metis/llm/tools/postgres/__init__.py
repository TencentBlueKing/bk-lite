"""PostgreSQL运维工具模块

这个模块包含了所有PostgreSQL相关的运维工具函数,按功能分类到不同的子模块中:
- resources: 基础资源查询工具(数据库/表/索引/角色等)
- dynamic: 动态SQL查询工具(安全的动态查询生成和执行)
- query: 高级查询分析工具(统计/膨胀/IO等)
- diagnostics: 故障诊断工具(慢查询/锁/连接/复制等)
- analysis: 配置分析工具(缓存/连接池/统计信息等)
- optimization: 性能优化建议工具(索引/配置/VACUUM等)
- tracing: 慢查询追踪和会话分析工具
- monitoring: 监控指标采集工具
- connection: 多实例连接管理
- utils: 通用辅助函数
"""

from apps.opspilot.metis.llm.tools.common.tool_exports import export_tools as _export_tools
from apps.opspilot.metis.llm.tools.postgres import analysis, diagnostics, dynamic, monitoring, optimization, query, resources, tracing, utils

CONSTRUCTOR_PARAMS = [
    {
        "name": "postgres_instances",
        "type": "string",
        "required": False,
        "description": "PostgreSQL多实例JSON配置",
    },
    {
        "name": "postgres_default_instance_id",
        "type": "string",
        "required": False,
        "description": "默认PostgreSQL实例ID",
    },
]

__all__ = _export_tools(
    globals(),
    # 基础资源查询工具 (P0)
    resources.get_current_database_info,  # 新增:获取当前数据库信息
    resources.list_postgres_databases,
    resources.list_postgres_tables,
    resources.list_postgres_indexes,
    resources.list_postgres_schemas,
    resources.get_table_structure,
    resources.list_postgres_extensions,
    resources.list_postgres_roles,
    resources.get_database_config,
    # 动态SQL查询工具 (P0) - 安全的动态查询生成和执行
    dynamic.get_table_schema_details,  # 获取表的详细结构信息
    dynamic.search_tables_by_keyword,  # 根据关键字搜索表和列
    dynamic.execute_safe_select,  # 执行安全的SELECT查询
    dynamic.explain_query_plan,  # 获取查询执行计划
    dynamic.get_sample_data,  # 获取表的示例数据
    # 高级查询分析工具 (P1)
    query.query_table_stats,
    query.query_index_usage,
    query.query_bloat_analysis,
    query.query_table_io_stats,
    query.search_objects,
    # 故障诊断工具 (P0)
    diagnostics.diagnose_slow_queries,
    diagnostics.diagnose_lock_conflicts,
    diagnostics.diagnose_connection_issues,
    diagnostics.check_database_health,
    diagnostics.check_replication_lag,
    diagnostics.diagnose_autovacuum_issues,
    diagnostics.get_failed_transactions,
    # 配置分析工具 (P1)
    analysis.analyze_cache_hit_ratio,
    analysis.analyze_connection_pool_usage,
    analysis.analyze_table_statistics,
    analysis.analyze_checkpoint_activity,
    analysis.analyze_transaction_patterns,
    # 性能优化建议工具 (P1)
    optimization.check_unused_indexes,
    optimization.recommend_vacuum_strategy,
    optimization.recommend_index_optimization,
    optimization.check_configuration_tuning,
    # 慢查询追踪和会话分析工具 (P0)
    tracing.get_top_queries,
    tracing.trace_lock_chain,
    tracing.get_active_sessions,
    tracing.analyze_query_pattern,
    # 监控指标采集工具 (P1)
    monitoring.get_database_metrics,
    monitoring.get_table_metrics,
    monitoring.get_replication_metrics,
    monitoring.get_bgwriter_stats,
    monitoring.get_wal_metrics,
    # 通用工具函数
    utils.prepare_context,
    utils.format_size,
    utils.format_duration,
    utils.parse_pg_version,
    utils.calculate_percentage,
)
