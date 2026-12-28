"""Redis 和 Elasticsearch 的 JSON 值转换与成功响应。"""

from typing import Any, Dict


def ensure_json_serializable(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            return value.hex()
    if isinstance(value, dict):
        return {str(k): ensure_json_serializable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [ensure_json_serializable(item) for item in value]
    return str(value)


def build_success_response(data: Any, **kwargs: Any) -> Dict[str, Any]:
    response = {"success": True, "data": ensure_json_serializable(data)}
    response.update({key: ensure_json_serializable(val) for key, val in kwargs.items()})
    return response
