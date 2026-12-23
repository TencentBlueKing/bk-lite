from __future__ import annotations

import asyncio
import concurrent.futures
import json
import os
import posixpath
import re
from collections.abc import Awaitable, Callable, Sequence
from pathlib import PurePosixPath
from typing import Any, Literal

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse, hook_config
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import BaseTool

from apps.core.logger import opspilot_logger as logger
from apps.core.logger import safe_exception_info
from apps.opspilot.metis.llm.agent.tool_execution_planner import (
    _DEFAULT_PLANNED_AI_TEXT_CHARS,
    _DEFAULT_PLANNED_TOOL_RESULT_CHARS,
    attachment_step_produced_file,
    compact_planned_execution_messages,
)
from apps.opspilot.metis.llm.common.job_target_choice import selected_job_targets
from apps.opspilot.metis.llm.common.tool_failure import POLICY_RESULT_MARKER, is_non_replanable_tool_failure, is_tool_result_failure
from apps.opspilot.metis.llm.common.tool_input import tool_input_request

# 兼容旧导入路径（实现见 planned_execution_limits）。
from apps.opspilot.metis.llm.middleware.planned_execution_limits import get_planned_execution_max_tokens_budget  # noqa: F401
from apps.opspilot.services.python_sandbox.result_backend import RESULT_READ_TOOLS, is_result_read
from apps.opspilot.services.skill_channel_tool_organization import OrganizationChoiceRequired
from apps.opspilot.services.workflow_attachment_service import MINIO_CONNECTION_FAILURE_MESSAGE
from apps.opspilot.utils.pending_question import job_confirmation_owner

# 规划/执行分步模式下禁止暴露给模型的 DeepAgent 内置能力。
# FS 工具允许在执行步常驻（便于大结果落盘）；write_todos / task / execute 会绕过
# 「按步精确工具可见性」，必须隐藏。
PLANNED_EXECUTION_HIDDEN_DEEPAGENT_TOOLS = frozenset(
    {
        "write_todos",
        "task",
        "execute",
    }
)

# 执行步可常驻的 DeepAgent 文件系统工具（总结轮须关闭）。
PLANNED_EXECUTION_ALWAYS_VISIBLE_FS_TOOLS = frozenset(
    {
        "write_file",
        "read_file",
        "ls",
        "edit_file",
        "glob",
        "glob_search",
        "grep",
        "grep_search",
    }
)

# 若已注册到业务工具池，执行步始终可见（总结轮清空）。
PLANNED_EXECUTION_ALWAYS_ON_BUSINESS_TOOLS = frozenset(
    {
        "knowledge_retrieve",
        "request_user_choice",
        "report_config_diff",
        "generate_repair_report",
        "python_execute_direct",
    }
)

_PROGRESSIVE_TOOLS_ENV = "OPSPILOT_DEEPAGENT_PROGRESSIVE_TOOLS"
_PROGRESSIVE_TOOLS_FALSE = frozenset({"0", "false", "off", "no"})


def is_progressive_tools_enabled() -> bool:
    """按步工具可见性总开关；默认开启，显式 0/false/off/no 时回退全量 Schema。"""
    raw = os.getenv(_PROGRESSIVE_TOOLS_ENV, "1").strip().lower()
    return raw not in _PROGRESSIVE_TOOLS_FALSE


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
# 指标目录按 keyword 筛空不是「没有数据」。可以换 keyword，由工具让用户选，而不是逐个试。
_EMPTY_RETRY_WITH_DIFFERENT_ARGS = frozenset({"monitor_list_object_metrics"})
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


