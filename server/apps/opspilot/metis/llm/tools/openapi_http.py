"""用内置系统令牌调用 OpenAPI 网关。模型只提交方法、路径和正文。"""

import json
import re
import sys
from typing import Any, Dict, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlencode, urlsplit
from urllib.request import Request, urlopen

from django.conf import settings
from django.utils import timezone
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from apps.core.openapi.opspilot_builtin_scope import OPSPILOT_BUILTIN_SYSTEM_ID, OPSPILOT_BUILTIN_TOKEN_NAME
from apps.opspilot.metis.llm.common.tool_failure import is_tool_result_failure
from apps.opspilot.metis.llm.tools.metric_history import HISTORY_PATH, analyze_history
from apps.opspilot.metis.llm.tools.mlops.monitor_store import record_monitor_metric_query
from apps.opspilot.metis.llm.tools.rpc_identity import resolve_rpc_user_info, wrap_error, wrap_success
from apps.opspilot.metis.llm.tools.trend_report import active_store, chat_trend_summary
from apps.opspilot.services.attachment_verification import MAX_FILE_BYTES
from apps.opspilot.services.builtin_openapi_token import BuiltinOpenApiTokenError, derive_builtin_secret
from apps.opspilot.services.openapi_job_session import after_job_response, confirm_or_block, is_query_endpoint, prepare_job_call, public_body
from apps.opspilot.services.openapi_job_session import submitted_job as submitted_task
from apps.opspilot.services.openapi_job_session import target_candidates
from apps.opspilot.services.openapi_policy_session import after_policy_response, prepare_policy_call
from apps.system_mgmt.models import SystemAPIToken

_METHODS = {"GET", "POST", "PUT", "DELETE"}
_WINDOW_FIELDS = {"start", "end", "step"}
_QUERY_FIELDS = _WINDOW_FIELDS | {"page", "page_size"}
_TREND_FIELDS = {"lookback_days", "threshold", "horizon_days", "report"}
_METRIC_RANGE_PATH = "monitor/metrics/range"
_CATALOG_PATH = "system-mgmt/openapi-catalog"
_CATALOG_QUESTION_RE = re.compile(r"接口目录|有哪些接口|可调用的接口|能调哪些|openapi-catalog", re.I)

__all__ = [
    "catalog_followup_instruction",
    "catalog_only_objective",
    "catalog_result_needs_business_call",
    "catalog_step_needs_followup",
    "openapi_http",
    "submitted_task",
]
_CATALOG_OBJECTIVE_RE = re.compile(r"目录|openapi-catalog|可用查询接口|可用接口", re.I)
_BUSINESS_OBJECTIVE_RE = re.compile(r"告警|日志|监控|CMDB|主机|指标|实例|alerts/|log/|monitor/|cmdb/", re.I)
_LOCKED_HEADERS = {
    "authorization",
    "x-bklite-acting-user",
    "x-bklite-acting-team",
    "x-bklite-acting-include-children",
}


def _port_from_address(value: str) -> str:
    text = str(value or "").strip()
    if text.startswith("[") and "]" in text:
        tail = text.rsplit("]", 1)[-1]
        text = tail[1:] if tail.startswith(":") else ""
    elif ":" in text:
        text = text.rsplit(":", 1)[-1]
    if text.isdigit() and 0 < int(text) <= 65535:
        return text
    return ""


def _listen_port(argv) -> str:
    args = [str(item) for item in (argv or [])]
    for index, arg in enumerate(args):
        if arg == "--port" and index + 1 < len(args):
            return _port_from_address(args[index + 1])
        if arg.startswith("--port="):
            return _port_from_address(arg.split("=", 1)[1])
        if arg in {"--bind", "-b"} and index + 1 < len(args):
            return _port_from_address(args[index + 1])
        if arg.startswith("--bind=") or arg.startswith("-b="):
            return _port_from_address(arg.split("=", 1)[1])
        if arg == "runserver" and index + 1 < len(args):
            return _port_from_address(args[index + 1])
    return ""


def _gateway_base(argv=None) -> str:
    configured = str(getattr(settings, "OPSPILOT_OPENAPI_BASE_URL", "") or "").strip().rstrip("/")
    if configured:
        return configured
    port = _listen_port(sys.argv if argv is None else argv)
    if port:
        return f"http://127.0.0.1:{port}"
    return "http://127.0.0.1:8000"


