from typing import Any, Dict, Optional

from apps.opspilot.metis.llm.tools.redis.connection import get_redis_connection_from_item
from apps.opspilot.metis.llm.tools.redis.utils import build_success_response, redis_tools

redis_tool = redis_tools(lambda item: get_redis_connection_from_item(item))


@redis_tool()
def redis_xadd(client, key: str, fields: Dict[str, Any], expiration: Optional[int] = None):
    """向 Redis stream 追加消息。"""
    entry_id = client.xadd(key, fields)
    if expiration is not None:
        client.expire(key, expiration)
    return build_success_response({"key": key, "entry_id": entry_id, "expiration": expiration})


@redis_tool()
def redis_xread(client, streams: Dict[str, str], count: Optional[int] = None, block: Optional[int] = None):
    """从一个或多个 Redis stream 读取消息。"""
    return build_success_response(client.xread(streams=streams, count=count, block=block))


@redis_tool()
def redis_xrange(client, key: str, min_id: str = "-", max_id: str = "+", count: Optional[int] = None):
    """正序读取 Redis stream 范围消息。"""
    return build_success_response(client.xrange(key, min=min_id, max=max_id, count=count), key=key)


@redis_tool()
def redis_xrevrange(client, key: str, max_id: str = "+", min_id: str = "-", count: Optional[int] = None):
    """倒序读取 Redis stream 范围消息。"""
    return build_success_response(client.xrevrange(key, max=max_id, min=min_id, count=count), key=key)


@redis_tool()
def redis_xdel(client, key: str, entry_id: str):
    """删除 Redis stream 指定消息。"""
    return build_success_response({"key": key, "deleted": client.xdel(key, entry_id), "entry_id": entry_id})


@redis_tool()
def redis_xgroup_create(client, key: str, group_name: str, id: str = "$", mkstream: bool = False):
    """创建 Redis stream consumer group。"""
    return build_success_response({"created": client.xgroup_create(key, group_name, id=id, mkstream=mkstream), "key": key, "group_name": group_name})


@redis_tool()
def redis_xreadgroup(client, group_name: str, consumer_name: str, streams: Dict[str, str], count: Optional[int] = None, block: Optional[int] = None):
    """以 consumer group 方式读取 Redis stream。"""
    return build_success_response(client.xreadgroup(group_name, consumer_name, streams=streams, count=count, block=block))


@redis_tool()
def redis_xack(client, key: str, group_name: str, entry_ids: list[str]):
    """确认 Redis stream consumer group 消息。"""
    return build_success_response({"acked": client.xack(key, group_name, *entry_ids), "key": key, "group_name": group_name})
