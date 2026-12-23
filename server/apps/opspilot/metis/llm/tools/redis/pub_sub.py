from typing import Optional

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from apps.opspilot.metis.llm.tools.redis.connection import get_redis_connection_from_item
from apps.opspilot.metis.llm.tools.redis.utils import build_success_response, run_redis


@tool()
def redis_publish(
    channel: str, message: str, instance_name: Optional[str] = None, instance_id: Optional[str] = None, config: RunnableConfig = None
):
    """向 Redis channel 发布消息。"""

    def _operation(client):
        return build_success_response({"channel": channel, "receivers": client.publish(channel, message)})

    return run_redis(config, instance_name, instance_id, get_redis_connection_from_item, _operation)


@tool()
def redis_pubsub_channels(
    pattern: str = "*", instance_name: Optional[str] = None, instance_id: Optional[str] = None, config: RunnableConfig = None
):
    """列出当前 Redis pubsub channels。"""

    def _operation(client):
        return build_success_response(client.pubsub_channels(pattern))

    return run_redis(config, instance_name, instance_id, get_redis_connection_from_item, _operation)


@tool()
def redis_subscribe(
    channel: str, instance_name: Optional[str] = None, instance_id: Optional[str] = None, config: RunnableConfig = None
):
    """短调用方式订阅 Redis channel。"""

    def _operation(client):
        pubsub = client.pubsub()
        pubsub.subscribe(channel)
        return build_success_response({"channel": channel, "subscribed": True})

    return run_redis(config, instance_name, instance_id, get_redis_connection_from_item, _operation)


@tool()
def redis_unsubscribe(
    channel: str, instance_name: Optional[str] = None, instance_id: Optional[str] = None, config: RunnableConfig = None
):
    """短调用方式取消订阅 Redis channel。"""

    def _operation(client):
        pubsub = client.pubsub()
        pubsub.unsubscribe(channel)
        return build_success_response({"channel": channel, "unsubscribed": True})

    return run_redis(config, instance_name, instance_id, get_redis_connection_from_item, _operation)
