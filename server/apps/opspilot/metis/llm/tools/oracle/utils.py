"""Oracle通用工具函数"""

import json

import oracledb
from langchain_core.runnables import RunnableConfig

from apps.opspilot.metis.llm.tools.common.client_tool import database_tools
from apps.opspilot.metis.llm.tools.common.credentials import execute_with_connection
from apps.opspilot.metis.llm.tools.common.db_output import calculate_percentage as calculate_percentage
from apps.opspilot.metis.llm.tools.common.db_output import format_duration as format_duration
from apps.opspilot.metis.llm.tools.common.db_output import format_size as format_size
from apps.opspilot.metis.llm.tools.common.sql_guard import log_db_failure, run_blocking
from apps.opspilot.metis.llm.tools.common.sql_guard import validate_sql_safety as _shared_validate_sql_safety
from apps.opspilot.metis.llm.tools.oracle.connection import build_oracle_normalized_from_runnable, get_oracle_connection_from_item

if not hasattr(oracledb, "Error"):
    oracledb.Error = getattr(getattr(oracledb, "exceptions", None), "Error", Exception)


def _run_oracle(config, instance_name, instance_id, operation):
    normalized = build_oracle_normalized_from_runnable(config, instance_name, instance_id)
    return safe_json_dumps(execute_with_connection(normalized, get_oracle_connection_from_item, operation, oracledb.Error))


oracle_tool = database_tools(_run_oracle)


def prepare_context(config: RunnableConfig = None) -> dict:
    """
    准备Oracle连接上下文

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
        "port": configurable.get("port", 1521),
        "database": configurable.get("database", ""),
        "user": configurable.get("user", ""),
        "password": configurable.get("password", ""),
    }

    return db_config


def execute_readonly_query(conn, query: str, params: tuple = None) -> list:
    """
    安全执行只读查询

    Args:
        conn: Oracle连接对象(调用方管理生命周期)
        query: SQL查询语句
        params: 查询参数(用于参数化查询),使用:name或位置参数作为占位符

    Returns:
        list: 查询结果(字典列表)
    """

    def _run():
        cursor = None
        try:
            cursor = conn.cursor()
            cursor.execute("SET TRANSACTION READ ONLY")
            if params:
                cursor.execute(query, params)
            else:
                cursor.execute(query)

            columns = [col[0] for col in cursor.description]
            return [dict(zip(columns, row)) for row in cursor.fetchall()]
        except oracledb.Error as e:
            # 不记录原始错误详情(可能含连接信息);由上层统一脱敏处理
            log_db_failure("Oracle查询执行失败", e)
            raise
        finally:
            if cursor:
                cursor.close()

    # 阻塞 IO 在异步上下文中卸载到线程,避免阻塞事件循环 (F038)
    return run_blocking(_run)


def validate_sql_safety(sql: str) -> tuple[bool, str]:
    """Oracle SQL 安全校验,委托共享护栏 (黑名单 + 单条只读语句白名单)。"""
    return _shared_validate_sql_safety(sql, "oracle")


def safe_json_dumps(data) -> str:
    """
    安全的JSON序列化,处理特殊类型(包括Oracle LOB类型)

    Args:
        data: 要序列化的数据

    Returns:
        str: JSON字符串
    """

    def default_handler(obj):
        if hasattr(obj, "isoformat"):
            return obj.isoformat()
        if isinstance(obj, oracledb.LOB):
            return obj.read()
        return str(obj)

    return json.dumps(data, default=default_handler, ensure_ascii=False, indent=2)
