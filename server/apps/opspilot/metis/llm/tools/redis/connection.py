from typing import Any, Dict, Optional
from urllib.parse import urlparse

import redis
from langchain_core.runnables import RunnableConfig
from redis import Redis
from redis.cluster import RedisCluster

from apps.opspilot.metis.llm.tools.common.credentials import CredentialItem, CredentialValidationError, NormalizedCredentials
from apps.opspilot.metis.llm.tools.common.instances import InstanceCredentialAdapter, normalize_text

REDIS_INSTANCE_FIELDS = (
    "id",
    "name",
    "url",
    "username",
    "password",
    "ssl",
    "ssl_ca_path",
    "ssl_keyfile",
    "ssl_certfile",
    "ssl_cert_reqs",
    "ssl_ca_certs",
    "cluster_mode",
)


def _normalize_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def parse_redis_url(url: str) -> Dict[str, Any]:
    parsed = urlparse(url)
    db = 0
    if parsed.path and parsed.path != "/":
        try:
            db = int(parsed.path.strip("/"))
        except ValueError:
            db = 0
    return {
        "host": parsed.hostname or "127.0.0.1",
        "port": parsed.port or 6379,
        "db": db,
        "username": parsed.username,
        "password": parsed.password,
        "ssl": parsed.scheme == "rediss",
    }


def normalize_redis_instance(instance: Dict[str, Any], fallback_name: str = "Redis - 1", fallback_id: str = "redis-1") -> Dict[str, Any]:
    normalized = {key: instance.get(key) for key in REDIS_INSTANCE_FIELDS}
    normalized["id"] = normalize_text(normalized.get("id")) or fallback_id
    normalized["name"] = normalize_text(normalized.get("name")) or fallback_name
    normalized["url"] = normalize_text(normalized.get("url"))
    normalized["username"] = normalize_text(normalized.get("username"))
    normalized["password"] = normalize_text(normalized.get("password"))
    normalized["ssl"] = _normalize_bool(normalized.get("ssl"))
    normalized["ssl_ca_path"] = normalize_text(normalized.get("ssl_ca_path"))
    normalized["ssl_keyfile"] = normalize_text(normalized.get("ssl_keyfile"))
    normalized["ssl_certfile"] = normalize_text(normalized.get("ssl_certfile"))
    normalized["ssl_cert_reqs"] = normalize_text(normalized.get("ssl_cert_reqs"))
    normalized["ssl_ca_certs"] = normalize_text(normalized.get("ssl_ca_certs"))
    normalized["cluster_mode"] = _normalize_bool(normalized.get("cluster_mode"))
    return normalized


def parse_redis_instances(raw_instances: Any) -> list[Dict[str, Any]]:
    return _redis_adapter.parse(raw_instances)


def get_redis_instances_from_configurable(configurable: Dict[str, Any]) -> tuple[list[Dict[str, Any]], str]:
    return _redis_adapter.configured(configurable)


def _build_legacy_redis_config(configurable: Dict[str, Any]) -> Dict[str, Any]:
    redis_url = configurable.get("url") or configurable.get("redis_url")
    if redis_url:
        parsed = parse_redis_url(redis_url)
        if configurable.get("username"):
            parsed["username"] = configurable.get("username")
        if configurable.get("password"):
            parsed["password"] = configurable.get("password")
        if configurable.get("ssl") is not None:
            parsed["ssl"] = _normalize_bool(configurable.get("ssl"))
        parsed["ssl_ca_path"] = configurable.get("ssl_ca_path")
        parsed["ssl_keyfile"] = configurable.get("ssl_keyfile")
        parsed["ssl_certfile"] = configurable.get("ssl_certfile")
        parsed["ssl_cert_reqs"] = configurable.get("ssl_cert_reqs")
        parsed["ssl_ca_certs"] = configurable.get("ssl_ca_certs")
        parsed["cluster_mode"] = _normalize_bool(configurable.get("cluster_mode", False))
        return parsed
    return {
        "host": configurable.get("host", "127.0.0.1"),
        "port": configurable.get("port", 6379),
        "db": configurable.get("db", 0),
        "username": configurable.get("username"),
        "password": configurable.get("password"),
        "ssl": _normalize_bool(configurable.get("ssl", False)),
        "ssl_ca_path": configurable.get("ssl_ca_path"),
        "ssl_keyfile": configurable.get("ssl_keyfile"),
        "ssl_certfile": configurable.get("ssl_certfile"),
        "ssl_cert_reqs": configurable.get("ssl_cert_reqs"),
        "ssl_ca_certs": configurable.get("ssl_ca_certs"),
        "cluster_mode": _normalize_bool(configurable.get("cluster_mode", False)),
    }


