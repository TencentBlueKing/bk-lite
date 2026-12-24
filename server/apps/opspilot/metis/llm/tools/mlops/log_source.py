"""日志聚类仍要按调用人身份查询日志中心。这里不是给模型的日志工具。"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from langchain_core.runnables import RunnableConfig

from apps.core.logger import opspilot_logger as logger
from apps.core.utils.time_util import format_rfc3339_utc
from apps.opspilot.metis.llm.tools.rpc_identity import resolve_rpc_user_info, unwrap_rpc_result, wrap_error, wrap_success
from apps.opspilot.metis.llm.tools.user_clock import parse_user_wall_time
from apps.opspilot.services.skill_channel_tool_organization import OrganizationChoiceRequired
from apps.rpc.log import LogOperationAnaRpc

_TIME_FORMAT_ERROR = "start 和 end 要是时间，例如 2026-10-22 14:28:00 或 2026-10-22T06:28:00Z。没写时区时按当前用户时区理解。"


def call_log_rpc(method_name: str, config: Optional[RunnableConfig], **kwargs: Any) -> Dict[str, Any]:
    try:
        user_info = resolve_rpc_user_info(config, "日志中心")
        rpc = LogOperationAnaRpc()
        method = getattr(rpc, method_name)
        result = method(user_info=user_info, **kwargs)
        return wrap_success(unwrap_rpc_result(result))
    except OrganizationChoiceRequired:
        raise
    except Exception as exc:
        logger.exception("log llm tool rpc failed: method=%s error_type=%s", method_name, type(exc).__name__)
        return wrap_error(str(exc))


def resolve_log_time_range(
    start: Optional[str],
    end: Optional[str],
    tz_name: str | None = None,
) -> Tuple[Optional[List[str]], Optional[Dict[str, Any]]]:
    has_start = bool(str(start or "").strip())
    has_end = bool(str(end or "").strip())
    if has_start != has_end:
        return None, wrap_error("start and end must be provided together")
    if has_start and has_end:
        try:
            start_at = parse_user_wall_time(start, tz_name)
            end_at = parse_user_wall_time(end, tz_name)
        except ValueError:
            return None, wrap_error(_TIME_FORMAT_ERROR)
        return [format_rfc3339_utc(start_at), format_rfc3339_utc(end_at)], None
    now = datetime.now(timezone.utc)
    end_s = now.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    start_s = (now - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return [start_s, end_s], None
