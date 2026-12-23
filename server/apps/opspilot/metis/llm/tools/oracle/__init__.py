"""Oracle运维工具模块

这个模块包含了所有Oracle相关的运维工具函数,按功能分类到不同的子模块中:
- resources: 基础资源查询工具(数据库/表空间/表/索引/用户等)
- dynamic_queries: 动态SQL查询工具(安全的动态查询生成和执行)
- diagnostics: 故障诊断工具(慢查询/锁/连接/Data Guard等)
- monitoring: 监控指标采集工具
- optimization: 优化建议工具(表空间/索引/碎片/配置)
- utils: 通用辅助函数
- connection: 多实例连接管理
"""

from apps.opspilot.metis.llm.tools.common.tool_exports import export_tools as _export_tools
from apps.opspilot.metis.llm.tools.oracle import diagnostics, dynamic_queries, monitoring, optimization, resources, utils

CONSTRUCTOR_PARAMS = [
    {"name": "oracle_instances", "type": "string", "required": False, "description": "Oracle多实例JSON配置"},
    {"name": "oracle_default_instance_id", "type": "string", "required": False, "description": "默认Oracle实例ID"},
]

__all__ = _export_tools(
    globals(),
    # 基础资源查询工具
    resources.get_current_database_info,
    resources.list_oracle_tablespaces,
    resources.list_oracle_tables,
    resources.list_oracle_indexes,
    resources.get_table_structure,
    resources.list_oracle_users,
    resources.get_database_config,
    # 动态SQL查询工具
    dynamic_queries.search_tables_by_keyword,
    dynamic_queries.execute_safe_select,
    dynamic_queries.explain_query_plan,
    # 故障诊断工具
    diagnostics.diagnose_slow_queries,
    diagnostics.diagnose_lock_conflicts,
    diagnostics.diagnose_connection_issues,
    diagnostics.check_database_health,
    diagnostics.check_dataguard_status,
    # 监控指标采集工具
    monitoring.get_database_metrics,
    monitoring.get_table_metrics,
    monitoring.get_sga_pga_stats,
    monitoring.get_io_stats,
    monitoring.check_redo_log_status,
    monitoring.get_processlist,
    # 优化建议工具
    optimization.check_tablespace_usage,
    optimization.check_unused_indexes,
    optimization.check_table_fragmentation,
    optimization.check_configuration_tuning,
    # 通用工具函数
    utils.prepare_context,
    utils.format_size,
    utils.format_duration,
    utils.safe_json_dumps,
    utils.calculate_percentage,
)
