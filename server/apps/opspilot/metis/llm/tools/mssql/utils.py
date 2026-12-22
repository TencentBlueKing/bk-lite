"""MSSQL通用工具函数"""

import re
from numbers import Number

import pyodbc
from langchain_core.runnables import RunnableConfig

from apps.core.logger import opspilot_logger as logger
from apps.opspilot.metis.llm.tools.common.db_output import (
    calculate_percentage as calculate_percentage,
    format_duration as format_duration,
    format_size as format_size,
    safe_json_dumps as _dump_json,
)
from apps.opspilot.metis.llm.tools.common.sql_guard import log_db_failure, run_blocking

# 合法的数据库标识符:字母、数字、下划线,长度受限,防止 SQL 注入(如 ']' 逃逸 [] 引用)
_VALID_DATABASE_IDENTIFIER = re.compile(r"^[A-Za-z0-9_]{1,128}$")


def quote_database_identifier(database: str) -> str:
    """
    校验并安全引用数据库标识符,用于 ``USE [<database>]`` 语句。

    数据库名通常来自 LLM,直接插值存在注入风险(如 ``]`` 可逃逸方括号引用)。
    此处对标识符做严格白名单校验,非法时抛出异常而非执行。

    Args:
        database: 数据库名

    Returns:
        str: 已用方括号安全包裹的标识符,如 ``[mydb]``

    Raises:
        ValueError: 数据库名为空或包含非法字符
    """
    if not database or not _VALID_DATABASE_IDENTIFIER.match(database):
        raise ValueError(f"非法的数据库名: {database!r}。仅允许字母、数字和下划线,且长度为1-128。")
    return f"[{database}]"


def _format_kb(value) -> str:
    return format_size(float(value) * 1024)


def _format_mb(value) -> str:
    return format_size(float(value) * 1024 * 1024)


def _format_growth_mb(value) -> str:
    return format_size(abs(float(value)) * 1024 * 1024)


def _format_seconds(value) -> str:
    return format_duration(float(value) * 1000)


def _format_hours(value) -> str:
    return format_duration(float(value) * 60 * 60 * 1000)


def _format_percent(value) -> str:
    return f"{float(value):.2f}%"


# 字段与显示规则、旧版结果中的别名一一对应。growth_mb 和 daily_growth_mb 只显示变化量的绝对值。
_UNIT_FIELDS = {
    "size_bytes": (format_size, None),
    "total_size_bytes": (format_size, None),
    "used_size_bytes": (format_size, None),
    "total_time_ms": (format_duration, "total_time_formatted"),
    "avg_time_ms": (format_duration, "avg_time_formatted"),
    "max_time_ms": (format_duration, "max_time_formatted"),
    "total_cpu_time_ms": (format_duration, None),
    "threshold_ms": (format_duration, None),
    "wait_time_ms": (format_duration, "wait_time_formatted"),
    "duration_ms": (format_duration, "duration_formatted"),
    "usage_percent": (_format_percent, None),
    "size_mb": (_format_mb, "size_formatted"),
    "used_mb": (_format_mb, None),
    "free_mb": (_format_mb, None),
    "log_send_queue_kb": (_format_kb, "log_send_queue_formatted"),
    "redo_queue_kb": (_format_kb, "redo_queue_formatted"),
    "data_size_mb": (_format_mb, "data_size_formatted"),
    "log_size_mb": (_format_mb, "log_size_formatted"),
    "total_size_mb": (_format_mb, None),
    "total_space_kb": (_format_kb, "total_space_formatted"),
    "used_space_kb": (_format_kb, "used_space_formatted"),
    "unused_space_kb": (_format_kb, None),
    "wait_time_s": (_format_seconds, "wait_time_formatted"),
    "max_wait_time_ms": (format_duration, "max_wait_time_formatted"),
    "signal_wait_time_s": (_format_seconds, None),
    "signal_wait_percent": (_format_percent, None),
    "locked_pages_mb": (_format_mb, None),
    "memory_used_mb": (_format_mb, "memory_used_formatted"),
    "virtual_memory_mb": (_format_mb, "virtual_memory_formatted"),
    "committed_memory_mb": (_format_mb, None),
    "memory_utilization_percentage": (_format_percent, None),
    "sql_cpu_percent": (_format_percent, None),
    "system_idle_percent": (_format_percent, None),
    "other_process_cpu_percent": (_format_percent, None),
    "mb_read": (_format_mb, "mb_read_formatted"),
    "mb_written": (_format_mb, "mb_written_formatted"),
    "io_stall_read_ms": (format_duration, None),
    "avg_read_latency_ms": (format_duration, "avg_read_latency_formatted"),
    "io_stall_write_ms": (format_duration, None),
    "avg_write_latency_ms": (format_duration, "avg_write_latency_formatted"),
    "total_io_stall_ms": (format_duration, None),
    "size_on_disk_mb": (_format_mb, "size_on_disk_formatted"),
    "duration_seconds": (_format_seconds, "duration_formatted"),
    "backup_size_mb": (_format_mb, "backup_size_formatted"),
    "compressed_size_mb": (_format_mb, "compressed_size_formatted"),
    "hours_since_full_backup": (_format_hours, None),
    "hours_since_log_backup": (_format_hours, None),
    "max_latency_seconds": (_format_seconds, "max_latency_formatted"),
    "first_size_mb": (_format_mb, None),
    "last_size_mb": (_format_mb, "size_formatted"),
    "growth_mb": (_format_growth_mb, "growth_formatted"),
    "daily_growth_mb": (_format_growth_mb, None),
    "growth_percent": (_format_percent, None),
}


