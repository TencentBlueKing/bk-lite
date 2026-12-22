from typing import Any, Dict

from apps.opspilot.metis.llm.tools.common.tool_response import (
    build_success_response as build_success_response,
    ensure_json_serializable as ensure_json_serializable,
)


def build_error_response(error: Any, error_type: str = "es_error") -> Dict[str, Any]:
    return {"success": False, "error": str(error), "error_type": error_type}


def require_confirm(confirm: bool, operation: str):
    if confirm:
        return None
    return build_error_response(f"Operation '{operation}' requires confirm=True", error_type="confirmation_required")
