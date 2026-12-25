import json
from functools import partial
from typing import Any, Callable, Dict, Optional, Sequence

from langchain_core.runnables import RunnableConfig
from redis.exceptions import RedisError

from apps.opspilot.metis.llm.tools.common import tool_response as _response
from apps.opspilot.metis.llm.tools.common.client_tool import client_tools
from apps.opspilot.metis.llm.tools.common.credentials import CredentialItem, NormalizedCredentials, execute_with_credentials
from apps.opspilot.metis.llm.tools.redis.connection import build_redis_normalized_from_runnable

build_success_response = _response.build_success_response
ensure_json_serializable = _response.ensure_json_serializable


def safe_json_dumps(value: Any) -> str:
    return json.dumps(ensure_json_serializable(value), ensure_ascii=False)


def build_error_response(error: Any, error_type: str = "redis_error") -> Dict[str, Any]:
    return {"success": False, "error": str(error), "error_type": error_type}


def run_redis(
    config: Optional[RunnableConfig],
    instance_name: Optional[str],
    instance_id: Optional[str],
    connect: Callable[[CredentialItem], Any],
    operation: Callable[[Any], Any],
    error_type: str = "redis_error",
    normalize: Callable[..., NormalizedCredentials] = build_redis_normalized_from_runnable,
) -> Any:
    normalized = normalize(config, instance_name, instance_id)

    def execute(item: CredentialItem) -> Any:
        try:
            return operation(connect(item))
        except (RedisError, ValueError) as error:
            return build_error_response(error, error_type=error_type)

    return execute_with_credentials(normalized, execute)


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


def redis_tools(connect, *, normalize=build_redis_normalized_from_runnable):
    target = (("instance_name", Optional[str]), ("instance_id", Optional[str]), ("config", RunnableConfig))
    return client_tools(partial(run_redis, normalize=normalize), connect, target, require_confirm)
