"""工具与技能脚本失败分型。无 langchain 依赖，供宿主判断是否需要停止调用。"""

from __future__ import annotations

import json
import re
from typing import Any

from apps.core.utils.nats_reply_budget import REPLY_TOO_LARGE_MESSAGE

POLICY_RESULT_MARKER = "[OPSPILOT_POLICY]"
SKILL_RESULT_MARKER = "[OPSPILOT_SKILL_RESULT]"
SKILL_STOP_MARKER = "[OPSPILOT_SKILL_STOP]"

_POLICY_GUIDANCE_MARKERS = (
    POLICY_RESULT_MARKER,
    SKILL_STOP_MARKER,
    SKILL_RESULT_MARKER,
    "当前不可用。不要用 read_file",
    "不要用 read_file/ls/grep 扫技能包",
)

# 扫包拒绝、成功/改命令提示：正文不拿去分型。脚本失败（含 401）要分型，故不含「脚本失败」。
_CONTROL_GUIDANCE_MARKERS = (
    POLICY_RESULT_MARKER,
    SKILL_STOP_MARKER,
    "当前不可用。不要用 read_file",
    "不要用 read_file/ls/grep 扫技能包",
)
_SKILL_CONTROL_RESULT_HINTS = (
    "已成功返回数据",
    "已成功结束且无匹配数据",
    "脚本不存在",
    "参数错误",
    "被沙箱拒绝",
    "禁止 read_file/ls/grep 扫技能包",
    "不要再用 cat/ls/grep/echo 探测",
)


def is_policy_guidance(content: Any) -> bool:
    """可见性拦截 / 停手提示：不是工具硬失败，不应触发错误处理。"""
    text = str(content or "")
    if not text:
        return False
    return any(marker in text for marker in _POLICY_GUIDANCE_MARKERS)


def is_control_guidance(content: Any) -> bool:
    """扫包/停手/成功/改命令：不算凭据类失败。脚本失败正文仍要分型。"""
    text = str(content or "")
    if not text:
        return False
    if any(marker in text for marker in _CONTROL_GUIDANCE_MARKERS):
        return True
    if SKILL_RESULT_MARKER in text and any(hint in text for hint in _SKILL_CONTROL_RESULT_HINTS):
        return True
    return False


def is_skill_policy_guidance(content: Any) -> bool:
    """兼容旧名。"""
    return is_policy_guidance(content)


def _envelope_http_status(payload: Any) -> int | None:
    if not isinstance(payload, dict):
        return None
    data = payload.get("data")
    raw = data.get("status") if isinstance(data, dict) and "status" in data else payload.get("status")
    if isinstance(raw, bool) or not isinstance(raw, int):
        return None
    return raw


def _payload_has_error(payload: dict[str, Any]) -> bool:
    err = payload.get("error")
    return err not in (None, "", [], {})


def _is_retrieved_tool_text(content: Any) -> bool:
    text = str(content or "").strip()
    if not text:
        return False
    first = text.splitlines()[0]
    if re.match(r"\d+(?:\.\d+)?\t", first):
        return True
    return bool(re.match(r"(?:/|[A-Za-z]:[\\/]).*:", first))


def openapi_result_success(text: str) -> bool | None:
    """只有网关与业务状态均确认成功的回执可复用。交互或无法确认的结果返回 None。"""
    try:
        payload = json.loads(text)
    except (TypeError, ValueError, RecursionError):
        return None
    if not isinstance(payload, dict):
        return None
    if payload.get("success") is False or _payload_has_error(payload):
        return False
    data = payload.get("data")
    if not isinstance(data, dict) or data.get("ask") is True:
        return None
    status = _envelope_http_status(payload)
    if status is not None and status >= 400:
        return False
    body = data.get("body")
    if not isinstance(body, dict) or body.get("ask") is True:
        return None
    if body.get("result") is False or body.get("success") is False:
        return False
    batch = data.get("batch")
    if isinstance(batch, dict) and batch.get("status") != "complete":
        return False if batch.get("status") == "failed" else None
    if payload.get("success") is True and "status" in data and status is not None and 200 <= status < 300 and body.get("result") is True:
        return True
    return None


