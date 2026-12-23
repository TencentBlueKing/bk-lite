from typing import Optional

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from apps.opspilot.metis.llm.tools.redis.connection import get_redis_connection_from_item
from apps.opspilot.metis.llm.tools.redis.utils import build_success_response, run_redis


@tool()
def redis_sadd(
    key: str, member: str, instance_name: Optional[str] = None, instance_id: Optional[str] = None, config: RunnableConfig = None
):
    """向 Redis set 添加成员。"""

    def _operation(client):
        return build_success_response({"added": client.sadd(key, member)}, key=key)

    return run_redis(config, instance_name, instance_id, get_redis_connection_from_item, _operation)


@tool()
def redis_smembers(key: str, instance_name: Optional[str] = None, instance_id: Optional[str] = None, config: RunnableConfig = None):
    """读取 Redis set 的全部成员。"""

    def _operation(client):
        return build_success_response(list(client.smembers(key)), key=key)

    return run_redis(config, instance_name, instance_id, get_redis_connection_from_item, _operation)


@tool()
def redis_srem(
    key: str, member: str, instance_name: Optional[str] = None, instance_id: Optional[str] = None, config: RunnableConfig = None
):
    """从 Redis set 中移除成员。"""

    def _operation(client):
        return build_success_response({"removed": client.srem(key, member)}, key=key)

    return run_redis(config, instance_name, instance_id, get_redis_connection_from_item, _operation)


@tool()
def redis_sismember(
    key: str, member: str, instance_name: Optional[str] = None, instance_id: Optional[str] = None, config: RunnableConfig = None
):
    """检查成员是否属于指定 Redis set。"""

    def _operation(client):
        return build_success_response({"key": key, "member": member, "is_member": bool(client.sismember(key, member))})

    return run_redis(config, instance_name, instance_id, get_redis_connection_from_item, _operation)


@tool()
def redis_scard(key: str, instance_name: Optional[str] = None, instance_id: Optional[str] = None, config: RunnableConfig = None):
    """获取 Redis set 的成员数量。"""

    def _operation(client):
        return build_success_response({"key": key, "count": client.scard(key)})

    return run_redis(config, instance_name, instance_id, get_redis_connection_from_item, _operation)


@tool()
def redis_sinter(
    keys: list[str], instance_name: Optional[str] = None, instance_id: Optional[str] = None, config: RunnableConfig = None
):
    """获取多个 Redis set 的交集。"""

    def _operation(client):
        return build_success_response(list(client.sinter(keys)))

    return run_redis(config, instance_name, instance_id, get_redis_connection_from_item, _operation)


@tool()
def redis_sunion(
    keys: list[str], instance_name: Optional[str] = None, instance_id: Optional[str] = None, config: RunnableConfig = None
):
    """获取多个 Redis set 的并集。"""

    def _operation(client):
        return build_success_response(list(client.sunion(keys)))

    return run_redis(config, instance_name, instance_id, get_redis_connection_from_item, _operation)


@tool()
def redis_sdiff(
    keys: list[str], instance_name: Optional[str] = None, instance_id: Optional[str] = None, config: RunnableConfig = None
):
    """获取多个 Redis set 的差集。"""

    def _operation(client):
        return build_success_response(list(client.sdiff(keys)))

    return run_redis(config, instance_name, instance_id, get_redis_connection_from_item, _operation)
