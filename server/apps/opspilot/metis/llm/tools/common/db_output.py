"""数据库工具的输出格式，保持各驱动可独立加载。"""

import json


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
