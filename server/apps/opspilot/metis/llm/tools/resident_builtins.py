"""常驻内置工具。聊天、规划器和工具目录都只读 `_SPECS`。"""

from __future__ import annotations

import enum
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import AbstractSet, Any, NewType

from apps.opspilot.enum import SkillTypeChoices
from apps.opspilot.metis.llm.chain.entity import ToolsServer
from apps.opspilot.metis.llm.tools.date.current_time import CURRENT_TIME_USAGE_PROMPT
from apps.opspilot.services.workflow_attachment_service import ATTACHMENT_FILE_TYPE_CONFIG

CatalogName = NewType("CatalogName", str)
InvokeName = NewType("InvokeName", str)

__all__ = (
    "ForcedStep",
    "install_resident_tools",
    "forced_resident_steps",
    "resident_catalog_hints",
    "resident_planner_rules",
    "picker_hidden_catalog_names",
    "lightweight_invoke_names",
    "looks_like_attachment_file_task",
)


class _ChatToolScope(enum.Enum):
    KNOWLEDGE = "knowledge"
    OPERATIONAL = "operational"


class _ScopePolicy(enum.Enum):
    ALL_CHATS = "all"
    OPERATIONAL_ONLY = "operational"


class _PickerListing(enum.Enum):
    LISTED = "listed"
    HIDDEN = "hidden"


@dataclass(frozen=True)
class ForcedStep:
    """规划器必须补上的一步。`forced_resident_steps` 返回之后，调用方直接插入。"""

    invoke_name: InvokeName
    objective: str
    goal_if_empty: str = ""


_ForceFn = Callable[[str, Sequence[Any] | None], ForcedStep | None]


@dataclass(frozen=True)
class _ResidentSpec:
    catalog_name: CatalogName
    invoke_name: InvokeName
    scope_policy: _ScopePolicy
    picker: _PickerListing
    lightweight: bool
    yields_to_ppt_master: bool
    guidance_marker: str
    guidance: str
    catalog_hint: str
    planner_rule: str
    force: _ForceFn


_CLOCK_INVOKE = InvokeName("get_current_time")
_ATTACHMENT_INVOKE = InvokeName("generate_attachment_file")
GENERATE_ATTACHMENT_FILE_TOOL_NAME = _ATTACHMENT_INVOKE

# 「当前时间段/范围/窗」和 current time range/window/period 是时间窗，不是在问现在。
_CLOCK_ZH_RE = re.compile(r"(?:现在|今天|今日)的时间" r"|当前时间(?!段|范围|窗)" r"|(?:现在|当前|今天|今日).{0,8}?(?:几点|几号|日期|星期几|周几|礼拜几)")
_CLOCK_EN_RE = re.compile(
    r"\bwhat\s+time\s+is\s+it\b"
    r"|\bwhat(?:['’]s|\s+is)\s+today['’]?s\s+date\b"
    r"|\bwhat\s+day\s+is\s+it\b"
    r"|\bcurrent\s+time\b(?!\s+(?:range|window|period)\b)",
    re.IGNORECASE,
)

_CLOCK_GUIDANCE = f"\n\n【当前时间】{CURRENT_TIME_USAGE_PROMPT}问候和闲聊不要调用。不要凭记忆编造当前时间。"
_CLOCK_CATALOG_HINT = f"能力导读：目录含 get_current_time。{CURRENT_TIME_USAGE_PROMPT}问候和闲聊不要为了报时规划该工具。没有调用该工具时，禁止编造当前时间。"
_CLOCK_PLANNER_RULE = f"若目录含 get_current_time，{CURRENT_TIME_USAGE_PROMPT}问候和闲聊不要规划该工具。没有调用该工具时，禁止编造当前时间。"

