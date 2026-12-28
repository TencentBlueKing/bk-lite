"""PostgreSQL通用工具函数"""

import psycopg2
from langchain_core.runnables import RunnableConfig
from psycopg2.extras import RealDictCursor

from apps.core.logger import opspilot_logger as logger
from apps.opspilot.metis.llm.tools.common.db_output import (
    calculate_percentage as calculate_percentage,
    format_duration as format_duration,
    format_size as format_size,
    safe_json_dumps as safe_json_dumps,
)
from apps.opspilot.metis.llm.tools.common.sql_guard import log_db_failure, run_blocking


def prepare_context(config: RunnableConfig = None) -> dict:
    """
    准备PostgreSQL连接上下文

    从config中提取数据库连接参数,返回连接配置字典

    Args:
        config: RunnableConfig对象,包含配置参数

    Returns:
        dict: 数据库连接配置
    """
    if config is None:
        config = {}

    # 从config的configurable中提取参数
    configurable = config.get("configurable", {}) if isinstance(config, dict) else getattr(config, "configurable", {})

    db_config = {
        "host": configurable.get("host", "localhost"),
        "port": configurable.get("port", 5432),
        "database": configurable.get("database", "postgres"),
        "user": configurable.get("user", "postgres"),
        "password": configurable.get("password", ""),
    }

    return db_config


def get_db_connection(config: RunnableConfig = None, database: str = None, instance_name: str = None, instance_id: str = None):
    """
    获取数据库连接。优先使用多实例配置（postgres_instances），
    无多实例配置时回退到平铺字段（host/port/database/user/password）。

    Args:
        config: RunnableConfig对象
        database: 可选的数据库名,如果提供则覆盖config中的database

    Returns:
        psycopg2.connection: 数据库连接对象
    """
    configurable = config.get("configurable", {}) if isinstance(config, dict) else (getattr(config, "configurable", {}) if config else {})

    # 多实例路径
    if configurable.get("postgres_instances"):
        from apps.opspilot.metis.llm.tools.postgres.connection import (
            build_postgres_normalized_from_runnable,
            get_postgres_connection_from_item,
            get_postgres_instances_from_configurable,
            resolve_postgres_instance,
        )

        instances, default_id = get_postgres_instances_from_configurable(configurable)
        instance = resolve_postgres_instance(instances, default_id, instance_name=instance_name, instance_id=instance_id)
        normalized = build_postgres_normalized_from_runnable(config, instance_id=instance["id"])
        item = normalized["items"][0]
        if database:
            item = {**item, "config": {**item["config"], "database": database}}
        return get_postgres_connection_from_item(item)

    if instance_name or instance_id:
        raise ValueError("PostgreSQL instance selection is unavailable for legacy single-instance configuration")

    # 平铺字段（legacy）回退路径
    db_config = prepare_context(config)
    if database:
        db_config["database"] = database

    try:
        conn = psycopg2.connect(
            host=db_config["host"],
            port=db_config["port"],
            database=db_config["database"],
            user=db_config["user"],
            password=db_config["password"],
            cursor_factory=RealDictCursor,
            connect_timeout=10,
        )
        return conn
    except psycopg2.Error as e:
        # 不记录连接参数/异常详情,避免泄露 host/账号信息 (F077)
        log_db_failure("PostgreSQL数据库连接失败", e)
        raise


def _execute_readonly_query_blocking(
    query: str,
    params: tuple = None,
    config: RunnableConfig = None,
    database: str = None,
    instance_name: str = None,
    instance_id: str = None,
):
    """阻塞实现:建立连接、开启只读事务、执行查询并返回结果。"""
    conn = None
    cursor = None

    try:
        conn = get_db_connection(config, database=database, instance_name=instance_name, instance_id=instance_id)
        cursor = conn.cursor()

        # 开启只读事务
        cursor.execute("BEGIN TRANSACTION READ ONLY")

        # 执行查询
        if params:
            cursor.execute(query, params)
        else:
            cursor.execute(query)

        # 获取结果
        results = cursor.fetchall()

        # 提交事务
        conn.commit()

        # 转换为列表字典
        return [dict(row) for row in results]

    except psycopg2.Error as e:
        # 不在此处拼接错误详情(可能含连接信息);由调用方统一脱敏处理
        log_db_failure("PostgreSQL查询执行失败", e)
        if conn:
            conn.rollback()
        raise
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()


def execute_readonly_query(
    query: str,
    params: tuple = None,
    config: RunnableConfig = None,
    database: str = None,
    instance_name: str = None,
    instance_id: str = None,
):
    """
    安全执行只读查询。阻塞 IO 在异步上下文中自动卸载到线程,避免阻塞事件循环 (F038)。

    Args:
        query: SQL查询语句
        params: 查询参数(用于参数化查询)
        config: RunnableConfig对象
        database: 可选的数据库名,如果提供则连接到指定数据库

    Returns:
        list: 查询结果列表
    """
    return run_blocking(
        _execute_readonly_query_blocking,
        query,
        params=params,
        config=config,
        database=database,
        instance_name=instance_name,
        instance_id=instance_id,
    )


def parse_pg_version(config: RunnableConfig = None) -> dict:
    """
    解析PostgreSQL版本信息

    Args:
        config: RunnableConfig对象

    Returns:
        dict: 版本信息
    """
    try:
        result = execute_readonly_query("SELECT version() as version", config=config)
        version_string = result[0]["version"]

        # 解析版本号
        # 例如: "PostgreSQL 14.5 on x86_64-pc-linux-gnu..."
        parts = version_string.split()
        version_number = parts[1] if len(parts) > 1 else "unknown"
        major_version = int(version_number.split(".")[0]) if "." in version_number else 0

        return {"full_version": version_string, "version_number": version_number, "major_version": major_version}
    except Exception as e:
        logger.error(f"解析版本失败: {e}")
        return {"full_version": "unknown", "version_number": "unknown", "major_version": 0}
