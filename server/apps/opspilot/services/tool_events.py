"""业务工具只向本次调用绑定的回调发送事件。"""

from langchain_core.runnables.config import var_child_runnable_config


def _config(config=None):
    if config is None:
        config = var_child_runnable_config.get()
    return (config or {}).get("configurable", {})


def emit_from_tool(name, data, config=None):
    emit = _config(config).get("pi_emit_sync")
    if emit is not None:
        emit(name, data)


async def emit_job_event(name, data):
    options = _config()
    emit = options.get("pi_emit")
    if emit is not None:
        await emit(name, data)
