from apps.opspilot.metis.llm.tools.redis.connection import get_redis_connection_from_item
from apps.opspilot.metis.llm.tools.redis.utils import build_success_response, redis_tools

redis_tool = redis_tools(lambda item: get_redis_connection_from_item(item))


@redis_tool()
def redis_publish(client, channel: str, message: str):
    """向 Redis channel 发布消息。"""
    return build_success_response({"channel": channel, "receivers": client.publish(channel, message)})


@redis_tool()
def redis_pubsub_channels(client, pattern: str = "*"):
    """列出当前 Redis pubsub channels。"""
    return build_success_response(client.pubsub_channels(pattern))


@redis_tool()
def redis_subscribe(client, channel: str):
    """短调用方式订阅 Redis channel。"""
    pubsub = client.pubsub()
    pubsub.subscribe(channel)
    return build_success_response({"channel": channel, "subscribed": True})


@redis_tool()
def redis_unsubscribe(client, channel: str):
    """短调用方式取消订阅 Redis channel。"""
    pubsub = client.pubsub()
    pubsub.unsubscribe(channel)
    return build_success_response({"channel": channel, "unsubscribed": True})
