from typing import Any, Dict, Optional

from langchain_core.runnables import RunnableConfig
from mysql.connector import connect

from apps.opspilot.metis.llm.tools.common.credentials import (
    CredentialItem,
    CredentialValidationError,  # noqa: F401 - 驱动模块公开的异常类型
    NormalizedCredentials,
)
from apps.opspilot.metis.llm.tools.common.db_instances import DatabaseCredentialAdapter, instance_fields, normalize_int

MYSQL_INSTANCE_FIELDS = (
    "id",
    "name",
    "host",
    "port",
    "database",
    "user",
    "password",
    "charset",
    "collation",
    "ssl",
    "ssl_ca",
    "ssl_cert",
    "ssl_key",
)


def _normalize_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def normalize_mysql_instance(instance: Dict[str, Any], fallback_name: str = "MySQL - 1", fallback_id: str = "mysql-1") -> Dict[str, Any]:
    normalized = instance_fields(instance, MYSQL_INSTANCE_FIELDS, fallback_name, fallback_id, 3306)
    normalized["database"] = normalized["database"] or "mysql"
    normalized["charset"] = normalized["charset"] or "utf8mb4"
    normalized["collation"] = normalized["collation"] or "utf8mb4_unicode_ci"
    normalized["ssl"] = _normalize_bool(normalized["ssl"])
    return normalized


def parse_mysql_instances(raw_instances: Any) -> list[Dict[str, Any]]:
    return _mysql_adapter.parse(raw_instances)


def get_mysql_instances_from_configurable(configurable: Dict[str, Any]) -> tuple[list[Dict[str, Any]], str]:
    return _mysql_adapter.configured(configurable)


def resolve_mysql_instance(
    instances: list[Dict[str, Any]],
    default_instance_id: str = "",
    instance_name: Optional[str] = None,
    instance_id: Optional[str] = None,
) -> Dict[str, Any]:
    return _mysql_adapter.resolve(instances, default_instance_id, instance_name, instance_id)


def _build_legacy_mysql_config(configurable: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "host": configurable.get("host", "127.0.0.1"),
        "port": normalize_int(configurable.get("port"), 3306),
        "database": configurable.get("database", "mysql"),
        "user": configurable.get("user", ""),
        "password": configurable.get("password", ""),
    }


def build_mysql_config_from_instance(instance: Dict[str, Any]) -> Dict[str, Any]:
    normalized = normalize_mysql_instance(instance)
    params: Dict[str, Any] = {
        "host": normalized.get("host") or "127.0.0.1",
        "port": normalized.get("port", 3306),
        "database": normalized.get("database") or "mysql",
        "user": normalized.get("user") or "",
        "password": normalized.get("password") or "",
        "charset": normalized.get("charset") or "utf8mb4",
        "collation": normalized.get("collation") or "utf8mb4_unicode_ci",
    }
    if normalized.get("ssl"):
        ssl_config: Dict[str, Any] = {}
        if normalized.get("ssl_ca"):
            ssl_config["ca"] = normalized["ssl_ca"]
        if normalized.get("ssl_cert"):
            ssl_config["cert"] = normalized["ssl_cert"]
        if normalized.get("ssl_key"):
            ssl_config["key"] = normalized["ssl_key"]
        if ssl_config:
            params["ssl_ca"] = ssl_config.get("ca")
            params["ssl_cert"] = ssl_config.get("cert")
            params["ssl_key"] = ssl_config.get("key")
    return params


def _create_mysql_connection(params: Dict[str, Any]):
    conn_params = params.copy()
    conn_params["autocommit"] = True
    conn_params["connect_timeout"] = 10
    conn_params["sql_mode"] = "TRADITIONAL"
    return connect(**{k: v for k, v in conn_params.items() if v is not None and v != ""})


def get_mysql_connection(
    config: Optional[RunnableConfig] = None,
    instance_name: Optional[str] = None,
    instance_id: Optional[str] = None,
):
    params = _mysql_adapter.single_config(config, instance_name, instance_id)
    return _create_mysql_connection(params)


MYSQL_FLAT_FIELDS = ["host", "port", "database", "user", "password"]


class MysqlCredentialAdapter(DatabaseCredentialAdapter):
    key = "mysql"
    label = "MySQL"
    normalize = staticmethod(normalize_mysql_instance)
    flat_fields = MYSQL_FLAT_FIELDS

    def build_from_flat_config(self, configurable: Dict[str, Any]) -> Dict[str, Any]:
        return _build_legacy_mysql_config(configurable)

    def build_from_credential_item(self, item: Dict[str, Any]) -> Dict[str, Any]:
        return build_mysql_config_from_instance(item)


_mysql_adapter = MysqlCredentialAdapter()


def build_mysql_normalized_from_runnable(
    config: Optional[RunnableConfig],
    instance_name: Optional[str] = None,
    instance_id: Optional[str] = None,
) -> NormalizedCredentials:
    return _mysql_adapter.from_runnable(config, instance_name, instance_id)


def get_mysql_connection_from_item(item: CredentialItem):
    """Create a MySQL connection from a CredentialItem (for use in executors)."""
    return _create_mysql_connection(item["config"].copy())


def test_mysql_instance(instance: Dict[str, Any]) -> bool:
    normalized = normalize_mysql_instance(instance)
    if not normalized.get("host"):
        raise ValueError("MySQL host is required")
    params = build_mysql_config_from_instance(normalized)
    conn = _create_mysql_connection(params)
    try:
        conn.ping(reconnect=False)
        return True
    finally:
        conn.close()


def get_mysql_instances_prompt(configurable: Dict[str, Any]) -> str:
    return _mysql_adapter.prompt(configurable)
