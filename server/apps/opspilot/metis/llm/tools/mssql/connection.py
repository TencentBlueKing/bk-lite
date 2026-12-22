from typing import Any, Dict, Optional

import pyodbc
from langchain_core.runnables import RunnableConfig

from apps.opspilot.metis.llm.tools.common.credentials import (
    CredentialItem,
    CredentialValidationError,  # noqa: F401 - 驱动模块公开的异常类型
    NormalizedCredentials,
)
from apps.opspilot.metis.llm.tools.common.db_instances import DatabaseCredentialAdapter, instance_fields, normalize_int
from apps.opspilot.metis.llm.tools.mssql.utils import get_available_driver

if not hasattr(pyodbc, "connect"):
    def _missing_pyodbc_connect(*args, **kwargs):
        raise RuntimeError("pyodbc.connect is unavailable")

    pyodbc.connect = _missing_pyodbc_connect

MSSQL_INSTANCE_FIELDS = (
    "id",
    "name",
    "host",
    "port",
    "database",
    "user",
    "password",
)


def normalize_mssql_instance(instance: Dict[str, Any], fallback_name: str = "MSSQL - 1", fallback_id: str = "mssql-1") -> Dict[str, Any]:
    normalized = instance_fields(instance, MSSQL_INSTANCE_FIELDS, fallback_name, fallback_id, 1433)
    normalized["database"] = normalized["database"] or "master"
    return normalized


def parse_mssql_instances(raw_instances: Any) -> list[Dict[str, Any]]:
    return _mssql_adapter.parse(raw_instances)


def get_mssql_instances_from_configurable(configurable: Dict[str, Any]) -> tuple[list[Dict[str, Any]], str]:
    return _mssql_adapter.configured(configurable)


def resolve_mssql_instance(
    instances: list[Dict[str, Any]],
    default_instance_id: str = "",
    instance_name: Optional[str] = None,
    instance_id: Optional[str] = None,
) -> Dict[str, Any]:
    return _mssql_adapter.resolve(instances, default_instance_id, instance_name, instance_id)


def _build_legacy_mssql_config(configurable: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "host": configurable.get("host", "localhost"),
        "port": normalize_int(configurable.get("port"), 1433),
        "database": configurable.get("database", "master"),
        "user": configurable.get("user", "sa"),
        "password": configurable.get("password", ""),
    }


def build_mssql_config_from_instance(instance: Dict[str, Any]) -> Dict[str, Any]:
    normalized = normalize_mssql_instance(instance)
    return {
        "host": normalized.get("host") or "localhost",
        "port": normalized.get("port", 1433),
        "database": normalized.get("database") or "master",
        "user": normalized.get("user") or "sa",
        "password": normalized.get("password") or "",
    }


def _create_mssql_connection(params: Dict[str, Any]):
    driver = get_available_driver()
    conn_str = (
        f"DRIVER={{{driver}}};"
        f"SERVER={params['host']},{params['port']};"
        f"DATABASE={params['database']};"
        f"UID={params['user']};"
        f"PWD={params['password']}"
    )
    if "18" in driver:
        conn_str += ";TrustServerCertificate=yes"
    return pyodbc.connect(conn_str, timeout=10)


def get_mssql_connection(
    config: Optional[RunnableConfig] = None,
    instance_name: Optional[str] = None,
    instance_id: Optional[str] = None,
):
    params = _mssql_adapter.single_config(config, instance_name, instance_id)
    return _create_mssql_connection(params)


MSSQL_FLAT_FIELDS = ["host", "port", "database", "user", "password"]


class MssqlCredentialAdapter(DatabaseCredentialAdapter):
    key = "mssql"
    label = "MSSQL"
    normalize = staticmethod(normalize_mssql_instance)
    flat_fields = MSSQL_FLAT_FIELDS

    def build_from_flat_config(self, configurable: Dict[str, Any]) -> Dict[str, Any]:
        return _build_legacy_mssql_config(configurable)

    def build_from_credential_item(self, item: Dict[str, Any]) -> Dict[str, Any]:
        return build_mssql_config_from_instance(item)


_mssql_adapter = MssqlCredentialAdapter()


def build_mssql_normalized_from_runnable(
    config: Optional[RunnableConfig],
    instance_name: Optional[str] = None,
    instance_id: Optional[str] = None,
) -> NormalizedCredentials:
    return _mssql_adapter.from_runnable(config, instance_name, instance_id)


def get_mssql_connection_from_item(item: CredentialItem):
    return _create_mssql_connection(item["config"].copy())


def test_mssql_instance(instance: Dict[str, Any]) -> bool:
    normalized = normalize_mssql_instance(instance)
    if not normalized.get("host"):
        raise ValueError("MSSQL host is required")
    params = build_mssql_config_from_instance(normalized)
    conn = _create_mssql_connection(params)
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT 1")
        cursor.close()
        return True
    finally:
        conn.close()


def get_mssql_instances_prompt(configurable: Dict[str, Any]) -> str:
    return _mssql_adapter.prompt(configurable)