_ATTACHMENT_GUIDANCE = (
    "\n\n【附件生成】仅当用户本轮明确要求生成、导出、保存或写入一份新的文件、报告或附件时，"
    "才调用 generate_attachment_file。本会话已经生成过文件时，用户再要求修改内容、字体或排版，"
    "必须再调用一次 generate_attachment_file 写出完整新文件；没调用成功就不要说已经改好，也不要用文字方案代替文件。"
    "上一轮工具结果里的停止生成只对那一轮有效，不能用来拒绝用户的新修改。"
    "文件名沿用上一份的主名，版本由工具处理：首次为 _v1.0，改同一份则为 _v1.1、_v1.2。"
    "修改已有文件时必须保持原格式，上一份是 pptx 就继续用 pptx，禁止改成 md、docx 或 pdf。"
    "Word、PPT 和 PDF 的正文由系统写成微软雅黑，不要说工具不支持字体，也不要让用户自己到 Word 里改字体。"
    "一次调用必须写入用户要的全部章节。禁止写到一半就停，禁止让用户再说一句「重新生成完整版」。"
    "同一次回复里只调用一次该工具，成功后立即结束，不要接着 request_user_choice。"
    "询问已有或上传文件的内容时直接文字回复，不要生成文件。"
    "格式支持 txt、md、pdf、docx、pptx、xlsx、csv。用户要 txt 时用 file_type=txt，不要改成 md。"
    "用户要 PPT 时 file_type 必须是 pptx，文件名用 .pptx，禁止降级成 docx 或 pdf。"
    "docx、pdf 和 pptx 的 content 用 Markdown，生成时会渲染成标题、段落、表格和幻灯片，不要指望 #、**、| 留在文件里。"
    "pptx 的一级标题是封面，后面的短段落是副标题；二级标题分页。要突出几个数字时，列表每一条用数字开头。"
    "要并排对比时用三级标题。行动项用有序列表，标题加粗，冒号后写说明。"
    "xlsx 和 csv 的 content 必须是带表头的逗号分隔数据，不要用 Markdown 表格。"
    "调用成功后只给简短摘要，不要在回复或正文里粘贴下载 URL、file://、/api/proxy 或加密 token。"
)
_ATTACHMENT_CATALOG_HINT = (
    "能力导读：目录含 generate_attachment_file。仅当用户本轮明确要求生成、导出、保存或写入"
    "一份新的报告、文档或可下载附件时，才规划 generate_attachment_file。"
    "若本会话已经生成过文件，用户要求修改、补充或调整该报告/文件的内容时，也要再规划该工具并写出完整新文件。"
    "只是提到文件，或询问已有、已上传文件的内容时，不要规划该工具。寒暄问候返回空 steps。"
)
_ATTACHMENT_PLANNER_RULE = (
    "若目录含 generate_attachment_file，仅当用户本轮明确要求生成、导出、保存或写入新文件时才规划该步骤；"
    "本会话已经生成过文件、用户要求修改内容、字体或排版时，也要规划该步骤并写出完整新文件。"
    "上一轮已经生成过，不能当作本轮禁止再生成；用户新的修改要求必须重新规划该工具。"
    "修改已有文件时保持原格式，上一份是 pptx 就继续规划 pptx。"
    "询问已有或上传文件的内容时不要规划 generate_attachment_file。"
    "没有调用 generate_attachment_file 成功时，禁止回复已经改好文件。"
)

