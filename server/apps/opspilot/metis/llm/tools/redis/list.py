from typing import Optional

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from apps.opspilot.metis.llm.tools.redis.connection import get_redis_connection_from_item
from apps.opspilot.metis.llm.tools.redis.utils import build_success_response, run_redis


@tool()
def redis_lpush(
    key: str, value: str, instance_name: Optional[str] = None, instance_id: Optional[str] = None, config: RunnableConfig = None
):
    """向 Redis list 左侧压入一个元素。"""

    def _operation(client):
        return build_success_response({"length": client.lpush(key, value)}, key=key)

    return run_redis(config, instance_name, instance_id, get_redis_connection_from_item, _operation)


@tool()
def redis_lrange(
    key: str,
    start: int = 0,
    end: int = -1,
    instance_name: Optional[str] = None,
    instance_id: Optional[str] = None,
    config: RunnableConfig = None,
):
    """读取 Redis list 指定区间内的元素。"""

    def _operation(client):
        return build_success_response(client.lrange(key, start, end), key=key)

    return run_redis(config, instance_name, instance_id, get_redis_connection_from_item, _operation)


@tool()
def redis_rpush(
    key: str, value: str, instance_name: Optional[str] = None, instance_id: Optional[str] = None, config: RunnableConfig = None
):
    """向 Redis list 右侧压入一个元素。"""

    def _operation(client):
        return build_success_response({"length": client.rpush(key, value)}, key=key)

    return run_redis(config, instance_name, instance_id, get_redis_connection_from_item, _operation)


@tool()
def redis_lpop(key: str, instance_name: Optional[str] = None, instance_id: Optional[str] = None, config: RunnableConfig = None):
    """从 Redis list 左侧弹出一个元素。"""

    def _operation(client):
        return build_success_response({"key": key, "value": client.lpop(key)})

    return run_redis(config, instance_name, instance_id, get_redis_connection_from_item, _operation)


@tool()
def redis_rpop(key: str, instance_name: Optional[str] = None, instance_id: Optional[str] = None, config: RunnableConfig = None):
    """从 Redis list 右侧弹出一个元素。"""

    def _operation(client):
        return build_success_response({"key": key, "value": client.rpop(key)})

    return run_redis(config, instance_name, instance_id, get_redis_connection_from_item, _operation)


@tool()
def redis_llen(key: str, instance_name: Optional[str] = None, instance_id: Optional[str] = None, config: RunnableConfig = None):
    """获取 Redis list 的长度。"""

    def _operation(client):
        return build_success_response({"key": key, "length": client.llen(key)})

    return run_redis(config, instance_name, instance_id, get_redis_connection_from_item, _operation)


@tool()
def redis_lindex(
    key: str, index: int, instance_name: Optional[str] = None, instance_id: Optional[str] = None, config: RunnableConfig = None
):
    """读取 Redis list 指定索引位置的元素。"""

    def _operation(client):
        return build_success_response({"key": key, "index": index, "value": client.lindex(key, index)})

    return run_redis(config, instance_name, instance_id, get_redis_connection_from_item, _operation)
