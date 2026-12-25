from apps.opspilot.metis.llm.tools.redis.connection import get_redis_connection_from_item
from apps.opspilot.metis.llm.tools.redis.utils import build_success_response, redis_tools

redis_tool = redis_tools(lambda item: get_redis_connection_from_item(item))


@redis_tool()
def redis_lpush(client, key: str, value: str):
    """向 Redis list 左侧压入一个元素。"""
    return build_success_response({"length": client.lpush(key, value)}, key=key)


@redis_tool()
def redis_lrange(client, key: str, start: int = 0, end: int = -1):
    """读取 Redis list 指定区间内的元素。"""
    return build_success_response(client.lrange(key, start, end), key=key)


@redis_tool()
def redis_rpush(client, key: str, value: str):
    """向 Redis list 右侧压入一个元素。"""
    return build_success_response({"length": client.rpush(key, value)}, key=key)


@redis_tool()
def redis_lpop(client, key: str):
    """从 Redis list 左侧弹出一个元素。"""
    return build_success_response({"key": key, "value": client.lpop(key)})


@redis_tool()
def redis_rpop(client, key: str):
    """从 Redis list 右侧弹出一个元素。"""
    return build_success_response({"key": key, "value": client.rpop(key)})


@redis_tool()
def redis_llen(client, key: str):
    """获取 Redis list 的长度。"""
    return build_success_response({"key": key, "length": client.llen(key)})


@redis_tool()
def redis_lindex(client, key: str, index: int):
    """读取 Redis list 指定索引位置的元素。"""
    return build_success_response({"key": key, "index": index, "value": client.lindex(key, index)})