def prepare_context(config: RunnableConfig = None, instance_name: str = None, instance_id: str = None) -> dict:
    """
    准备MSSQL连接上下文

    从config中提取数据库连接参数,支持多实例和旧式单实例配置

    Args:
        config: RunnableConfig对象,包含配置参数

    Returns:
        dict: 数据库连接配置
    """
    if config is None:
        config = {}

    configurable = config.get("configurable", {}) if isinstance(config, dict) else getattr(config, "configurable", {})

    from apps.opspilot.metis.llm.tools.mssql.connection import (
        build_mssql_config_from_instance,
        get_mssql_instances_from_configurable,
        resolve_mssql_instance,
    )

    instances, default_instance_id = get_mssql_instances_from_configurable(configurable)
    if instances:
        instance = resolve_mssql_instance(instances, default_instance_id, instance_name=instance_name, instance_id=instance_id)
        return build_mssql_config_from_instance(instance)

    if instance_name or instance_id:
        raise ValueError("MSSQL instance selection is unavailable for legacy single-instance configuration")

    return {
        "host": configurable.get("host", "localhost"),
        "port": configurable.get("port", 1433),
        "database": configurable.get("database", "master"),
        "user": configurable.get("user", "sa"),
        "password": configurable.get("password", ""),
    }


def get_available_driver() -> str:
    """
    获取可用的MSSQL ODBC驱动名称

    按优先级顺序尝试以下驱动:
    1. ODBC Driver 18 for SQL Server
    2. ODBC Driver 17 for SQL Server
    3. SQL Server (旧版驱动)

    Returns:
        str: 可用的驱动名称

    Raises:
        RuntimeError: 如果没有找到可用的驱动
    """
    # 按优先级排序的驱动列表
    preferred_drivers = [
        "ODBC Driver 18 for SQL Server",
        "ODBC Driver 17 for SQL Server",
        "SQL Server",
    ]

    try:
        available_drivers = pyodbc.drivers()
        for driver in preferred_drivers:
            if driver in available_drivers:
                return driver
    except Exception as e:
        logger.warning(f"获取ODBC驱动列表失败: {e}")

    # 如果无法获取驱动列表,返回默认驱动让pyodbc尝试
    raise RuntimeError("未找到可用的SQL Server ODBC驱动。请安装以下驱动之一: ODBC Driver 18 for SQL Server, ODBC Driver 17 for SQL Server, 或 SQL Server")


def get_db_connection(config: RunnableConfig = None, database: str = None, instance_name: str = None, instance_id: str = None):
    """
    获取数据库连接

    Args:
        config: RunnableConfig对象
        database: 可选的数据库名,如果提供则覆盖config中的database
        instance_name: 可选的实例名称,用于多实例场景
        instance_id: 可选的实例ID,用于多实例场景

    Returns:
        pyodbc.Connection: 数据库连接对象
    """
    db_config = prepare_context(config, instance_name=instance_name, instance_id=instance_id)

    # 如果提供了database参数,则覆盖配置中的database
    if database:
        if instance_name or instance_id:
            quote_database_identifier(database)
        db_config["database"] = database

    try:
        driver = get_available_driver()
        conn_str = (
            f"DRIVER={{{driver}}};"
            f"SERVER={db_config['host']},{db_config['port']};"
            f"DATABASE={db_config['database']};"
            f"UID={db_config['user']};"
            f"PWD={db_config['password']};"
            # 连接层声明只读意图,作为只读事务强制的一部分 (F066)
            f"ApplicationIntent=ReadOnly"
        )

        # 对于Driver 18,可能需要额外的TrustServerCertificate设置
        if "18" in driver:
            conn_str += ";TrustServerCertificate=yes"

        conn = pyodbc.connect(conn_str, timeout=10)
        return conn
    except pyodbc.Error as e:
        # 不记录连接参数/异常详情,避免泄露 host/账号/口令信息 (F077)
        log_db_failure("MSSQL数据库连接失败", e)
        raise