def repeated_or_search_denial(request: Any) -> ToolMessage | None:
    """全局重试：空结果和服务不可达不再调用；参数错误可以改正后再试。"""
    call = getattr(request, "tool_call", None) or {}
    name = str(call.get("name") or "")
    if not name:
        return None
    call_id = str(call.get("id") or "")
    metadata = getattr(getattr(request, "tool", None), "metadata", None) or {}
    scope_fields = metadata.get("empty_result_scope") or {}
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
        if _is_empty_success(content) and prior_scopes.get(message.tool_call_id, current_scope) == current_scope:
            saw_empty = True
    if saw_empty and name in _EMPTY_RETRY_WITH_DIFFERENT_ARGS:
        return None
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
            content=(f"{POLICY_RESULT_MARKER} 工具 {name} 已完成。" "不要再调用。直接根据已有结果回答并结束本步。"),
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
    for message in messages:
        for previous in getattr(message, "tool_calls", None) or []:
            if not isinstance(previous, dict) or not previous.get("id"):
                continue
            args_by_id[str(previous["id"])] = (
                str(previous.get("name") or ""),
                _canonical_tool_args(previous.get("args")),
            )
    last_question = None
    for message in messages:
        if not isinstance(message, ToolMessage) or args_by_id.get(message.tool_call_id) != (name, args_key):
            continue
        if tool_input_request(message) is not None:
            last_question = message
            continue
        if str(getattr(message, "status", "") or "").lower() == "error":
            continue
        content = str(getattr(message, "content", "") or "")
        if POLICY_RESULT_MARKER in content or is_tool_result_failure(content):
            continue
        return _retry_denial(
            name,
            call_id,
            f"{POLICY_RESULT_MARKER} 工具 {name} 已用相同参数成功执行过。这是重复调用拦截，不是参数错误，也不是空结果。不要再调用。直接根据已有结果回答并结束本步。",
        )
    if last_question is not None and not _input_was_answered(request, last_question):
        return _retry_denial(name, call_id, f"{POLICY_RESULT_MARKER} 工具 {name} 仍需用户输入。请说明工具提出的问题并结束本步。")
    return None


def _tool_name(tool: Any) -> str:
    if isinstance(tool, dict):
        function = tool.get("function")
        if isinstance(function, dict):
            return str(function.get("name") or "")
        return str(tool.get("name") or "")
    return str(getattr(tool, "name", "") or "")


