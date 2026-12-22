import json
from typing import Any, Dict, Sequence

from apps.opspilot.metis.llm.tools.common.tool_response import (
    build_success_response as build_success_response,
    ensure_json_serializable as ensure_json_serializable,
)


def safe_json_dumps(value: Any) -> str:
    return json.dumps(ensure_json_serializable(value), ensure_ascii=False)


def build_error_response(error: Any, error_type: str = "redis_error") -> Dict[str, Any]:
    return {"success": False, "error": str(error), "error_type": error_type}


def truncate_sequence(items: Sequence[Any], max_items: int = 100) -> Dict[str, Any]:
    items_list = list(items)
    truncated_items = items_list[:max_items]
    return {
        "items": ensure_json_serializable(truncated_items),
        "truncated": len(items_list) > max_items,
        "returned_count": len(truncated_items),
        "total_count": len(items_list),
    }


def truncate_mapping(data: Dict[str, Any], max_items: int = 100) -> Dict[str, Any]:
    items = list(data.items())
    truncated = dict(items[:max_items])
    return {
        "items": ensure_json_serializable(truncated),
        "truncated": len(items) > max_items,
        "returned_count": len(truncated),
        "total_count": len(items),
    }


def require_confirm(confirm: bool, operation: str):
    if confirm:
        return None
    return build_error_response(f"Operation '{operation}' requires confirm=True", error_type="confirmation_required")
