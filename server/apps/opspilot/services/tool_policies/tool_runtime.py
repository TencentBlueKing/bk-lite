from __future__ import annotations

import json
import os
import re
import shlex
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from apps.opspilot.metis.llm.common.job_target_choice import selected_job_targets
from apps.opspilot.metis.llm.common.tool_failure import POLICY_RESULT_MARKER, is_tool_result_failure, openapi_result_success
from apps.opspilot.metis.llm.common.tool_input import tool_input_request
from apps.opspilot.services.python_sandbox.result_backend import RESULT_READ_TOOLS
from apps.opspilot.services.workflow_attachment_service import MINIO_CONNECTION_FAILURE_MESSAGE
from apps.opspilot.utils.pending_question import CLEARED_TOOL_RESULT_PLACEHOLDER, EXPIRED_RESULT_FILE, job_confirmation_owner


def _canonical_tool_args(args: Any) -> str:
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            return args
    try:
        return json.dumps(args if args is not None else {}, sort_keys=True, ensure_ascii=False, default=str)
    except TypeError:
        return str(args)


_SERVICE_UNREACHABLE_RE = re.compile(
    r"HTTPConnectionPool|Max retries exceeded|Failed to establish a new connection|"
    r"NewConnectionError|WinError 10061|ConnectionRefusedError|"
    r"Name or service not known|nodename nor servname|Temporary failure in name resolution|"
    r"Connection aborted|RemoteDisconnected|ConnectTimeoutError|"
    r"目标计算机积极拒绝|由于目标计算机积极拒绝",
    re.I,
)
_EMPTY_LIST_KEYS = ("items", "results", "rows", "series", "list", "logs", "alerts", "instances", "result")
_EMPTY_COUNT_KEYS = ("count", "total", "hits", "total_count", "hit_count")


def _series_matched_is_zero(value: dict) -> bool:
    """Prometheus stats.seriesMatched 为 0。布尔值不算计数。"""
    stats = value.get("stats")
    if not isinstance(stats, dict) or "seriesMatched" not in stats:
        return False
    matched = stats["seriesMatched"]
    if isinstance(matched, bool):
        return False
    if matched == 0 or matched == "0":
        return True
    return isinstance(matched, str) and matched.isdigit() and int(matched) == 0


def _has_nonempty_tracked_list(value: Any) -> bool:
    """本层或嵌套 data 里，空列表键对应的列表是否有元素。"""
    if isinstance(value, list):
        return bool(value)
    if not isinstance(value, dict):
        return False
    for key in _EMPTY_LIST_KEYS:
        item = value.get(key)
        if isinstance(item, list) and item:
            return True
    nested = value.get("data")
    if nested is not value:
        return _has_nonempty_tracked_list(nested)
    return False


def _explicit_empty(value: Any) -> bool:
    """只认明确的空列表、0 计数，或 stats.seriesMatched=0。有 result 键但列表非空不算空。"""
    if isinstance(value, list):
        return len(value) == 0
    if not isinstance(value, dict):
        return False
    nested = value.get("data")
    if nested is not value and isinstance(nested, (list, dict)) and _explicit_empty(nested):
        return True
    saw = False
    for key in _EMPTY_LIST_KEYS:
        item = value.get(key)
        if isinstance(item, list):
            saw = True
            if item:
                return False
    for key in _EMPTY_COUNT_KEYS:
        raw = value.get(key)
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            continue
        saw = True
        if raw > 0:
            return False
    if _series_matched_is_zero(value) and not _has_nonempty_tracked_list(value):
        return True
    return saw


def _is_empty_success(content: str) -> bool:
    if is_tool_result_failure(content):
        return False
    try:
        payload = json.loads(str(content or ""))
    except json.JSONDecodeError:
        return False
    if not isinstance(payload, dict):
        return False
    if payload.get("success") is False or payload.get("result") is False or payload.get("error"):
        return False
    if "data" in payload:
        return _explicit_empty(payload.get("data"))
    return _explicit_empty(payload)


