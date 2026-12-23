"""MySQL运维工具模块

这个模块包含了所有MySQL相关的运维工具函数,按功能分类到不同的子模块中:
- resources: 基础资源查询工具(数据库/表/索引/用户等)
- dynamic: 动态SQL查询工具(安全的动态查询生成和执行)
- diagnostics: 故障诊断工具(慢查询/锁/连接/复制等)
- monitoring: 监控指标采集工具
- optimization: 优化建议工具(索引/碎片/配置)
- analysis: 性能分析工具(缓冲池/查询模式/表统计)
- utils: 通用辅助函数
- connection: 多实例连接管理
"""

from apps.opspilot.metis.llm.tools.common.tool_exports import export_tools as _export_tools
from apps.opspilot.metis.llm.tools.mysql import analysis, diagnostics, dynamic, monitoring, optimization, resources, utils

CONSTRUCTOR_PARAMS = [
    {"name": "mysql_instances", "type": "string", "required": False, "description": "MySQL多实例JSON配置"},
    {"name": "mysql_default_instance_id", "type": "string", "required": False, "description": "默认MySQL实例ID"},
]

__all__ = _export_tools(
    globals(),
    # 基础资源查询工具
    resources.get_current_database_info,
    resources.list_mysql_databases,
    resources.list_mysql_tables,
    resources.list_mysql_indexes,
    resources.list_mysql_schemas,
    resources.get_table_structure,
    resources.list_mysql_users,
    resources.get_database_config,
    # 动态SQL查询工具
    dynamic.get_table_schema_details,
    dynamic.search_tables_by_keyword,
    dynamic.execute_safe_select,
    dynamic.explain_query_plan,
    dynamic.get_sample_data,
    # 故障诊断工具
    diagnostics.diagnose_slow_queries,
    diagnostics.diagnose_lock_conflicts,
    diagnostics.diagnose_connection_issues,
    diagnostics.check_database_health,
    diagnostics.check_replication_lag,
    diagnostics.diagnose_deadlocks,
    diagnostics.get_failed_queries,
    # 监控指标采集工具
    monitoring.get_database_metrics,
    monitoring.get_table_metrics,
    monitoring.get_innodb_stats,
    monitoring.get_io_stats,
    monitoring.check_binary_log_status,
    monitoring.check_replication_status,
    monitoring.get_processlist,
    monitoring.check_database_size_growth,
    # 优化建议工具
    optimization.check_unused_indexes,
    optimization.recommend_index_optimization,
    optimization.check_table_fragmentation,
    optimization.check_configuration_tuning,
    # 性能分析工具
    analysis.analyze_buffer_pool_usage,
    analysis.analyze_query_patterns,
    analysis.analyze_table_statistics,
    # 通用工具函数
    utils.prepare_context,
    utils.format_size,
    utils.format_duration,
    utils.parse_mysql_version,
    utils.safe_json_dumps,
    utils.calculate_percentage,
)