def is_tool_result_failure(content: Any, status: str = "") -> bool:
    """识别工具硬失败与 JSON 软失败（如 {"error": "..."}）。"""
    if is_policy_guidance(content):
        return False
    if str(status or "").lower() == "error":
        return True

    if content is None:
        return False

    payload = content if isinstance(content, dict) else None
    if payload is None:
        text = str(content).strip()
        if not text:
            return False
        lowered = text.casefold()
        if lowered.startswith(("error", "exception")):
            return True
        if text[0] not in "{[":
            return False
        try:
            parsed = json.loads(text)
        except Exception:
            return False
        if not isinstance(parsed, dict):
            return False
        payload = parsed

    if _payload_has_error(payload):
        return True
    return _envelope_http_status(payload) in {401, 403}


TOOL_FAILURE_AUTHN = "authn"
TOOL_FAILURE_AUTHZ = "authz"
TOOL_FAILURE_CONFIG = "config"
TOOL_FAILURE_INTERNAL = "internal"
TOOL_FAILURE_OTHER = "other"
TOOL_FAILURE_REPAIRABLE = "repairable"

# 与 chat.plannedStep.abortedByCredentials 同一句。配置正则认不出它。
CHAT_VAULT_STOP_ZH = "步骤因凭据、权限或配置失败已中止"
CHAT_VAULT_STOP_EN = "Step aborted due to credentials, permissions or configuration"
_CHAT_VAULT_STOPS = (CHAT_VAULT_STOP_ZH, CHAT_VAULT_STOP_EN)


def chat_vault_stop_sentence(locale: str | None = None) -> str:
    if str(locale or "").lower().startswith("zh"):
        return CHAT_VAULT_STOP_ZH
    return CHAT_VAULT_STOP_EN


def chat_vault_stop_in(text: str) -> str:
    if not text:
        return ""
    for sentence in _CHAT_VAULT_STOPS:
        if sentence in text:
            return sentence
    return ""


_AUTHN_FAILURE_RE = re.compile(
    r"\b401\b|unauthorized|invalid[_\s-]token|\binvalid token\b|"
    r"expired[_\s-]token|\bexpired token\b|"
    r"invalid[_\s-]?credentials|bad[_\s-]?credentials|invalid certificate|"
    r"certificate expired|x509|authentication failed|鉴权失败",
    re.I,
)
_AUTHZ_FAILURE_RE = re.compile(
    r"\b403\b|forbidden|permission denied|access denied|没有权限|未授权",
    re.I,
)
_AUTHN_WORD_RE = re.compile(
    r"unauthorized|invalid[_\s-]token|\binvalid token\b|"
    r"expired[_\s-]token|\bexpired token\b|"
    r"invalid[_\s-]?credentials|bad[_\s-]?credentials|invalid certificate|"
    r"certificate expired|x509|authentication failed|鉴权失败",
    re.I,
)
_AUTHZ_WORD_RE = re.compile(
    r"forbidden|permission denied|access denied|没有权限|未授权",
    re.I,
)
_INTERNAL_FAILURE_RE = re.compile(
    r"AttributeError|TypeError|NameError|ImportError|ModuleNotFoundError|" r"SyntaxError|IndentationError|Traceback \(most recent call last\)",
)
_CONFIG_FAILURE_RE = re.compile(
    r"connection_failed|无法加载\s*kubernetes|请检查 kubeconfig|api server|"
    r"CredentialValidationError|(?:host|url) is required|"
    r"No \w+ instances configured|"
    r"decrypt failed|Failed to decrypt|InvalidToken|解密失败",
    re.I,
)


def _tool_failure_payload(content: Any) -> dict | None:
    if isinstance(content, dict):
        return content
    if not isinstance(content, str):
        return None
    text = content.strip()
    candidates = [text]
    marker = "执行失败:"
    if marker in text:
        candidates.append(text.split(marker, 1)[1].strip())
    for item in candidates:
        if not item.startswith("{"):
            continue
        try:
            payload = json.loads(item)
        except (ValueError, TypeError):
            continue
        if isinstance(payload, dict):
            return payload
    return None


