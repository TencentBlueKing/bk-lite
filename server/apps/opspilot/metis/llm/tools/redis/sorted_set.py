from typing import Dict

from apps.opspilot.metis.llm.tools.redis.connection import get_redis_connection_from_item
from apps.opspilot.metis.llm.tools.redis.utils import build_success_response, redis_tools

redis_tool = redis_tools(lambda item: get_redis_connection_from_item(item))


@redis_tool()
def redis_zadd(client, key: str, members: Dict[str, float]):
    """向 Redis sorted set 批量添加带分值的成员。"""
    return build_success_response({"added": client.zadd(key, members)}, key=key)


@redis_tool()
def redis_zrange(client, key: str, start: int = 0, end: int = -1, withscores: bool = False):
    """读取 Redis sorted set 指定区间内的成员，可选返回分值。"""
    return build_success_response(client.zrange(key, start, end, withscores=withscores), key=key)


@redis_tool()
def redis_zrem(client, key: str, member: str):
    """从 Redis sorted set 中移除成员。"""
    return build_success_response({"removed": client.zrem(key, member)}, key=key)


@redis_tool()
def redis_zscore(client, key: str, member: str):
    """获取 Redis sorted set 成员的分值。"""
    return build_success_response({"key": key, "member": member, "score": client.zscore(key, member)})


@redis_tool()
def redis_zcard(client, key: str):
    """获取 Redis sorted set 的成员数量。"""
    return build_success_response({"key": key, "count": client.zcard(key)})


@redis_tool()
def redis_zrevrange(client, key: str, start: int = 0, end: int = -1, withscores: bool = False):
    """按分值倒序读取 Redis sorted set 区间成员。"""
    return build_success_response(client.zrevrange(key, start, end, withscores=withscores), key=key)


@redis_tool()
def redis_zrangebyscore(client, key: str, min_score: float, max_score: float, withscores: bool = False):
    """按分值范围读取 Redis sorted set 成员。"""
    return build_success_response(client.zrangebyscore(key, min_score, max_score, withscores=withscores), key=key)


@redis_tool()
def redis_zrank(client, key: str, member: str):
    """获取成员在 Redis sorted set 中的排名。"""
    return build_success_response({"key": key, "member": member, "rank": client.zrank(key, member)})