def execute_readonly_query(
    query: str,
    params: tuple = None,
    config: RunnableConfig = None,
    database: str = None,
    instance_name: str = None,
    instance_id: str = None,
):
    """
    安全执行只读查询

    Args:
        query: SQL查询语句
        params: 查询参数(用于参数化查询),使用?作为占位符
        config: RunnableConfig对象
        database: 可选的数据库名,如果提供则连接到指定数据库

    Returns:
        list: 查询结果列表
    """

    def _run():
        conn = None
        cursor = None

        try:
            conn = get_db_connection(config, database=database, instance_name=instance_name, instance_id=instance_id)

            # 只读事务强制 (F066):与 PostgreSQL 的 ``SET TRANSACTION READ ONLY`` 对齐。
            # T-SQL 无直接的 "READ ONLY 事务" 语法,这里采用两层措施:
            #   1) 连接层声明读取意图 ``ApplicationIntent=ReadOnly`` (见 get_db_connection)
            #   2) 关闭 autocommit,显式开启事务,查询后仅 rollback (绝不 commit),
            #      确保即便误含写操作也不会被持久化。
            # 真正的写入拦截仍应由数据库侧只读账号保证 (见 sql_guard 模块说明)。
            try:
                conn.autocommit = False
            except pyodbc.Error:
                logger.warning("MSSQL关闭autocommit失败,继续依赖只读账号防护")
            cursor = conn.cursor()

            # 执行查询
            if params:
                cursor.execute(query, params)
            else:
                cursor.execute(query)

            # 获取列名
            columns = [column[0] for column in cursor.description]

            # 获取结果并转换为字典列表
            return [dict(zip(columns, row)) for row in cursor.fetchall()]

        except pyodbc.Error as e:
            # 不记录原始错误详情(可能含连接信息);由上层统一脱敏处理
            log_db_failure("MSSQL查询执行失败", e)
            raise
        finally:
            if cursor:
                cursor.close()
            if conn:
                # 只读语义:回滚而非提交,确保只读事务中不持久化任何变更
                try:
                    conn.rollback()
                except pyodbc.Error:
                    pass
                conn.close()

    # 阻塞 IO 在异步上下文中卸载到线程,避免阻塞事件循环 (F038)
    return run_blocking(_run)


def parse_mssql_version(config: RunnableConfig = None) -> dict:
    """
    解析MSSQL版本信息

    Args:
        config: RunnableConfig对象

    Returns:
        dict: 版本信息
    """
    try:
        result = execute_readonly_query("SELECT @@VERSION as version, SERVERPROPERTY('ProductVersion') as product_version", config=config)
        version_string = result[0]["version"]
        product_version = result[0]["product_version"]

        # 解析主版本号
        major_version = int(product_version.split(".")[0]) if product_version else 0

        return {"full_version": version_string, "version_number": product_version, "major_version": major_version}
    except Exception as e:
        logger.error(f"解析版本失败: {e}")
        return {"full_version": "unknown", "version_number": "unknown", "major_version": 0}


def _is_numeric_value(value) -> bool:
    return isinstance(value, Number) and not isinstance(value, bool)


def enrich_unit_fields(data):
    """递归为带单位语义的数字字段补充人类可读展示值。"""
    if isinstance(data, list):
        return [enrich_unit_fields(item) for item in data]

    if isinstance(data, dict):
        enriched = {}
        for key, value in data.items():
            enriched_value = enrich_unit_fields(value)
            enriched[key] = enriched_value

            if key.endswith("_formatted"):
                alias_key = f"{key[:-10]}_display"
                if alias_key not in data:
                    enriched[alias_key] = enriched_value
                continue

            if key.endswith("_display") or not _is_numeric_value(value):
                continue

            rule = _UNIT_FIELDS.get(key.lower())
            if rule is None:
                continue
            formatter, alias_key = rule
            display_value = formatter(value)
            display_key = f"{key}_display"
            if display_key not in data:
                enriched[display_key] = display_value
            if alias_key and alias_key not in data:
                enriched[alias_key] = display_value

        return enriched

    return data


def safe_json_dumps(data: dict) -> str:
    return _dump_json(enrich_unit_fields(data))
