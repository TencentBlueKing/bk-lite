"""终止式提问的会话续接标记。

发出选择后本轮结束。下一轮用 conversation_key 取回证据，每张卡只接受一次回复。
存储使用 Django cache，不新增表。
"""

from __future__ import annotations

import time
import uuid
from typing import Any

from django.core.cache import cache
from langchain_core.load import dumpd, load
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

from apps.core.logger import opspilot_logger as logger

PENDING_QUESTION_PREFIX = "opspilot:pending_question"
K8S_ANALYSIS_STASH_PREFIX = "opspilot:k8s_analysis_detail"
PENDING_QUESTION_TTL_SECONDS = 30 * 60
CLEARED_TOOL_RESULT_PLACEHOLDER = "[工具结果已移出上下文，不要因此重复执行有副作用的操作]"
RESULT_PREVIEW = "opspilot_result_preview"
EXPIRED_RESULT_FILE = "opspilot_expired_result_file"
KEEP_RECENT_TOOL_RESULTS = 4
KIND_USER_CHOICE = "user_choice"
KIND_LIMIT_CONTINUE = "limit_continue"
KIND_K8S_REPAIR_MODE = "k8s_repair_mode"
PENDING_KINDS = frozenset({KIND_USER_CHOICE, KIND_LIMIT_CONTINUE, KIND_K8S_REPAIR_MODE})
TERMINAL_CHOICE_METADATA = "opspilot_terminal_choice"
CHOICE_RESOURCE_SUMMARY = "opspilot_choice_resource_summary"

_SAVED_LOG = "event=pending_question_saved conversation_key=%s kind=%s evidence_tokens=%s"
_HIT_LOG = "event=pending_question_hit conversation_key=%s kind=%s evidence_tokens=%s"
_EXPIRED_LOG = "event=pending_question_expired conversation_key=%s kind=%s evidence_tokens=%s"


def resolve_conversation_key(
    *,
    bot_id: Any = None,
    session_id: Any = None,
    thread_id: Any = None,
    skill_session_id: Any = None,
    conversation_key: Any = None,
) -> str:
    """把四个入口的会话标识归一成一个 key。缺标识时返回空串。"""
    explicit = str(conversation_key or "").strip()
    if explicit:
        return explicit
    skill_session = str(skill_session_id or "").strip()
    if skill_session:
        return f"skill:{skill_session}"
    bot = str(bot_id or "").strip()
    session = str(session_id or "").strip()
    if bot and session:
        return f"flow:{bot}:{session}"
    thread = str(thread_id or "").strip()
    if thread:
        return f"thread:{thread}"
    if session:
        return f"session:{session}"
    return ""


def resolve_conversation_key_from_mapping(source: Any) -> str:
    if not isinstance(source, dict):
        return ""
    graph_request = source.get("graph_request")
    extra = {}
    if graph_request is not None:
        raw_extra = getattr(graph_request, "extra_config", None) or {}
        if isinstance(raw_extra, dict):
            extra = raw_extra
    return resolve_conversation_key(
        conversation_key=source.get("conversation_key") or extra.get("conversation_key"),
        bot_id=source.get("bot_id") or extra.get("bot_id"),
        session_id=source.get("session_id") or extra.get("session_id"),
        thread_id=source.get("thread_id") or getattr(graph_request, "thread_id", None) or extra.get("thread_id"),
        skill_session_id=source.get("skill_session_id") or extra.get("skill_session_id"),
    )


def job_confirmation_owner(identity: Any) -> dict[str, Any] | None:
    """Job 始终限于调用者的当前组织；是否包含子组织不改变确认卡归属。"""
    fields = ("username", "domain", "team_id")
    if not isinstance(identity, dict) or not all(identity.get(key) for key in fields):
        return None
    return {key: identity[key] for key in fields}