_ATTACHMENT_FORMAT_ALIASES = {"markdown": "md", "excel": "xlsx"}
_ATTACHMENT_FORMATS = {
    name: config["extension"] for name, config in ATTACHMENT_FILE_TYPE_CONFIG.items() if name != "text"
} | _ATTACHMENT_FORMAT_ALIASES
_ATTACHMENT_FORMAT_PATTERN = rf"(?<![a-z0-9_])(?:{'|'.join(sorted(_ATTACHMENT_FORMATS, key=len, reverse=True))})(?![a-z0-9_])"
_ATTACHMENT_FORMAT_RE = re.compile(_ATTACHMENT_FORMAT_PATTERN, re.IGNORECASE)
_FILE_GENERATION_INTENT_RE = re.compile(
    r"(?:(?:^|[，,。；;！!\s]|并(?:且)?|然后|再|后|技能包?|帮我|为我|(?:请|麻烦|能否|可以)(?:帮我|为我)?)制作"
    r"|生成|导出|保存|写入|写成|输出成|做成|整理成|梳理成|产出|写一份|写个|写一个|出一份|另存为|下载成"
    r"|\b(?:write|export|save|generate|create)\b).{0,24}?"
    rf"(?:文件|文档|报告|月报|附件|表格|\b(?:file|report|document|attachment)s?\b|{_ATTACHMENT_FORMAT_PATTERN})",
    re.IGNORECASE,
)
_ATTACHMENT_CLAUSE_SPLIT_RE = re.compile(r"[，,。；;！!？?\n]+")
_ATTACHMENT_NON_GENERATION_RE = re.compile(
    r"不要|不用|无需|不必|不需要|请勿|禁止|别再|别给|(?:^|\s)别|不(?:再|用)?\s*$|如何|怎么|怎样|" r"\b(?:do not|don't|never|no need to|how (?:to|do|can))\b",
    re.IGNORECASE,
)
_ATTACHMENT_CHITCHAT_RE = re.compile(
    r"^(你好|您好|hello|hi|hey|谢谢|thanks|thank you|在吗|早上好|晚上好)[\s!！.。?？～~]*$",
    re.IGNORECASE,
)
_ATTACHMENT_REVISION_RE = re.compile(
    r"(?:报告|文档|附件|文件|表格|word|excel|ppt)"
    r".{0,48}"
    r"(?:要有|加上|增加|补充|改成|改为|修改|更新|调整|去掉|删除|换成|重写|重新生成|再生成|完善|补上|加入)"
    r"|(?:要有|加上|增加|补充|改成|改为|修改|更新|调整|去掉|删除|换成|重写|重新生成|再生成|完善|补上|加入)"
    r".{0,48}"
    r"(?:报告|文档|附件|文件|表格|word|excel|ppt|docx|xlsx|pptx|pdf)",
    re.IGNORECASE,
)
_ATTACHMENT_READONLY_RE = re.compile(r"内容是什么|讲了什么|说了什么|什么意思|打开看看|看一下|预览")
_ATTACHMENT_FOLLOWUP_EDIT_RE = re.compile(
    r"字体|排版|配色|字号|幻灯片|润色|重点介绍|写详细|写具体|再改|改一版|这一版|新版本" r"|调整.{0,16}(?:字体|内容|结构|章节|标题|排版|正文)" r"|(?:字体|内容|结构|章节|标题|排版|正文).{0,16}调整",
)
_GENERATED_ATTACHMENT_NAME_RE = re.compile(
    r"[\w\u4e00-\u9fff][\w\u4e00-\u9fff ._-]{0,80}\.(?:docx|xlsx|pptx|pdf|csv|txt|md|html|gif|png|jpe?g|webp|svg|zip)\b",
    re.IGNORECASE,
)
_ASSISTANT_GENERATED_ROLES = frozenset({"ai", "aimessage", "assistant", "bot"})
# 举例紧挨文件名时不当成已生成。下一轮历史只有可见正文，真正的「已生成 …报告.docx」仍要认。
_ATTACHMENT_EXAMPLE_CUE_RE = re.compile(r"例如|比如|譬如|举例|样例|示例|比方|e\.g\.|for example", re.IGNORECASE)
_EXAMPLE_CUE_LOOKBEHIND = 32


def _asks_current_clock(user_message: str) -> bool:
    """只看本轮原文。在问现在的时刻、今天的日期或星期几时为真。"""
    text = (user_message or "").strip()
    if not text:
        return False
    return _CLOCK_ZH_RE.search(text) is not None or _CLOCK_EN_RE.search(text) is not None