def tool_failure_class(content: Any) -> str:
    payload = _tool_failure_payload(content)
    if not payload:
        return ""
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    value = data.get("failureClass") or payload.get("failureClass")
    return str(value) if value else ""


def is_repairable_tool_failure(content: Any) -> bool:
    return tool_failure_class(content) == TOOL_FAILURE_REPAIRABLE


def _tool_failure_text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, dict):
        parts = [content.get("error"), content.get("message"), content.get("suggestion")]
        dumped = json.dumps(content, ensure_ascii=False)
        return " ".join(str(part) for part in (*parts, dumped) if part)
    return str(content)


def classify_tool_failure_kind(content: Any, status: str = "", *, child_process: bool = False) -> str:
    """把工具/技能脚本失败分成凭据/权限/配置/其它，供外层决定是否停止调用。"""
    if not child_process and is_control_guidance(content):
        return TOOL_FAILURE_OTHER
    if is_repairable_tool_failure(content):
        return TOOL_FAILURE_OTHER
    # 这句现有中止文案不匹配配置正则。先认它，避免落成其它类型后继续执行。
    if chat_vault_stop_in(_tool_failure_text(content)):
        return TOOL_FAILURE_CONFIG
    payload = _tool_failure_payload(content)
    envelope_status = _envelope_http_status(payload)
    if envelope_status == 401:
        return TOOL_FAILURE_AUTHN
    if envelope_status == 403:
        return TOOL_FAILURE_AUTHZ
    if str(status or "").lower() != "error" and isinstance(payload, dict) and payload.get("success") is True and not is_tool_result_failure(payload):
        return TOOL_FAILURE_OTHER
    # 读文件和 grep 的成功正文可以带 401/403。纯文本权限失败仍要分型。
    if (
        str(status or "").lower() == "success"
        and _is_retrieved_tool_text(content)
        and not is_tool_result_failure(content, status)
        and SKILL_RESULT_MARKER not in _tool_failure_text(content)
    ):
        return TOOL_FAILURE_OTHER
    text = _tool_failure_text(content)
    truncated_json = payload is None and _looks_like_truncated_json(content)
    if truncated_json:
        # 截断回执里的组件编号可能是 401/403，不能据此当成权限失败。
        if _AUTHN_WORD_RE.search(text):
            return TOOL_FAILURE_AUTHN
        if _AUTHZ_WORD_RE.search(text):
            return TOOL_FAILURE_AUTHZ
    elif _AUTHN_FAILURE_RE.search(text):
        return TOOL_FAILURE_AUTHN
    elif _AUTHZ_FAILURE_RE.search(text):
        return TOOL_FAILURE_AUTHZ
    # 应用 previous 日志常带 Traceback；只有工具硬失败才算实现异常。
    if not child_process and _INTERNAL_FAILURE_RE.search(text) and is_tool_result_failure(content, status):
        return TOOL_FAILURE_INTERNAL
    if _CONFIG_FAILURE_RE.search(text):
        return TOOL_FAILURE_CONFIG
    return TOOL_FAILURE_OTHER


def _looks_like_truncated_json(content: Any) -> bool:
    text = content.strip() if isinstance(content, str) else ""
    if not text:
        return False
    marker = "执行失败:"
    if marker in text:
        text = text.split(marker, 1)[1].strip()
    return text.startswith("{") or text.startswith("[")


def is_non_replanable_tool_failure(content: Any, status: str = "", *, child_process: bool = False) -> bool:
    """旧名称。终态失败不能靠再规划同一调用修好。"""
    return is_terminal_tool_failure(content, status, child_process=child_process)