def _is_service_unreachable(content: str) -> bool:
    """下游服务连不上。成功结果里出现的 connection refused 字样不算。"""
    text = str(content or "")
    if text.strip() == MINIO_CONNECTION_FAILURE_MESSAGE:
        return True
    if not is_tool_result_failure(content):
        return False
    if MINIO_CONNECTION_FAILURE_MESSAGE in text:
        return True
    return _SERVICE_UNREACHABLE_RE.search(text) is not None


def _retry_denial(name: str, call_id: str, content: str) -> ToolMessage:
    return ToolMessage(content=content, tool_call_id=call_id, name=name, status="error")


def _is_finished_tool_result(message: Any) -> bool:
    """工具可能返回了提问，等用户回答后才有可供重试策略判断的执行结果。"""
    return isinstance(message, ToolMessage) and tool_input_request(message) is None


def _empty_result_scope(args: dict, fields: dict) -> tuple[str, ...]:
    scope = []
    for field, aliases in fields.items():
        value = str(args.get(field) or "")
        scope.append(aliases.get(value, value))
    return tuple(scope)


def is_read_only_query(request: Any) -> bool:
    call = getattr(request, "tool_call", None) or {}
    if call.get("name") == "openapi_http":
        from apps.opspilot.metis.llm.tools.openapi_http import is_builtin_http, is_http_query

        return is_builtin_http(getattr(request, "tool", None)) and is_http_query(call.get("args") or {})
    metadata = getattr(getattr(request, "tool", None), "metadata", None) or {}
    return metadata.get("readOnlyHint") is True


def repeated_or_search_denial(request: Any) -> ToolMessage | None:
    """服务不可达时拦截同名调用。未指定范围的只读工具由同参成功策略去重。"""
    call = getattr(request, "tool_call", None) or {}
    name = str(call.get("name") or "")
    if not name:
        return None
    call_id = str(call.get("id") or "")
    metadata = getattr(getattr(request, "tool", None), "metadata", None) or {}
    scope_fields = metadata.get("empty_result_scope") or {}
    check_empty = bool(scope_fields) or (name != "openapi_http" and not is_read_only_query(request))
    current_scope = _empty_result_scope(call.get("args") or {}, scope_fields)
    prior_scopes = {}
    saw_empty = False
    for message in _request_messages(request):
        if scope_fields and isinstance(message, AIMessage):
            for previous in message.tool_calls:
                if previous["name"] == name:
                    prior_scopes[previous["id"]] = _empty_result_scope(previous["args"], scope_fields)
        if not _is_finished_tool_result(message):
            continue
        if str(getattr(message, "name", "") or "") != name:
            continue
        content = str(getattr(message, "content", "") or "")
        if POLICY_RESULT_MARKER in content:
            continue
        if _is_service_unreachable(content):
            return _retry_denial(
                name,
                call_id,
                f"{POLICY_RESULT_MARKER} 工具 {name} 调用的服务不可达。不要改参数重试，把失败原因告诉用户。",
            )
        if check_empty and _is_empty_success(content) and prior_scopes.get(message.tool_call_id, current_scope) == current_scope:
            saw_empty = True
    if saw_empty:
        return _retry_denial(
            name,
            call_id,
            f"{POLICY_RESULT_MARKER} 工具 {name} 在该查询范围内已成功返回空结果。空结果表示没有命中，不是参数错误。" "不要更换筛选条件重复查询同一范围，依据实际查询范围回答。",
        )
    return None


