from apps.opspilot.metis.llm.tools.redis.connection import get_redis_connection_from_item
from apps.opspilot.metis.llm.tools.redis.utils import build_success_response, redis_tools

redis_tool = redis_tools(lambda item: get_redis_connection_from_item(item))


@redis_tool()
def redis_sadd(client, key: str, member: str):
    """向 Redis set 添加成员。"""
    return build_success_response({"added": client.sadd(key, member)}, key=key)


@redis_tool()
def redis_smembers(client, key: str):
    """读取 Redis set 的全部成员。"""
    return build_success_response(list(client.smembers(key)), key=key)


@redis_tool()
def redis_srem(client, key: str, member: str):
    """从 Redis set 中移除成员。"""
    return build_success_response({"removed": client.srem(key, member)}, key=key)


@redis_tool()
def redis_sismember(client, key: str, member: str):
    """检查成员是否属于指定 Redis set。"""
    return build_success_response({"key": key, "member": member, "is_member": bool(client.sismember(key, member))})


@redis_tool()
def redis_scard(client, key: str):
    """获取 Redis set 的成员数量。"""
    return build_success_response({"key": key, "count": client.scard(key)})


@redis_tool()
def redis_sinter(client, keys: list[str]):
    """获取多个 Redis set 的交集。"""
    return build_success_response(list(client.sinter(keys)))


@redis_tool()
def redis_sunion(client, keys: list[str]):
    """获取多个 Redis set 的并集。"""
    return build_success_response(list(client.sunion(keys)))


@redis_tool()
def redis_sdiff(client, keys: list[str]):
    """获取多个 Redis set 的差集。"""
    return build_success_response(list(client.sdiff(keys)))