def build_redis_config_from_instance(instance: Dict[str, Any]) -> Dict[str, Any]:
    normalized = normalize_redis_instance(instance)
    params: Dict[str, Any]
    if normalized.get("url"):
        params = parse_redis_url(normalized["url"])
    else:
        params = {"host": "127.0.0.1", "port": 6379, "db": 0, "username": None, "password": None, "ssl": False}
    if normalized.get("username"):
        params["username"] = normalized.get("username")
    if normalized.get("password"):
        params["password"] = normalized.get("password")
    if normalized.get("ssl") is not None:
        params["ssl"] = normalized.get("ssl")
    params["ssl_ca_path"] = normalized.get("ssl_ca_path") or None
    params["ssl_keyfile"] = normalized.get("ssl_keyfile") or None
    params["ssl_certfile"] = normalized.get("ssl_certfile") or None
    params["ssl_cert_reqs"] = normalized.get("ssl_cert_reqs") or None
    params["ssl_ca_certs"] = normalized.get("ssl_ca_certs") or None
    params["cluster_mode"] = normalized.get("cluster_mode", False)
    return params


def get_redis_instances_prompt(configurable: Dict[str, Any]) -> str:
    return _redis_adapter.prompt(configurable)


def resolve_redis_instance(
    instances: list[Dict[str, Any]],
    default_instance_id: str = "",
    instance_name: Optional[str] = None,
    instance_id: Optional[str] = None,
) -> Dict[str, Any]:
    return _redis_adapter.resolve(instances, default_instance_id, instance_name, instance_id)


def build_redis_config_from_runnable(
    config: Optional[RunnableConfig], instance_name: Optional[str] = None, instance_id: Optional[str] = None
) -> Dict[str, Any]:
    return _redis_adapter.single_config(config, instance_name, instance_id)


def _create_redis_client(params: Dict[str, Any], decode_responses: bool = True):
    cluster_mode = params.pop("cluster_mode", False)
    params["decode_responses"] = decode_responses
    if cluster_mode:
        params.pop("db", None)
        return RedisCluster(**{k: v for k, v in params.items() if v is not None})
    return redis.Redis(**{k: v for k, v in params.items() if v is not None})


def get_redis_connection(
    config: Optional[RunnableConfig] = None,
    decode_responses: bool = True,
    instance_name: Optional[str] = None,
    instance_id: Optional[str] = None,
):
    params = build_redis_config_from_runnable(config, instance_name=instance_name, instance_id=instance_id)
    return _create_redis_client(params, decode_responses=decode_responses)


def get_binary_redis_connection(config: Optional[RunnableConfig] = None, instance_name: Optional[str] = None, instance_id: Optional[str] = None):
    return get_redis_connection(config=config, decode_responses=False, instance_name=instance_name, instance_id=instance_id)


def test_redis_instance(instance: Dict[str, Any]) -> bool:
    normalized = normalize_redis_instance(instance)
    if not normalized.get("url"):
        raise ValueError("Redis URL is required")
    client = _create_redis_client(build_redis_config_from_instance(normalized), decode_responses=True)
    try:
        return bool(client.ping())
    finally:
        if isinstance(client, Redis):
            client.close()
REDIS_FLAT_FIELDS = [
    "url",
    "redis_url",
    "host",
    "username",
    "password",
    "ssl",
    "ssl_ca_path",
    "ssl_keyfile",
    "ssl_certfile",
    "ssl_cert_reqs",
    "ssl_ca_certs",
    "cluster_mode",
]


class RedisCredentialAdapter(InstanceCredentialAdapter):
    key = "redis"
    label = "Redis"
    normalize = staticmethod(normalize_redis_instance)
    flat_fields = REDIS_FLAT_FIELDS

    def build_from_flat_config(self, configurable: Dict[str, Any]) -> Dict[str, Any]:
        return _build_legacy_redis_config(configurable)

    def build_from_credential_item(self, item: Dict[str, Any]) -> Dict[str, Any]:
        return build_redis_config_from_instance(item)

    def validate(self, config: Dict[str, Any]) -> None:
        if not config.get("host") and not config.get("url"):
            raise CredentialValidationError("Redis host/url is required")


_redis_adapter = RedisCredentialAdapter()


def build_redis_normalized_from_runnable(
    config: Optional[RunnableConfig], instance_name: Optional[str] = None, instance_id: Optional[str] = None
) -> NormalizedCredentials:
    return _redis_adapter.from_runnable(config, instance_name, instance_id)


def get_redis_connection_from_item(item: CredentialItem, decode_responses: bool = True):
    """Create a Redis client from a CredentialItem (for use in executors)."""
    return _create_redis_client(item["config"].copy(), decode_responses=decode_responses)


def get_binary_redis_connection_from_item(item: CredentialItem):
    return get_redis_connection_from_item(item, decode_responses=False)