def _history_message_parts(message: Any) -> tuple[str, str, list[Any], str]:
    """返回 role、工具名、tool_calls、正文。系统提示里的格式说明不当成已生成文件。"""
    if isinstance(message, dict):
        role = str(message.get("role") or message.get("type") or "")
        name = str(message.get("name") or "")
        tool_calls = list(message.get("tool_calls") or [])
        content = message.get("content") or ""
    else:
        role = message.__class__.__name__.lower()
        name = str(getattr(message, "name", "") or "")
        tool_calls = list(getattr(message, "tool_calls", None) or [])
        content = getattr(message, "content", "") or ""
    if not isinstance(content, str):
        content = str(content)
    return role, name, tool_calls, content


def _tool_call_name(call: Any) -> str:
    if isinstance(call, dict):
        return str(call.get("name") or "")
    return str(getattr(call, "name", "") or "")


def _message_records_generated_attachment(name: str, tool_calls: list[Any], content: str) -> bool:
    """工具消息、下载链接，或同时带 file_url 与 filename 的结果。"""
    if name == GENERATE_ATTACHMENT_FILE_TOOL_NAME:
        return True
    if any(_tool_call_name(call) == GENERATE_ATTACHMENT_FILE_TOOL_NAME for call in tool_calls):
        return True
    if "workflow_attachment/download/" in content:
        return True
    return "file_url" in content and "filename" in content


def _assistant_generated_filenames(content: str) -> list[str]:
    """助手可见正文里的已生成文件名。紧挨「例如/比如」的举例不算。

    文件名正则会吃进前面的汉字和空格，举例用语可能落在匹配串内部，不能只看匹配起点之前。
    """
    names: list[str] = []
    for match in _GENERATED_ATTACHMENT_NAME_RE.finditer(content or ""):
        prefix_start = max(0, match.start() - _EXAMPLE_CUE_LOOKBEHIND)
        prefix = content[prefix_start : match.start()]
        if _ATTACHMENT_EXAMPLE_CUE_RE.search(prefix) or _ATTACHMENT_EXAMPLE_CUE_RE.search(match.group(0)):
            continue
        name = match.group(0).strip()
        if name:
            names.append(name)
    return names


def conversation_has_generated_attachment(messages: Sequence[Any] | None) -> bool:
    """本会话是否已经生成过附件。

    下一轮进规划器的历史经过 visible_assistant_text，工具事件和 file_url 会被丢掉，
    只剩「已生成 Word 报告：xxx.docx」这类正文。助手正文里的文件名因此要算已生成；
    紧挨举例用语的文件名不算。同轮仍留在状态里的工具消息和下载链接也算。
    """
    for message in messages or []:
        role, name, tool_calls, content = _history_message_parts(message)
        if "system" in role:
            continue
        if _message_records_generated_attachment(name, tool_calls, content):
            return True
        if role in _ASSISTANT_GENERATED_ROLES and _assistant_generated_filenames(content):
            return True
    return False


def collect_generated_attachment_filenames(messages: Sequence[Any] | None) -> list[str]:
    """按出现顺序收集本会话已生成的文件名，供下一次改文件时递增版本。"""
    found: list[str] = []
    for message in messages or []:
        role, name, tool_calls, content = _history_message_parts(message)
        if "system" in role or role in {"human", "humanmessage", "user"}:
            continue
        if _message_records_generated_attachment(name, tool_calls, content) or role in {"tool", "toolmessage"}:
            found.extend(_GENERATED_ATTACHMENT_NAME_RE.findall(content))
            continue
        if role in _ASSISTANT_GENERATED_ROLES:
            found.extend(_assistant_generated_filenames(content))
    deduped: list[str] = []
    seen: set[str] = set()
    for name in found:
        key = name.strip()
        if not key or key in seen:
            continue
        seen.add(key)
        deduped.append(key)
    return deduped


