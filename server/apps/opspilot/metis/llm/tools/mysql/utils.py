"""MySQL通用工具函数"""

from langchain_core.runnables import RunnableConfig
from mysql.connector import Error

from apps.core.logger import opspilot_logger as logger
from apps.opspilot.metis.llm.tools.common.client_tool import database_tools
from apps.opspilot.metis.llm.tools.common.credentials import execute_with_connection
from apps.opspilot.metis.llm.tools.common.db_output import calculate_percentage as calculate_percentage
from apps.opspilot.metis.llm.tools.common.db_output import format_duration as format_duration
from apps.opspilot.metis.llm.tools.common.db_output import format_size as format_size
from apps.opspilot.metis.llm.tools.common.db_output import safe_json_dumps as safe_json_dumps
from apps.opspilot.metis.llm.tools.common.sql_guard import log_db_failure, run_blocking
from apps.opspilot.metis.llm.tools.common.sql_guard import validate_sql_safety as _shared_validate_sql_safety
from apps.opspilot.metis.llm.tools.mysql.connection import build_mysql_normalized_from_runnable, get_mysql_connection_from_item


def execute_mysql_tool(normalized, connect, operation):
    return safe_json_dumps(execute_with_connection(normalized, connect, operation, Error))


def _run_mysql(config, instance_name, instance_id, operation):
    normalized = build_mysql_normalized_from_runnable(config, instance_name, instance_id)
    return execute_mysql_tool(normalized, get_mysql_connection_from_item, operation)


mysql_tool = database_tools(_run_mysql)


def prepare_context(config: RunnableConfig = None) -> dict:
    """
    准备MySQL连接上下文

    从config中提取数据库连接参数,返回连接配置字典

    Args:
        config: RunnableConfig对象,包含配置参数

    Returns:
        dict: 数据库连接配置
    """
    if config is None:
        config = {}

    configurable = config.get("configurable", {}) if isinstance(config, dict) else getattr(config, "configurable", {})

    db_config = {
        "host": configurable.get("host", "localhost"),
        "port": configurable.get("port", 3306),
        "database": configurable.get("database", ""),
        "user": configurable.get("user", "root"),
        "password": configurable.get("password", ""),
    }

    return db_config


def execute_readonly_query(conn, query: str, params: tuple = None) -> list:
    """
    安全执行只读查询

    Args:
        conn: MySQL连接对象(调用方管理生命周期)
        query: SQL查询语句
        params: 查询参数(用于参数化查询),使用%s作为占位符

    Returns:
        list: 查询结果(字典列表)
    """

    def _run():
        cursor = None
        try:
            cursor = conn.cursor()
            cursor.execute("SET SESSION TRANSACTION READ ONLY")
            if params:
                cursor.execute(query, params)
            else:
                cursor.execute(query)

            columns = [col[0] for col in cursor.description]
            return [dict(zip(columns, row)) for row in cursor.fetchall()]
        except Error as e:
            # 不记录原始错误详情(可能含连接信息);由上层统一脱敏处理
            log_db_failure("MySQL查询执行失败", e)
            raise
        finally:
            if cursor:
                cursor.close()

    # 阻塞 IO 在异步上下文中卸载到线程,避免阻塞事件循环 (F038)
    return run_blocking(_run)


def validate_sql_safety(sql: str) -> tuple[bool, str]:
    """MySQL SQL 安全校验,委托共享护栏 (黑名单 + 单条只读语句白名单)。"""
    return _shared_validate_sql_safety(sql, "mysql")


def parse_mysql_version(conn) -> dict:
    """
    解析MySQL版本信息

    Args:
        conn: MySQL连接对象

    Returns:
        dict: 版本信息,包含 full_version 和 major_version
    """
    try:
        result = execute_readonly_query(conn, "SELECT VERSION() as version")
        version_string = result[0]["version"]
        major_version = int(version_string.split(".")[0]) if version_string else 0
        return {"full_version": version_string, "major_version": major_version}
    except Exception as e:
        logger.error(f"解析版本失败: {e}")
        return {"full_version": "unknown", "major_version": 0}
