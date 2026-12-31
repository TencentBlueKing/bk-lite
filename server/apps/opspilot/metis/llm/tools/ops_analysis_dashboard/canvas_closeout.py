"""画布提案投递后的收口判断和面向用户的说明。"""

from __future__ import annotations

import json
import re

from langchain_core.messages import BaseMessage, ToolMessage

REUSED_PRIOR_RESULT = "reused_prior_result"


def tools_invoked_in_step(messages: list[BaseMessage] | None) -> list[str]:
    names: list[str] = []
    for message in messages or []:
        if not isinstance(message, ToolMessage):
            continue
        name = str(getattr(message, "name", "") or "").strip()
        if name and name not in names:
            names.append(name)
    return names


_CANVAS_PROPOSAL_TOOLS = frozenset({"prepare_dashboard_proposal", "prepare_screen_proposal"})
_CANVAS_WRITE_FLOW_TOOLS = _CANVAS_PROPOSAL_TOOLS | {
    "describe_dashboard_capability",
    "describe_screen_capability",
    "describe_datasource_capability",
    "search_data_sources",
    "resolve_dashboard_data_origin",
}
_CANVAS_DELIVERED_NOTICE = "方案已交给当前页面，尚未确认应用，也尚未保存。"
_TOOL_FAIL_PREFIX_RE = re.compile(r"^工具\s+\S+\s+执行失败:\s*")
_MODEL_ONLY_NOTICE_RE = re.compile(r"回复只能说明没有写入和原因[^。\n]*。?|不要把这段提示给用户。?")


