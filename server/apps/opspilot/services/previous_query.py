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


def _parameters(raw, method):
    from apps.opspilot.metis.llm.tools.openapi_http import _merge_call_params, _object_params, _split_path_query

    args = _object(raw)
    _, path_query = _split_path_query(args.get("path"))
    query, params = args.get("query"), args.get("params")
    if method == "GET":
        query, params = _object_params(query), _object_params(params)
    return _merge_call_params(_object(args.get("body")), query, params, path_query)


def _window(params):
    # 留下可重查的分页和时间窗口，不复制自由文本过滤条件、凭据或目标清单。
    fields = ("start", "end", "start_time", "end_time", "step", "lookback_days", "horizon_days", "page", "page_size", "limit", "offset")
    return {k: params[k] for k in fields if k in params and re.fullmatch(r"[0-9][0-9+.:TZ -]*[smhd]?", str(params[k]))}


def _coverage(raw, path):
    envelope = _object(_object(raw).get("data"))
    data = _object(envelope.get("body")).get("data")
    if isinstance(data, list):
        return {"returned": len(data)}
    if not isinstance(data, dict):
        return {}
    aggregate = data.get("aggregation")
    if path == "log/search" and isinstance(aggregate, dict):
        counts = {k: aggregate[k] for k in ("rows", "unique", "missing", "complete") if type(aggregate.get(k)) in (int, bool)}
        if isinstance(aggregate.get("field"), str) and re.fullmatch(r"[\w.-]{1,64}", aggregate["field"]):
            counts["field"] = aggregate["field"]
        return {"aggregation": counts}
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
        selections = {}
        for key, method, path in queries[-KEEP_RECENT_TOOL_RESULTS:]:
            params = _parameters(args.get(key), method)
            coverage = _coverage(results[key], path)
            selection = {}
            if "aggregation" in coverage:
                # 筛选组编号只在这条消息内有效。避免把查询表达式、对象名带入历史。
                group = (params.get("log_group_id"), params.get("query") or "*")
                number = selections.setdefault(json.dumps(group, sort_keys=True), len(selections) + 1)
                selection["selection"] = {"group": number, "filtered": group[1] != "*"}
            self.items.append(
                {
                    "method": method,
                    "path": path,
                    "parameters": _window(params),
                    "coverage": coverage,
                    **selection,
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
        note = "上一轮查询摘要，参数仅列出时间与分页。需要最新值或更多明细时重新查询。"
        if any("selection" in item for item in queries):
            note += "统计的 selection.group 只在本条记录内区分来源与筛选组合，filtered 为真表示还有限定条件。"
        session.evidence.append({"tool": "openapi_http", "result": note, "queries": queries})
