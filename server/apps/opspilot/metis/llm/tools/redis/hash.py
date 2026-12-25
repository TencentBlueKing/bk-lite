from typing import List, Optional

import numpy as np

from apps.opspilot.metis.llm.tools.redis.connection import get_binary_redis_connection_from_item, get_redis_connection_from_item
from apps.opspilot.metis.llm.tools.redis.utils import build_success_response, redis_tools

redis_tool = redis_tools(lambda item: get_redis_connection_from_item(item))
binary_tool = redis_tools(lambda item: get_binary_redis_connection_from_item(item))


@redis_tool()
def redis_hset(client, name: str, key: str, value: str | int | float, expire_seconds: Optional[int] = None):
    """设置 Redis hash 中的字段值，可选过期时间。"""
    client.hset(name, key, value)
    if expire_seconds is not None:
        client.expire(name, expire_seconds)
    return build_success_response({"name": name, "key": key, "expire_seconds": expire_seconds})


@redis_tool()
def redis_hgetall(client, name: str):
    """读取 Redis hash 的全部字段和值。"""
    return build_success_response(client.hgetall(name), name=name)


@redis_tool()
def redis_hget(client, name: str, key: str):
    """读取 Redis hash 指定字段的值。"""
    return build_success_response({"name": name, "key": key, "value": client.hget(name, key)})


@redis_tool()
def redis_hdel(client, name: str, key: str):
    """删除 Redis hash 指定字段。"""
    return build_success_response({"name": name, "key": key, "deleted": client.hdel(name, key)})


@redis_tool()
def redis_hexists(client, name: str, key: str):
    """检查 Redis hash 中字段是否存在。"""
    return build_success_response({"name": name, "key": key, "exists": bool(client.hexists(name, key))})


@redis_tool()
def redis_hkeys(client, name: str):
    """获取 Redis hash 的全部字段名。"""
    return build_success_response(client.hkeys(name))


@redis_tool()
def redis_hvals(client, name: str):
    """获取 Redis hash 的全部字段值。"""
    return build_success_response(client.hvals(name))


@redis_tool()
def redis_hlen(client, name: str):
    """获取 Redis hash 的字段数量。"""
    return build_success_response({"name": name, "length": client.hlen(name)})


@redis_tool()
def redis_set_vector_in_hash(client, name: str, vector: List[float], vector_field: str = "vector"):
    """将向量以 float32 二进制形式写入 Redis hash。"""
    vector_blob = np.array(vector, dtype=np.float32).tobytes()
    client.hset(name, vector_field, vector_blob)
    return build_success_response({"name": name, "vector_field": vector_field, "stored": True})


@binary_tool()
def redis_get_vector_from_hash(client, name: str, vector_field: str = "vector"):
    """从 Redis hash 读取 float32 二进制向量并还原。"""
    binary_blob = client.hget(name, vector_field)
    if not binary_blob:
        return build_success_response([])
    vector_array = np.frombuffer(binary_blob, dtype=np.float32)
    return build_success_response(vector_array.tolist())