class ToolVisibilityMiddleware(AgentMiddleware):
    def __init__(
        self,
        *,
        business_tools: Sequence[BaseTool],
        active_tools: list[BaseTool],
        activator: BaseTool | None = None,
        hidden_tools: set[str] | frozenset[str] | None = None,
        always_visible_tools: set[str] | frozenset[str] | None = None,
        allow_unregistered_tools: bool = True,
        include_always_visible: bool = True,
    ) -> None:
        super().__init__()
        self._business_tool_names = {_tool_name(tool) for tool in business_tools if _tool_name(tool)}
        self._active_tools = active_tools
        self._activator = activator
        self._hidden_tools = frozenset(hidden_tools or ())
        self._always_visible_tools = frozenset(always_visible_tools or ())
        self._allow_unregistered_tools = allow_unregistered_tools
        self.include_always_visible = include_always_visible
        self.prerequisite_tools: set[str] = set()
        self.allowed_tools: frozenset[str] | None = None

    def _excluded(self, name: str) -> bool:
        return name in self._hidden_tools or (self.allowed_tools is not None and name not in self.allowed_tools)

    def _filter_request(self, request: ModelRequest) -> ModelRequest:
        visible_business_names = {_tool_name(tool) for tool in self._active_tools if _tool_name(tool)}
        if self._activator is not None:
            visible_business_names.add(_tool_name(self._activator))
        if self.include_always_visible:
            visible_business_names |= self._always_visible_tools

        visible_tools = []
        for tool in request.tools:
            name = _tool_name(tool)
            if self._excluded(name):
                continue
            if not self._allow_unregistered_tools and name not in visible_business_names:
                continue
            if name in self._business_tool_names and name not in visible_business_names:
                continue
            visible_tools.append(tool)
        if self.prerequisite_tools and self.include_always_visible and any(_tool_name(t) in self.prerequisite_tools for t in visible_tools):
            for message in reversed(request.messages):
                if isinstance(message, HumanMessage):
                    break
                if isinstance(message, ToolMessage) and message.name in self.prerequisite_tools:
                    return request.override(tools=visible_tools)
            visible_tools = [t for t in visible_tools if _tool_name(t) in self.prerequisite_tools]
        return request.override(tools=visible_tools)

    def _tool_is_visible(self, name: str) -> bool:
        if not name or self._excluded(name):
            return False
        visible_business_names = {_tool_name(tool) for tool in self._active_tools if _tool_name(tool)}
        if self._activator is not None:
            visible_business_names.add(_tool_name(self._activator))
        if self.include_always_visible:
            visible_business_names |= self._always_visible_tools
        if not self._allow_unregistered_tools and name not in visible_business_names:
            return False
        if name in self._business_tool_names and name not in visible_business_names:
            return False
        return True

    def _deny_invisible_tool(self, request: Any) -> ToolMessage | None:
        call = getattr(request, "tool_call", None) or {}
        name = str(call.get("name") or "")
        if self._tool_is_visible(name):
            return None
        if self._tool_is_visible("execute"):
            next_hint = "不要改调未计划工具或扫文件。" "直接 execute 本步技能脚本；若脚本已返回，把结果告诉用户并结束。"
        else:
            next_hint = "只调用本步骤可见的业务工具。" "不要改调其他工具，不要用文件工具绕过。" "已有结构化结果（含空列表）时直接回答并结束本步，不要因此重规划。"
        return ToolMessage(
            content=f"{POLICY_RESULT_MARKER} 工具 {name or '(unknown)'} 当前不可用。{next_hint}",
            tool_call_id=str(call.get("id") or ""),
            name=name or "unknown",
            status="error",
        )

    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse | AIMessage],
    ) -> ModelResponse | AIMessage:
        return handler(self._filter_request(request))

    async def awrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[
            [ModelRequest],
            Awaitable[ModelResponse | AIMessage],
        ],
    ) -> ModelResponse | AIMessage:
        return await handler(self._filter_request(request))

    def wrap_tool_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        denied = self._deny_invisible_tool(request)
        if denied is not None:
            return denied
        repeated = terminal_success_denial(request) or repeated_successful_tool_denial(request) or repeated_or_search_denial(request)
        if repeated is not None:
            return repeated
        return handler(request)

    async def awrap_tool_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        denied = self._deny_invisible_tool(request)
        if denied is not None:
            return denied
        repeated = terminal_success_denial(request) or repeated_successful_tool_denial(request) or repeated_or_search_denial(request)
        if repeated is not None:
            return repeated
        return await handler(request)


_SKILL_RESULT_MARKER = "[OPSPILOT_SKILL_RESULT]"
_SKILL_STOP_MARKER = "[OPSPILOT_SKILL_STOP]"
_SKILL_SCRIPT_RE = re.compile(r"/skills/[^/\s]+/scripts/[^/\s]+\.py")
_AUTHORED_REFERENCE_RE = re.compile(r"^/skills/([^/]+)/(?:SKILL\.md|references(?:/.*)?)$")
_SKILL_SUCCESS_HINTS = ("已成功返回数据", "已成功结束且无匹配数据")
_SKILL_FAIL_HINTS = ("脚本失败", "被沙箱拒绝")
_SKILL_STOP_HINT = f"{_SKILL_STOP_MARKER} 不要再次执行脚本；可用 read_file/grep 查阅 /large_tool_results/ 中的已有结果，取得证据后结束。"

SkillHistoryKind = Literal["ok", "fail", "fs_probe", "other"]


