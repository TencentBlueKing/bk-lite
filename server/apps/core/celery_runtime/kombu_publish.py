from kombu.entity import Queue
from kombu.messaging import Producer

_installed = False


def install_kombu_publish_fix():
    global _installed
    if _installed:
        return
    Producer._publish = _publish_on_current_channel
    _installed = True


def _publish_on_current_channel(
    self,
    body,
    priority,
    content_type,
    content_encoding,
    headers,
    properties,
    routing_key,
    mandatory,
    immediate,
    exchange,
    declare,
    timeout=None,
    confirm_timeout=None,
    retry=False,
    retry_policy=None,
):
    retry_policy = {} if retry_policy is None else retry_policy
    channel = self.channel
    message = channel.prepare_message(
        body,
        priority,
        content_type,
        content_encoding,
        headers,
        properties,
    )
    if declare:
        maybe_declare = self.maybe_declare
        for entity in declare:
            maybe_declare(entity, retry=retry, **retry_policy)
        channel = self.channel
        if getattr(channel, "connection", None) is None:
            connection = self.connection
            if connection is None:
                transport = getattr(getattr(declare[0], "channel", None), "connection", None)
                connection = getattr(transport, "client", None)
            if connection is not None:
                self.revive(connection)
                channel = self.channel
                message = channel.prepare_message(
                    body,
                    priority,
                    content_type,
                    content_encoding,
                    headers,
                    properties,
                )

    reply_to = properties.get("reply_to")
    if isinstance(reply_to, Queue):
        properties["reply_to"] = reply_to.name
    return channel.basic_publish(
        message,
        exchange=exchange,
        routing_key=routing_key,
        mandatory=mandatory,
        immediate=immediate,
        timeout=timeout,
        confirm_timeout=confirm_timeout,
    )
