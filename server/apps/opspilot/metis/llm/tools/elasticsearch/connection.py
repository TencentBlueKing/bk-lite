"""Elasticsearch 多实例凭据管理 - 对齐 mysql/connection.py 模式"""

from typing import Any, Dict, Optional

from elasticsearch import Elasticsearch
from langchain_core.runnables import RunnableConfig

from apps.opspilot.metis.llm.tools.common.credentials import CredentialItem, CredentialValidationError, NormalizedCredentials
from apps.opspilot.metis.llm.tools.common.instances import InstanceCredentialAdapter, normalize_text

ES_INSTANCE_FIELDS = ("id", "name", "url", "username", "password", "api_key", "verify_certs", "ca_certs", "client_cert", "client_key")


def _normalize_bool(value: Any, default: bool = True) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.lower() not in ("false", "0", "no", "off")
    return default


def normalize_es_instance(
    instance: Dict[str, Any],
    fallback_name: str = "Elasticsearch - 1",
    fallback_id: str = "es-1",
) -> Dict[str, Any]:
    normalized = {key: instance.get(key) for key in ES_INSTANCE_FIELDS}
    normalized["id"] = normalize_text(normalized.get("id")) or fallback_id
    normalized["name"] = normalize_text(normalized.get("name")) or fallback_name
    normalized["url"] = normalize_text(normalized.get("url")) or "http://127.0.0.1:9200"
    normalized["username"] = normalize_text(normalized.get("username"))
    normalized["password"] = normalize_text(normalized.get("password"))
    normalized["api_key"] = normalize_text(normalized.get("api_key"))
    normalized["verify_certs"] = _normalize_bool(normalized.get("verify_certs"), True)
    normalized["ca_certs"] = normalize_text(normalized.get("ca_certs"))
    normalized["client_cert"] = normalize_text(normalized.get("client_cert"))
    normalized["client_key"] = normalize_text(normalized.get("client_key"))
    return normalized


def parse_es_instances(raw_instances: Any) -> list:
    return _es_adapter.parse(raw_instances)


def get_es_instances_from_configurable(configurable: Dict[str, Any]) -> tuple:
    return _es_adapter.configured(configurable)


def resolve_es_instance(
    instances: list,
    default_instance_id: str = "",
    instance_name: Optional[str] = None,
    instance_id: Optional[str] = None,
) -> Dict[str, Any]:
    return _es_adapter.resolve(instances, default_instance_id, instance_name, instance_id)


def _build_legacy_es_config(configurable: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "url": configurable.get("url") or "http://127.0.0.1:9200",
        "username": configurable.get("username", ""),
        "password": configurable.get("password", ""),
        "api_key": configurable.get("api_key", ""),
        "verify_certs": _normalize_bool(configurable.get("verify_certs"), True),
        "ca_certs": configurable.get("ca_certs", ""),
        "client_cert": configurable.get("client_cert", ""),
        "client_key": configurable.get("client_key", ""),
    }


def _build_es_client_kwargs(cfg: Dict[str, Any]) -> Dict[str, Any]:
    kwargs: Dict[str, Any] = {
        "hosts": [cfg["url"]],
        "verify_certs": cfg.get("verify_certs", True),
    }
    if cfg.get("api_key"):
        kwargs["api_key"] = cfg["api_key"]
    elif cfg.get("username") or cfg.get("password"):
        kwargs["http_auth"] = (cfg.get("username", ""), cfg.get("password", ""))
    if cfg.get("ca_certs"):
        kwargs["ca_certs"] = cfg["ca_certs"]
    if cfg.get("client_cert"):
        kwargs["client_cert"] = cfg["client_cert"]
    if cfg.get("client_key"):
        kwargs["client_key"] = cfg["client_key"]
    return kwargs


ES_FLAT_FIELDS = ["url", "username", "password", "api_key", "verify_certs", "ca_certs", "client_cert", "client_key"]


class ESCredentialAdapter(InstanceCredentialAdapter):
    key = "es"
    label = "Elasticsearch"
    normalize = staticmethod(normalize_es_instance)
    flat_fields = ES_FLAT_FIELDS

    def build_from_flat_config(self, configurable: Dict[str, Any]) -> Dict[str, Any]:
        return _build_legacy_es_config(configurable)

    def build_from_credential_item(self, item: Dict[str, Any]) -> Dict[str, Any]:
        normalized = normalize_es_instance(item)
        return {
            "url": normalized.get("url") or "http://127.0.0.1:9200",
            "username": normalized.get("username", ""),
            "password": normalized.get("password", ""),
            "api_key": normalized.get("api_key", ""),
            "verify_certs": normalized.get("verify_certs", True),
            "ca_certs": normalized.get("ca_certs", ""),
            "client_cert": normalized.get("client_cert", ""),
            "client_key": normalized.get("client_key", ""),
        }

    def validate(self, config: Dict[str, Any]) -> None:
        if not config.get("url"):
            raise CredentialValidationError("Elasticsearch URL is required")


_es_adapter = ESCredentialAdapter()


def build_es_normalized_from_runnable(
    config: Optional[RunnableConfig], instance_name: Optional[str] = None, instance_id: Optional[str] = None
) -> NormalizedCredentials:
    return _es_adapter.from_runnable(config, instance_name, instance_id)


def get_es_client_from_item(item: CredentialItem) -> Elasticsearch:
    """Create an Elasticsearch client from a CredentialItem."""
    return Elasticsearch(**_build_es_client_kwargs(item["config"]))


def get_es_instances_prompt(configurable: Dict[str, Any]) -> str:
    return _es_adapter.prompt(configurable)


def test_es_instance(instance: Dict[str, Any]) -> bool:
    """测试 Elasticsearch 实例连接是否可达，失败时抛出异常。"""
    normalized = normalize_es_instance(instance)
    if not normalized.get("url"):
        raise ValueError("Elasticsearch URL is required")
    client = Elasticsearch(**_build_es_client_kwargs(normalized))
    try:
        if not client.ping():
            raise ConnectionError("Elasticsearch ping returned False")
        return True
    finally:
        client.close()


# ── Legacy compatibility ──────────────────────────────────────────────────────


def build_es_config_from_runnable(
    config: Optional[RunnableConfig], instance_name: Optional[str] = None, instance_id: Optional[str] = None
) -> Dict[str, Any]:
    return _build_es_client_kwargs(_es_adapter.single_config(config, instance_name, instance_id))


def get_es_client(config: Optional[RunnableConfig] = None, instance_name: Optional[str] = None, instance_id: Optional[str] = None) -> Elasticsearch:
    """Return a client for exactly one selected/default instance."""
    return Elasticsearch(**build_es_config_from_runnable(config, instance_name=instance_name, instance_id=instance_id))