def terminal_success_denial(request: Any) -> ToolMessage | None:
    """工具结果已声明不要再次调用时，同名工具不再执行，参数变了也一样。"""
    call = getattr(request, "tool_call", None) or {}
    name = str(call.get("name") or "")
    if not name:
        return None
    phrase = f"不要再次调用 {name}"
    for message in _request_messages(request):
        if not _is_finished_tool_result(message):
            continue
        if str(getattr(message, "name", "") or "") != name:
            continue
        if str(getattr(message, "status", "") or "").lower() == "error":
            continue
        content = str(getattr(message, "content", "") or "")
        if POLICY_RESULT_MARKER in content or phrase not in content:
            continue
        return ToolMessage(
            content=(f"{POLICY_RESULT_MARKER} 工具 {name} 已完成。不要再调用。直接根据已有结果回答并结束本步。"),
            tool_call_id=str(call.get("id") or ""),
            name=name,
            status="error",
        )
    return None


def _job_target_identity(target: Any) -> tuple[str, str] | None:
    if not isinstance(target, dict):
        return None
    source, target_id = target.get("source"), target.get("id")
    if source in ("manual", "node_mgmt") and isinstance(target_id, str) and target_id:
        return source, target_id
    return None


def _job_target_choice_answered(configurable, extra, pending, message: ToolMessage) -> bool:
    # 目标卡只补全作业范围。用服务端已绑定的目标和该工具原始候选核对，不能当作脚本执行批准。
    if message.name not in {"job_mgmt_run_custom", "job_mgmt_run_library", "job_mgmt_distribute"} or extra.get("selected_choice") is not True:
        return False
    artifact = message.artifact or {}
    targets = artifact.get("job_target_options")
    choice = pending.get("job_target_choice")
    selected = pending.get("selected_job_target")
    if "job_confirmation" in artifact or not isinstance(targets, list) or not isinstance(choice, dict) or not isinstance(selected, dict):
        return False
    owner = job_confirmation_owner(configurable.get("caller_identity"))
    if not owner or choice.get("owner") != owner or selected.get("owner") != owner or selected != configurable.get("_selected_job_target"):
        return False
    options = choice.get("options")
    option_key = extra.get("choice_option")
    option_keys = extra.get("choice_options", [option_key])
    selected_targets = selected_job_targets(selected)
    if (
        not isinstance(options, dict)
        or not isinstance(option_keys, list)
        or not option_keys
        or option_keys[0] != option_key
        or not all(isinstance(key, str) for key in option_keys)
        or len(option_keys) != len(set(option_keys))
        or len(option_keys) != len(selected_targets)
    ):
        return False
    selected_identities = {_job_target_identity(target) for target in selected_targets}
    answered_identities = {_job_target_identity(options.get(key)) for key in option_keys}
    if None in selected_identities or len(selected_identities) != len(selected_targets) or selected_identities != answered_identities:
        return False
    issued_targets = {_job_target_identity(target) for target in targets}
    card_targets = {_job_target_identity(target) for target in options.values()}
    return (
        None not in issued_targets
        and all(source == selected.get("source") for source, _ in selected_identities)
        and selected_identities <= issued_targets
        and issued_targets == card_targets
    )


def _input_was_answered(request: Any, message: ToolMessage) -> bool:
    config = getattr(getattr(request, "runtime", None), "config", None) or {}
    configurable = config.get("configurable") or {}
    graph_request = configurable.get("graph_request")
    extra = getattr(graph_request, "extra_config", None) or {}
    pending = extra.get("pending_question") or {}
    if pending.get("tool_input_call_id") == message.tool_call_id:
        return True
    proposal_id = (pending.get("job_confirmation") or {}).get("id")
    if proposal_id and (message.artifact.get("job_confirmation") or {}).get("id") == proposal_id:
        return True
    return _job_target_choice_answered(configurable, extra, pending, message)