def _normalize_path(path: str) -> str:
    text = str(path or "").strip()
    if "://" in text or text.startswith("//"):
        raise ValueError("path 必须是网关相对路径")
    text = text.lstrip("/")
    if text.startswith("openapi/v1/"):
        text = text[len("openapi/v1/") :]
    parts = [part for part in text.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts):
        raise ValueError("path 必须是网关相对路径")
    return "/".join(parts)


def _call_path(call: dict) -> str:
    args = call.get("args") if isinstance(call, dict) else None
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {}
    if not isinstance(args, dict):
        return ""
    try:
        path = args.get("path")
        if isinstance(path, str) and "?" in path:
            path = path.split("?", 1)[0]
        return _normalize_path(path)
    except ValueError:
        return ""


def catalog_result_needs_business_call(messages, user_message: str = "") -> bool:
    """目录查询成功后，用户要的仍是业务数据时，同一步还要调用具体接口。"""
    if user_asked_for_openapi_catalog(user_message):
        return False
    paths_by_id: Dict[str, str] = {}
    for message in messages or []:
        for call in getattr(message, "tool_calls", None) or []:
            if not isinstance(call, dict) or str(call.get("name") or "") != "openapi_http":
                continue
            call_id = str(call.get("id") or "")
            if call_id:
                paths_by_id[call_id] = _call_path(call)
    succeeded: list[str] = []
    for message in messages or []:
        if str(getattr(message, "name", "") or "") != "openapi_http" or not getattr(message, "tool_call_id", ""):
            continue
        if is_tool_result_failure(getattr(message, "content", None), getattr(message, "status", "") or ""):
            continue
        path = paths_by_id.get(str(message.tool_call_id), "")
        if path:
            succeeded.append(path)
    return bool(succeeded) and all(path == _CATALOG_PATH for path in succeeded)


def catalog_step_needs_followup(messages, user_message: str = "", later_step_tools=None) -> bool:
    """目录只是当前步的准备时，后续步骤会自己调用业务接口。"""
    for tools in later_step_tools or []:
        if "openapi_http" in (tools or []):
            return False
    return catalog_result_needs_business_call(messages, user_message)


def user_asked_for_openapi_catalog(user_message: str = "") -> bool:
    return bool(_CATALOG_QUESTION_RE.search(str(user_message or "")))


def catalog_only_objective(objective: str) -> bool:
    """步骤目标只要求取目录或时间窗，还没有点名业务查询。"""
    text = " ".join(str(objective or "").split())
    if not text or not _CATALOG_OBJECTIVE_RE.search(text):
        return False
    return not _BUSINESS_OBJECTIVE_RE.search(text)


def catalog_followup_instruction(step_objective: str = "", plan_goal: str = "") -> str:
    """目录之后继续取业务数据。目录步骤改用计划目标，避免把取目录当成完成。"""
    objective = " ".join(str(step_objective or "").split())
    goal = " ".join(str(plan_goal or "").split())
    if catalog_only_objective(objective) and goal:
        objective = goal
    if len(objective) > 200:
        objective = objective[:200]
    quoted = f"本步目标是：{objective}。" if objective else ""
    return (
        "刚才的 openapi_http 只返回了接口目录。"
        f"{quoted}"
        "目录不是答案。从这份目录里选择能完成该目标的方法和路径，再调用 openapi_http 取得业务数据。"
        "不要再次获取目录，不要只复述接口名称，不要在取得业务数据前结束，也不要改用与该目标无关的接口。"
    )


def _looks_like_query_string(text: str) -> bool:
    return "=" in text


def _parse_query_string(text: str) -> Dict[str, Any]:
    raw = text[1:] if text.startswith("?") else text
    parsed = parse_qs(raw, keep_blank_values=True)
    values: Dict[str, Any] = {}
    for key, items in parsed.items():
        if not items:
            continue
        values[key] = items[-1] if len(items) == 1 else items
    return values


def _split_path_query(path: str) -> tuple[str, Dict[str, Any]]:
    text = str(path or "")
    if "?" not in text:
        return text, {}
    head, tail = text.split("?", 1)
    return head, _parse_query_string(tail)


def _object_params(value):
    # 部分模型会将 GET 参数对象再编码一层。仍按原合并顺序和授权规则处理。
    if isinstance(value, str) and value.lstrip().startswith("{"):
        try:
            parsed = json.loads(value)
        except (ValueError, RecursionError):
            return value
        if isinstance(parsed, dict):
            return parsed
    return value


