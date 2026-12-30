"""普通追问只延续上轮授权查询的来源与覆盖范围，不恢复工具消息或工作区。"""

import json
import re
from dataclasses import dataclass, field

from django.core.signing import Signer

from apps.core.openapi.opspilot_builtin_scope import CATALOG_ENDPOINT
from apps.opspilot.utils.pending_question import KEEP_RECENT_TOOL_RESULTS


def query_scope(conversation_id, channel_id, caller):
    # 同一会话也可能切换组织、子组织范围或渠道。回放事件不暴露调用人信息。
    return Signer(salt="opspilot.previous_query").signature(json.dumps([conversation_id, channel_id, caller], sort_keys=True))


def _object(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, RecursionError):
            return {}
    return value if isinstance(value, dict) else {}


def _parameters(raw):
    from apps.opspilot.metis.llm.tools.openapi_http import _merge_call_params, _split_path_query

    args = _object(raw)
    _, query = _split_path_query(args.get("path"))
    params = _merge_call_params(_object(args.get("body")), args.get("query"), args.get("params"), query)
    # 留下可重查的分页和时间窗口，不复制自由文本过滤条件、凭据或目标清单。
    fields = ("start", "end", "start_time", "end_time", "step", "lookback_days", "horizon_days", "page", "page_size", "limit", "offset")
    return {k: params[k] for k in fields if k in params and re.fullmatch(r"[0-9][0-9+.:TZ -]*[smhd]?", str(params[k]))}


def _coverage(raw):
    envelope = _object(_object(raw).get("data"))
    data = _object(envelope.get("body")).get("data")
    if isinstance(data, list):
        return {"returned": len(data)}
    if not isinstance(data, dict):
        return {}
    summary = {k: data[k] for k in ("count", "total", "page", "page_size", "host_count", "has_next") if type(data.get(k)) in (int, bool)}
    if isinstance(data.get("items"), list):
        summary["returned"] = len(data["items"])
    return summary


@dataclass
class PreviousQueries:
    """仅由服务端读取已保存的会话消息生成，客户端历史不能构造。"""

    scope: str = ""
    items: list[dict] = field(default_factory=list)

    def collect(self, events, message):
        args, results, queries = {}, {}, []
        for event in events:
            if not isinstance(event, dict):
                continue
            kind = event.get("type")
            if kind == "RUN_ERROR" or (kind == "CUSTOM" and event.get("name") == "user_choice_request"):
                return
            if kind == "RUN_FINISHED":
                self.scope = event.get("query_scope")
            key = event.get("toolCallId") or event.get("tool_call_id")
            if kind == "TOOL_CALL_ARGS" and isinstance(key, str):
                args[key] = event.get("delta")
            elif kind == "TOOL_CALL_RESULT" and isinstance(key, str):
                results[key] = event.get("content")
            elif kind == "CUSTOM" and event.get("name") == "planned_execution_step" and (query := _read_receipt(event.get("value"), results)):
                queries.append(query)
        if not self.scope:
            return
        for key, method, path in queries[-KEEP_RECENT_TOOL_RESULTS:]:
            self.items.append(
                {
                    "method": method,
                    "path": path,
                    "parameters": _parameters(args.get(key)),
                    "coverage": _coverage(results[key]),
                    "message_id": message.pk,
                    "recorded_at": message.created_at.isoformat(),
                }
            )


def _read_receipt(step, results):
    from apps.opspilot.metis.llm.tools.openapi_http import is_http_query

    if not isinstance(step, dict) or step.get("phase") != "end" or step.get("status") != "done":
        return None
    if step.get("operation") != "tool" or step.get("objective") != "openapi_http":
        return None
    key = step.get("tool_call_id")
    endpoint = step.get("openapi")
    if not isinstance(key, str) or key not in results or not is_http_query(endpoint):
        return None
    method, path = endpoint.get("method"), endpoint.get("path")
    if f"{method} {path}" != CATALOG_ENDPOINT:
        return key, method, path
    return None


async def restore_previous_queries(session):
    """有候选才加载本轮授权目录；只给模型历史摘要，不参与执行结果缓存或自动重放。"""
    previous = (session.request.extra_config or {}).get("previous_queries")
    if not previous or not session.request.chat_history or "openapi_http" not in session.query_only_tools:
        return
    allowed = {(row["method"], row["path"]): row["summary"] for row in await session.discovery_endpoints()}
    queries = [{**item, "source": allowed[key]} for item in previous if (key := (item["method"], item["path"])) in allowed]
    if queries:
        session.evidence.append({"tool": "openapi_http", "result": "上一轮查询摘要，参数仅列出时间与分页。需要最新值或更多明细时重新查询。", "queries": queries})
