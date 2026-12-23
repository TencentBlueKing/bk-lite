import json
from typing import Optional

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from apps.opspilot.metis.llm.tools.redis.connection import get_redis_connection_from_item
from apps.opspilot.metis.llm.tools.redis.utils import build_success_response, redis_tools, run_redis

redis_tool = redis_tools(lambda item: get_redis_connection_from_item(item))


@tool()
def redis_json_set(
    name: str,
    path: str,
    value: str,
    expire_seconds: Optional[int] = None,
    instance_name: Optional[str] = None,
    instance_id: Optional[str] = None,
    config: RunnableConfig = None,
):
    """在 Redis JSON 文档指定 path 写入值。"""
    try:
        parsed_value = json.loads(value)
    except (json.JSONDecodeError, TypeError):
        parsed_value = value

    def _operation(client):
        client.json().set(name, path, parsed_value)
        if expire_seconds is not None:
            client.expire(name, expire_seconds)
        return build_success_response({"name": name, "path": path, "expire_seconds": expire_seconds})

    return run_redis(config, instance_name, instance_id, get_redis_connection_from_item, _operation, error_type="unsupported_feature")


@redis_tool(error_type="unsupported_feature")
def redis_json_get(client, name: str, path: str = "$"):
    """读取 Redis JSON 文档指定 path 的值。"""
    return build_success_response(client.json().get(name, path))


@redis_tool(error_type="unsupported_feature")
def redis_json_del(client, name: str, path: str = "$"):
    """删除 Redis JSON 文档指定 path 的值。"""
    return build_success_response({"name": name, "path": path, "deleted": client.json().delete(name, path)})


@redis_tool(error_type="unsupported_feature")
def redis_json_arrappend(client, name: str, path: str, values: list):
    """向 Redis JSON 数组 path 追加元素。"""
    return build_success_response(client.json().arrappend(name, path, *values))


@redis_tool(error_type="unsupported_feature")
def redis_json_objkeys(client, name: str, path: str = "$"):
    """获取 Redis JSON 对象的 key 列表。"""
    return build_success_response(client.json().objkeys(name, path))