def _merge_call_params(
    body: Optional[Dict[str, Any]],
    query: Any = None,
    params: Any = None,
    path_query: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    merged: Dict[str, Any] = {}
    if isinstance(path_query, dict):
        merged.update(path_query)
    if isinstance(params, dict):
        merged.update(params)
    elif isinstance(params, str) and _looks_like_query_string(params):
        merged.update(_parse_query_string(params))
    if isinstance(query, dict):
        merged.update(query)
    elif isinstance(query, str) and query.strip():
        if _looks_like_query_string(query):
            merged.update(_parse_query_string(query))
        elif "query" not in merged:
            merged["query"] = query
    if isinstance(body, dict):
        merged.update(body)
    return merged


def _query(body: Dict[str, Any]) -> str:
    pairs = []
    for key, value in body.items():
        if value is None:
            continue
        if isinstance(value, bool):
            text = "true" if value else "false"
        elif isinstance(value, (list, tuple)):
            items = [str(item) for item in value]
            name = str(key)
            # 混用两种写法时保留原字段名，避免合并后掩盖网关应报告的参数冲突。
            if items and name.endswith("[]"):
                pairs.extend((name, item) for item in items)
                continue
            if body.get(f"{name}[]") is None and any("," in item for item in items):
                pairs.extend((f"{name}[]", item) for item in items)
                continue
            text = ",".join(items)
        else:
            text = str(value)
        pairs.append((str(key), text))
    return urlencode(pairs, quote_via=quote)


def load_builtin_bearer() -> str:
    """读取已初始化的内置令牌。缺失、停用、过期或哈希不一致时不创建新行。"""
    try:
        secret = derive_builtin_secret()
    except BuiltinOpenApiTokenError as exc:
        raise BuiltinOpenApiTokenError(str(exc)) from exc
    row = SystemAPIToken.objects.filter(system_id=OPSPILOT_BUILTIN_SYSTEM_ID, name=OPSPILOT_BUILTIN_TOKEN_NAME).first()
    if row is None or not row.enabled:
        raise BuiltinOpenApiTokenError("内置 OpenAPI 令牌不可用")
    if row.expires_at is not None and row.expires_at <= timezone.now():
        raise BuiltinOpenApiTokenError("内置 OpenAPI 令牌不可用")
    if row.secret_hash != SystemAPIToken.hash_secret(secret):
        raise BuiltinOpenApiTokenError("内置 OpenAPI 令牌不可用")
    return secret


def send_gateway_request(method: str, url: str, headers: Dict[str, str], payload: Optional[bytes]) -> tuple[int, str]:
    request = Request(url, data=payload, headers=headers, method=method)
    limited = urlsplit(url).path.endswith(f"/openapi/v1/{HISTORY_PATH}")

    def read_body(response):
        raw = response.read(MAX_FILE_BYTES + 1) if limited else response.read()
        if limited and len(raw) > MAX_FILE_BYTES:
            raise BuiltinOpenApiTokenError("指标历史响应超过单次查询预算，请缩小查询范围。")
        return raw.decode("utf-8", errors="replace")

    try:
        with urlopen(request, timeout=30) as response:
            return response.status, read_body(response)
    except HTTPError as exc:
        with exc:
            return exc.code, read_body(exc)
    except URLError as exc:
        raise BuiltinOpenApiTokenError("OpenAPI 网关不可达") from exc


def _runtime_headers(identity: Dict[str, Any], model_headers: Optional[Dict[str, Any]]) -> Dict[str, str]:
    headers = {}
    if isinstance(model_headers, dict):
        for key, value in model_headers.items():
            if str(key).lower() in _LOCKED_HEADERS:
                continue
            headers[str(key)] = str(value)
    headers["Authorization"] = f"Bearer {identity['secret']}"
    headers["X-Bklite-Acting-User"] = f"{identity['user']}@{identity['domain']}"
    headers["X-Bklite-Acting-Team"] = str(identity["team"])
    headers["X-Bklite-Acting-Include-Children"] = "1" if identity["include_children"] else "0"
    return headers


def _trend_params(trends, payload_body):
    params = {key: value for key, value in payload_body.items() if key not in _QUERY_FIELDS and key != "report"}
    if trends is not None and trends.disk_full and params["metric"] == "disk_used_percent":
        params["threshold"] = 100
    return params


def _analyze_trend(trends, caller, payload_body, sent):
    def fetch_page(fields):
        url = f"{_gateway_base()}/openapi/v1/{HISTORY_PATH}?{_query(fields)}"
        status, text = send_gateway_request("GET", url, sent, None)
        payload = json.loads(text)
        if status != 200 or payload.get("result") is not True:
            raise ValueError(f"无法读取指标历史（HTTP {status}），请核对查询范围和权限。")
        return payload["data"]

    try:
        data = analyze_history(payload_body, fetch_page, overview=trends is None)
        summary = trends.remember(caller, payload_body, data) if trends is not None else chat_trend_summary(data)
    except (KeyError, TypeError, AttributeError, json.JSONDecodeError):
        return wrap_error("指标历史响应格式异常，无法分析趋势。")
    except (BuiltinOpenApiTokenError, ValueError) as exc:
        return wrap_error(str(exc))
    return wrap_success({"status": 200, "body": {"result": True, "data": {"result": True, "data": summary, "message": ""}}})


def invoke_openapi_http(
    method: str,
    path: str,
    body: Optional[Dict[str, Any]],
    headers: Optional[Dict[str, Any]],
    config: Optional[RunnableConfig],
    query: Any = None,
    params: Any = None,
    *,
    observation=False,
):
    try:
        caller = resolve_rpc_user_info(config, "OpenAPI")
        path_only, path_query = _split_path_query(path)
        relative = _normalize_path(path_only)
        verb = str(method or "").strip().upper()
        if verb not in _METHODS:
            return wrap_error("method 只接受 GET、POST、PUT、DELETE")
        secret = load_builtin_bearer()
    except BuiltinOpenApiTokenError as exc:
        return wrap_error(str(exc))
    except ValueError as exc:
        return wrap_error(str(exc))

    if observation and not is_query_endpoint(verb, relative):
        return wrap_error("任务跟踪只允许查询操作。")
    if verb == "GET":
        query, params = _object_params(query), _object_params(params)
    payload_body = _merge_call_params(body, query, params, path_query)
    prepared = prepare_job_call(config, verb, relative, payload_body, caller)
    if prepared.blocked is not None:
        return prepared.blocked
    payload_body = prepared.body if isinstance(prepared.body, dict) else {}
    policy_prepared = prepare_policy_call(config, verb, relative, payload_body, caller)
    if policy_prepared.blocked is not None:
        return policy_prepared.blocked
    payload_body = policy_prepared.body if isinstance(policy_prepared.body, dict) else {}
    blocked, payload_body = confirm_or_block(config, verb, relative, payload_body, caller)
    if blocked is not None:
        return blocked
    session_body = payload_body if isinstance(payload_body, dict) else {}
    payload_body = public_body(session_body)
    trends = active_store(config) if verb == "GET" and relative in {"monitor/metrics", HISTORY_PATH} else None
    history = verb == "GET" and relative == HISTORY_PATH
    managed_history = history and (trends is not None or _QUERY_FIELDS.isdisjoint(payload_body))
    if history and not managed_history and not _TREND_FIELDS.isdisjoint(payload_body):
        return wrap_error("趋势分析请省略时间和分页参数。查询原始点时请移除趋势分析参数。")
    if trends is not None or managed_history:
        key, alias = ("monitor_obj_id", "monitor_object_id") if relative != "monitor/metrics" else ("monitor_object_id", "monitor_obj_id")
        if key not in payload_body and alias in payload_body:
            payload_body[key] = payload_body.pop(alias)
        if not payload_body.get(key):
            return wrap_error(f"{relative} 需要 {key}。先用 monitor/objects 查监控对象。")
    sent = _runtime_headers({**caller, "secret": secret}, headers)
    if managed_history:
        if not payload_body.get("metric"):
            return wrap_error("monitor/metrics/history 需要 metric 指标名称。先用 monitor/metrics 查询。")
        # 文件可以比较多个原始窗口。只有趋势分析才统一选择时间范围和分页。
        raw_window = _WINDOW_FIELDS.issubset(payload_body) and _TREND_FIELDS.isdisjoint(payload_body)
        if not raw_window:
            trend_params = _trend_params(trends, payload_body)
            if trends is not None and trends.already_covered(trend_params):
                return wrap_error("本轮已取得此指标的报告明细，不能通过更换阈值或回看窗口补数。请沿用本轮统计并标明缺口。")
            return _analyze_trend(trends, caller, trend_params, sent)
    return _dispatch(config, verb, relative, session_body, payload_body, sent, caller, observation=observation)


def _dispatch(config, verb, relative, session_body, payload_body, sent, caller, *, observation=False):
    url = f"{_gateway_base()}/openapi/v1/{relative}"
    raw = None
    if verb == "GET":
        query = _query(payload_body)
        if query:
            url = f"{url}?{query}"
    else:
        raw = json.dumps(payload_body).encode("utf-8")
    if raw is not None:
        sent["Content-Type"] = "application/json"
    try:
        status, text = send_gateway_request(verb, url, sent, raw)
    except (BuiltinOpenApiTokenError, TimeoutError, OSError) as exc:
        if not is_query_endpoint(verb, relative):
            return {**wrap_error("未取得写入回执，请先核对原任务，禁止自动重试。"), "outcome_unknown": True}
        return wrap_error(str(exc) if isinstance(exc, BuiltinOpenApiTokenError) else "网关查询超时")
    if status >= 500 and not is_query_endpoint(verb, relative):
        return {**wrap_error("网关未确认写入结果，请先核对原任务，禁止自动重试。"), "outcome_unknown": True}
    try:
        parsed = json.loads(text) if text else {}
    except ValueError:
        parsed = {"raw": text}
    if not is_query_endpoint(verb, relative) and status < 400 and (not isinstance(parsed, dict) or not parsed or "raw" in parsed):
        return {**wrap_error("未收到可核实的写入回执，请核对原任务。"), "outcome_unknown": True}
    # 宿主查询先核对任务号，再发布结果。不要触发交互式查询的提问或定时调度。
    if observation:
        return wrap_success({"status": status, "body": parsed})
    if 200 <= status < 300:
        if verb == "GET" and relative == HISTORY_PATH and isinstance(parsed, dict) and parsed.get("result") is True:
            trends = active_store(config)
            if trends is not None:
                try:
                    trends.remember_history(caller, payload_body, parsed["data"])
                except (KeyError, TypeError, AttributeError):
                    return wrap_error("指标历史响应格式异常，无法记录报告范围。")
                except ValueError as exc:
                    return wrap_error(str(exc))
        parsed = after_job_response(config, verb, relative, session_body, parsed)
        parsed = after_policy_response(config, verb, relative, session_body, parsed)
    if isinstance(parsed, dict) and parsed.get("ask") is True:
        return {"success": True, "data": parsed}
    reply = {"status": status}
    if verb == "GET" and relative == _METRIC_RANGE_PATH and 200 <= status < 300 and isinstance(parsed, dict) and parsed.get("result") is True:
        data = parsed.get("data")
        if isinstance(data, dict):
            batch = _metric_range_batch(data)
            if batch:
                reply["batch"] = batch
            if not batch or batch["status"] == "complete":
                _remember_metric_range(config, payload_body, data)
    return wrap_success({**reply, "body": parsed})


def _metric_range_batch(data: dict[str, Any]) -> dict[str, Any] | None:
    """区间批量查询由每项 result 表示成败，空序列仍是成功回执。"""
    items = data.get("items")
    if not isinstance(items, list):
        return None
    succeeded = [item for item in items if isinstance(item, dict) and item.get("result") is True]
    failed = len(items) - len(succeeded)
    return {
        "status": "failed" if not succeeded else "partial" if failed else "complete",
        "succeeded": len(succeeded),
        "failed": failed,
        "empty_series": sum(item.get("series") == [] for item in succeeded),
    }


def _remember_metric_range(config, request_body: dict[str, Any], data: dict[str, Any]) -> None:
    """成功的指标区间留给同轮预测工具，避免模型抄点。"""
    payload = _series_payload(data)
    if not payload.get("series"):
        return
    metric_id = data.get("metric_id")
    if metric_id in (None, "") and isinstance(request_body, dict):
        metric_id = request_body.get("metric_id")
    if metric_id in (None, ""):
        return
    record_monitor_metric_query(config, str(metric_id), _instance_ids(request_body, data), payload)


def _instance_ids(request_body: Dict[str, Any], data: Dict[str, Any]) -> list:
    body = request_body if isinstance(request_body, dict) else {}
    if isinstance(data.get("items"), list):
        ids = [str(item["instance_id"]) for item in data["items"] if item.get("instance_id") is not None]
        if ids:
            return ids
    many = body.get("instance_ids")
    if isinstance(many, str):
        many = [item.strip() for item in many.split(",") if item.strip()]
    if isinstance(many, (list, tuple)) and any(str(item).strip() for item in many):
        return [str(item).strip() for item in many if str(item).strip()]
    one = body.get("instance_id") or data.get("instance_id")
    if one in (None, ""):
        return []
    return [str(one)]


def _series_payload(data: Dict[str, Any]) -> Dict[str, Any]:
    if isinstance(data.get("series"), list):
        return data
    items = data.get("items")
    if not isinstance(items, list):
        return data
    series = []
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("series"), list):
            series.extend(item["series"])
    return {"series": series}


