import asyncio


def capture(queue):
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    def send(name, data):
        event = {"name": name, "data": data}
        try:
            current = asyncio.get_running_loop()
        except RuntimeError:
            current = None
        if loop and loop is not current:
            loop.call_soon_threadsafe(queue.put_nowait, event)
        else:
            queue.put_nowait(event)

    async def emit(name, data):
        await queue.put({"name": name, "data": data})

    return {"pi_emit_sync": send, "pi_emit": emit}


def capture_tool_events(config, queue):
    config.setdefault("configurable", {}).update(capture(queue))
    return config
