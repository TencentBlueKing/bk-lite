import json
from typing import Any, Optional

from apps.opspilot.metis.llm.tools.redis.connection import get_binary_redis_connection_from_item, get_redis_connection_from_item
from apps.opspilot.metis.llm.tools.redis.utils import build_success_response, redis_tools


def _encode_value(value: Any) -> Any:
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return value


def _normalize_string_value(value: Any) -> dict:
    if value is None:
        return {"value": None, "encoding": None, "is_binary": False, "byte_length": 0}

    if isinstance(value, bytes):
        try:
            decoded = value.decode("utf-8")
            return {
                "value": decoded,
                "encoding": "utf-8",
                "is_binary": False,
                "byte_length": len(value),
            }
        except UnicodeDecodeError:
            return {
                "value": value.hex(),
                "encoding": "hex",
                "is_binary": True,
                "byte_length": len(value),
            }

    return {
        "value": value,
        "encoding": "utf-8",
        "is_binary": False,
        "byte_length": len(str(value).encode("utf-8")),
    }


redis_tool = redis_tools(lambda item: get_redis_connection_from_item(item))
binary_tool = redis_tools(lambda item: get_binary_redis_connection_from_item(item))


@redis_tool()
def redis_set(client, key: str, value: Any, expiration: Optional[int] = None):
    """设置 Redis string 值，可选过期时间。"""
    encoded_value = _encode_value(value)
    if expiration is not None:
        client.setex(key, expiration, encoded_value)
    else:
        client.set(key, encoded_value)
    return build_success_response({"key": key, "expiration": expiration})


@binary_tool()
def redis_get(client, key: str):
    """读取指定 Redis string key 的值。"""
    value = client.get(key)
    nval = _normalize_string_value(value)
    return build_success_response({"key": key, **nval})


@binary_tool()
def redis_mget(client, keys: list[str]):
    """批量读取多个 Redis string key 的值。"""
    values = client.mget(keys)
    normalized_values = [_normalize_string_value(value) for value in values]
    return build_success_response({"keys": keys, "values": normalized_values})


@redis_tool()
def redis_append(client, key: str, value: str):
    """向已有 Redis string 末尾追加字符串。"""
    return build_success_response({"key": key, "length": client.append(key, value)})


@redis_tool()
def redis_strlen(client, key: str):
    """获取 Redis string 的长度。"""
    return build_success_response({"key": key, "length": client.strlen(key)})


@binary_tool()
def redis_getdel(client, key: str):
    """读取指定 key 的值并删除该 key。"""
    nval = _normalize_string_value(client.getdel(key))
    return build_success_response({"key": key, **nval})