def is_http_query(args):
    if not isinstance(args, dict):
        return False
    path = _call_path({"args": args})
    # 此入口还可以登记定时检查，不继承调度能力。
    return path != "job-mgmt/job-detail" and is_query_endpoint(str(args.get("method") or "").strip().upper(), path)


def is_builtin_http(tool):
    return getattr(tool, "name", None) == "openapi_http" and getattr(tool, "func", None) is openapi_http.func and not getattr(tool, "coroutine", None)


def _tool_result(result):
    if isinstance(result, dict) and result.get("outcome_unknown") is True:
        return result, {"outcome_unknown": True}
    data = result.get("data") if isinstance(result, dict) else None
    if isinstance(data, dict) and data.get("job_confirmation_id"):
        visible = dict(data)
        marker = {
            "id": visible.pop("job_confirmation_id"),
            "question": visible.get("question"),
            "options": visible.get("options") or [],
            "method": visible.get("method"),
            "path": visible.get("path"),
        }
        return visible, {"job_confirmation": marker, "user_input_request": {"question": marker["question"], "options": marker["options"]}}
    if isinstance(data, dict) and data.get("ask") is True:
        return data, {"user_input_request": {"question": data.get("question"), "options": data.get("options") or []}}
    body = data.get("body") if isinstance(data, dict) else None
    inner = body.get("data") if isinstance(body, dict) else None
    task_id = None
    if isinstance(inner, dict):
        task_id = inner.get("task_id") or inner.get("execution_id")
    elif isinstance(body, dict):
        task_id = body.get("task_id")
    if task_id not in (None, "", 0, "0") and result.get("success") is True and 200 <= data.get("status", 0) < 300 and body.get("result") is True:
        return result, {"task_id": task_id}
    return result, None