def is_terminal_tool_failure(content: Any, status: str = "", *, child_process: bool = False) -> bool:
    """凭据、权限、连接配置或实现异常无法通过重复调用修正，应直接收口告诉用户。

    技能脚本失败常带 [OPSPILOT_SKILL_RESULT]，仍按同一套分型；扫包/成功/改命令提示除外。
    """
    if (not child_process and is_control_guidance(content)) or is_repairable_tool_failure(content):
        return False
    return classify_tool_failure_kind(content, status, child_process=child_process) in {
        TOOL_FAILURE_AUTHN,
        TOOL_FAILURE_AUTHZ,
        TOOL_FAILURE_CONFIG,
        TOOL_FAILURE_INTERNAL,
    }


UNRECOVERABLE_SKILL_RESULT_HINT = f"{SKILL_RESULT_MARKER} 连接、凭据、权限或脚本实现失败，禁止重试。" "把错误原样告诉用户并结束，不要改参，不要 read_file。"

MISSING_PARAMS_CHOICE_HINT = (
    "工具因缺少必要参数失败，这不是系统故障。" "必须立即调用 request_user_choice，用选项让用户补全缺失信息" "（查询对象、时间范围、看 CPU/内存/磁盘还是告警等）。" "禁止编造 uvx、python -m、白名单命令或其他替代排查方案，禁止换其他工具盲猜。"
)

# 查询缺参：走选择器。namespace 仍留给 K8s 反查；host/url 走配置失败。
# 覆盖服务端中文缺参文案（如 monitor 的「instance_ids 不能为空」「必须是列表」），
# 否则这类错误落进「失败但不缺参」灰区，既不追问也不换参，只会反复空参重试。
_MISSING_PARAMS_RE = re.compile(
    r"missing parameters|missing required|field required|"
    r"缺少必要(?:的)?(?:检索)?参数|"
    r"\b(?:monitor_obj_id|metric|instance_id|instance_ids|search|model_id|"
    r"start|end|query|alert_id)\s+is required\b|"
    r"\b(?:monitor_obj_id|metric|instance_id|instance_ids|search|model_id|"
    r"start|end|query|alert_id)\b.{0,8}(?:不能为空|不可为空|必须提供|必填|不能同时为空)|"
    r"(?:不能为空|不可为空|必须提供|必填).{0,8}\b(?:monitor_obj_id|metric|instance_id|instance_ids|"
    r"search|model_id|start|end|query|alert_id)\b|"
    r"\b(?:instance_ids|instance_id|monitor_obj_id|metric|search|model_id|alert_id)\s*"
    r"(?:必须|须)是列表\b",
    re.I,
)


def is_missing_tool_params_failure(content: Any, status: str = "") -> bool:
    """工具/校验因查询必填参数缺失失败，应问用户而不是换工具或编 CLI。"""
    if is_terminal_tool_failure(content, status) or is_repairable_tool_failure(content):
        return False
    text = _tool_failure_text(content)
    if not text:
        return False
    return bool(_MISSING_PARAMS_RE.search(text))


def _coverage_int(value: Any) -> int | None:
    if isinstance(value, bool) or value in (None, ""):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value)
    return None


_PAGE_ROW_KEYS = ("items", "insts", "results", "entries", "data")


def _page_rows(node: dict[str, Any]) -> list[Any] | None:
    for key in _PAGE_ROW_KEYS:
        rows = node.get(key)
        if isinstance(rows, list):
            return rows
    return None


def _has_page_fields(node: dict[str, Any]) -> bool:
    page = _coverage_int(node.get("page"))
    page_size = _coverage_int(node.get("page_size"))
    total = _coverage_int(node.get("count"))
    if total is None:
        total = _coverage_int(node.get("total"))
    return page is not None and page_size is not None and total is not None


def find_paginated_rows(node: Any, depth: int = 0) -> tuple[list[Any], dict[str, Any]] | None:
    """找到带 page、page_size 和总数的那一层列表。OpenAPI 结果会再包一层 body。"""
    if depth > 6 or not isinstance(node, dict):
        return None
    rows = _page_rows(node)
    if rows is not None and _has_page_fields(node):
        return rows, node
    for key, value in node.items():
        if key in {"coverage", "index"}:
            continue
        found = find_paginated_rows(value, depth + 1)
        if found is not None:
            return found
    return None


_RECORD_ROW_KEYS = ("items", "insts", "results", "entries", "instances", "list")


