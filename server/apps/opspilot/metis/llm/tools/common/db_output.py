"""数据库工具的输出格式，保持各驱动可独立加载。"""

import json
from functools import wraps


def json_tool_result(dumps):
    """工具只构造业务结果，成功和失败都使用对应驱动的 JSON 格式。"""
    def decorate(func):
        @wraps(func)
        def wrapped(*args, **kwargs):
            try:
                return dumps(func(*args, **kwargs))
            except Exception as error:
                # 参数绑定失败时尚未进入工具，调用方仍应收到原始 TypeError。
                if isinstance(error, TypeError) and error.__traceback__.tb_next is None:
                    raise
                return dumps({"error": str(error)})

        return wrapped

    return decorate


def format_size(bytes_value) -> str:
    if bytes_value is None:
        return "0 B"
    bytes_value = int(bytes_value)
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if bytes_value < 1024.0:
            return f"{bytes_value:.2f} {unit}"
        bytes_value /= 1024.0
    return f"{bytes_value:.2f} EB"


def format_duration(milliseconds) -> str:
    if milliseconds is None:
        return "0ms"
    milliseconds = float(milliseconds)
    if milliseconds < 1:
        return f"{milliseconds * 1000:.2f}μs"
    if milliseconds < 1000:
        return f"{milliseconds:.2f}ms"
    if milliseconds < 60000:
        return f"{milliseconds / 1000:.2f}s"
    if milliseconds < 3600000:
        return f"{milliseconds / 60000:.2f}min"
    return f"{milliseconds / 3600000:.2f}h"


def calculate_percentage(part: float, total: float) -> float:
    if total == 0:
        return 0.0
    return round((part / total) * 100, 2)


def safe_json_dumps(data) -> str:
    def default_handler(obj):
        if hasattr(obj, "isoformat"):
            return obj.isoformat()
        return str(obj)

    return json.dumps(data, default=default_handler, ensure_ascii=False, indent=2)