OPENAPI_QUERY_DESCRIPTION = (
    "调用 OpenAPI 网关。用 tool_search 按接口用途或路径查找授权接口和参数，未取得定义时再 GET system-mgmt/openapi-catalog。"
    "method、path、body 由你填写。GET 参数放在 body，若写成 query 或 params 也会发出。"
    "不要填写用户、组织、子组织或令牌。"
    "分页结果中的 index 是精简索引。分析和统计用 coverage.records_path 指向的本页原始记录或服务端汇总。"
    "趋势分析用 GET monitor/metrics/history，body 只填 monitor_obj_id、metric 和可选 instance_ids、lookback_days、horizon_days、threshold。"
    "不填时间和分页，工具自动按授权分页并在本地估算每日变化和达阈时间。样本不足标为未知。"
    "普通查询需要历史原始点时显式填写 start、end、step。"
    "告警条件从 GET monitor/policy-admin/condition-metrics 选已有指标，不要用 GET monitor/metrics 编写条件。"
)


@tool(
    response_format="content_and_artifact",
    description=(
        OPENAPI_QUERY_DESCRIPTION + "需要执行时直接提交合法草稿，由平台统一确认并跟踪有查询契约的异步任务。不要用 request_user_choice 重复确认，也不要自行添加确认字段。"
        "脚本、Playbook、文件分发和监控策略保存会先出示确认卡。用户选择确认执行后才会发出请求。"
        "修改监控策略前先 POST monitor/policy-admin/preview。保存用 POST monitor/policy-admin/apply。"
    ),
)
def openapi_http(
    method: str,
    path: str,
    body: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, Any]] = None,
    query: Any = None,
    params: Any = None,
    config: RunnableConfig = None,
):
    result = invoke_openapi_http(method, path, body, headers, config, query=query, params=params)
    content, artifact = _tool_result(result)
    if _call_path({"args": {"path": path}}) in {"job-mgmt/target-search", "job-mgmt/targets"}:
        scope = (config or {}).get("configurable", {})
        if artifact and artifact.get("user_input_request") and scope.get("_http_target_options"):
            artifact["job_target_options"] = scope.pop("_http_target_options")
        data = result.get("data") or {}
        envelope = data.get("body") or {}
        if data.get("status") == 200 and isinstance(envelope, dict) and envelope.get("result") is True:
            candidates = target_candidates(envelope.get("data"))
            if len(candidates) == 1:
                artifact = {"job_target": candidates[0]}
    return content, artifact
