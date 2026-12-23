"""MSSQL运维工具模块

这个模块包含了所有MSSQL相关的运维工具函数,按功能分类到不同的子模块中:
- resources: 基础资源查询工具(数据库/表/索引/角色等)
- dynamic: 动态SQL查询工具(安全的动态查询生成和执行)
- diagnostics: 故障诊断工具(慢查询/锁/连接/复制等)
- monitoring: 监控指标采集工具
- utils: 通用辅助函数
"""

from apps.opspilot.metis.llm.tools.common.tool_exports import export_tools as _export_tools
from apps.opspilot.metis.llm.tools.mssql import diagnostics, dynamic, monitoring, resources, utils

CONSTRUCTOR_PARAMS = [
    {"name": "mssql_instances", "type": "string", "required": False, "description": "MSSQL多实例JSON配置"},
    {"name": "mssql_default_instance_id", "type": "string", "required": False, "description": "默认MSSQL实例ID"},
]

__all__ = _export_tools(
    globals(),
    # 基础资源查询工具 (P0)
    resources.get_current_database_info,
    resources.list_mssql_databases,
    resources.list_mssql_tables,
    resources.list_mssql_indexes,
    resources.list_mssql_schemas,
    resources.get_table_structure,
    resources.list_mssql_logins,
    resources.get_database_config,
    # 动态SQL查询工具 (P0) - 安全的动态查询生成和执行
    dynamic.get_table_schema_details,
    dynamic.search_tables_by_keyword,
    dynamic.execute_safe_select,
    dynamic.execute_fallback_readonly_sql,
    dynamic.explain_query_plan,
    dynamic.get_sample_data,
    # 故障诊断工具 (P0)
    diagnostics.diagnose_slow_queries,
    diagnostics.diagnose_lock_conflicts,
    diagnostics.diagnose_connection_issues,
    diagnostics.check_database_health,
    diagnostics.check_replication_lag,
    diagnostics.diagnose_deadlocks,
    diagnostics.get_failed_queries,
    # 监控指标采集工具 (P1)
    monitoring.get_database_metrics,
    monitoring.get_table_metrics,
    monitoring.get_wait_stats,
    monitoring.get_instance_metrics,
    monitoring.get_io_stats,
    monitoring.check_backup_status,
    monitoring.check_agent_jobs,
    monitoring.check_replication_status,
    monitoring.check_database_size_growth,
    # 通用工具函数
    utils.prepare_context,
    utils.format_size,
    utils.format_duration,
    utils.parse_mssql_version,
    utils.calculate_percentage,
)