def repeated_successful_tool_denial(request: Any) -> ToolMessage | None:
    """同参的已完成调用直接复用，索要输入的调用等对应回答后可再执行。"""
    call = getattr(request, "tool_call", None) or {}
    name = str(call.get("name") or "")
    if not name or name in RESULT_READ_TOOLS:
        return None
    call_id = str(call.get("id") or "")
    args_key = _canonical_tool_args(call.get("args"))
    args_by_id: dict[str, tuple[str, str]] = {}
    messages = _request_messages(request)
    read = is_read_only_query(request)
    last_refresh = -1
    for index, message in enumerate(messages):
        if read and isinstance(message, HumanMessage) and re.search(r"刷新|重新(?:查询|获取|拉取|读取)|再查一次|\b(?:refresh|refetch|requery)\b", message.text, re.I):
            last_refresh = index
        for previous in getattr(message, "tool_calls", None) or []:
            if not isinstance(previous, dict) or not previous.get("id"):
                continue
            args_by_id[str(previous["id"])] = (
                str(previous.get("name") or ""),
                _canonical_tool_args(previous.get("args")),
            )
    last_question = None
    for index, message in enumerate(messages):
        if not isinstance(message, ToolMessage) or args_by_id.get(message.tool_call_id) != (name, args_key):
            continue
        if tool_input_request(message) is not None:
            last_question = message
            continue
        if str(getattr(message, "status", "") or "").lower() == "error":
            continue
        content = str(getattr(message, "content", "") or "")
        if read and (message.response_metadata.get(EXPIRED_RESULT_FILE) or content == CLEARED_TOOL_RESULT_PLACEHOLDER or index < last_refresh):
            continue
        if POLICY_RESULT_MARKER in content:
            continue
        if read and name == "openapi_http":
            # 旧会话没有宿主在大结果转存前记录的状态，只能按完整原文判定。
            metadata = message.response_metadata
            success = metadata["openapi_success"] if "openapi_success" in metadata else openapi_result_success(content)
            if success is not True:
                continue
            return message.model_copy(update={"tool_call_id": call_id, "response_metadata": {**message.response_metadata, "query_reused": True}})
        if is_tool_result_failure(content):
            continue
        return _retry_denial(
            name,
            call_id,
            f"{POLICY_RESULT_MARKER} 工具 {name} 已用相同参数成功执行过。这是重复调用拦截，不是参数错误，也不是空结果。不要再调用。直接根据已有结果回答并结束本步。",
        )
    if last_question is not None and not _input_was_answered(request, last_question):
        return _retry_denial(name, call_id, f"{POLICY_RESULT_MARKER} 工具 {name} 仍需用户输入。请说明工具提出的问题并结束本步。")
    return None


def literal_shell_output(tool, args):
    """只识别无输入、无重定向、无展开的常量输出。"""
    from apps.opspilot.metis.llm.tools.shell import shell_execute

    if getattr(tool, "func", None) is not shell_execute.func or getattr(tool, "coroutine", None):
        return False
    commands = args.get("commands")
    if not isinstance(commands, list) or not commands:
        return False
    for command in commands:
        if not isinstance(command, str) or re.search(r"[|&;<>\n$\x60*?{}()\\\[]", command):
            return False
        try:
            words = shlex.split(command)
        except ValueError:
            return False
        if not words or words[0] not in {"echo", "printf", "true", ":"} or words[:2] == ["printf", "-v"]:
            return False
    return True


def _request_messages(request: Any) -> list[Any]:
    messages = getattr(request, "messages", None)
    if messages:
        return list(messages)
    state = getattr(request, "state", None)
    if isinstance(state, dict):
        return list(state.get("messages") or [])
    if state is not None:
        nested = getattr(state, "messages", None)
        if nested:
            return list(nested)
    return []


_DEFAULT_TOOL_INVOKE_TIMEOUT_SECONDS = 300.0
_JOB_TOOL_INVOKE_TIMEOUT_SECONDS = 360.0


def tool_invoke_timeout_seconds() -> float:
    """单次工具调用墙钟上限；默认 300s，非法或 ≤0 回退默认（不允许无限）。"""
    raw = os.getenv("TOOL_INVOKE_TIMEOUT", str(int(_DEFAULT_TOOL_INVOKE_TIMEOUT_SECONDS)))
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return _DEFAULT_TOOL_INVOKE_TIMEOUT_SECONDS
    if value <= 0:
        return _DEFAULT_TOOL_INVOKE_TIMEOUT_SECONDS
    return value