def inspect_skill_execution_history(messages: Sequence[Any] | None) -> tuple[int, int, SkillHistoryKind | None]:
    """统计技能脚本 execute 成败，以及最后一次工具调用类型。"""
    script_ok = 0
    script_fail = 0
    last_kind: SkillHistoryKind | None = None
    script_calls = {
        call.get("id")
        for message in messages or []
        for call in getattr(message, "tool_calls", None) or []
        if call.get("name") == "execute" and _SKILL_SCRIPT_RE.search(str((call.get("args") or {}).get("command") or ""))
    }
    for message in messages or []:
        if not isinstance(message, ToolMessage):
            continue
        name = str(getattr(message, "name", "") or "")
        content = str(message.content or "")
        if name in PLANNED_EXECUTION_ALWAYS_VISIBLE_FS_TOOLS:
            last_kind = "fs_probe"
            continue
        if name != "execute":
            last_kind = "other"
            continue
        if message.tool_call_id in script_calls:
            if "[Command succeeded with exit code 0]" in content:
                script_ok += 1
                last_kind = "ok"
                continue
            if "[Command failed with exit code " in content:
                script_fail += 1
                last_kind = "fail"
                continue
        if _SKILL_RESULT_MARKER in content:
            if any(hint in content for hint in _SKILL_SUCCESS_HINTS):
                script_ok += 1
                last_kind = "ok"
            elif any(hint in content for hint in _SKILL_FAIL_HINTS):
                script_fail += 1
                last_kind = "fail"
            else:
                script_fail += 1
                last_kind = "fail"
            continue
        if "当前不可用" in content or "禁止 read_file" in content or "不要扫" in content:
            last_kind = "fs_probe"
            continue
        last_kind = "other"
    return script_ok, script_fail, last_kind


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


class SkillExecutionGuardMiddleware(AgentMiddleware):
    """纯技能步：拦住扫包工具，脚本成功或失败探文件后收掉工具，避免读到 10 次上限。"""

    def __init__(self, *, enabled: bool = False, max_script_attempts: int = 2, readable_skill_ids=None) -> None:
        super().__init__()
        self.enabled = enabled
        self.max_script_attempts = max(1, int(max_script_attempts))
        self.readable_skill_ids = frozenset(str(item).strip() for item in (readable_skill_ids or ()) if str(item).strip())

    def _allows_authored_reference_read(self, call: dict) -> bool:
        if not self.readable_skill_ids or str(call.get("name") or "") != "read_file":
            return False
        raw = str((call.get("args") or {}).get("file_path") or "").replace("\\", "/").strip()
        if not raw or "~" in raw or ".." in PurePosixPath(raw).parts:
            return False
        path = posixpath.normpath(raw)
        if not path.startswith("/"):
            path = "/" + path
        match = _AUTHORED_REFERENCE_RE.fullmatch(path)
        return match is not None and match.group(1) in self.readable_skill_ids

    def _has_unrecoverable_script_failure(self, messages: Sequence[Any] | None) -> bool:
        for message in messages or []:
            if not isinstance(message, ToolMessage):
                continue
            if str(getattr(message, "name", "") or "") != "execute":
                continue
            status = str(getattr(message, "status", "") or "")
            if is_non_replanable_tool_failure(message.content, status):
                return True
        return False

    def _terminal(
        self,
        script_ok: int,
        script_fail: int,
        last_kind: SkillHistoryKind | None,
        messages: Sequence[Any] | None = None,
    ) -> bool:
        if script_ok >= 1:
            return True
        if self._has_unrecoverable_script_failure(messages):
            return True
        if script_fail >= self.max_script_attempts:
            return True
        return script_fail >= 1 and last_kind == "fs_probe"

    def _filter_request(self, request: ModelRequest) -> ModelRequest:
        if not self.enabled:
            return request
        messages = _request_messages(request)
        script_ok, script_fail, last_kind = inspect_skill_execution_history(messages)
        if not self._terminal(script_ok, script_fail, last_kind, messages):
            return request
        if not any(_SKILL_STOP_MARKER in str(getattr(message, "content", "") or "") for message in messages):
            messages = messages + [HumanMessage(content=_SKILL_STOP_HINT)]
        return request.override(messages=messages, tools=[tool for tool in request.tools if _tool_name(tool) in RESULT_READ_TOOLS])

    def _deny_tool(self, request: Any) -> ToolMessage | None:
        if not self.enabled:
            return None
        call = getattr(request, "tool_call", None) or {}
        name = str(call.get("name") or "")
        call_id = str(call.get("id") or "")
        messages = _request_messages(request)
        script_ok, script_fail, last_kind = inspect_skill_execution_history(messages)
        terminal = self._terminal(script_ok, script_fail, last_kind, messages)

        if is_result_read(call):
            return None

        if self._allows_authored_reference_read(call):
            return None

        if name in PLANNED_EXECUTION_ALWAYS_VISIBLE_FS_TOOLS:
            return ToolMessage(
                content=(f"{_SKILL_RESULT_MARKER} 禁止 read_file/ls/grep 扫技能包。" "直接 execute `/skills/<包名>/scripts/...`；" "若脚本已失败，把错误原样告诉用户并结束，不要再读文件。"),
                tool_call_id=call_id,
                name=name or "unknown",
                status="error",
            )

        if name != "execute":
            if terminal:
                return ToolMessage(
                    content=_SKILL_STOP_HINT,
                    tool_call_id=call_id,
                    name=name or "unknown",
                    status="error",
                )
            return None

        command = str((call.get("args") or {}).get("command") or "")
        is_script = bool(_SKILL_SCRIPT_RE.search(command))
        if terminal:
            return ToolMessage(
                content=_SKILL_STOP_HINT,
                tool_call_id=call_id,
                name="execute",
                status="error",
            )
        if script_ok >= 1 or script_fail >= 1:
            if not is_script:
                return ToolMessage(
                    content=(f"{_SKILL_RESULT_MARKER} 不要再用 cat/ls/grep/echo 探测。" "最多再 execute 一次 `/skills/<包名>/scripts/...`；" "否则把上一轮错误原样告诉用户并结束。"),
                    tool_call_id=call_id,
                    name="execute",
                    status="error",
                )
        return None

    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse | AIMessage],
    ) -> ModelResponse | AIMessage:
        return handler(self._filter_request(request))

    async def awrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], Awaitable[ModelResponse | AIMessage]],
    ) -> ModelResponse | AIMessage:
        return await handler(self._filter_request(request))

    def wrap_tool_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        denied = self._deny_tool(request)
        if denied is not None:
            return denied
        return handler(request)

    async def awrap_tool_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        denied = self._deny_tool(request)
        if denied is not None:
            return denied
        return await handler(request)