def find_record_rows(node: Any, depth: int = 0) -> tuple[list[Any], dict[str, Any]] | None:
    """找到记录列表。分页字段可以没有，日志检索这类结果只有 items 和 limit。"""
    if depth > 6 or not isinstance(node, dict):
        return None
    for key in _RECORD_ROW_KEYS:
        rows = node.get(key)
        if isinstance(rows, list):
            return rows, node
    for key, value in node.items():
        if key in {"coverage", "index"}:
            continue
        found = find_record_rows(value, depth + 1)
        if found is not None:
            return found
    return None


def flatten_record(row: Any) -> Any:
    """把一层嵌套标量摊到记录上，索引才能留下 host 这类字段。"""
    if not isinstance(row, dict):
        return row
    flat: dict[str, Any] = {}
    nested: list[dict[str, Any]] = []
    for key, value in row.items():
        if isinstance(value, dict):
            nested.append(value)
        else:
            flat[key] = value
    for group in nested:
        for key, value in group.items():
            if key not in flat and isinstance(value, (str, int, float, bool)):
                flat[key] = value
    return flat


_INDEX_FIELD_LIMIT = 2
_INDEX_VALUE_LIMIT = 40
_INDEX_SOURCE_LIMIT = 80


def _add_index_field(item: dict[str, Any], key: Any, value: Any) -> bool:
    if not isinstance(key, str) or not key.strip() or key in item:
        return False
    if isinstance(value, bool) or isinstance(value, (int, float)):
        item[key] = value
        return True
    if isinstance(value, str):
        text = " ".join(value.split())
        if text and len(text) <= _INDEX_SOURCE_LIMIT:
            item[key] = text[:_INDEX_VALUE_LIMIT]
            return True
    return False


def _index_row(row: Any) -> dict[str, Any] | None:
    nested_groups = [value for value in row.values() if isinstance(value, dict)] if isinstance(row, dict) else []
    row = flatten_record(row)
    if not isinstance(row, dict):
        text = " ".join(str(row).split())
        return {"value": text[:_INDEX_VALUE_LIMIT]} if text else None
    item: dict[str, Any] = {}
    for group in nested_groups:
        for key, value in group.items():
            _add_index_field(item, key, value)
    top_added = 0
    for key, value in row.items():
        if key in item:
            continue
        if _add_index_field(item, key, value):
            top_added += 1
        if top_added >= _INDEX_FIELD_LIMIT:
            break
    return item or None


def page_index(rows: list[Any]) -> list[dict[str, Any]]:
    index = []
    for row in rows:
        item = _index_row(row)
        if item is not None:
            index.append(item)
    return index


def _with_page_front(payload: dict[str, Any], coverage: dict[str, Any], rows: list[Any]) -> dict[str, Any]:
    # 大结果预览从 coverage 开始。只标记本次实际取到的列表，不从相似的字段名猜路径。
    data = payload.get("data")
    body = data.get("body") if isinstance(data, dict) else None
    page = body.get("data") if isinstance(body, dict) else None
    if isinstance(page, dict):
        for key, value in page.items():
            if value is rows:
                coverage["records_path"] = f"data.body.data.{key}"
                break
    ordered: dict[str, Any] = {"coverage": coverage, "index": page_index(rows)}
    for key, value in payload.items():
        if key not in {"coverage", "index"}:
            ordered[key] = value
    payload.clear()
    payload.update(ordered)
    return payload


def _coverage_sources(payload: dict[str, Any]) -> tuple[list[Any] | None, list[dict[str, Any]]]:
    data = payload.get("data")
    sources = [payload]
    if isinstance(data, dict):
        sources.insert(0, data)
        for key in ("items", "insts", "results", "data"):
            rows = data.get(key)
            if isinstance(rows, list):
                return rows, sources
        nested = find_paginated_rows(data)
        if nested is not None:
            rows, page = nested
            return rows, [page, data, payload]
    if isinstance(data, list):
        return data, sources
    return None, sources