def _optional_positive_int(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _skill_package_draft(draft: Any) -> dict[str, Any] | None:
    """只保留确认写入要用的字段。正文留在缓存里，不进日志。"""
    if not isinstance(draft, dict):
        return None
    triggers = draft.get("triggers") or []
    if not isinstance(triggers, list):
        triggers = []
    stored = {
        "skill_id": draft.get("skill_id"),
        "name": str(draft.get("name") or ""),
        "description": str(draft.get("description") or ""),
        "triggers": [str(item) for item in triggers if str(item or "").strip()],
        "skill_markdown": str(draft.get("skill_markdown") or ""),
        "files": _draft_files(draft.get("files")),
        "source_type": str(draft.get("source_type") or ""),
        "source_url": str(draft.get("source_url") or ""),
        "github_select": _github_select(draft.get("github_select")),
        "choice_id": str(draft.get("choice_id") or ""),
        "confirm_option": str(draft.get("confirm_option") or ""),
    }
    attach_package_id = _optional_positive_int(draft.get("attach_package_id"))
    if attach_package_id:
        stored["attach_package_id"] = attach_package_id
    return stored


def _github_select(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    candidates = [str(item) for item in raw.get("candidates") or [] if str(item or "").strip()]
    if not candidates:
        return None
    stored = {
        "url": str(raw.get("url") or ""),
        "version": str(raw.get("version") or ""),
        "candidates": candidates,
        "user_text": str(raw.get("user_text") or ""),
    }
    ref = str(raw.get("ref") or "").strip()
    if ref:
        stored["ref"] = ref
    companions = [str(item) for item in raw.get("companions") or [] if str(item or "").strip()]
    if companions:
        stored["companions"] = companions
    skill_files = {}
    raw_files = raw.get("skill_files")
    if isinstance(raw_files, dict):
        for key, files in raw_files.items():
            paths = [str(item) for item in files or [] if str(item or "").strip()]
            if str(key or "").strip() and paths:
                skill_files[str(key)] = paths
    if skill_files:
        stored["skill_files"] = skill_files
    return stored


def _draft_files(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        return []
    files = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        path = str(item.get("path") or "")
        if not path:
            continue
        files.append({"path": path, "content": str(item.get("content") or "")})
    return files


def _cache_key(conversation_key: str) -> str:
    return f"{PENDING_QUESTION_PREFIX}:{conversation_key}"


def _evidence_tokens(messages: list[Any] | None) -> int:
    text = []
    for message in messages or []:
        if isinstance(message, dict):
            text.append(str(message.get("content") or message.get("kwargs", {}).get("content") or ""))
        else:
            text.append(str(getattr(message, "content", "") or ""))
    return len("".join(text)) // 4


def _created_at_ms(payload: dict[str, Any]) -> int:
    try:
        return int(payload.get("created_at") or 0)
    except (TypeError, ValueError):
        return 0


def _is_expired(payload: dict[str, Any], *, now_ms: int | None = None) -> bool:
    created = _created_at_ms(payload)
    if created <= 0:
        return False
    current = int(now_ms if now_ms is not None else time.time() * 1000)
    return current - created > PENDING_QUESTION_TTL_SECONDS * 1000


def collect_evidence_messages(messages: list[Any] | None) -> list[BaseMessage]:
    """只保留当前用户消息之后的 AI tool_calls 与 ToolMessage。"""
    items = list(messages or [])
    last_human = -1
    for index, message in enumerate(items):
        if isinstance(message, HumanMessage) or getattr(message, "type", "") == "human":
            last_human = index
    current = items[last_human + 1 :] if last_human >= 0 else items
    evidence: list[BaseMessage] = []
    for message in current:
        tool_calls = getattr(message, "tool_calls", None) or []
        message_type = str(getattr(message, "type", "") or "")
        if tool_calls and message_type in {"ai", "AIMessage"}:
            evidence.append(message)
            continue
        if isinstance(message, ToolMessage) or message_type == "tool":
            evidence.append(message)
    # 清理早期结果的正文，保留调用配对、业务回执和宿主生成的大结果摘要。
    result_indexes = [
        i for i, message in enumerate(evidence) if isinstance(message, ToolMessage) and message.content != CLEARED_TOOL_RESULT_PLACEHOLDER
    ]
    for i in result_indexes[:-KEEP_RECENT_TOOL_RESULTS]:
        message = evidence[i]
        evidence[i] = message.model_copy(update={"content": CLEARED_TOOL_RESULT_PLACEHOLDER})
    return evidence


def _expire_result_file(message: ToolMessage) -> ToolMessage:
    metadata = dict(message.response_metadata)
    preview = metadata.pop(RESULT_PREVIEW, None)
    if preview is None:
        # 已发出的旧选择卡只有文件通知，可能已被裁掉摘要。
        prefix = "Tool result too large, the result of this tool call was saved in the filesystem at this path: /large_tool_results/"
        if not message.text.startswith(prefix):
            return message
        preview = message.text.partition("\n")[2].partition("\n")[2][:512]
    metadata[EXPIRED_RESULT_FILE] = True
    return message.model_copy(update={"content": f"[上一轮结果文件已失效，仅保留摘要]\n{preview}", "response_metadata": metadata})


def serialize_evidence(messages: list[Any] | None) -> list[dict[str, Any]]:
    serialized = []
    for message in messages or []:
        if isinstance(message, BaseMessage):
            serialized.append(dumpd(message))
    return serialized


def deserialize_evidence(raw: Any) -> list[BaseMessage]:
    if not isinstance(raw, list):
        return []
    messages: list[BaseMessage] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        loaded = load(item)
        if isinstance(loaded, BaseMessage):
            messages.append(_expire_result_file(loaded) if isinstance(loaded, ToolMessage) else loaded)
    return messages


def format_choice_text(question: str, question_type: str, options: list[Any] | None) -> str:
    """问题加编号选项。confirm 固定为是/否，text 只有问题。"""
    title = str(question or "").strip()
    if question_type == "text":
        return title
    if question_type == "confirm":
        labels = ["是", "否"]
    else:
        labels = []
        for option in options or []:
            if isinstance(option, dict):
                label = str(option.get("label") or option.get("key") or "").strip()
            else:
                label = str(option or "").strip()
            if label:
                labels.append(label)
    if not labels:
        return title
    lines = [title, ""] if title else []
    lines.extend(f"{index}. {label}" for index, label in enumerate(labels, start=1))
    return "\n".join(lines).strip()


def choice_options(question_type: str, options: list[Any] | None) -> tuple[list[dict[str, Any]], bool]:
    if question_type == "confirm":
        return (
            [
                {"key": "yes", "label": "是", "description": "", "recommended": False},
                {"key": "no", "label": "否", "description": "", "recommended": False},
            ],
            False,
        )
    if question_type == "text":
        return [], False
    normalized = []
    for option in options or []:
        if isinstance(option, dict):
            label = str(option.get("label") or option.get("key") or "").strip()
        else:
            label = str(option or "").strip()
        if label:
            normalized.append({"key": label, "label": label, "description": "", "recommended": False})
    return normalized, question_type == "multi_select"


def build_choice_request(
    *,
    question: str,
    question_type: str,
    options: list[Any] | None,
    execution_id: str,
    node_id: str,
    description: str = "",
) -> dict[str, Any]:
    from apps.opspilot.metis.llm.chain.report_renderers.k8s import build_a2ui_report_contract

    options_data, multiple = choice_options(question_type, options)
    return {
        "execution_id": execution_id,
        "node_id": node_id,
        "choice_id": uuid.uuid4().hex[:8],
        "a2ui": build_a2ui_report_contract(
            component="user-choice",
            event_name="user_choice_request",
            actions=[],
        ),
        "title": question,
        "description": description,
        "options": options_data,
        "multiple": multiple,
        "min_select": 1 if options_data else 0,
        "max_select": len(options_data) if multiple else (1 if options_data else 0),
        "display_hint": "text" if question_type == "text" else "auto",
    }


def save_pending_question(
    conversation_key: str,
    payload: dict[str, Any],
) -> dict[str, Any] | None:
    key = str(conversation_key or "").strip()
    if not key:
        return None
    kind = str(payload.get("kind") or "")
    if kind not in PENDING_KINDS:
        return None
    evidence = payload.get("evidence_messages") or []
    stored = {
        "claim_id": uuid.uuid4().hex,
        "kind": kind,
        "choice_id": str(payload.get("choice_id") or ""),
        "execution_id": str(payload.get("execution_id") or ""),
        "node_id": str(payload.get("node_id") or ""),
        "question": str(payload.get("question") or ""),
        "options": list(payload.get("options") or []),
        "question_text": str(payload.get("question_text") or ""),
        "evidence_messages": evidence if isinstance(evidence, list) else [],
        "k8s_analysis": payload.get("k8s_analysis"),
        "created_at": int(payload.get("created_at") or time.time() * 1000),
    }
    if kind == KIND_USER_CHOICE and payload.get("user_requests"):
        stored["user_requests"] = list(payload["user_requests"])
    if kind in {KIND_USER_CHOICE, KIND_LIMIT_CONTINUE} and payload.get("planned_completed_steps"):
        stored["planned_completed_steps"] = list(payload["planned_completed_steps"])
    if kind == KIND_USER_CHOICE and payload.get("job_confirmation"):
        stored["job_confirmation"] = payload["job_confirmation"]
    elif kind == KIND_USER_CHOICE and payload.get("tool_input_call_id"):
        stored["tool_input_call_id"] = payload["tool_input_call_id"]
    for field in ("job_target_choice", "selected_job_target", "job_target_inventory"):
        if payload.get(field):
            stored[field] = payload[field]
    draft = _skill_package_draft(payload.get("skill_package_draft"))
    if draft is not None:
        stored["skill_package_draft"] = draft
    cache.set(_cache_key(key), stored, PENDING_QUESTION_TTL_SECONDS)
    logger.info(_SAVED_LOG, key, kind, _evidence_tokens(stored["evidence_messages"]))
    return stored


def peek_pending_question(conversation_key: str) -> dict[str, Any] | None:
    key = str(conversation_key or "").strip()
    if not key:
        return None
    payload = cache.get(_cache_key(key))
    if not isinstance(payload, dict):
        return None
    if _is_expired(payload):
        if cache.add(_answered_key(key, payload), True, PENDING_QUESTION_TTL_SECONDS):
            logger.info(_EXPIRED_LOG, key, payload.get("kind") or "", _evidence_tokens(payload.get("evidence_messages")))
        return None
    if cache.get(_answered_key(key, payload)):
        return None
    return payload


def _answered_key(key: str, payload: dict[str, Any]) -> str:
    # 发布前生成的卡片也可能仍处于 30 分钟的有效期内。
    claim_id = payload.get("claim_id") or payload.get("created_at")
    return f"{_cache_key(key)}:answered:{claim_id}"


def _claimed_job_key(key: str) -> str:
    return f"{_cache_key(key)}:claimed-job"


def peek_claimed_job_confirmation(conversation_key: str, choice_id: str) -> dict[str, Any] | None:
    """返回本会话最近已领取的作业卡证据，只供查回原作业。"""
    if not isinstance(choice_id, str) or not 0 < len(choice_id) <= 64:
        return None
    key = str(conversation_key or "").strip()
    if not key:
        return None
    payload = cache.get(_claimed_job_key(key))
    if not isinstance(payload, dict):
        return None
    marker = payload.get("job_confirmation")
    if not isinstance(marker, dict) or marker.get("recovery_allowed") is not True or marker.get("choice_id") != choice_id or _is_expired(payload):
        return None
    return payload if cache.get(_answered_key(key, payload)) else None


def consume_pending_question(conversation_key: str, *, expected: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """只领取读到的这张卡，并发回复不能移除后来签发的卡。"""
    key = str(conversation_key or "").strip()
    payload = peek_pending_question(key)
    if payload is None or (expected is not None and _answered_key(key, payload) != _answered_key(key, expected)):
        return None
    if not cache.add(_answered_key(key, payload), True, PENDING_QUESTION_TTL_SECONDS):
        return None
    marker = payload.get("job_confirmation")
    if isinstance(marker, dict) and marker.get("recovery_allowed") is True:
        cache.set(_claimed_job_key(key), payload, PENDING_QUESTION_TTL_SECONDS)
    logger.info(_HIT_LOG, key, payload.get("kind") or "", _evidence_tokens(payload.get("evidence_messages")))
    return payload


def allows_user_questions(extra: dict | None) -> bool:
    """能否在当前会话等待收件人回复，与工具审批策略独立。"""
    return not isinstance(extra, dict) or (extra.get("unattended") is not True and extra.get("reply_channel") != "WECOM_BOT")


def is_numbered_question(text: str) -> bool:
    """识别询问后跟编号选项的消息，保留普通报告里的编号分项。"""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for heading, first, second in zip(lines, lines[1:], lines[2:]):
        if not first.startswith(("1.", "1、")) or not second.startswith(("2.", "2、")):
            continue
        options = (first[2:].strip().casefold(), second[2:].strip().casefold())
        if options in {("是", "否"), ("yes", "no"), ("确认", "取消")}:
            return True
        if any(word in heading.casefold() for word in ("请选择", "请确认", "你希望", "您希望", "选择哪", "please choose", "please select", "would you like")):
            return True
    return False


def messages_include_terminal_choice(messages: list[Any] | None) -> bool:
    """只有本步发卡产生的回执可以暂停外层计划。"""
    for message in messages or []:
        if isinstance(message, AIMessage):
            receipt = message.response_metadata
        elif (
            isinstance(message, ToolMessage)
            and message.status == "success"
            and message.name in {"request_user_choice", "prepare_conversation_skill_package"}
        ):
            receipt = message.artifact
        else:
            continue
        choice_id = receipt.get(TERMINAL_CHOICE_METADATA) if isinstance(receipt, dict) else None
        if isinstance(choice_id, str) and choice_id:
            return True
    return False


def store_k8s_analysis_details(execution_id: str, deployments: list[Any]) -> None:
    execution = str(execution_id or "").strip()
    if not execution:
        return
    cache.set(f"{K8S_ANALYSIS_STASH_PREFIX}:{execution}", list(deployments or []), PENDING_QUESTION_TTL_SECONDS)


def take_k8s_analysis_details(execution_id: str) -> list[Any]:
    execution = str(execution_id or "").strip()
    if not execution:
        return []
    key = f"{K8S_ANALYSIS_STASH_PREFIX}:{execution}"
    details = cache.get(key)
    cache.delete(key)
    return list(details) if isinstance(details, list) else []