class ToolExceptionAsResultMiddleware(AgentMiddleware):
    """工具抛异常时写成 ToolMessage，保证 AG-UI 能收到 TOOL_CALL_RESULT。

    kubeconfig 解析失败等会在工具内 raise；若不拦截，ainvoke 直接崩掉，前端只能把
    挂起的 TOOL_CALL_START 收成「已完成但未收到结果」，看起来像成功。
    """

    def _error_message(self, request: Any, exc: BaseException) -> ToolMessage:
        call = getattr(request, "tool_call", None) or {}
        name = str(call.get("name") or "unknown")
        call_id = str(call.get("id") or "")
        logger.error(
            "event=agent_tool_failed failed_stage=tool_call error_type=%s tool_name=%s",
            type(exc).__name__,
            name,
            exc_info=safe_exception_info(exc),
        )
        text = str(exc).strip() or f"{type(exc).__name__}: tool execution failed"
        return ToolMessage(
            content=text[:2000],
            tool_call_id=call_id,
            name=name,
            status="error",
        )

    def wrap_tool_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        try:
            return handler(request)
        except OrganizationChoiceRequired:
            raise
        except Exception as exc:
            return self._error_message(request, exc)

    async def awrap_tool_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        try:
            return await handler(request)
        except OrganizationChoiceRequired:
            raise
        except Exception as exc:
            return self._error_message(request, exc)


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


