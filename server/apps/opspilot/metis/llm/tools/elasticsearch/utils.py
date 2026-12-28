from typing import Any, Callable, Dict, Optional

from langchain_core.runnables import RunnableConfig

from apps.opspilot.metis.llm.tools.common import tool_response as _response
from apps.opspilot.metis.llm.tools.common.client_tool import client_tools

build_success_response = _response.build_success_response
ensure_json_serializable = _response.ensure_json_serializable


def build_error_response(error: Any, error_type: str = "es_error") -> Dict[str, Any]:
    return {"success": False, "error": str(error), "error_type": error_type}


def run_es(
    config: Optional[RunnableConfig],
    instance_name: Optional[str],
    instance_id: Optional[str],
    connect: Callable[..., Any],
    operation: Callable[[Any], Any],
    error_type: str = "es_error",
) -> Dict[str, Any]:
    try:
        client = connect(config=config, instance_name=instance_name, instance_id=instance_id)
        return operation(client)
    except Exception as error:
        return build_error_response(error, error_type=error_type)


def require_confirm(confirm: bool, operation: str):
    if confirm:
        return None
    return build_error_response(f"Operation '{operation}' requires confirm=True", error_type="confirmation_required")


def es_tools(connect):
    target = (("config", RunnableConfig), ("instance_name", str), ("instance_id", str))
    return client_tools(run_es, connect, target, require_confirm)
