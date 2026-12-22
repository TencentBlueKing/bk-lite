"""PostgreSQL 多实例凭据管理 - 对齐 mysql/connection.py 模式"""

from typing import Any, Dict, Optional

import psycopg2
from langchain_core.runnables import RunnableConfig
from psycopg2.extras import RealDictCursor

from apps.opspilot.metis.llm.tools.common.credentials import (
    CredentialItem,
    CredentialValidationError,  # noqa: F401 - 驱动模块公开的异常类型
    NormalizedCredentials,
)
from apps.opspilot.metis.llm.tools.common.db_instances import DatabaseCredentialAdapter, instance_fields, normalize_int

POSTGRES_INSTANCE_FIELDS = (
    "id",
    "name",
    "host",
    "port",
    "database",
    "user",
    "password",
)


def normalize_postgres_instance(
    instance: Dict[str, Any],
    fallback_name: str = "PostgreSQL - 1",
    fallback_id: str = "postgres-1",
) -> Dict[str, Any]:
    normalized = instance_fields(instance, POSTGRES_INSTANCE_FIELDS, fallback_name, fallback_id, 5432)
    normalized["database"] = normalized["database"] or "postgres"
    return normalized


def parse_postgres_instances(raw_instances: Any) -> list[Dict[str, Any]]:
    return _postgres_adapter.parse(raw_instances)


def get_postgres_instances_from_configurable(
    configurable: Dict[str, Any],
) -> tuple[list[Dict[str, Any]], str]:
    return _postgres_adapter.configured(configurable)


def resolve_postgres_instance(
    instances: list[Dict[str, Any]],
    default_instance_id: str = "",
    instance_name: Optional[str] = None,
    instance_id: Optional[str] = None,
) -> Dict[str, Any]:
    return _postgres_adapter.resolve(instances, default_instance_id, instance_name, instance_id)


def _build_legacy_postgres_config(configurable: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "host": configurable.get("host", "localhost"),
        "port": normalize_int(configurable.get("port"), 5432),
        "database": configurable.get("database", "postgres"),
        "user": configurable.get("user", "postgres"),
        "password": configurable.get("password", ""),
    }


def build_postgres_config_from_item(item: CredentialItem) -> Dict[str, Any]:
    """从 CredentialItem 构建 psycopg2 连接参数字典。"""
    cfg = item["config"]
    return {
        "host": cfg.get("host") or "localhost",
        "port": cfg.get("port", 5432),
        "database": cfg.get("database") or "postgres",
        "user": cfg.get("user") or "postgres",
        "password": cfg.get("password") or "",
    }


POSTGRES_FLAT_FIELDS = ["host", "port", "database", "user", "password"]


class PostgresCredentialAdapter(DatabaseCredentialAdapter):
    key = "postgres"
    label = "PostgreSQL"
    normalize = staticmethod(normalize_postgres_instance)
    flat_fields = POSTGRES_FLAT_FIELDS

    def build_from_flat_config(self, configurable: Dict[str, Any]) -> Dict[str, Any]:
        return _build_legacy_postgres_config(configurable)

    def build_from_credential_item(self, item: Dict[str, Any]) -> Dict[str, Any]:
        normalized = normalize_postgres_instance(item)
        return {
            "host": normalized.get("host") or "localhost",
            "port": normalized.get("port", 5432),
            "database": normalized.get("database") or "postgres",
            "user": normalized.get("user") or "postgres",
            "password": normalized.get("password") or "",
        }


_postgres_adapter = PostgresCredentialAdapter()


def build_postgres_normalized_from_runnable(
    config: Optional[RunnableConfig],
    instance_name: Optional[str] = None,
    instance_id: Optional[str] = None,
) -> NormalizedCredentials:
    return _postgres_adapter.from_runnable(config, instance_name, instance_id)


def get_postgres_connection_from_item(item: CredentialItem):
    """Create a psycopg2 connection from a CredentialItem (uses RealDictCursor)."""
    cfg = build_postgres_config_from_item(item)
    return psycopg2.connect(
        host=cfg["host"],
        port=cfg["port"],
        database=cfg["database"],
        user=cfg["user"],
        password=cfg["password"],
        cursor_factory=RealDictCursor,
        connect_timeout=10,
    )


def get_postgres_instances_prompt(configurable: Dict[str, Any]) -> str:
    return _postgres_adapter.prompt(configurable)


def test_postgres_instance(instance: Dict[str, Any]) -> bool:
    """测试 PostgreSQL 实例连接是否可达，连接失败时抛出异常。"""
    normalized = normalize_postgres_instance(instance)
    if not normalized.get("host"):
        raise ValueError("PostgreSQL host is required")
    conn = psycopg2.connect(
        host=normalized["host"],
        port=normalized["port"],
        database=normalized["database"],
        user=normalized["user"],
        password=normalized["password"],
        connect_timeout=10,
    )
    try:
        conn.cursor().execute("SELECT 1")
        return True
    finally:
        conn.close()
