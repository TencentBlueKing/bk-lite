"""MSSQL运维工具模块

这个模块包含了所有MSSQL相关的运维工具函数,按功能分类到不同的子模块中:
- resources: 基础资源查询工具(数据库/表/索引/角色等)
- dynamic: 动态SQL查询工具(安全的动态查询生成和执行)
- diagnostics: 故障诊断工具(慢查询/锁/连接/复制等)
- monitoring: 监控指标采集工具
- utils: 通用辅助函数
"""


from .diagnostics import (
    check_database_health,
    check_replication_lag,
    diagnose_connection_issues,
    diagnose_deadlocks,
    diagnose_lock_conflicts,
    diagnose_slow_queries,
    get_failed_queries,
)
from .dynamic import (
    execute_fallback_readonly_sql,
    execute_safe_select,
    explain_query_plan,
    get_sample_data,
    get_table_schema_details,
    search_tables_by_keyword,
)
from .monitoring import (
    check_agent_jobs,
    check_backup_status,
    check_database_size_growth,
    check_replication_status,
    get_database_metrics,
    get_instance_metrics,
    get_io_stats,
    get_table_metrics,
    get_wait_stats,
)
from .resources import (
    get_current_database_info,
    get_database_config,
    get_table_structure,
    list_mssql_databases,
    list_mssql_indexes,
    list_mssql_logins,
    list_mssql_schemas,
    list_mssql_tables,
)
from .utils import (
    calculate_percentage,
    format_duration,
    format_size,
    parse_mssql_version,
    prepare_context,
)

CONSTRUCTOR_PARAMS = [
    {"name": "mssql_instances", "type": "string", "required": False, "description": "MSSQL多实例JSON配置"},
    {"name": "mssql_default_instance_id", "type": "string", "required": False, "description": "默认MSSQL实例ID"},
]

__all__ = [
    "CONSTRUCTOR_PARAMS",
    "get_current_database_info",
    "list_mssql_databases",
    "list_mssql_tables",
    "list_mssql_indexes",
    "list_mssql_schemas",
    "get_table_structure",
    "list_mssql_logins",
    "get_database_config",
    "get_table_schema_details",
    "search_tables_by_keyword",
    "execute_safe_select",
    "execute_fallback_readonly_sql",
    "explain_query_plan",
    "get_sample_data",
    "diagnose_slow_queries",
    "diagnose_lock_conflicts",
    "diagnose_connection_issues",
    "check_database_health",
    "check_replication_lag",
    "diagnose_deadlocks",
    "get_failed_queries",
    "get_database_metrics",
    "get_table_metrics",
    "get_wait_stats",
    "get_instance_metrics",
    "get_io_stats",
    "check_backup_status",
    "check_agent_jobs",
    "check_replication_status",
    "check_database_size_growth",
    "prepare_context",
    "format_size",
    "format_duration",
    "parse_mssql_version",
    "calculate_percentage",
]