def _coverage_field(sources: list[dict[str, Any]], *keys: str) -> int | None:
    for source in sources:
        for key in keys:
            if key not in source:
                continue
            number = _coverage_int(source.get(key))
            if number is not None:
                return number
    return None


def attach_coverage(payload: dict[str, Any]) -> dict[str, Any]:
    """补上这次拿回多少、一共多少、下一片参数。不判断目标是否已经满足。"""
    if payload.get("success") is False and REPLY_TOO_LARGE_MESSAGE in str(payload.get("error") or ""):
        payload["coverage"] = {"returned": 0, "delivered": False, "shrink": ["page_size", "limit"]}
        return payload
    rows, sources = _coverage_sources(payload)
    if rows is None:
        located = find_record_rows(payload)
        if located is None:
            return payload
        rows, container = located
        sources = [container, payload]
    total = _coverage_field(sources, "count", "total")
    page = _coverage_field(sources, "page")
    page_size = _coverage_field(sources, "page_size")
    if total is None or page is None or page_size is None or page < 1 or page_size < 1:
        limit = _coverage_field(sources, "limit")
        if isinstance(sources[0].get("aggregation"), dict) and not rows:
            return payload
        if "next_cursor" in sources[0]:
            coverage = {"returned": len(rows), "delivered": True, "has_next": bool(sources[0]["next_cursor"])}
            if limit is not None:
                coverage["limit"] = limit
            return _with_page_front(payload, coverage, rows)
        if limit is None or limit < 1:
            return payload
        coverage = {
            "returned": len(rows),
            "limit": limit,
            "delivered": True,
            "truncated": len(rows) >= limit,
        }
        return _with_page_front(payload, coverage, rows)
    coverage: dict[str, Any] = {
        "returned": len(rows),
        "total": total,
        "delivered": True,
        "has_next": page * page_size < total,
    }
    if coverage["has_next"]:
        coverage["next"] = {"page": page + 1}
    return _with_page_front(payload, coverage, rows)


def is_undelivered_slice(content: Any) -> bool:
    """这一片没有送达。模型可以缩小后再调同一个工具，允许继续执行。"""
    payload = content if isinstance(content, dict) else None
    if payload is None and isinstance(content, str):
        text = content.strip()
        if text.startswith("{"):
            try:
                parsed = json.loads(text)
            except (ValueError, TypeError):
                parsed = None
            if isinstance(parsed, dict):
                payload = parsed
        elif REPLY_TOO_LARGE_MESSAGE in text:
            return True
    if not isinstance(payload, dict):
        return False
    coverage = payload.get("coverage")
    if isinstance(coverage, dict) and coverage.get("delivered") is False:
        return True
    return payload.get("success") is False and REPLY_TOO_LARGE_MESSAGE in str(payload.get("error") or "")


def wrap_tool_error_payload(message: str) -> dict[str, Any]:
    payload: dict[str, Any] = {"success": False, "error": message}
    if is_missing_tool_params_failure(message):
        payload["_next_step_hint"] = MISSING_PARAMS_CHOICE_HINT
    return attach_coverage(payload)


def _message_is_tool_result(message: Any) -> bool:
    if getattr(message, "type", "") == "tool":
        return True
    return type(message).__name__ == "ToolMessage"


_JOB_SCRIPT_FENCE = re.compile(r"^[ \t]*```(?:shell|bash|sh|python3?|powershell|pwsh|bat|cmd)[ \t]*\n.+?^[ \t]*```[ \t]*$", re.I | re.M | re.S)
_ASK_TO_RUN = re.compile(r"^[ \t]*(?:请确认|是否(?:确认)?|please confirm)[^\n]*(?:执行|运行|execute|run)", re.I | re.M)
_SCRIPT_TEXT_ONLY = re.compile(
    r"(?:只|仅)(?:需(?:要)?|要)?(?:给我|生成|提供|输出|展示)?(?:脚本|代码)(?:文本|内容)?"
    r"|(?:只|仅)(?:需(?:要)?)?(?:解释|分析)(?:脚本|代码|这段)|(?:不要|无需|不用)(?:实际)?(?:执行|运行)(?:[。，,；;！!\s]|$)"
    r"|^(?:请|帮我)?(?:解释|解读|分析)(?:一下)?(?:这段|这个|以下|下面的)?(?:代码|脚本)"
    r"|\b(?:code|script) only\b|\bdo not (?:execute|run)\b|^(?:please )?explain (?:this|the) (?:code|script)\b",
    re.I,
)


