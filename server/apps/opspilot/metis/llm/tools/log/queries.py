from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from apps.core.utils.time_util import format_rfc3339_utc
from apps.opspilot.metis.llm.tools.log.utils import call_log_rpc, wrap_error
from apps.opspilot.metis.llm.tools.search_terms import SEARCH_NOTE, resolve_search_terms, user_message_from_config
from apps.opspilot.metis.llm.tools.user_clock import parse_user_wall_time, timezone_name_from_config

_TIME_FORMAT_ERROR = "start 和 end 要是时间，例如 2026-10-22 14:28:00 或 2026-10-22T06:28:00Z。没写时区时按当前用户时区理解。"
_LOG_SEARCH_LIMIT_MAX = 100
_LOG_SEARCH_LIMIT_DEFAULT = 10


def _log_search_limit(limit: Any) -> int:
    try:
        number = int(limit)
    except (TypeError, ValueError):
        return _LOG_SEARCH_LIMIT_DEFAULT
    if number < 1:
        return _LOG_SEARCH_LIMIT_DEFAULT
    return min(number, _LOG_SEARCH_LIMIT_MAX)


def _resolve_log_time_range(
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


def _search_logs(config, query_data):
    result = call_log_rpc("search_structured", config, query_data=query_data)
    if not isinstance(result, dict) or not result.get("success"):
        return result

    # Large responses are offloaded. Keep the query bounds visible in the preview.
    header: dict[str, Any] = {"success": result["success"]}
    notes = []
    rows = result.get("data")
    if isinstance(rows, list):
        limit = query_data["limit"]
        reached = len(rows) >= limit
        header["query_scope"] = {
            "time_range": query_data["time_range"],
            "limit": limit,
            "returned": len(rows),
            "limit_reached": reached,
        }
        if reached:
            notes.append("返回行数已达上限，结果可能不完整。")
    terms = query_data.get("keywords")
    if terms is not None:
        notes.append(SEARCH_NOTE if terms else "本次未按关键词过滤。")
    if notes:
        header["search_note"] = " ".join(notes)
    if terms is not None:
        header["searched_keywords"] = terms
    return {**header, **result}


@tool(description="列出当前用户可访问的日志分组，后续查询可按分组收窄。")
def log_list_groups(
    config: RunnableConfig = None,
) -> Dict[str, Any]:
    return call_log_rpc("list_log_groups", config)


@tool(
    description=(
        "日志检索：按关键词查询日志中心的原始记录。关键字只取正文内容，并在 message 上做或匹配。"
        "中文正文必须用 keyword 传入，并且这个词要原样出现在用户原话里。状态、时间和查询口头语不要传，中英文都一样。"
        "问句里的普通英文单词和输出格式不会变成关键字。error、主机名、IP、指标名可以。"
        "服务端不会从整句里再拆中文关键字。"
        "start 和 end 必须成对出现。没写时区时按当前用户时区理解，例如 2026-10-22 14:28:00；"
        "写了 Z 或 ±HH:MM 则按该偏移。两者都省略时默认近 24 小时。"
        "可选日志分组。不要自己拼接关键字，不要手写查询语句，也不要因为空结果换词重搜。"
        "单次最多 100 条，默认 10。"
        "参数错误是调用失败，不是没有日志；按错误改正后再查。成功且结果为空才是没有命中。"
    )
)
def log_search_structured(
    keyword: Optional[str] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
    log_group_ids: Optional[List[str]] = None,
    limit: int = 10,
    config: RunnableConfig = None,
) -> Dict[str, Any]:
    time_range, error = _resolve_log_time_range(start, end, timezone_name_from_config(config))
    if error:
        return error
    terms = resolve_search_terms(user_message_from_config(config), keyword)
    query_data = {
        "keywords": terms,
        "time_range": time_range,
        "limit": _log_search_limit(limit),
        "log_group_ids": log_group_ids or [],
    }
    return _search_logs(config, query_data)


@tool(
    description=(
        "日志检索：在日志中心执行原生 LogsQL 查询。单次最多 100 条，默认 10。"
        "start 和 end 必须成对出现。没写时区时按当前用户时区理解，例如 2026-10-22 14:28:00；"
        "写了 Z 或 ±HH:MM 则按该偏移。两者都省略时默认近 24 小时。权限仍按调用方日志分组过滤。"
    )
)
def log_search_raw(
    query: str,
    start: Optional[str] = None,
    end: Optional[str] = None,
    limit: int = 10,
    log_group_ids: Optional[List[str]] = None,
    config: RunnableConfig = None,
) -> Dict[str, Any]:
    if not query:
        return wrap_error("query is required")
    time_range, error = _resolve_log_time_range(start, end, timezone_name_from_config(config))
    if error:
        return error
    query_data = {
        "query": query,
        "time_range": time_range,
        "limit": _log_search_limit(limit),
        "log_group_ids": log_group_ids or [],
    }
    return _search_logs(config, query_data)


for _lookup in (log_list_groups, log_search_structured, log_search_raw):
    _lookup.metadata = {"readOnlyHint": True}