def _tool_result_payload(content):
    if isinstance(content, dict):
        return content
    text = str(content or "").strip()
    if not text:
        return None
    if text[0] not in "{[":
        marker = "执行失败:"
        if marker in text:
            text = text.split(marker, 1)[1].strip()
        if not text or text[0] not in "{[":
            return None
    try:
        payload = json.loads(text)
    except (TypeError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _delivered_page_action(messages) -> dict | None:
    found = None
    for message in messages or []:
        if not isinstance(message, ToolMessage):
            continue
        if str(getattr(message, "name", "") or "") not in _CANVAS_PROPOSAL_TOOLS:
            continue
        payload = _tool_result_payload(getattr(message, "content", None))
        if not isinstance(payload, dict) or payload.get("success") is not True:
            continue
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        turn = data.get("turn") if isinstance(data.get("turn"), dict) else {}
        delivered = turn.get("delivered") is True or data.get("delivered") is True
        if data.get("ok") is True and (isinstance(data.get("pageAction"), dict) or delivered):
            found = data
    return found


def canvas_proposal_delivered(messages) -> bool:
    return _delivered_page_action(messages) is not None


def drop_canvas_write_followups(steps):
    """投递完成后去掉同一写入任务的查阅和准备步骤，保留独立任务。"""
    kept = []
    for step in steps or []:
        tools = {str(name) for name in (getattr(step, "tools", None) or []) if name}
        if tools & _CANVAS_PROPOSAL_TOOLS or (tools and tools <= _CANVAS_WRITE_FLOW_TOOLS):
            continue
        kept.append(step)
    return kept


def canvas_failures_after_delivery(failures, messages):
    """成功投递前的提案失败只保留为历史，不再决定当前步骤成败。"""
    delivered_at = None
    for index, message in enumerate(messages or []):
        if canvas_proposal_delivered([message]):
            delivered_at = index
    if delivered_at is None:
        return list(failures or [])
    kept = []
    for args, receipt in failures or []:
        name = str(getattr(receipt, "name", "") or "")
        if name in _CANVAS_PROPOSAL_TOOLS:
            receipt_at = next((index for index, message in enumerate(messages or []) if message is receipt), -1)
            if receipt_at < delivered_at:
                continue
        kept.append((args, receipt))
    return kept


def _component_id(item: dict) -> str:
    return str(item.get("i") or item.get("id") or "")


def _component_label(item: dict) -> str:
    label = item.get("title") or item.get("name")
    return label.strip() if isinstance(label, str) and label.strip() != _component_id(item) else ""


def attach_canvas_labels(result: dict, before, written) -> None:
    """差量只含获准写入的字段，缺失的显示名从当前画布取，留在回执里。"""
    targets = {
        _component_id(item) for item in [*(written or []), *(result.get("skipped") or [])] if isinstance(item, dict) and not _component_label(item)
    }
    labels = {}
    for item in before or []:
        if not isinstance(item, dict):
            continue
        ident = _component_id(item)
        if ident and ident in targets and (label := _component_label(item)):
            labels[ident] = label
    if labels:
        result["componentLabels"] = labels


def canvas_delivery_notice(messages) -> str:
    data = _delivered_page_action(messages)
    if not data:
        return ""
    action = data.get("pageAction") if isinstance(data.get("pageAction"), dict) else {}
    proposal = ((action.get("value") or {}).get("proposal") or {}) if isinstance(action.get("value"), dict) else {}
    items = proposal.get("items") if isinstance(proposal.get("items"), list) else proposal.get("layout")
    labels = data.get("componentLabels") or {}

    def display_name(item):
        return _component_label(item) or labels.get(_component_id(item)) or "未命名组件"

    names, removed = [], []
    for item in items or []:
        if isinstance(item, dict):
            target = removed if item.get("removed") is True else names
            target.append(display_name(item))
    skipped = list(dict.fromkeys(display_name(item) for item in data.get("skipped") or [] if isinstance(item, dict)))
    notice = _CANVAS_DELIVERED_NOTICE
    if names:
        notice += "这次交给页面的组件是：" + "、".join(names) + "。"
    if removed:
        notice += "拟移除的组件：" + "、".join(removed) + "。"
    if skipped:
        notice += "未送出的项：" + "、".join(skipped) + "。"
    notice += "应用结果和筛选范围以页面显示为准。"
    return notice


def tool_result_requests_stop(content, name="") -> bool:
    if str(name or "") not in _CANVAS_WRITE_FLOW_TOOLS:
        return False
    payload = _tool_result_payload(content)
    if not isinstance(payload, dict):
        return False
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    action = data.get("action") or payload.get("action")
    reason = data.get("reason") or payload.get("reason")
    if action == "stop" or reason == "already_delivered":
        return True
    if payload.get("success") is True and data.get("ok") is True:
        turn = data.get("turn") if isinstance(data.get("turn"), dict) else {}
        if isinstance(data.get("pageAction"), dict) or data.get("delivered") is True or turn.get("delivered") is True:
            return True
    return False


def planned_notice_is_canvas_related(notice: str, messages=None) -> bool:
    if canvas_proposal_delivered(messages):
        return True
    for message in messages or []:
        if isinstance(message, ToolMessage) and str(getattr(message, "name", "") or "") in _CANVAS_WRITE_FLOW_TOOLS:
            return True
    text = str(notice or "")
    return any(tool in text for tool in _CANVAS_WRITE_FLOW_TOOLS)


def user_facing_planned_notice(notice: str, *, delivered: bool, facts: str = "", canvas_related: bool = False) -> str:
    if delivered:
        return facts or _CANVAS_DELIVERED_NOTICE
    if not canvas_related:
        text = str(notice or "").strip()
        return text or "这一步没有完成。请稍后重试。"
    lines = []
    for raw_line in str(notice or "").splitlines():
        piece = _TOOL_FAIL_PREFIX_RE.sub("", raw_line.strip())
        payload = _tool_result_payload(piece)
        if isinstance(payload, dict):
            piece = str(payload.get("notice") or payload.get("message") or payload.get("error") or "").strip()
        piece = _MODEL_ONLY_NOTICE_RE.sub("", piece).strip()
        if piece and piece[0] not in "{[" and "_next_step_hint" not in piece:
            lines.append(piece)
    cleaned = "\n".join(lines).strip()
    return cleaned or "这一步没有完成。请稍后重试。"


def build_planned_step_end_payload(
    *,
    step_index: int,
    total_steps: int,
    objective: str,
    planned_tools: list,
    step_messages: list[BaseMessage] | None = None,
    status: str | None = None,
    error: str | None = None,
    reused: bool = False,
) -> dict:
    """规划步结束事件。复用只在调用方明确 reused=True 时打标。"""
    payload: dict = {
        "phase": "end",
        "step_index": step_index,
        "total_steps": total_steps,
        "objective": objective,
        "tools": list(planned_tools),
        "tools_invoked": tools_invoked_in_step(step_messages),
    }
    if status:
        payload["status"] = status
    if error:
        payload["error"] = error
    if reused:
        payload["outcome"] = REUSED_PRIOR_RESULT
    return payload