def _attachment_generation_targets(text: str) -> Iterator[str]:
    for clause in _ATTACHMENT_CLAUSE_SPLIT_RE.split(text):
        intent = _FILE_GENERATION_INTENT_RE.search(clause)
        if intent and not _ATTACHMENT_READONLY_RE.search(clause) and not _ATTACHMENT_NON_GENERATION_RE.search(clause[: intent.start()]):
            yield clause[intent.start() :]


def requested_attachment_file_type(user_message: str) -> str | None:
    """明确要求生成一种格式时，返回该格式的规范扩展名。"""
    formats = {
        _ATTACHMENT_FORMATS[match.group().lower()]
        for clause in _attachment_generation_targets(user_message or "")
        for match in _ATTACHMENT_FORMAT_RE.finditer(clause)
    }
    return formats.pop() if len(formats) == 1 else None


def looks_like_attachment_file_task(
    user_message: str = "",
    agent_system_prompt: str = "",
    conversation_messages: Sequence[Any] | None = None,
) -> bool:
    """是否应落盘。明确要求生成文件，或本会话已有文件且用户在改这份报告。

    附件工具常驻后，提示词里的「月报 / 报告 / 文件」不能单独触发落盘。
    agent_system_prompt 保留是为了兼容既有调用签名。
    """
    del agent_system_prompt
    text = (user_message or "").strip()
    if not text or _ATTACHMENT_CHITCHAT_RE.match(text):
        return False
    if next(_attachment_generation_targets(text), None) is not None:
        return True
    if _ATTACHMENT_READONLY_RE.search(text) or _ATTACHMENT_NON_GENERATION_RE.search(text):
        return False
    if not conversation_has_generated_attachment(conversation_messages):
        return False
    return bool(_ATTACHMENT_REVISION_RE.search(text) or _ATTACHMENT_FOLLOWUP_EDIT_RE.search(text))


def _clock_force(user_message: str, conversation_messages: Sequence[Any] | None) -> ForcedStep | None:
    del conversation_messages
    if not _asks_current_clock(user_message):
        return None
    return ForcedStep(
        invoke_name=_CLOCK_INVOKE,
        objective="回答用户时区下的当前时间",
        goal_if_empty="回答用户时区下的当前时间",
    )


def _attachment_force(user_message: str, conversation_messages: Sequence[Any] | None) -> ForcedStep | None:
    if not looks_like_attachment_file_task(user_message, conversation_messages=conversation_messages):
        return None
    priors = collect_generated_attachment_filenames(conversation_messages)
    prior_ext = priors[-1].rsplit(".", 1)[-1].lower() if priors and "." in priors[-1] else ""
    objective = "生成可下载的报告/文档附件"
    requested_type = requested_attachment_file_type(user_message)
    if prior_ext:
        objective = f"按上一份 .{prior_ext} 生成修改后的新版本，禁止改成其他格式"
    elif requested_type:
        objective = f"生成可下载的 .{requested_type} 文件"
    return ForcedStep(invoke_name=_ATTACHMENT_INVOKE, objective=objective, goal_if_empty="生成报告附件")


_SPECS: tuple[_ResidentSpec, ...] = (
    _ResidentSpec(
        catalog_name=CatalogName("current_time"),
        invoke_name=_CLOCK_INVOKE,
        scope_policy=_ScopePolicy.ALL_CHATS,
        picker=_PickerListing.HIDDEN,
        lightweight=True,
        yields_to_ppt_master=False,
        guidance_marker="【当前时间】",
        guidance=_CLOCK_GUIDANCE,
        catalog_hint=_CLOCK_CATALOG_HINT,
        planner_rule=_CLOCK_PLANNER_RULE,
        force=_clock_force,
    ),
    _ResidentSpec(
        catalog_name=CatalogName("attachment_file"),
        invoke_name=_ATTACHMENT_INVOKE,
        scope_policy=_ScopePolicy.OPERATIONAL_ONLY,
        picker=_PickerListing.LISTED,
        lightweight=True,
        yields_to_ppt_master=True,
        guidance_marker="【附件生成】",
        guidance=_ATTACHMENT_GUIDANCE,
        catalog_hint=_ATTACHMENT_CATALOG_HINT,
        planner_rule=_ATTACHMENT_PLANNER_RULE,
        force=_attachment_force,
    ),
)


