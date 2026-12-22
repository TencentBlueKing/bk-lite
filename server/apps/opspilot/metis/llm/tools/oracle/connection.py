from typing import Any, Dict, Optional

import oracledb
from langchain_core.runnables import RunnableConfig

from apps.opspilot.metis.llm.tools.common.credentials import (
    CredentialItem,
    CredentialValidationError,  # noqa: F401 - 驱动模块公开的异常类型
    NormalizedCredentials,
)
from apps.opspilot.metis.llm.tools.common.db_instances import DatabaseCredentialAdapter, instance_fields, normalize_int

if not hasattr(oracledb, "makedsn"):
    def _compat_oracle_makedsn(host, port, service_name=None, sid=None, **_kwargs):
        if service_name:
            return f"{host}:{port}/{service_name}"
        if sid:
            return f"{host}:{port}:{sid}"
        return f"{host}:{port}"

    oracledb.makedsn = _compat_oracle_makedsn

if not hasattr(oracledb, "connect"):
    def _missing_oracle_connect(*_args, **_kwargs):
        raise RuntimeError("oracledb.connect is unavailable in the installed Oracle driver")

    oracledb.connect = _missing_oracle_connect

ORACLE_INSTANCE_FIELDS = (
    "id",
    "name",
    "host",
    "port",
    "service_name",
    "user",
    "password",
    "nls_lang",
)


def _normalize_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def normalize_oracle_instance(instance: Dict[str, Any], fallback_name: str = "Oracle - 1", fallback_id: str = "oracle-1") -> Dict[str, Any]:
    normalized = instance_fields(instance, ORACLE_INSTANCE_FIELDS, fallback_name, fallback_id, 1521)
    normalized["service_name"] = normalized["service_name"] or "ORCL"
    return normalized


def parse_oracle_instances(raw_instances: Any) -> list[Dict[str, Any]]:
    return _oracle_adapter.parse(raw_instances)


def get_oracle_instances_from_configurable(configurable: Dict[str, Any]) -> tuple[list[Dict[str, Any]], str]:
    return _oracle_adapter.configured(configurable)


def resolve_oracle_instance(
    instances: list[Dict[str, Any]],
    default_instance_id: str = "",
    instance_name: Optional[str] = None,
    instance_id: Optional[str] = None,
) -> Dict[str, Any]:
    return _oracle_adapter.resolve(instances, default_instance_id, instance_name, instance_id)


def _build_legacy_oracle_config(configurable: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "host": configurable.get("host", "127.0.0.1"),
        "port": normalize_int(configurable.get("port"), 1521),
        "service_name": configurable.get("service_name", "ORCL"),
        "user": configurable.get("user", ""),
        "password": configurable.get("password", ""),
    }


def build_oracle_config_from_instance(instance: Dict[str, Any]) -> Dict[str, Any]:
    normalized = normalize_oracle_instance(instance)
    params: Dict[str, Any] = {
        "host": normalized.get("host") or "127.0.0.1",
        "port": normalized.get("port", 1521),
        "service_name": normalized.get("service_name") or "ORCL",
        "user": normalized.get("user") or "",
        "password": normalized.get("password") or "",
        "nls_lang": normalized.get("nls_lang") or "",
    }
    return params


def _create_oracle_connection(params: Dict[str, Any]):
    host = params.get("host", "127.0.0.1")
    port = params.get("port", 1521)
    service_name = params.get("service_name", "ORCL")
    user = params.get("user", "")
    password = params.get("password", "")

    dsn = oracledb.makedsn(host, port, service_name=service_name)
    conn = oracledb.connect(user=user, password=password, dsn=dsn)
    return conn


def get_oracle_connection(
    config: Optional[RunnableConfig] = None,
    instance_name: Optional[str] = None,
    instance_id: Optional[str] = None,
):
    params = _oracle_adapter.single_config(config, instance_name, instance_id)
    return _create_oracle_connection(params)


ORACLE_FLAT_FIELDS = ["host", "port", "service_name", "user", "password"]


class OracleCredentialAdapter(DatabaseCredentialAdapter):
    key = "oracle"
    label = "Oracle"
    normalize = staticmethod(normalize_oracle_instance)
    flat_fields = ORACLE_FLAT_FIELDS

    def build_from_flat_config(self, configurable: Dict[str, Any]) -> Dict[str, Any]:
        return _build_legacy_oracle_config(configurable)

    def build_from_credential_item(self, item: Dict[str, Any]) -> Dict[str, Any]:
        return build_oracle_config_from_instance(item)


_oracle_adapter = OracleCredentialAdapter()


def build_oracle_normalized_from_runnable(
    config: Optional[RunnableConfig],
    instance_name: Optional[str] = None,
    instance_id: Optional[str] = None,
) -> NormalizedCredentials:
    return _oracle_adapter.from_runnable(config, instance_name, instance_id)


def get_oracle_connection_from_item(item: CredentialItem):
    """Create an Oracle connection from a CredentialItem (for use in executors)."""
    return _create_oracle_connection(item["config"].copy())


def test_oracle_instance(instance: Dict[str, Any]) -> bool:
    normalized = normalize_oracle_instance(instance)
    if not normalized.get("host"):
        raise ValueError("Oracle host is required")
    params = build_oracle_config_from_instance(normalized)
    conn = _create_oracle_connection(params)
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT 1 FROM DUAL")
        cursor.close()
        return True
    finally:
        conn.close()


def get_oracle_instances_prompt(configurable: Dict[str, Any]) -> str:
    return _oracle_adapter.prompt(configurable)