class ToolTimeoutMiddleware(AgentMiddleware):
    """单次工具调用超时兜底：超时写成错误 ToolMessage，由模型决定重试或结束。"""

    def __init__(self, timeout_seconds: float | None = None) -> None:
        super().__init__()
        self._timeout_seconds = tool_invoke_timeout_seconds() if timeout_seconds is None else float(timeout_seconds)
        if self._timeout_seconds <= 0:
            self._timeout_seconds = _DEFAULT_TOOL_INVOKE_TIMEOUT_SECONDS

    def _timeout_for(self, request: Any) -> float:
        call = getattr(request, "tool_call", None) or {}
        name = str(call.get("name") or "")
        if name == "openapi_http" or name.startswith("job_mgmt_"):
            return _JOB_TOOL_INVOKE_TIMEOUT_SECONDS
        return self._timeout_seconds

    def _timeout_message(self, request: Any) -> ToolMessage:
        call = getattr(request, "tool_call", None) or {}
        name = str(call.get("name") or "unknown")
        call_id = str(call.get("id") or "")
        timeout_seconds = self._timeout_for(request)
        logger.warning(
            "event=agent_tool_timeout failed_stage=tool_call tool_name=%s timeout_seconds=%s",
            name,
            timeout_seconds,
        )
        if name == "openapi_http" or name.startswith("job_mgmt_"):
            text = "作业调用等待被中断。不要重新提交。请用 GET job-mgmt/job-detail 查询本会话已记录的作业号。"
        else:
            text = f"工具调用超时（>{int(timeout_seconds)}s），已中断。可换参数重试或改用其他方式。"
        return ToolMessage(
            content=text[:2000],
            tool_call_id=call_id,
            name=name,
            status="error",
        )

    def wrap_tool_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(handler, request)
            try:
                return future.result(timeout=self._timeout_for(request))
            except concurrent.futures.TimeoutError:
                future.cancel()
                return self._timeout_message(request)

    async def awrap_tool_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        try:
            return await asyncio.wait_for(handler(request), timeout=self._timeout_for(request))
        except asyncio.TimeoutError:
            return self._timeout_message(request)


class AttachmentStepFinishMiddleware(AgentMiddleware):
    """附件单工具步骤收到本批次的发布回执后交回外层计划。"""

    enabled = False

    @hook_config(can_jump_to=["end"])
    def before_model(self, state, runtime):
        if self.enabled:
            for message in reversed(state["messages"]):
                if not isinstance(message, ToolMessage):
                    break
                if attachment_step_produced_file([message]):
                    return {"jump_to": "end", "messages": [AIMessage(content="文件已生成，可以下载。")]}
        return None


class PptExportFinishMiddleware(AgentMiddleware):
    """pptx 已经写出后不再发起下一轮模型调用，避免导出成功后停在等待。"""

    def __init__(self, graph_request: Any) -> None:
        super().__init__()
        self._graph_request = graph_request

    def _finish(self) -> dict[str, Any] | None:
        if not getattr(self._graph_request, "_ppt_export_ready", False):
            return None
        return {"jump_to": "end", "messages": [AIMessage(content="PPT 已导出，可以下载。")]}

    @hook_config(can_jump_to=["end"])
    def before_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        del state, runtime
        return self._finish()

    @hook_config(can_jump_to=["end"])
    async def abefore_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        del state, runtime
        return self._finish()


class ToolResultCompactionMiddleware(AgentMiddleware):
    """分步执行步内：每次模型调用前截断过长工具结果，上限随输入工作预算放大。"""

    def __init__(
        self,
        *,
        max_tool_chars: int = _DEFAULT_PLANNED_TOOL_RESULT_CHARS,
        max_ai_chars: int = _DEFAULT_PLANNED_AI_TEXT_CHARS,
        preserve_tool_results: bool = False,
    ) -> None:
        super().__init__()
        self._max_tool_chars = max_tool_chars
        self._max_ai_chars = max_ai_chars
        self._preserve_tool_results = preserve_tool_results

    def _compact_request(self, request: ModelRequest) -> ModelRequest:
        messages = list(getattr(request, "messages", None) or [])
        compacted = compact_planned_execution_messages(
            messages,
            max_tool_chars=self._max_tool_chars,
            max_ai_chars=self._max_ai_chars,
            preserve_tool_results=self._preserve_tool_results,
        )
        return request.override(messages=compacted)

    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse | AIMessage],
    ) -> ModelResponse | AIMessage:
        return handler(self._compact_request(request))

    async def awrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[
            [ModelRequest],
            Awaitable[ModelResponse | AIMessage],
        ],
    ) -> ModelResponse | AIMessage:
        return await handler(self._compact_request(request))