def _scope_for_skill_type(skill_type: int) -> _ChatToolScope:
    if skill_type == SkillTypeChoices.KNOWLEDGE_TOOL:
        return _ChatToolScope.KNOWLEDGE
    return _ChatToolScope.OPERATIONAL


def _in_scope(spec: _ResidentSpec, scope: _ChatToolScope) -> bool:
    if spec.scope_policy is _ScopePolicy.ALL_CHATS:
        return True
    return scope is _ChatToolScope.OPERATIONAL


def _runtime_descriptor(catalog_name: str) -> dict:
    descriptor = {
        "name": catalog_name,
        "url": f"langchain:{catalog_name}",
        "enable_auth": False,
        "auth_token": "",
        "extra_tools_prompt": "",
        "extra_param_prompt": {},
    }
    ToolsServer.model_validate(descriptor)
    return descriptor


def _server_catalog_name(tool: Any) -> str:
    if isinstance(tool, dict):
        return str(tool.get("name") or "")
    return str(getattr(tool, "name", "") or "")


def install_resident_tools(chat_kwargs: dict, skill_type: int) -> None:
    """按会话类型补上常驻工具和提示。目录名或提示标记已在时不重复追加。"""
    scope = _scope_for_skill_type(skill_type)
    tools = chat_kwargs.get("tools_servers")
    if not isinstance(tools, list):
        tools = []
        chat_kwargs["tools_servers"] = tools
    prompt = chat_kwargs.get("system_message_prompt")
    if not isinstance(prompt, str):
        prompt = ""
    for spec in _SPECS:
        if not _in_scope(spec, scope):
            continue
        if not any(_server_catalog_name(tool) == spec.catalog_name for tool in tools):
            tools.append(_runtime_descriptor(spec.catalog_name))
        if spec.guidance_marker not in prompt:
            prompt += spec.guidance
    chat_kwargs["system_message_prompt"] = prompt


def forced_resident_steps(
    user_message: str,
    available_invoke_names: AbstractSet[str],
    *,
    conversation_messages: Sequence[Any] | None = None,
    ppt_master: bool = False,
) -> tuple[ForcedStep, ...]:
    """本轮必须包含的步骤。只包含已经加载、且没有让给 ppt-master 的常驻工具。"""
    loaded = {str(name) for name in available_invoke_names}
    steps: list[ForcedStep] = []
    for spec in _SPECS:
        if spec.invoke_name not in loaded:
            continue
        if ppt_master and spec.yields_to_ppt_master:
            continue
        step = spec.force(user_message, conversation_messages)
        if step is not None:
            steps.append(step)
    return tuple(steps)


def resident_catalog_hints(available_invoke_names: AbstractSet[str]) -> tuple[str, ...]:
    """已加载常驻工具的能力导读，顺序与常驻表一致。"""
    loaded = {str(name) for name in available_invoke_names}
    return tuple(spec.catalog_hint for spec in _SPECS if spec.invoke_name in loaded and spec.catalog_hint)


def resident_planner_rules() -> str:
    """规划器系统提示里的常驻规则，顺序与常驻表一致。"""
    return "".join(spec.planner_rule for spec in _SPECS)


def picker_hidden_catalog_names() -> frozenset[CatalogName]:
    """工具列表要藏起来、但保留 SkillTools 行和已保存技能 JSON 的目录名。"""
    return frozenset(spec.catalog_name for spec in _SPECS if spec.picker is _PickerListing.HIDDEN)


def lightweight_invoke_names() -> frozenset[InvokeName]:
    """单独出现时不算业务工具的调用名。"""
    return frozenset(spec.invoke_name for spec in _SPECS if spec.lightweight)