def is_script_text_only_request(user_request: str) -> bool:
    return bool(_SCRIPT_TEXT_ONLY.search(user_request))


def is_unissued_job_confirmation(text: str, user_request: str) -> bool:
    """识别执行步骤在正文里写出的确认请求，只看脚本代码块之外的提问。"""
    if is_script_text_only_request(user_request):
        return False
    prose, script_count = _JOB_SCRIPT_FENCE.subn("\n", text)
    return bool(script_count and _ASK_TO_RUN.search(prose))


def _tool_call_targets(messages: list[Any] | tuple[Any, ...] | None) -> dict[str, tuple[str, str]]:
    targets: dict[str, tuple[str, str]] = {}
    for message in messages or ():
        for call in getattr(message, "tool_calls", None) or []:
            if not isinstance(call, dict):
                continue
            call_id = str(call.get("id") or "")
            if not call_id:
                continue
            args = call.get("args")
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except (TypeError, ValueError):
                    args = {}
            path = ""
            if isinstance(args, dict):
                path = str(args.get("path") or "")
                if "?" in path:
                    path = path.split("?", 1)[0]
            targets[call_id] = (str(call.get("name") or ""), path)
    return targets


def _tool_result_succeeded(message: Any) -> bool:
    content = getattr(message, "content", None)
    status = getattr(message, "status", "") or ""
    if is_missing_tool_params_failure(content, status):
        return False
    payload = content if isinstance(content, dict) else None
    if payload is None and isinstance(content, str):
        text = content.strip()
        if text.startswith("{"):
            try:
                parsed = json.loads(text)
            except (TypeError, ValueError):
                parsed = None
            if isinstance(parsed, dict):
                payload = parsed
    if isinstance(payload, dict):
        if payload.get("success") is False:
            return False
        data = payload.get("data")
        if isinstance(data, dict):
            code = data.get("status")
            if isinstance(code, int) and code >= 400:
                return False
            body = data.get("body")
            if isinstance(body, dict) and body.get("result") is False:
                return False
    return not is_tool_result_failure(content, status)


def step_has_unasked_missing_params(messages: list[Any] | tuple[Any, ...] | None) -> bool:
    """步骤报告缺参且本步尚未发出提问，执行器应继续询问。同路径后来查成功的，不再追问。"""
    # pending_question 依赖 LangChain；本模块被无 LangChain 的技能执行器导入，故延迟到调用时。
    from apps.opspilot.utils.pending_question import messages_include_terminal_choice

    rows = list(messages or ())
    if messages_include_terminal_choice(rows):
        return False
    targets = _tool_call_targets(rows)
    for index, message in enumerate(rows):
        if not _message_is_tool_result(message):
            continue
        if not is_missing_tool_params_failure(getattr(message, "content", None), getattr(message, "status", "") or ""):
            continue
        call_id = str(getattr(message, "tool_call_id", "") or "")
        name, path = targets.get(call_id, (str(getattr(message, "name", "") or ""), ""))
        recovered = False
        for later in rows[index + 1 :]:
            if not _message_is_tool_result(later):
                continue
            later_id = str(getattr(later, "tool_call_id", "") or "")
            later_name, later_path = targets.get(later_id, (str(getattr(later, "name", "") or ""), ""))
            if later_name != name:
                continue
            if path and later_path and later_path != path:
                continue
            if _tool_result_succeeded(later):
                recovered = True
                break
        if not recovered:
            return True
    return False


def unrecoverable_skill_result_hint(text: str) -> str | None:
    """技能脚本 stdout 若是凭据/配置/实现异常，返回禁止重试提示。"""
    if is_terminal_tool_failure(text or ""):
        return UNRECOVERABLE_SKILL_RESULT_HINT
    return None
